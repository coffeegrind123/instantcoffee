#!/usr/bin/env python3
"""Report why the backend stopped, instead of a hardcoded "stop".

Historically this also stopped forge destroying a reasoning-only turn; upstream
took that half over in 0.11.2 (see "AT 0.11.4").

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

AT 0.11.4 (re-read 2026-12-23; SHRUNK). 0.11.0 kept the reasoning as a
``ReasoningPart`` but filtered it out at the proxy's last step; 0.11.2 fixed that
half. A plain chat now goes through ``_emit_reply`` (``proxy/handler.py:448-452``)
and ``reply_to_openai`` sets ``reasoning_content`` under ``keep-last`` and
``full`` (``proxy/convert.py:134-139``), so with this stack's
``FORGE_REASONING_REPLAY=full`` the reasoning-only turn is upstream's to keep.
Under ``none`` upstream hides reasoning from the client on purpose; this patch no
longer overrides that.

What is left is ``finish_reason``, still read nowhere: ``LlamafileClient.send``
(``clients/llamafile.py:632-635``) and the shared stream parser
(``clients/replies.py:58-109``) both drop ``choices[0]["finish_reason"]``,
``RichMessage`` has no field for it, and ``text_response_to_openai`` hardcodes
``"stop"`` (``proxy/convert.py:42``).

Note what this does NOT do: it does not put reasoning into ``content``. That
distinction is the whole safety argument. pi maps ``reasoning_content`` onto a
*thinking* block, and downstream consumers that forward assistant output — the
Matrix channel in vendor/prinny-channel — allowlist ``text`` blocks only. So the
model's reasoning becomes visible to the harness without becoming visible to
whoever is on the other end of a chat channel. Setting
``--reasoning-format none`` on llama-server would have recovered the same tokens
by putting them in ``content``, and would have leaked them to Matrix.

``text_response_to_openai`` hardcodes ``"stop"``, so every text response claims
the model finished naturally whether it did or not — llama-server said
``length`` for the truncated control above and forge said ``stop``.

That is not only a diagnostic loss. A truncated ANSWER looks identical to a
finished one: the model writes past ``max_tokens``, gets cut mid-sentence, and pi
records a normal completed turn whose last half-sentence is now "the answer" —
forwarded to a chat channel as though the model had said its piece. Nothing
downstream can tell. With a truthful ``length`` the harness can continue
generation instead of shipping a fragment.

THE FIX, at 0.11.4:

1. ``RichMessage`` gains ``finish_reason: str | None = None``. It is a field the
   renderers never read (``render_openai`` / ``render_anthropic`` read named
   fields and ``extra_fields`` only), so it is never replayed to a backend. It is
   NOT put in ``extra_fields`` for exactly that reason: ``render_openai`` copies
   ``extra_fields`` into the outgoing history message on every retry.
2. ``LlamafileClient.send`` and ``openai_stream`` (shared by the llama.cpp and
   OpenAI-compatible stream paths) record the backend's finish_reason on the
   reply they return.
3. ``reply_to_openai`` reports it for a reply without calls, and
   ``reply_to_sse_events`` copies it from there. ``"tool_calls"`` is not
   reported for a reply whose calls were stripped (respond(), or a call nobody
   asked for): the client would wait on calls it was never given.
4. The handler rebuilds the reply twice on its way out, which would lose the
   field; both rebuilds pass it on.

Patch 6 maps the same field onto the Anthropic wire and patch 7 carries it
across the agent-turn exception. Both verify this one ran.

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

    @property
    def text_finish_reason(self) -> str | None:
        # For a client that is being given no tool calls.
        if self.finish_reason in ("tool_calls", "function_call"):
            return None
        return self.finish_reason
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

# --- 3. the response builder has to report it ---------------------------------

CONVERT_OLD = """    response = text_response_to_openai(text, model, usage)
    message = response["choices"][0]["message"]
"""

CONVERT_NEW = """    response = text_response_to_openai(text, model, usage)
    # The backend's reason, not the builder's hardcoded "stop"; a reply with
    # calls overrides it below. patches/forge_reasoning_passthrough.py.
    response["choices"][0]["finish_reason"] = reply.text_finish_reason or "stop"
    message = response["choices"][0]["message"]
"""

# --- 4. and the handler must not lose it when it rebuilds the reply ------------

HANDLER_EDITS = [
    (
        """        return _emit_reply(
            RichMessage(response.role, parts), model_name, protocol, is_stream, usage, reasoning_replay
        )
""",
        """        return _emit_reply(
            # finish_reason: patches/forge_reasoning_passthrough.py.
            RichMessage(response.role, parts, finish_reason=response.finish_reason),
            model_name, protocol, is_stream, usage, reasoning_replay
        )
""",
        1,
    ),
    (
        """    return _emit_reply(
        RichMessage(reply.role, parts), model_name, protocol, is_stream, usage, reasoning_replay
    )
""",
        """    return _emit_reply(
        # finish_reason: patches/forge_reasoning_passthrough.py.
        RichMessage(reply.role, parts, finish_reason=reply.finish_reason),
        model_name, protocol, is_stream, usage, reasoning_replay
    )
""",
        1,
    ),
]


def fail(message: str) -> None:
    print(f"forge_reasoning_passthrough: {message}", file=sys.stderr)
    raise SystemExit(1)


def _apply(
    path: Path, rel: str, edits: list[tuple[str, str, int]], marker: str,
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
    path.write_text(source)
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
    _apply(root / CONVERT_REL, CONVERT_REL, [(CONVERT_OLD, CONVERT_NEW, 1)],
           marker="reply.text_finish_reason")
    _apply(root / HANDLER_REL, HANDLER_REL, HANDLER_EDITS,
           marker="finish_reason=reply.finish_reason")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
