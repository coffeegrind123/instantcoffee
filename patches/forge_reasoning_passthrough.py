#!/usr/bin/env python3
"""Stop forge destroying a reasoning-only turn on the way to the client.

THE BUG (forge-guardrails 0.9.0; STILL PRESENT ON 0.9.5, re-verified
2026-08-30 by a clean build plus test_forge_patches.py inside the image):

``TextResponse`` carries one field. ``ToolCall`` carries ``reasoning``;
``TextResponse`` does not, and ``forge/clients/llamafile.py`` says so outright:

    # Strip [THINK] tags from text responses — reasoning is only
    # useful on ToolCall, TextResponse just gets clean content

That holds right up until the model produces reasoning and *nothing else*. Then
``accumulated_content`` is empty, the accumulated reasoning has nowhere to live,
and the client hands back ``TextResponse(content="")``. Everything the model
generated is gone before the response is built.

Measured 2026-08-17, matched control pair, identical request
(``max_tokens=250``, a prompt that induces a long think):

    llama-server :8080  ->  finish_reason "length",
                            reasoning_content: 490 chars, content: 0
    forge        :8081  ->  finish_reason "stop",
                            no reasoning_content key at all, content: 0

llama.cpp is blameless. It parsed the ``<think>`` block correctly, reported the
truncation honestly, and put 490 characters of reasoning on the wire.

WHY IT MATTERS HERE: pi records the result as an assistant message with
``content: []`` and ``stopReason: "stop"`` — a clean, successful, empty turn. It
settles the run. On this stack that has meant a Matrix question answered with
silence, and (before it was guarded) with the *previous* turn's deliberation
forwarded as though it were the answer. Reconstructed from the session that
prompted this: 126 tokens generated, at 43% of the context window, none of them
delivered anywhere.

AT 0.11.1 (re-read 2026-12-19; PORTED, not dropped). 0.11.0 replaced
TextResponse with ``RichMessage`` and ordered parts, so the reasoning of a
text-only turn now SURVIVES the client as a ``ReasoningPart``
(``clients/replies.py:118-135``). It is destroyed one layer later instead:

    proxy/handler.py:448   text = "\n".join(p.text for p in response.parts
                                             if isinstance(p, TextPart))
    proxy/handler.py:537   def _emit_text(text, model, protocol, is_stream, usage)
    proxy/convert.py:42    "finish_reason": "stop",

``_emit_text`` takes the TEXT parts only, so the reasoning is filtered out at the
last step and a reasoning-only turn still reaches the client as ``content: ""``
with no ``reasoning_content``. And ``finish_reason`` is not read anywhere any
more: ``LlamafileClient.send`` (``clients/llamafile.py:633-636``) and the shared
stream parser (``clients/replies.py:148-199``) both drop
``choices[0]["finish_reason"]``, and ``RichMessage`` has no field for it.
scripts/test_forge_patches.py drives both halves, and both fail on an unpatched
0.11.1 image.

Note what this does NOT do: it does not put reasoning into ``content``. That
distinction is the whole safety argument. pi maps ``reasoning_content`` onto a
*thinking* block, and downstream consumers that forward assistant output — the
Matrix channel in vendor/prinny-channel — allowlist ``text`` blocks only. So the
model's reasoning becomes visible to the harness without becoming visible to
whoever is on the other end of a chat channel. Setting
``--reasoning-format none`` on llama-server would have recovered the same tokens
by putting them in ``content``, and would have leaked them to Matrix.

``finish_reason`` is fixed here too. ``text_response_to_openai`` hardcodes
``"stop"``, so every text response claims the model finished naturally whether it
did or not — llama-server said ``length`` for the truncated control above and
forge said ``stop``.

That is not only a diagnostic loss. A truncated ANSWER looks identical to a
finished one: the model writes past ``max_tokens``, gets cut mid-sentence, and pi
records a normal completed turn whose last half-sentence is now "the answer" —
forwarded to a chat channel as though the model had said its piece. Nothing
downstream can tell. With a truthful ``length`` the harness can continue
generation instead of shipping a fragment.

THE FIX, at 0.11.1:

1. ``RichMessage`` gains ``finish_reason: str | None = None``. It is a field the
   renderers never read (``render_openai`` / ``render_anthropic`` read named
   fields and ``extra_fields`` only), so it is never replayed to a backend. It is
   NOT put in ``extra_fields`` for exactly that reason: ``render_openai`` copies
   ``extra_fields`` into the outgoing history message on every retry.
2. ``LlamafileClient.send`` and ``openai_stream`` (shared by the llama.cpp and
   OpenAI-compatible stream paths) record the backend's finish_reason on the
   reply they return.
3. ``text_response_to_openai`` takes ``reasoning`` and ``finish_reason``;
   ``_emit_text`` takes both and passes them on the non-streaming OpenAI path;
   the no-tools passthrough supplies them from the reply's parts.

The other three ``_emit_text`` routes are patches 6 (Anthropic) and 9 (OpenAI
SSE); the agent-turn passthrough is patch 7. All three verify this one ran.

Applied at image build time rather than vendored, so the upstream package stays a
pinned dependency. It verifies the exact source text before rewriting and exits
non-zero if it is absent, so a forge upgrade that touches these lines fails the
build loudly instead of quietly shipping unpatched.
"""

from __future__ import annotations

import sys
from pathlib import Path

MESSAGES_REL = "forge/core/messages.py"
CLIENT_REL = "forge/clients/llamafile.py"
REPLIES_REL = "forge/clients/replies.py"
CONVERT_REL = "forge/proxy/convert.py"
HANDLER_REL = "forge/proxy/handler.py"

# --- 1. the reply needs somewhere to put the finish_reason --------------------

MESSAGES_OLD = """    # Preserve an explicit whole-message empty field; never denotes an invocation.
    empty_tool_calls: bool = False
"""

MESSAGES_NEW = """    # Preserve an explicit whole-message empty field; never denotes an invocation.
    empty_tool_calls: bool = False
    # Why the backend stopped generating this reply ("stop", "length", ...), or
    # None when it did not say. Without it every response builder hardcodes
    # "stop" and a turn cut off at max_tokens is indistinguishable from one the
    # model chose to end. A plain field rather than an extra_fields entry ON
    # PURPOSE: render_openai copies extra_fields into the history it replays to
    # the backend, and no renderer reads this. patches/forge_reasoning_passthrough.py.
    finish_reason: str | None = None
"""

# --- 2. the clients have to stop dropping it ----------------------------------

CLIENT_OLD = """        return self._prompt_reply(
            openai_reply(choices[0].get("message", {}), capture_reasoning=self._think),
            request,
        )
"""

CLIENT_NEW = """        reply = self._prompt_reply(
            openai_reply(choices[0].get("message", {}), capture_reasoning=self._think),
            request,
        )
        # `message` is inside the choice; finish_reason sits on the choice itself,
        # which is why openai_reply never sees it. patches/forge_reasoning_passthrough.py.
        reply.finish_reason = choices[0].get("finish_reason")
        return reply
"""

REPLIES_EDITS = [
    (
        """    content = ""
    reasoning = {}
    calls = {}
""",
        """    content = ""
    reasoning = {}
    calls = {}
    # Only the LAST chunk carries it, so it is captured as it goes past.
    # patches/forge_reasoning_passthrough.py.
    stream_finish_reason = None
""",
        1,
    ),
    (
        """        delta = choices[0].get("delta", {})
""",
        """        delta = choices[0].get("delta", {})
        if choices[0].get("finish_reason"):
            stream_finish_reason = choices[0]["finish_reason"]
""",
        1,
    ),
    (
        """    reply = openai_reply(message, capture_reasoning=capture_reasoning)
""",
        """    reply = openai_reply(message, capture_reasoning=capture_reasoning)
    reply.finish_reason = stream_finish_reason
""",
        1,
    ),
]

# --- 3. the response builder has to emit both ----------------------------------

CONVERT_OLD = '''def text_response_to_openai(
    text: str,
    model: str = "forge",
    usage: Any | None = None,
) -> dict[str, Any]:
    """Convert a text response to an OpenAI chat completions response object."""
    response = {
        "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion",
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": text,
                },
                "finish_reason": "stop",
            }
        ],
'''

CONVERT_NEW = '''def text_response_to_openai(
    text: str,
    model: str = "forge",
    usage: Any | None = None,
    reasoning: str | None = None,
    finish_reason: str | None = None,
) -> dict[str, Any]:
    """Convert a text response to an OpenAI chat completions response object.

    ``reasoning`` is emitted as ``reasoning_content``, never merged into
    ``content``: consumers treat the two differently, and a channel that relays
    assistant text to a person must not relay chain-of-thought with it.

    ``finish_reason`` comes from the backend. It used to be hardcoded ``"stop"``,
    which made a response truncated at ``max_tokens`` indistinguishable from one
    the model chose to end. ``"stop"`` remains the default for callers that have
    nothing better to say. See patches/forge_reasoning_passthrough.py.
    """
    message: dict[str, Any] = {
        "role": "assistant",
        "content": text,
    }
    if reasoning:
        message["reasoning_content"] = reasoning
    response = {
        "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion",
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": message,
                "finish_reason": finish_reason or "stop",
            }
        ],
'''

# --- 4. and the handler has to pass them along ---------------------------------

HANDLER_OLD = '''def _emit_text(
    text: str,
    model: str,
    protocol: str,
    is_stream: bool,
    usage: Any | None = None,
) -> dict[str, Any] | list[dict[str, Any]]:
    """Protocol-aware text response emitter."""
    if protocol == "anthropic":
        if is_stream:
            return text_to_anthropic_sse(text, model=model, usage=usage)
        return text_response_to_anthropic(text, model=model, usage=usage)
    if is_stream:
        return text_to_sse_events(text, model=model, usage=usage)
    return text_response_to_openai(text, model=model, usage=usage)
'''

HANDLER_NEW = '''def _emit_text(
    text: str,
    model: str,
    protocol: str,
    is_stream: bool,
    usage: Any | None = None,
    reasoning: str | None = None,
    finish_reason: str | None = None,
) -> dict[str, Any] | list[dict[str, Any]]:
    """Protocol-aware text response emitter.

    ``reasoning`` and ``finish_reason`` are only carried on the non-streaming
    OpenAI path by patches/forge_reasoning_passthrough.py; the other three
    routes are patched separately.
    """
    if protocol == "anthropic":
        if is_stream:
            return text_to_anthropic_sse(text, model=model, usage=usage)
        return text_response_to_anthropic(text, model=model, usage=usage)
    if is_stream:
        return text_to_sse_events(text, model=model, usage=usage)
    return text_response_to_openai(
        text, model=model, usage=usage, reasoning=reasoning,
        finish_reason=finish_reason,
    )
'''

# The no-tools passthrough: the one call site that has the backend reply in hand.
HANDLER_CALL_OLD = '''        text = "\\n".join(p.text for p in response.parts if isinstance(p, TextPart))
        return _emit_text(
            text,
            model_name,
            protocol,
            is_stream,
            usage=usage,
        )
'''

HANDLER_CALL_NEW = '''        text = "\\n".join(p.text for p in response.parts if isinstance(p, TextPart))
        # The reply's reasoning parts survive the client since 0.11.0; this is
        # where they used to be filtered out. patches/forge_reasoning_passthrough.py.
        reasoning = _forge_reply_reasoning(response)
        return _emit_text(
            text,
            model_name,
            protocol,
            is_stream,
            usage=usage,
            reasoning=reasoning, finish_reason=response.finish_reason,
        )
'''

# Appended to handler.py. Patch 7 calls it too, from the exhaustion branch.
HANDLER_HELPER = '''

def _forge_reply_reasoning(reply: Any) -> str | None:
    """The reasoning parts of a reply as one string, or None if there are none.

    Joined the same way reply_to_openai joins them. Added by
    patches/forge_reasoning_passthrough.py.
    """
    from forge.core.messages import ReasoningPart

    text = "\\n".join(
        p.text for p in getattr(reply, "parts", ()) if isinstance(p, ReasoningPart) and p.text
    )
    return text or None
'''


def fail(message: str) -> None:
    print(f"forge_reasoning_passthrough: {message}", file=sys.stderr)
    raise SystemExit(1)


def _apply(
    path: Path, rel: str, edits: list[tuple[str, str, int]], marker: str, append: str = "",
) -> None:
    if not path.is_file():
        fail(f"{path} not found — is this a forge install?")
    source = path.read_text()
    if marker in source:
        print(f"forge_reasoning_passthrough: {rel} already patched")
        return
    for old, new, expected in edits:
        count = source.count(old)
        if count != expected:
            fail(
                f"expected {expected} occurrence(s) of a block in {rel}, found {count}. "
                "forge changed it — re-read the file before shipping."
            )
        source = source.replace(old, new)
    path.write_text(source + append)
    print(f"forge_reasoning_passthrough: patched {rel} ({len(edits)} site(s))")


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        fail("usage: forge_reasoning_passthrough.py <site-packages-dir>")
    root = Path(argv[0])
    if not root.is_dir():
        fail(f"{root} is not a directory")

    _apply(root / MESSAGES_REL, MESSAGES_REL, [(MESSAGES_OLD, MESSAGES_NEW, 1)],
           marker="patches/forge_reasoning_passthrough.py")
    _apply(root / CLIENT_REL, CLIENT_REL, [(CLIENT_OLD, CLIENT_NEW, 1)],
           marker="reply.finish_reason = choices[0].get(")
    _apply(root / REPLIES_REL, REPLIES_REL, REPLIES_EDITS,
           marker="stream_finish_reason = None")
    # NOT 'message["reasoning_content"] = reasoning' — that string already
    # exists in the tool-call builder under reasoning_replay="keep-last", so it
    # would report "already patched" on a pristine install and silently skip
    # the text path.
    _apply(root / CONVERT_REL, CONVERT_REL, [(CONVERT_OLD, CONVERT_NEW, 1)],
           marker='finish_reason or "stop"')
    _apply(root / HANDLER_REL, HANDLER_REL,
           [(HANDLER_OLD, HANDLER_NEW, 1), (HANDLER_CALL_OLD, HANDLER_CALL_NEW, 1)],
           marker="def _forge_reply_reasoning(", append=HANDLER_HELPER)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
