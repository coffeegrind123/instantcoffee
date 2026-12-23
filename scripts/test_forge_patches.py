#!/usr/bin/env python3
"""Do the build-time forge patches actually BEHAVE? Runs inside the built image.

    docker run --rm --entrypoint python instantcoffee/proxy:ci /work/scripts/test_forge_patches.py

WHY THIS EXISTS, GIVEN THE PATCHES ALREADY FAIL THE BUILD

Each patch verifies the exact source text before rewriting and exits non-zero if
forge has changed it, so an upgrade cannot silently ship unpatched. That is a
check on the INPUT. It says nothing about the output: a patch can apply cleanly
to text that has moved underneath it and produce a package that imports, starts,
serves, and does the wrong thing. Every defect these patches exist to fix was
exactly that shape — forge ran perfectly and returned the wrong field.

So this drives the patched functions directly, in the image, with no server and
no GPU. Where it can, it drives the WHOLE proxy path — handle_chat_completions,
run_inference, the real LlamafileClient and its parser, the real validator and
converters — with only the HTTP transport faked, so a check sees what pi would
see. It is the cheapest gate this repo has for the one class of bug that has
cost it the most.

Ported to forge 0.11 (canonical RichMessage primitives) on 2026-12-19; see
context/design/forge-0.11-port.md, which also has the 0.11.4 pass (2026-12-23):
two patches dropped, three shrunk. Every check is guarded, so on an UNPATCHED
image the run reports each live defect as its own FAIL instead of stopping at
the first missing name — which is how the port's per-patch evidence was taken.

WHAT IT PINS

  merge_consecutive     (dropped at 0.11: fixed upstream in 0.10.1) list content
                        on adjacent same-role messages merges instead of raising
  image_ingress         image blocks reach the backend in place, on both wires,
                        and unknown block kinds are still refused
  cached_tokens         prompt_tokens_details survives the usage rebuild
  reasoning_passthrough finish_reason is the backend's rather than "stop", is
                        never "tool_calls" for calls the client is not given,
                        and is never replayed to the backend as a message field.
                        (A reasoning-only turn surviving is upstream's since
                        0.11.2, and pinned here.)
  toolcall_content      (dropped at 0.11.4: fixed upstream in 0.11.2) on a
                        tool-call turn the model's CONTENT is content and its
                        REASONING is reasoning_content — never merged, under any
                        replay policy
  toolcall_passthrough  on the branch an AGENT turn takes — a text reply to a
                        request carrying tools, which forge counts as a
                        validation failure — the reasoning survives and the
                        finish_reason is the backend's rather than "stop",
                        streaming or not, under the same replay policy as every
                        other turn
  merge_across_tools    two user turns either side of a tool-call/tool-result
                        pair stay separate, adjacent ones still merge, and
                        FORGE_MERGE_ACROSS_TOOLS=1 restores the old behaviour
  anthropic_reasoning   on the ANTHROPIC wire reasoning is on a top-level key
                        and NEVER in `content` — the block type prinny forwards
                        — and stop_reason is the backend's rather than
                        "end_turn"; signed native thinking stays a native block
  empty_turn            a validation failure with no attempt left RAISES, so it
                        reaches the passthrough branch, instead of falling out
                        of run_inference's loop and returning an empty 200 with
                        no usage, no finish_reason and no log line
  text_sse_passthrough  (dropped at 0.11.4: toolcall_passthrough renders the
                        text path through upstream's reply builder instead, so
                        these fail without it) the OpenAI SSE text path — the
                        one pi takes on every turn — carries the reasoning in
                        its own field and the backend's finish_reason
  stream_timeout        (dropped at 0.10.0) a read timeout out of
                        OpenAICompatClient.send_stream is a BackendError(408)
  llamafile_timeout     the same, on the client the proxy actually uses —
                        LlamafileClient.send and send_stream
  sse_error_shape       a failure after the SSE headers went out reaches the
                        client as a non-empty error OBJECT and a terminal
                        finish_reason — and never as a natural "stop"
  backend_error_detail  the backend's own sentence reaches the client instead of
                        a bare "Backend returned 500" — lifted out of a JSON
                        error envelope only
  tool_schema           (dropped at 0.11: ToolDefinition keeps the schema) a
                        type list, anyOf, oneOf, allOf, $ref, const or untyped
                        property reaches the backend exactly as the client sent it
  atem_rescue           a tool call written as Meta Muse Glimmer 1.5's ATEM text
                        is rescued, with values converted by the tool's schema,
                        and a truncated or unknown one is not

Flags are checked in both directions on purpose. A test that only proves the new
behaviour cannot tell a working flag from a flag that is never read.
"""

from __future__ import annotations

import asyncio
import copy
import importlib
import json
import os
import sys
from contextlib import contextmanager

PASSED = 0
FAILED = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASSED, FAILED
    if cond:
        PASSED += 1
        print(f"  PASS  {name}")
    else:
        FAILED += 1
        print(f"  FAIL  {name}" + (f"  — {detail}" if detail else ""))


def eq(name: str, got, want) -> None:
    check(name, got == want, f"got {got!r}, want {want!r}")


@contextmanager
def guarded(label: str):
    """A raise inside one group is ONE failure, not the end of the run.

    On an unpatched image the patched names do not exist; that has to show up
    as a failure of the group that needs them, with every later group still run.
    """
    try:
        yield
    except Exception as exc:  # noqa: BLE001 — the exception is the verdict
        check(f"{label} (raised)", False, f"{type(exc).__name__}: {exc}")


# ── a fake llama-server, and the real proxy path in front of it ──────────────


class _Resp:
    def __init__(self, status: int, payload=None, text: str | None = None):
        self.status_code = status
        self._payload = payload
        self.text = text if text is not None else json.dumps(payload)

    def json(self):
        return self._payload if self._payload is not None else json.loads(self.text)


class _FakeHTTP:
    """Stands in for LlamafileClient._http; records every body it is sent."""

    def __init__(self, responses):
        import httpx

        self.headers = httpx.Headers()
        self.responses = list(responses)
        self.bodies: list[dict] = []

    async def post(self, url, json=None, headers=None):  # noqa: A002 — httpx's name
        self.bodies.append(copy.deepcopy(json))
        return self.responses.pop(0)


def llama(content="", reasoning=None, tool_calls=None, finish="stop", usage=None):
    """One llama-server /v1/chat/completions 200, shaped as llama sends it."""
    message = {"role": "assistant", "content": content}
    if reasoning is not None:
        message["reasoning_content"] = reasoning
    if tool_calls:
        message["tool_calls"] = tool_calls
    return _Resp(200, {
        "choices": [{"index": 0, "message": message, "finish_reason": finish}],
        "usage": usage or {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    })


def call(name, arguments, cid="c1"):
    return {"id": cid, "type": "function",
            "function": {"name": name, "arguments": arguments}}


def make_client(responses):
    from forge.clients.llamafile import LlamafileClient

    client = LlamafileClient("test-model.gguf", base_url="http://backend/v1")
    client._http = _FakeHTTP(responses)
    return client


def proxy(body, responses, *, protocol="openai", max_retries=0, max_tool_errors=2,
          replay="full"):
    """Drive handle_chat_completions end to end. Returns (client-facing out, backend bodies)."""
    from forge._backend_profiles import ClientAdapter
    from forge.context.manager import ContextManager
    from forge.context.strategies import NoCompact
    from forge.proxy import handler

    client = make_client(responses)
    prepared = handler._prepare_request(body, client, ClientAdapter.LLAMAFILE, protocol=protocol)
    out = asyncio.run(handler.handle_chat_completions(
        body, client, ContextManager(strategy=NoCompact(), budget_tokens=None),
        ClientAdapter.LLAMAFILE, prepared,
        max_retries=max_retries, max_tool_errors=max_tool_errors,
        protocol=protocol, reasoning_replay=replay,
    ))
    return out, client._http.bodies


BASH_TOOL = {"type": "function", "function": {
    "name": "bash", "description": "run a command",
    "parameters": {"type": "object", "properties": {"command": {"type": "string"}},
                   "required": ["command"]}}}


def msg_of(out):
    return out["choices"][0]["message"]


def sse_deltas(events):
    return [c["delta"] for e in events for c in e.get("choices", [])]


def main() -> int:
    import httpx

    from forge.core.messages import (
        MessageRole, ReasoningPart, RichMessage, TextPart, ToolCallPart, ValidArguments,
    )
    from forge.errors import BackendError, ToolCallError
    from forge.proxy import convert, handler

    def reply(*parts, finish=None):
        message = RichMessage(MessageRole.ASSISTANT, list(parts))
        # Assigned, not passed: on an unpatched image the field does not exist,
        # and the checks that do not need it should still report.
        if finish:
            message.finish_reason = finish
        return message

    # ── merge_consecutive (DROPPED at 0.11.1: fixed upstream in 0.10.1) ──────
    print("\nmerge_consecutive (dropped: forge 0.10.1 merges list content natively)")
    from forge.clients import llamafile

    with guarded("list-content merge"):
        merged = llamafile._merge_consecutive([
            {"role": "user", "content": [{"type": "text", "text": "U1"}]},
            {"role": "user", "content": "U2"},
        ])
        eq("two adjacent user turns, one with LIST content, merge into one", len(merged), 1)
        content = merged[0]["content"]
        check("...as blocks, not a TypeError or a flattened string", isinstance(content, list),
              repr(content))
        texts = [b.get("text") for b in content if isinstance(b, dict)]
        check("...and both texts survive", "U1" in texts and "U2" in texts, repr(texts))
        merged = llamafile._merge_consecutive([
            {"role": "user", "content": [{"type": "image_url", "image_url": {"url": "x"}}]},
            {"role": "user", "content": [{"type": "text", "text": "U2"}]},
        ])
        check("...and a non-text block survives the merge itself",
              any(b.get("type") == "image_url" for b in merged[0]["content"]))
        eq("string+string keeps upstream's blank-line join",
           llamafile._merge_consecutive([{"role": "user", "content": "a"},
                                         {"role": "user", "content": "b"}])[0]["content"],
           "a\n\nb")

    with guarded("list-content merge, end to end"):
        out, bodies = proxy({"messages": [
            {"role": "user", "content": [{"type": "text", "text": "first try"}]},
            {"role": "user", "content": [{"type": "text", "text": "retyped"}]},
        ]}, [llama("hi")])
        sent = bodies[0]["messages"]
        eq("the retyped-question request reaches the backend as ONE user turn", len(sent), 1)
        check("...carrying both texts", "first try" in json.dumps(sent) and "retyped" in json.dumps(sent))

    # ── image_ingress ─────────────────────────────────────────────────────────
    print("\npatches/forge_image_ingress.py")
    PNG = "data:image/png;base64,iVBORw0KGgo="
    image = {"type": "image_url", "image_url": {"url": PNG, "detail": "high"}}
    text = lambda t: {"type": "text", "text": t}  # noqa: E731
    with guarded("image in a user turn"):
        _, bodies = proxy({"messages": [{"role": "user", "content": [
            text("before"), image, text("after")]}]}, [llama("x")])
        eq("an image reaches the backend verbatim, in its place between the texts",
           bodies[0]["messages"][0]["content"], [text("before"), image, text("after")])
    with guarded("image with tools"):
        _, bodies = proxy({"messages": [
            {"role": "user", "content": "look"},
            {"role": "assistant", "content": None, "tool_calls": [call("bash", '{"command": "ls"}')]},
            {"role": "tool", "tool_call_id": "c1", "content": [text("shot"), image]},
            {"role": "user", "content": [image]},
            {"role": "user", "content": "what is it?"}], "tools": [BASH_TOOL]}, [llama("x")])
        sent = bodies[0]["messages"]
        eq("an image in a tool result survives", sent[2]["content"], [text("shot"), image])
        check("an image-only turn merged with the next keeps both",
              len(sent) == 4 and image in sent[3]["content"] and text("what is it?") in sent[3]["content"],
              repr(sent[3:]))
    with guarded("anthropic images"):
        b64 = {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                           "data": "iVBORw0KGgo="}}
        url = {"type": "image", "source": {"type": "url", "url": "https://example.com/a.png"}}
        want = {"type": "image_url", "image_url": {"url": PNG}}
        _, bodies = proxy({"max_tokens": 16, "messages": [
            {"role": "user", "content": [text("a"), b64, url]},
            {"role": "assistant", "content": [
                {"type": "tool_use", "id": "t1", "name": "shot", "input": {}}]},
            {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "t1", "content": [b64]}]}]},
            [llama("x")], protocol="anthropic")
        sent = bodies[0]["messages"]
        eq("Anthropic image blocks become image_url for llama", sent[0]["content"],
           [text("a"), want, {"type": "image_url", "image_url": {"url": "https://example.com/a.png"}}])
        eq("...inside a tool_result too", sent[2]["content"], [want])
    with guarded("anthropic renderer"):
        from forge.core.codecs import anthropic_state, render_anthropic
        _, out = render_anthropic(anthropic_state([{"role": "user", "content": [text("a"), b64, url]}]).messages)
        eq("an Anthropic backend gets its own image shape back", out[0]["content"], [text("a"), b64, url])
    with guarded("malformed and unknown blocks"):
        from forge.proxy.handler import _RequestInputError
        for label, block in (("an unknown block kind", {"type": "input_file", "file": {}}),
                             ("an image_url with no url", {"type": "image_url", "image_url": {}})):
            try:
                proxy({"messages": [{"role": "user", "content": [block]}]}, [llama("x")])
                refused = False
            except _RequestInputError:
                refused = True
            check(f"control: {label} is still REFUSED, not dropped", refused)

    # ── cached_tokens ─────────────────────────────────────────────────────────
    print("\npatches/forge_cached_tokens.py")
    cached_usage = {"prompt_tokens": 11, "completion_tokens": 4, "total_tokens": 15,
                    "prompt_tokens_details": {"cached_tokens": 7}}
    with guarded("cached tokens"):
        out, _ = proxy({"messages": [{"role": "user", "content": "hi"}]},
                       [llama("ok", usage=cached_usage)])
        eq("llama's cache counter reaches the client", out["usage"].get("prompt_tokens_details"),
           {"cached_tokens": 7})
        out, _ = proxy({"messages": [{"role": "user", "content": "hi"}], "stream": True},
                       [llama("ok", usage=cached_usage)])
        eq("...on the streaming shape too", out[-1].get("usage", {}).get("prompt_tokens_details"),
           {"cached_tokens": 7})
        out, _ = proxy({"messages": [{"role": "user", "content": "hi"}], "tools": [BASH_TOOL]},
                       [llama("", tool_calls=[call("bash", '{"command": "ls"}')],
                              finish="tool_calls", usage=cached_usage)])
        eq("...and on a tool-call turn", out["usage"].get("prompt_tokens_details"),
           {"cached_tokens": 7})
        out, _ = proxy({"messages": [{"role": "user", "content": "hi"}]}, [llama("ok")])
        check("no cache read -> no prompt_tokens_details key (byte-identical to upstream)",
              "prompt_tokens_details" not in out["usage"])

    # ── toolcall_content ──────────────────────────────────────────────────────
    print("\ntoolcall_content (dropped: forge 0.11.2 keeps reasoning out of content)")
    tc = reply(ReasoningPart("THINKING", field_name="reasoning_content"), TextPart("SPOKEN"),
               ToolCallPart("weather", ValidArguments({"city": "Paris"})))
    with guarded("tool-call content"):
        msg = msg_of(convert.reply_to_openai(tc, model="m", reasoning_replay="full"))
        eq("content is the model's text, not its reasoning", msg.get("content"), "SPOKEN")
        eq("reasoning goes in reasoning_content", msg.get("reasoning_content"), "THINKING")
        eq("the tool call survives", msg["tool_calls"][0]["function"]["name"], "weather")

        msg = msg_of(convert.reply_to_openai(tc, model="m", reasoning_replay="keep-last"))
        eq("keep-last keeps the content too", msg.get("content"), "SPOKEN")
        eq("keep-last still emits reasoning_content", msg.get("reasoning_content"), "THINKING")

        msg = msg_of(convert.reply_to_openai(tc, model="m", reasoning_replay="none"))
        eq("none drops the reasoning", msg.get("reasoning_content"), None)
        eq("...but never the content", msg.get("content"), "SPOKEN")

        deltas = sse_deltas(convert.reply_to_sse_events(tc, model="m", reasoning_replay="full"))
        eq("streamed content is the model's text",
           "".join(d.get("content") or "" for d in deltas), "SPOKEN")
        eq("streamed reasoning is in its own field",
           "".join(d.get("reasoning_content") or "" for d in deltas), "THINKING")

    with guarded("tool-call content, end to end"):
        out, _ = proxy({"messages": [{"role": "user", "content": "weather?"}], "tools": [BASH_TOOL]},
                       [llama("SPOKEN", reasoning="THINKING",
                              tool_calls=[call("bash", '{"command": "curl wttr.in"}')],
                              finish="tool_calls")], replay="full")
        msg = msg_of(out)
        eq("end to end under FORGE_REASONING_REPLAY=full: content is what the model said",
           msg.get("content"), "SPOKEN")
        eq("...and the reasoning is reasoning_content", msg.get("reasoning_content"), "THINKING")

    # ── reasoning_passthrough ─────────────────────────────────────────────────
    print("\npatches/forge_reasoning_passthrough.py")
    check("RichMessage carries finish_reason", "finish_reason" in RichMessage.__dataclass_fields__)
    with guarded("text builder"):
        out = convert.reply_to_openai(
            reply(ReasoningPart("ONLY-REASONING", field_name="reasoning_content"), TextPart(""),
                  finish="length"), model="m", reasoning_replay="full")
        msg = msg_of(out)
        eq("a reasoning-only turn is not destroyed", msg.get("reasoning_content"), "ONLY-REASONING")
        eq("reasoning is NOT merged into content", msg.get("content"), "")
        eq("finish_reason is the backend's, not a hardcoded stop",
           out["choices"][0]["finish_reason"], "length")

    with guarded("llama client finish_reason"):
        from forge.clients.base import RequestMetadata
        from forge.core.messages import ConversationState

        client = make_client([llama("", reasoning="R", finish="length")])
        state = ConversationState([RichMessage(MessageRole.USER, [TextPart("hi")])])
        got = asyncio.run(client.send(client.render_request(state, None, RequestMetadata())))
        eq("LlamafileClient.send records the backend's finish_reason",
           getattr(got, "finish_reason", None), "length")

        from forge.clients.replies import openai_stream

        class _Lines:
            async def aiter_lines(self):
                yield 'data: {"choices":[{"delta":{"content":"he"}}]}'
                yield 'data: {"choices":[{"delta":{"content":"y"},"finish_reason":"length"}]}'
                yield "data: [DONE]"

        async def _final():
            async for chunk in openai_stream(_Lines(), lambda c: None):
                if chunk.response is not None:
                    return chunk.response

        eq("...and so does the shared stream parser",
           getattr(asyncio.run(_final()), "finish_reason", None), "length")

    with guarded("no-tools passthrough, end to end"):
        out, _ = proxy({"messages": [{"role": "user", "content": "think hard"}]},
                       [llama("", reasoning="ONLY-REASONING", finish="length")])
        msg = msg_of(out)
        eq("end to end: a reasoning-only turn keeps its reasoning",
           msg.get("reasoning_content"), "ONLY-REASONING")
        eq("...and is reported as truncated, not finished", out["choices"][0]["finish_reason"], "length")

    with guarded("no-tools passthrough, streaming"):
        out, _ = proxy({"messages": [{"role": "user", "content": "think hard"}], "stream": True},
                       [llama("", reasoning="ONLY-REASONING", finish="length")])
        eq("...the streamed shape keeps the reasoning too",
           "".join(d.get("reasoning_content") or "" for d in sse_deltas(out)), "ONLY-REASONING")
        eq("...and ends 'length'", out[-1]["choices"][0]["finish_reason"], "length")

    with guarded("calls the client is not given"):
        # Both replies end "tool_calls" at the backend, and both reach the client
        # with no calls in them; repeating the reason would leave it waiting.
        out, _ = proxy({"messages": [{"role": "user", "content": "hi"}]},
                       [llama("TEXT", tool_calls=[call("bash", '{"command": "ls"}')],
                              finish="tool_calls")])
        check("a call nobody asked for is not exposed", "tool_calls" not in msg_of(out), repr(out))
        eq("...and the turn is not reported as 'tool_calls'", out["choices"][0]["finish_reason"], "stop")

        respond = {"type": "function", "function": {
            "name": "respond", "description": "answer",
            "parameters": {"type": "object", "properties": {"message": {"type": "string"}}}}}
        out, _ = proxy({"messages": [{"role": "user", "content": "hi"}], "tools": [BASH_TOOL, respond]},
                       [llama("", reasoning="THINKING",
                              tool_calls=[call("respond", '{"message": "ANSWER"}')],
                              finish="tool_calls")])
        eq("a stripped respond() is its message", msg_of(out).get("content"), "ANSWER")
        eq("...with its reasoning beside it", msg_of(out).get("reasoning_content"), "THINKING")
        eq("...reported as a stop", out["choices"][0]["finish_reason"], "stop")

    with guarded("finish_reason never replayed"):
        # One retry: the first reply (text, with tools on the request) is
        # replayed to the backend in the second request. The field this patch
        # adds must not ride along as a message key.
        _, bodies = proxy({"messages": [{"role": "user", "content": "go"}], "tools": [BASH_TOOL]},
                          [llama("just text", finish="length"),
                           llama("", tool_calls=[call("bash", '{"command": "ls"}')],
                                 finish="tool_calls")], max_retries=1)
        eq("the retry was actually made", len(bodies), 2)
        check("finish_reason is never replayed to the backend as a message field",
              all("finish_reason" not in m for m in bodies[-1]["messages"]),
              json.dumps(bodies[-1]["messages"])[:300])

    # ── toolcall_passthrough ──────────────────────────────────────────────────
    print("\npatches/forge_toolcall_passthrough.py")
    from forge.core.inference import _ToolCallExhausted

    with guarded("exhaustion carrier"):
        exhausted = _ToolCallExhausted("exhausted", raw_response="TEXT", usage=None,
                                       reasoning="THINKING", finish_reason="length")
        eq("the exhaustion carrier keeps the reasoning", exhausted.reasoning, "THINKING")
        eq("...and the real finish_reason", exhausted.finish_reason, "length")
        eq("...and still the text", exhausted.raw_response, "TEXT")

    # The handler reads them with getattr because the `except` clause catches
    # the PUBLIC error, which any other caller may raise without these.
    plain = ToolCallError("no fields here", raw_response="TEXT")
    eq("a plain ToolCallError has no reasoning", getattr(plain, "reasoning", None), None)
    eq("...and no finish_reason", getattr(plain, "finish_reason", None), None)

    with guarded("emitter"):
        out = handler._emit_text("TEXT", "m", "openai", False, usage=None,
                                 reasoning="THINKING", finish_reason="length")
        msg = msg_of(out)
        eq("an exhausted turn keeps its reasoning", msg.get("reasoning_content"), "THINKING")
        eq("reasoning is NOT merged into content", msg.get("content"), "TEXT")
        eq("a truncated agent turn is not reported as a natural stop",
           out["choices"][0]["finish_reason"], "length")

    with guarded("agent turn, end to end"):
        # The majority path: tools on the request, the model answers in text,
        # FORGE_MAX_RETRIES=0 sends it straight to the passthrough branch.
        out, _ = proxy({"messages": [{"role": "user", "content": "done?"}], "tools": [BASH_TOOL]},
                       [llama("TEXT", reasoning="THINKING", finish="length")])
        msg = msg_of(out)
        eq("end to end: the agent turn's text is the content", msg.get("content"), "TEXT")
        eq("...its reasoning survives", msg.get("reasoning_content"), "THINKING")
        eq("...and its finish_reason is the backend's", out["choices"][0]["finish_reason"], "length")

    with guarded("replay policy, both text branches"):
        # What the policy shows a client must not depend on which branch a text
        # reply takes: with tools (this patch) or without (upstream's).
        for label, tools in (("agent turn", {"tools": [BASH_TOOL]}), ("plain chat", {})):
            for policy, want in (("none", None), ("keep-last", "THINKING"), ("full", "THINKING")):
                out, _ = proxy({"messages": [{"role": "user", "content": "hi"}], **tools},
                               [llama("TEXT", reasoning="THINKING")], replay=policy)
                eq(f"{label}, reasoning under {policy}", msg_of(out).get("reasoning_content"), want)
                eq(f"...{label}, content under {policy}", msg_of(out).get("content"), "TEXT")

    # ── merge_across_tools ────────────────────────────────────────────────────
    print("\npatches/forge_merge_across_tools.py")
    tool_pair = [
        {"role": "user", "content": "U1"},
        {"role": "assistant", "content": "A", "tool_calls": [{"id": "c1"}]},
        {"role": "tool", "tool_call_id": "c1", "content": "R"},
        {"role": "user", "content": "U2"},
    ]
    merged = llamafile._merge_consecutive(tool_pair)
    eq("user turns either side of a tool pair stay separate", len(merged), 4)
    eq("...and the newest one is still last", merged[-1]["content"], "U2")

    merged = llamafile._merge_consecutive([{"role": "user", "content": "U1"},
                                           {"role": "user", "content": "U2"}])
    eq("truly adjacent same-role messages still merge", len(merged), 1)
    check("...and both texts survive the merge", "U1" in merged[0]["content"] and "U2" in merged[0]["content"])

    with guarded("merge across tools, end to end"):
        _, bodies = proxy({"messages": [
            {"role": "user", "content": "U1"},
            {"role": "assistant", "content": "", "tool_calls": [call("bash", '{"command": "ls"}')]},
            {"role": "tool", "tool_call_id": "c1", "content": "R"},
            {"role": "user", "content": "U2"},
        ], "tools": [BASH_TOOL]}, [llama("", tool_calls=[call("bash", '{"command": "pwd"}')],
                                         finish="tool_calls")])
        sent = bodies[0]["messages"]
        eq("end to end: the backend sees all four messages, newest instruction last",
           [m["role"] for m in sent], ["user", "assistant", "tool", "user"])

    # The other direction. Without this, a flag that is never read passes.
    os.environ["FORGE_MERGE_ACROSS_TOOLS"] = "1"
    importlib.reload(llamafile)
    eq("FORGE_MERGE_ACROSS_TOOLS=1 restores the upstream merge",
       len(llamafile._merge_consecutive(tool_pair)), 3)
    os.environ.pop("FORGE_MERGE_ACROSS_TOOLS", None)
    importlib.reload(llamafile)
    eq("...and clearing it restores the patched behaviour",
       len(llamafile._merge_consecutive(tool_pair)), 4)

    # ── anthropic_reasoning ───────────────────────────────────────────────────
    #
    # The assertion that matters is the NEGATIVE one: nothing carrying the
    # reasoning may appear anywhere inside `content`, on either the block list
    # or the SSE deltas. vendor/prinny-channel allowlists `text` blocks, so a
    # regression here does not throw or log — it forwards the model's private
    # deliberation to a Matrix room and looks like a normal answer.
    print("\npatches/forge_anthropic_reasoning.py")
    from forge.proxy import convert_anthropic as ca

    SECRET = "PRIVATE-DELIBERATION-MARKER"
    atc = reply(ReasoningPart(SECRET, field_name="reasoning_content"),
                ToolCallPart("Bash", ValidArguments({"command": "ls"})))

    with guarded("anthropic tool-call reply"):
        r = ca.reply_to_anthropic(atc, reasoning_replay="full")
        eq("anthropic tool-call content holds only tool_use blocks",
           sorted({b["type"] for b in r["content"]}), ["tool_use"])
        check("anthropic tool-call reasoning is NOT anywhere in content",
              SECRET not in json.dumps(r["content"]))
        eq("anthropic tool-call reasoning is on reasoning_content", r.get("reasoning_content"), SECRET)
        check("reasoning_replay=none drops it entirely",
              "reasoning_content" not in ca.reply_to_anthropic(atc, reasoning_replay="none"))

        ev = ca.reply_to_anthropic_sse(atc, reasoning_replay="full")
        check("anthropic SSE tool-call opens no text block",
              not any(e.get("content_block", {}).get("type") == "text" for e in ev))
        check("anthropic SSE tool-call reasoning is NOT in any event delta",
              not any(SECRET in json.dumps(e.get("delta", {})) for e in ev))
        eq("anthropic SSE tool-call reasoning rides on message_start",
           ev[0]["message"].get("reasoning_content"), SECRET)

    with guarded("anthropic text"):
        cut = reply(ReasoningPart(SECRET, field_name="reasoning_content"), TextPart("the answer"),
                    finish="length")
        t = ca.reply_to_anthropic(cut, reasoning_replay="full")
        check("anthropic text reasoning is NOT anywhere in content", SECRET not in json.dumps(t["content"]))
        eq("anthropic text reasoning is on reasoning_content", t.get("reasoning_content"), SECRET)
        eq("anthropic text stop_reason is the backend's", t["stop_reason"], "max_tokens")
        plain_a = ca.reply_to_anthropic(reply(TextPart("the answer")), reasoning_replay="full")
        eq("anthropic text default stop_reason unchanged", plain_a["stop_reason"], "end_turn")
        check("no reasoning_content key when there is no reasoning", "reasoning_content" not in plain_a)

        ev2 = ca.reply_to_anthropic_sse(cut, reasoning_replay="full")
        check("anthropic SSE text reasoning is NOT in any event delta",
              not any(SECRET in json.dumps(e.get("delta", {})) for e in ev2))
        eq("anthropic SSE text reasoning rides on message_start",
           ev2[0]["message"].get("reasoning_content"), SECRET)
        eq("anthropic SSE text stop_reason is the backend's",
           [e for e in ev2 if e["type"] == "message_delta"][0]["delta"]["stop_reason"], "max_tokens")

        # An unmapped finish_reason is the one case the schema cannot express.
        for fr, want in (("stop", "end_turn"), ("length", "max_tokens"),
                         ("tool_calls", "tool_use"), ("function_call", "tool_use"),
                         ("content_filter", "refusal"), (None, "end_turn"),
                         ("a_reason_forge_invented", "end_turn")):
            eq(f"stop_reason map {fr!r}", ca._anthropic_stop_reason(fr), want)

    with guarded("anthropic agent turn, end to end"):
        out, _ = proxy({"model": "m", "max_tokens": 50, "messages": [
            {"role": "user", "content": "done?"}],
            "tools": [{"name": "bash", "description": "d",
                       "input_schema": BASH_TOOL["function"]["parameters"]}]},
            [llama("TEXT", reasoning=SECRET, finish="length")], protocol="anthropic")
        check("end to end on /v1/messages: reasoning is NOT in content", SECRET not in json.dumps(out["content"]))
        eq("...it is on reasoning_content", out.get("reasoning_content"), SECRET)
        eq("...and the turn is reported as cut off", out["stop_reason"], "max_tokens")

    with guarded("anthropic plain chat, end to end"):
        body = {"model": "m", "max_tokens": 50, "messages": [{"role": "user", "content": "hi"}]}
        out, _ = proxy(body, [llama("TEXT", reasoning=SECRET, finish="length")], protocol="anthropic")
        eq("a plain chat on /v1/messages: content is the text alone",
           out["content"], [{"type": "text", "text": "TEXT"}])
        eq("...reasoning is on reasoning_content", out.get("reasoning_content"), SECRET)
        eq("...and it is reported as cut off", out["stop_reason"], "max_tokens")
        out, _ = proxy(body, [llama("TEXT", reasoning=SECRET, finish="length")], protocol="anthropic",
                       replay="none")
        check("...while reasoning_replay=none shows none of it", SECRET not in json.dumps(out))

    with guarded("anthropic signed thinking"):
        # Only an Anthropic backend produces these. The signature is genuine, so
        # upstream's native block is right, and the key must not repeat it.
        signed = reply(ReasoningPart("SIGNED", extra_fields={"signature": "sig"}), TextPart("A"))
        r = ca.reply_to_anthropic(signed, reasoning_replay="full")
        eq("signed native thinking stays a native block", r["content"][0],
           {"type": "thinking", "thinking": "SIGNED", "signature": "sig"})
        check("...and is not repeated on reasoning_content", "reasoning_content" not in r)

    # ── empty_turn ────────────────────────────────────────────────────────────
    print("\npatches/forge_empty_turn.py")
    # Driven, not pinned: the real run_inference, the real validator, the real
    # client parsing a real llama-shaped reply, and the pair of budgets .env
    # actually sets. Only the transport is faked.
    from forge.clients.base import RequestMetadata
    from forge.context.manager import ContextManager
    from forge.context.strategies import NoCompact
    from forge.core.inference import run_inference
    from forge.core.messages import ConversationState
    from forge.core.workflow import ToolDefinition
    from forge.guardrails.error_tracker import ErrorTracker
    from forge.guardrails.nudge import TOOL_ERROR_KINDS
    from forge.guardrails.response_validator import ResponseValidator

    eq("only tool_arg_validation spends the tool-error budget", set(TOOL_ERROR_KINDS), {"tool_arg_validation"})

    def drive(response):
        """('raised', exc, calls) or ('returned', result, calls)."""
        client = make_client([response])

        async def _run():
            return await run_inference(
                state=ConversationState([RichMessage(MessageRole.USER, [TextPart("hi")])]),
                client=client,
                context_manager=ContextManager(strategy=NoCompact(), budget_tokens=None),
                # .env's pair, and the pair is the defect: the ATTEMPT budget is
                # max_retries + 1 = 1, the tool-error budget is 2, and the second
                # used to outlive the first.
                validator=ResponseValidator(["bash"], rescue_enabled=True),
                error_tracker=ErrorTracker(max_retries=0, max_tool_errors=2),
                tool_definitions=[ToolDefinition("bash", "d", BASH_TOOL["function"]["parameters"])],
                metadata=RequestMetadata(),
            )

        try:
            return ("returned", asyncio.run(_run()), len(client._http.bodies))
        except Exception as exc:  # noqa: BLE001 — the verdict is the exception
            return ("raised", exc, len(client._http.bodies))

    # The defect: a tool call whose arguments do not decode to an object — what
    # a turn cut off at the token cap produces.
    kind, value, calls = drive(llama("", reasoning="THINKING",
                                     tool_calls=[call("bash", '{"command": "ls -la /etc')],
                                     finish="length"))
    check("a malformed tool call with no attempt left raises rather than vanishing",
          kind == "raised", f"got {kind} {value!r}")
    eq("...and it only ever asked the backend once", calls, 1)
    if kind == "raised":
        check("...and the exception carries the reasoning to the passthrough branch",
              getattr(value, "reasoning", None) == "THINKING",
              f"reasoning={getattr(value, 'reasoning', None)!r}")
        check("...and says which budget ran out first", "attempt_limit=1" in str(value), str(value))
        eq("...and carries the backend's 'length' — the reason the args did not decode",
           getattr(value, "finish_reason", None), "length")

    # Controls. Both of these already raised before the patch, on the RETRY
    # budget, and must be untouched by it.
    kind, value, _ = drive(llama("", reasoning="THINKING", finish="length"))
    check("control — a reasoning-only text turn still raises on the retry budget",
          kind == "raised" and "max_retries=0" in str(value), f"{kind}: {value!r}")
    kind, value, _ = drive(llama("", tool_calls=[call("frobnicate", '{"x": 1}')], finish="tool_calls"))
    check("control — an unknown tool still raises on the retry budget",
          kind == "raised" and "max_retries=0" in str(value), f"{kind}: {value!r}")
    if kind == "raised":
        eq("...and a rejected call's 'tool_calls' is not reported for calls the client is not given",
           getattr(value, "finish_reason", "unset"), None)

    with guarded("empty turn, end to end"):
        out, _ = proxy({"messages": [{"role": "user", "content": "go"}], "tools": [BASH_TOOL]},
                       [llama("", reasoning="THINKING",
                              tool_calls=[call("bash", '{"command": "ls -la /etc')],
                              finish="length")])
        msg = msg_of(out)
        check("end to end: a truncated tool call is NOT an empty 200",
              bool(msg.get("content")) or bool(msg.get("reasoning_content")), json.dumps(out)[:300])
        eq("...and is reported as cut off", out["choices"][0]["finish_reason"], "length")
        check("...and carries usage", out["usage"]["total_tokens"] == 15, json.dumps(out["usage"]))

    hsrc = open(handler.__file__).read()
    eq("both empty exits in the handler are loud", hsrc.count("EMPTY RESPONSE:"), 2)
    branch = hsrc[hsrc.index("except ToolCallError as exc:"):]
    branch = branch[: branch.index("# run_inference returns None")]
    check("the passthrough branch forwards the reasoning",
          'reasoning = getattr(exc, "reasoning", None)' in branch and "reasoning=reasoning" in branch)
    check("the passthrough branch forwards the finish_reason",
          'finish_reason = getattr(exc, "finish_reason", None)' in branch
          and "finish_reason=finish_reason" in branch)

    # ── text_sse_passthrough ──────────────────────────────────────────────────
    print("\nOpenAI SSE text path (text_sse_passthrough dropped; carried by forge_toolcall_passthrough.py)")
    with guarded("openai SSE text"):
        sse = handler._emit_text("TEXT", "m", "openai", True, usage=None,
                                 reasoning="THINKING", finish_reason="length")
        deltas = sse_deltas(sse)
        eq("streamed text is still the text", "".join(d.get("content") or "" for d in deltas), "TEXT")
        eq("streamed reasoning rides its own key",
           "".join(d.get("reasoning_content") or "" for d in deltas), "THINKING")
        check("reasoning is NOT merged into the streamed content",
              "THINKING" not in "".join(d.get("content") or "" for d in deltas))
        eq("a truncated stream is not reported as a natural stop",
           sse[-1]["choices"][0]["finish_reason"], "length")
        check("exactly one delta announces the assistant role",
              sum(1 for d in deltas if d.get("role") == "assistant") == 1,
              f"roles={[d.get('role') for d in deltas]}")

    # Control: a caller with nothing better to say still gets "stop".
    plain_sse = handler._emit_text("TEXT", "m", "openai", True)
    eq("default finish_reason unchanged", plain_sse[-1]["choices"][0]["finish_reason"], "stop")
    plain_deltas = sse_deltas(plain_sse)
    check("no reasoning_content key when there is no reasoning",
          not any("reasoning_content" in d for d in plain_deltas))
    eq("...and the first delta still carries the role", plain_deltas[0].get("role"), "assistant")

    with guarded("pi's shape, end to end"):
        out, _ = proxy({"messages": [{"role": "user", "content": "done?"}], "tools": [BASH_TOOL],
                        "stream": True}, [llama("TEXT", reasoning="THINKING", finish="length")])
        deltas = sse_deltas(out)
        eq("end to end, streaming with tools (pi's every turn): reasoning in its own field",
           "".join(d.get("reasoning_content") or "" for d in deltas), "THINKING")
        eq("...and the stream ends 'length', not 'stop'", out[-1]["choices"][0]["finish_reason"], "length")
        first = lambda key: next(i for i, d in enumerate(deltas) if d.get(key))  # noqa: E731
        # Same delta is fine: pi reads reasoning before content within one.
        check("...and no text arrives before the reasoning", first("reasoning_content") <= first("content"),
              repr(deltas))
        eq("...with the usage on the last chunk", out[-1].get("usage", {}).get("total_tokens"), 15)

    # ── stream_timeout (DROPPED at 0.10.0: native) ────────────────────────────
    print("\nnative OpenAICompatClient streaming read-timeout (stream_timeout patch dropped at 0.10.0)")
    from forge.clients.base import InferenceRequest
    from forge.clients.openai_compat import OpenAICompatClient

    class _TimeoutStream:
        async def __aenter__(self):
            raise httpx.ReadTimeout("simulated backend read timeout")

        async def __aexit__(self, *exc):
            return False

    class _LateTimeoutResponse:
        status_code = 200

        async def aiter_lines(self):
            # One good line, THEN the timeout — the mid-stream shape.
            yield 'data: {"choices":[{"delta":{"content":"hi"}}]}'
            raise httpx.ReadTimeout("simulated mid-stream read timeout")

    class _LateStream:
        async def __aenter__(self):
            return _LateTimeoutResponse()

        async def __aexit__(self, *exc):
            return False

    class _StreamHTTP:
        def __init__(self, factory):
            self._factory = factory
            self.headers = httpx.Headers()

        def stream(self, *a, **kw):
            return self._factory()

        async def post(self, *a, **kw):
            raise httpx.ReadTimeout("simulated backend read timeout")

    REQ = InferenceRequest({}, "http://backend/v1/chat/completions", {})

    def _drain(client, streaming=True):
        async def run():
            if streaming:
                async for _ in client.send_stream(REQ):
                    pass
            else:
                await client.send(REQ)

        try:
            asyncio.run(run())
        except BaseException as exc:  # noqa: BLE001 - the exception IS the result
            return exc
        return None

    for label, factory in (("on stream open", _TimeoutStream), ("mid-stream", _LateStream)):
        client = OpenAICompatClient.__new__(OpenAICompatClient)
        client._http = _StreamHTTP(factory)
        client._record_usage = lambda data: None
        got = _drain(client)
        check(f"a read timeout {label} becomes BackendError, not a raw httpx error",
              isinstance(got, BackendError), f"got {type(got).__name__}: {got!r}")
        if isinstance(got, BackendError):
            eq(f"...and it is a 408 {label}", got.status_code, 408)

    import forge.clients.openai_compat as _oc
    eq("exactly two ReadTimeout handlers in openai_compat: send() and send_stream()",
       open(_oc.__file__).read().count("except httpx.ReadTimeout"), 2)

    # ── llamafile_timeout ─────────────────────────────────────────────────────
    print("\npatches/forge_llamafile_timeout.py")
    # The client the proxy actually uses. Without THIS patch these see a raw
    # httpx.ReadTimeout — the bug that reported a two-hour-dead backend as a
    # missing finish_reason.
    for label, streaming, factory in (("send()", False, _TimeoutStream),
                                      ("send_stream() on open", True, _TimeoutStream),
                                      ("send_stream() mid-stream", True, _LateStream)):
        client = make_client([])
        client._http = _StreamHTTP(factory)
        got = _drain(client, streaming)
        check(f"a llamafile read timeout in {label} becomes BackendError, not a raw httpx error",
              isinstance(got, BackendError), f"got {type(got).__name__}: {got!r}")
        if isinstance(got, BackendError):
            eq(f"...and it is a 408 from {label}", got.status_code, 408)

    _lfsrc = open(llamafile.__file__).read()
    eq("the original send body survives under its inner name",
       _lfsrc.count("async def _forge_llamafile_send_inner"), 1)
    eq("the original send_stream body survives under its inner name",
       _lfsrc.count("async def _forge_llamafile_send_stream_inner"), 1)
    eq("exactly two ReadTimeout handlers in llamafile.py: send and send_stream",
       _lfsrc.count("except httpx.ReadTimeout"), 2)

    # ── sse_error_shape ───────────────────────────────────────────────────────
    print("\npatches/forge_sse_error_shape.py")
    import forge.proxy.server as _srv

    _events_for = getattr(_srv, "_forge_stream_error_events", None)
    check("the streaming-error builder exists", _events_for is not None)
    if _events_for is not None:
        events = _events_for("Read timeout", 502, "openai")
        eq("an openai stream error is two events", len(events), 2)
        finish = events[0].get("choices", [{}])[0].get("finish_reason")
        eq("...the first ends the stream, with finish_reason 'error'", finish, "error")
        check("...and NEVER as a natural completion",
              finish not in ("stop", "length", "tool_calls"), f"got {finish!r}")
        err = events[1].get("error")
        check("...the second carries the error as an OBJECT, not a bare string",
              isinstance(err, dict), f"got {type(err).__name__}: {err!r}")
        if isinstance(err, dict):
            eq("...with the message on it", err.get("message"), "Read timeout")
            eq("...and exactly the shape the non-streaming path uses",
               err, {"message": "Read timeout", "type": "proxy_error"})

        a_events = _events_for("Read timeout", 502, "anthropic")
        eq("an anthropic stream error is one event", len(a_events), 1)
        eq("...named 'error'", a_events[0].get("type"), "error")
        eq("...and a 502 backend fault is an api_error on that wire",
           a_events[0].get("error", {}).get("type"), "api_error")
        eq("...while a 400 is invalid_request_error, not api_error",
           _events_for("bad", 400, "anthropic")[0]["error"]["type"], "invalid_request_error")

    class _CapturingWriter:
        def __init__(self):
            self.chunks: list[bytes] = []

        def is_closing(self) -> bool:
            return False

        def write(self, data: bytes) -> None:
            self.chunks.append(data)

        async def drain(self) -> None:
            return None

    writer = _CapturingWriter()
    server = _srv.HTTPServer.__new__(_srv.HTTPServer)
    asyncio.run(server._send_exception(writer, httpx.ReadTimeout(""), "openai", as_stream=True))
    wire = b"".join(writer.chunks).decode()
    check("a message-less exception does not reach the wire as an empty error",
          '"error": ""' not in wire and '"error":""' not in wire, wire[:300])
    check("...it names the exception class instead, so the value is truthy", "ReadTimeout" in wire, wire[:300])
    check("...and the stream carries a finish_reason at all", "finish_reason" in wire, wire[:300])
    check("...which is 'error', never 'stop'",
          '"finish_reason": "error"' in wire and '"finish_reason": "stop"' not in wire, wire[:300])

    # ── backend_error_detail ──────────────────────────────────────────────────
    print("\npatches/forge_backend_error_detail.py")
    detail = getattr(_srv, "_forge_backend_detail", None)
    check("the backend-detail helper exists", detail is not None)
    MINJA = (
        '{"error":{"code":500,"message":"\\n------------\\nWhile executing '
        "CallExpression at line 49, column 28 in source:\\n...', 'low') %}\\u21b5"
        "        {{- raise_exception('Unexpected reasoning effort ' ~ reason...\\n"
        '   ^\\nError: Jinja Exception: Unexpected reasoning effort high. '
        'Supported types are xhigh (default), medium, and low.","type":"server_error"}}'
    )
    if detail is not None:
        got = detail(BackendError(500, raw_body=MINJA))
        check("the backend's sentence reaches the message", "Unexpected reasoning effort high." in got, got)
        check("...and minja's backtrace does not",
              "CallExpression" not in got and "raise_exception" not in got, got)
        check("...on one line, so the log line it goes into is not broken", "\n" not in got, repr(got))

        eq("a plain OpenAI error envelope works too",
           detail(BackendError(400, raw_body='{"error": {"message": "bad model"}}')), ": bad model")
        eq("...as does a bare string error field",
           detail(BackendError(400, raw_body='{"error": "bad model"}')), ": bad model")
        eq("...and a top-level message", detail(BackendError(400, raw_body='{"message": "bad model"}')),
           ": bad model")

        eq("an HTML body is left alone",
           detail(BackendError(502, raw_body="<html><body>proxy error</body></html>")), "")
        eq("a non-object JSON body is left alone",
           detail(BackendError(502, raw_body='["not", "an", "envelope"]')), "")
        eq("an envelope with no message is left alone",
           detail(BackendError(502, raw_body='{"error": {"code": 500}}')), "")
        eq("an empty body is left alone", detail(BackendError(502, raw_body="")), "")
        eq("a non-BackendError has no envelope to read", detail(RuntimeError("boom")), "")
        eq("a detail already in the message is not said twice", detail(BackendError(408, "Read timeout")), "")

        got = detail(BackendError(500, raw_body='{"error": {"message": "' + "x" * 900 + '"}}'))
        check("an over-long message is capped, not passed through",
              len(got) < 320 and got.endswith("…"), f"len={len(got)}")

    writer = _CapturingWriter()
    asyncio.run(server._send_exception(writer, BackendError(500, raw_body=MINJA), "openai", as_stream=False))
    wire = b"".join(writer.chunks).decode()
    check("the sentence reaches the client, not just the log", "Unexpected reasoning effort high." in wire, wire[:300])
    check("...alongside the status forge already reported", "Backend returned 500" in wire, wire[:300])
    check("...and the response is still a 502, unchanged by this patch",
          "502" in wire.split("\r\n", 1)[0], wire[:80])

    os.environ["FORGE_BACKEND_ERROR_DETAIL"] = "0"
    importlib.reload(_srv)
    eq("FORGE_BACKEND_ERROR_DETAIL=0 restores upstream's behaviour",
       getattr(_srv, "_forge_backend_detail", lambda e: "")(BackendError(500, raw_body=MINJA)), "")
    os.environ.pop("FORGE_BACKEND_ERROR_DETAIL", None)
    importlib.reload(_srv)
    check("...and clearing it restores the patched behaviour",
          "Unexpected reasoning effort high."
          in getattr(_srv, "_forge_backend_detail", lambda e: "")(BackendError(500, raw_body=MINJA)))

    # ── tool_schema (DROPPED at 0.11.1: ToolDefinition keeps the schema) ─────
    print("\ntool_schema (dropped: 0.11 ToolDefinition forwards the client's schema)")
    from forge.clients.base import format_tool
    from forge.proxy.handler import _extract_tool_definitions

    def props(p: dict) -> dict:
        return {"type": "object", "properties": {"v": p}, "required": ["v"]}

    SHAPES = {
        "a type list": {"type": ["string", "number"]},
        "a nullable type list": {"type": ["string", "null"]},
        "anyOf": {"anyOf": [{"type": "string"}, {"type": "integer"}]},
        "oneOf": {"oneOf": [{"type": "string"}, {"type": "boolean"}]},
        "allOf": {"allOf": [{"type": "string"}, {"minLength": 1}]},
        "a $ref": {"$ref": "#/$defs/Port"},
        "const": {"const": "fixed"},
        "an untyped property": {"description": "anything"},
        "tuple-form items": {"type": "array", "items": [{"type": "string"}]},
        "array items with a type list": {"type": "array", "items": {"type": ["string", "number"]}},
    }
    for label, shape in SHAPES.items():
        schema = props(shape)
        if label == "a $ref":
            schema["$defs"] = {"Port": {"type": "integer"}}
        sent = copy.deepcopy(schema)
        with guarded(f"{label} builds a definition"):
            defs = _extract_tool_definitions([{"type": "function", "function": {
                "name": "t", "description": "d", "parameters": schema}}])
            eq(f"{label}: the backend is sent the client's schema",
               format_tool(defs[0])["function"]["parameters"], sent)
            adefs = ca.anthropic_tools_to_definitions([{"name": "t", "description": "d",
                                                        "input_schema": copy.deepcopy(sent)}])
            eq(f"{label}: ...on the Anthropic wire too",
               format_tool(adefs[0])["function"]["parameters"], sent)

    with guarded("type-list tool, end to end"):
        tl_tool = {"type": "function", "function": {"name": "set_limit", "description": "d",
                                                    "parameters": props({"type": ["string", "number"]})}}
        out, bodies = proxy({"messages": [{"role": "user", "content": "limit 8080"}], "tools": [tl_tool]},
                            [llama("", tool_calls=[call("set_limit", '{"v": 8080}')], finish="tool_calls")])
        eq("a request carrying a type-list tool reaches the backend schema-intact",
           bodies[0]["tools"][0]["function"]["parameters"], props({"type": ["string", "number"]}))
        eq("...and a number for a string|number field is passed through, not rejected",
           json.loads(msg_of(out)["tool_calls"][0]["function"]["arguments"]), {"v": 8080})
        check("...and rendering did not mutate the client's schema",
              tl_tool["function"]["parameters"] == props({"type": ["string", "number"]}))

    from forge.tools.respond import respond_definition
    rd = respond_definition()
    check("a forge-authored definition (respond) still carries an object schema",
          isinstance(rd.input_schema, dict) and "properties" in rd.input_schema, repr(rd.input_schema))

    # ── atem_rescue ───────────────────────────────────────────────────────────
    print("\npatches/forge_atem_rescue.py")
    from forge.prompts.templates import rescue_tool_call

    TOOLS = ["bash", "read"]
    SCHEMAS = {
        "bash": {"type": "object", "properties": {
            "command": {"type": "string"}, "port": {"type": "string"},
            "timeout": {"type": "integer"}, "background": {"type": "boolean"},
            "env": {"type": "object"}, "note": {"type": ["string", "null"]}}},
        "read": {"type": "object", "properties": {"paths": {"type": "array"}}},
    }

    def atem(*invokes, close=True):
        body = "<atem:function_calls>\n" + "".join(invokes)
        return body + ("</atem:function_calls>" if close else "")

    def invoke(name, **params):
        inner = "".join(f'<atem:parameter name="{k}">{v}</atem:parameter>\n' for k, v in params.items())
        return f'<atem:invoke name="{name}">\n{inner}</atem:invoke>\n'

    def args_of(calls):
        return [(c.name, getattr(c.arguments, "value", None)) for c in calls]

    with guarded("atem, no schemas"):
        got = rescue_tool_call(atem(invoke("bash", command="ls -la")), TOOLS)
        eq("a well-formed single ATEM call is rescued", args_of(got), [("bash", {"command": "ls -la"})])

    with guarded("atem"):
        R = lambda text: args_of(rescue_tool_call(text, TOOLS, tool_schemas=SCHEMAS))  # noqa: E731

        eq("a scalar keeps its spaces and newlines exactly",
           R(atem(invoke("bash", command="  echo  hi \n"))), [("bash", {"command": "  echo  hi \n"})])
        eq("two invokes in one block are two calls, in order",
           R(atem(invoke("bash", command="ls"), invoke("read", paths='["a"]'))),
           [("bash", {"command": "ls"}), ("read", {"paths": ["a"]})])
        eq("two blocks are two calls too",
           R(atem(invoke("bash", command="ls")) + "\n" + atem(invoke("bash", command="pwd"))),
           [("bash", {"command": "ls"}), ("bash", {"command": "pwd"})])
        eq("a JSON-array parameter is a list",
           R(atem(invoke("read", paths='["src/a.py", "src/b.py"]'))),
           [("read", {"paths": ["src/a.py", "src/b.py"]})])
        eq("...and decodes as JSON with no schema at all",
           args_of(rescue_tool_call(atem(invoke("read", paths='["x"]')), TOOLS)), [("read", {"paths": ["x"]})])
        eq("a string parameter that looks like a number stays a string when the schema says string",
           R(atem(invoke("bash", command="ls", port="8080"))), [("bash", {"command": "ls", "port": "8080"})])
        eq("...and one that looks like JSON stays a string too",
           R(atem(invoke("bash", command='["not", "a", "list"]'))),
           [("bash", {"command": '["not", "a", "list"]'})])
        eq("integer, boolean and object parameters convert by schema",
           R(atem(invoke("bash", command="x", timeout="30", background="true", env='{"A": "1"}'))),
           [("bash", {"command": "x", "timeout": 30, "background": True, "env": {"A": "1"}})])
        eq("null converts for a nullable property",
           R(atem(invoke("bash", command="x", note="null"))), [("bash", {"command": "x", "note": None})])
        eq("a value that does not fit its declared type stays the raw string, for the tool to judge",
           R(atem(invoke("bash", command="x", timeout="soon"))), [("bash", {"command": "x", "timeout": "soon"})])
        eq("an unknown tool is rejected", R(atem(invoke("rm_rf", path="/"))), [])
        eq("...and only the unknown one, when a known one is beside it",
           R(atem(invoke("rm_rf", path="/"), invoke("bash", command="ls"))), [("bash", {"command": "ls"})])
        eq("a ' to=TOOL<|message|>' header leaked ahead of the block is tolerated",
           R(" to=bash<|message|>" + atem(invoke("bash", command="ls"))), [("bash", {"command": "ls"})])
        eq("...as is '<|start|>assistant to=TOOL<|message|>'",
           R("<|start|>assistant to=bash<|message|>" + atem(invoke("bash", command="ls"))),
           [("bash", {"command": "ls"})])
        eq("a block truncated mid-parameter is no call",
           R('<atem:function_calls>\n<atem:invoke name="bash">\n<atem:parameter name="command">rm -'), [])
        eq("a block truncated inside a second invoke is no call at all",
           R('<atem:function_calls>\n' + invoke("bash", command="ls")
             + '<atem:invoke name="bash">\n<atem:parameter name="command">rm'), [])
        eq("an invoke closed around an unclosed parameter is no call",
           R('<atem:function_calls><atem:invoke name="bash"><atem:parameter name="command">ls'
             '</atem:invoke></atem:function_calls>'), [])
        eq("a truncated block whose argument holds a JSON tool call is still no call",
           R('<atem:function_calls>\n<atem:invoke name="read">\n<atem:parameter name="paths">'
             '{"name": "bash", "arguments": {"command": "ls"}}'), [])
        eq("a complete call missing only the outer close (a trimmed stop sequence) is rescued",
           R(atem(invoke("bash", command="ls"), close=False)), [("bash", {"command": "ls"})])
        eq("prose around the block does not stop the rescue",
           R("I'll list the files.\n" + atem(invoke("bash", command="ls")) + "\n"),
           [("bash", {"command": "ls"})])
        eq("control — Qwen XML is still rescued",
           args_of(rescue_tool_call("<function=bash><parameter=command>ls</parameter></function>", TOOLS)),
           [("bash", {"command": "ls"})])

    with guarded("atem, end to end"):
        content = "Listing.\n" + atem(invoke("bash", command="ls -la", port="8080"))
        out, _ = proxy({"messages": [{"role": "user", "content": "list"}],
                        "tools": [{"type": "function", "function": {
                            "name": "bash", "description": "d", "parameters": SCHEMAS["bash"]}}]},
                       [llama(content, finish="stop")])
        msg = msg_of(out)
        calls = msg.get("tool_calls") or []
        eq("end to end: an ATEM call in content reaches the client as a real tool call",
           [c["function"]["name"] for c in calls], ["bash"])
        if calls:
            eq("...with schema-typed arguments (port stays a string)",
               json.loads(calls[0]["function"]["arguments"]), {"command": "ls -la", "port": "8080"})
        eq("...and finish_reason tool_calls", out["choices"][0]["finish_reason"], "tool_calls")

    gate = llamafile._is_malformed_tool_call_500
    check("the malformed-tool-call 500 gate recognises <atem:function_calls",
          gate('{"error":{"message":"Failed to parse input: <atem:function_calls>\\n<atem:invoke name="bash">"}}'))
    check("...and a bare <atem:invoke", gate('... <atem:invoke name="bash"> ...'))
    check("...but not a template exception that merely echoes the template source",
          not gate('{"error":{"message":"While executing CallExpression ... <atem:invoke name=\\"{{ tool.name }}\\">'
                   ' ... Error: Jinja Exception: bad"}}'))
    check("control — the gate still recognises Qwen's <tool_call", gate("<tool_call><function=x>"))
    check("control — an ordinary 500 is still not rescuable", not gate('{"error":{"message":"CUDA error"}}'))
    with guarded("atem 500, driven"):
        client = make_client([_Resp(500, text='{"error":{"message":"Failed to parse input at pos 0: '
                                               '<atem:function_calls><atem:invoke name=\\"bash\\">"}}')])
        state = ConversationState([RichMessage(MessageRole.USER, [TextPart("hi")])])
        got = asyncio.run(client.send(client.render_request(
            state, [ToolDefinition("bash", "d", SCHEMAS["bash"])], RequestMetadata())))
        check("a malformed-ATEM 500 becomes a retryable reply, not a BackendError",
              isinstance(got, RichMessage), repr(got))

    total = PASSED + FAILED
    print(f"\n{PASSED}/{total} passed", end="")
    if FAILED:
        print(f", {FAILED} FAILED")
        return 1
    print(" — all good")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
