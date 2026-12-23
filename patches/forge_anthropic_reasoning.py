#!/usr/bin/env python3
"""Patch 4's hole on the Anthropic wire: reasoning, and a truthful stop_reason.

`patches/forge_reasoning_passthrough.py` (patch 4) fixed both of these on the
OpenAI wire and said so in its own docstring:

    ``reasoning`` and ``finish_reason`` are only carried on the non-streaming
    OpenAI path for now; the other three emitters build their own event shapes
    and none of this stack's clients reach them.

That is now three defects on the Anthropic side, and the middle one is worse
than "not carried".

DEFECT 1 — REASONING IS EMITTED AS A ``text`` BLOCK, WHICH IS A SAFETY
INVERSION. ``convert_anthropic.py:tool_calls_to_anthropic`` did (0.9.x-0.10.0):

    if tool_calls and tool_calls[0].reasoning and reasoning_replay == "full":
        blocks.append({"type": "text", "text": tool_calls[0].reasoning})

``text`` is *exactly* the block type ``vendor/prinny-channel`` forwards to a
Matrix room — patch 4's whole safety argument is that reasoning must stay off
``content`` for that reason. On the OpenAI wire it does. On the Anthropic wire
the model's private deliberation is labelled as the thing that gets forwarded.
The SSE builder does the same, one block type deeper.

DEFECT 2 — ``text_response_to_anthropic`` HAS NEITHER PARAMETER. Not "does not
carry them": the signature is ``(text, model, usage)``. A reasoning-only turn on
the Anthropic wire loses everything the model generated, which is the exact
failure patch 4 exists to prevent, and ``stop_reason`` is the literal
``"end_turn"`` whether the model finished or was cut off at ``max_tokens``. A
truncated ANSWER is indistinguishable from a finished one.

DEFECT 3 — ``text_to_anthropic_sse`` is defect 2 again, streaming.

THE DECISION THIS ENCODES, AND WHY IT IS NOT THE ANTHROPIC-NATIVE SHAPE.

The obvious fix is a ``thinking`` block — that is what the Anthropic API uses,
and prinny does not forward it. It is rejected here, deliberately.

An Anthropic ``thinking`` block carries a ``signature`` that the API ISSUES and
VERIFIES. A proxy in front of a local model cannot mint one. That leaves three
options and only one of them is safe:

  - **A fabricated signature.** A forged attestation, written into a durable
    transcript, which a later session can replay against the real API. It is the
    one option that cannot be walked back once a transcript exists. Refused.
  - **A ``thinking`` block with no signature.** The real API rejects a thinking
    block without one when it is sent back in a subsequent request, so this
    produces a document that is valid nowhere — it looks native and is not.
    Refused.
  - **Reasoning off ``content`` entirely**, on a top-level ``reasoning_content``
    key. Chosen.

The third also makes the safety property STRUCTURAL rather than borrowed. Any
in-``content`` block relies on prinny's allowlist — code in a different repo —
continuing to allowlist ``text`` only. Keeping reasoning out of ``content``
holds even if that allowlist changes, and it mirrors patch 4's OpenAI decision
exactly: one rule, two wires.

Clients that do not want the key ignore it, the same way they ignore
``reasoning_content`` on the OpenAI wire today.

THE STOP-REASON MAPPING, and the one case where the wire still cannot be
truthful. OpenAI finish reasons map onto Anthropic stop reasons:

    stop            -> end_turn
    length          -> max_tokens
    tool_calls      -> tool_use
    function_call   -> tool_use
    content_filter  -> refusal

An unrecognised value falls back to ``end_turn`` because the Anthropic schema
has no "unknown" — that is the one case this patch cannot fix, and the table is
written out rather than hidden behind a bare ``.get`` so a new upstream value is
visible in review instead of silently becoming "the model finished".

APPLY: same shape as every other patch here — run against a site-packages
directory, refuses if the upstream block is not exactly what it expects, and is
idempotent via a marker.

AT 0.11.4 (re-read 2026-12-23; SHRUNK). Defect 1 is FIXED upstream since 0.11.2:
reasoning is never a ``text`` block. But ``anthropic_thinking_block``
(``core/codecs.py:306-310``) returns None for reasoning that came off an OpenAI
wire, since there is no signature to give it, the same argument as above. Every
reply from llama.cpp is such a reply, so on this stack ``/v1/messages`` drops the
reasoning in silence under ``full`` too. Defects 2 and 3 moved: plain replies now
go through ``reply_to_anthropic``, which still takes the builder's literal
``"end_turn"``.

THE FIX, at 0.11.4, all in ``reply_to_anthropic`` (``reply_to_anthropic_sse``
copies that dict into message_start and message_delta):

- the reasoning ``anthropic_thinking_block`` refuses goes on the top-level
  ``reasoning_content`` key, under any policy but ``none``. Signed native
  thinking stays upstream's block and is not repeated on the key.
- ``stop_reason`` is the backend's finish_reason, mapped.

DEPENDS ON patches/forge_reasoning_passthrough.py for ``RichMessage.finish_reason``.
Checked, not assumed.
"""

from __future__ import annotations

import sys
from pathlib import Path

CONVERT_REL = "forge/proxy/convert_anthropic.py"
MESSAGES_REL = "forge/core/messages.py"


# ── the stop-reason table and the reasoning carrier, above the emitter ──

HELPER_ANCHOR = "def reply_to_anthropic(\n"

HELPER = '''# OpenAI finish_reason -> Anthropic stop_reason. Written out rather than hidden
# behind a bare .get() so that a value forge starts emitting and this table does
# not know about is visible in review, instead of silently arriving on the wire
# as "the model finished naturally". patches/forge_anthropic_reasoning.py.
_ANTHROPIC_STOP_REASON = {
    "stop": "end_turn",
    "length": "max_tokens",
    "tool_calls": "tool_use",
    "function_call": "tool_use",
    "content_filter": "refusal",
}


def _anthropic_stop_reason(finish_reason: str | None) -> str:
    """Map a finish_reason onto the Anthropic schema.

    An unmapped value becomes "end_turn" because the schema has no "unknown".
    That is the single case where this cannot be truthful, and it is the reason
    the table above is explicit.
    """
    if not finish_reason:
        return "end_turn"
    return _ANTHROPIC_STOP_REASON.get(finish_reason, "end_turn")


'''

# ── the one builder both shapes come from ────────────────────────────────────

REPLY_OLD = '''    response = text_response_to_anthropic("", model, usage)
    blocks = []
'''

REPLY_NEW = '''    response = text_response_to_anthropic("", model, usage)
    # The builder says "end_turn" even for a turn cut off at max_tokens; a reply
    # with calls overrides this below. patches/forge_anthropic_reasoning.py.
    response["stop_reason"] = _anthropic_stop_reason(reply.text_finish_reason)
    blocks = []
'''

REPLY_TAIL_OLD = '''    response["content"] = blocks
    return response
'''

REPLY_TAIL_NEW = '''    response["content"] = blocks
    # Reasoning with no signature has no native block, so it would vanish here.
    # A top-level key, NEVER `content`: that is what a chat channel forwards.
    # patches/forge_anthropic_reasoning.py.
    unsigned = "\\n".join(
        p.text
        for p in reply.parts
        if isinstance(p, ReasoningPart) and p.text and anthropic_thinking_block(p) is None
    )
    if unsigned and mode != "none":
        response["reasoning_content"] = unsigned
    return response
'''


def fail(message: str) -> None:
    print(f"forge_anthropic_reasoning: {message}", file=sys.stderr)
    raise SystemExit(1)


def _apply(path: Path, rel: str, edits: list[tuple[str, str, int]], marker: str) -> None:
    if not path.is_file():
        fail(f"{path} not found — is this a forge install?")
    source = path.read_text()
    if marker in source:
        print(f"forge_anthropic_reasoning: {rel} already patched")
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
    print(f"forge_anthropic_reasoning: patched {rel} ({len(edits)} site(s))")


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        fail("usage: forge_anthropic_reasoning.py <site-packages-dir>")
    root = Path(argv[0])
    if not root.is_dir():
        fail(f"{root} is not a directory")

    messages = root / MESSAGES_REL
    if not messages.is_file() or "def text_finish_reason(" not in messages.read_text():
        fail(
            "RichMessage does not carry finish_reason yet — apply "
            "forge_reasoning_passthrough.py before this patch (see the COPY/RUN "
            "order in Dockerfile.forge)."
        )

    # The marker is the helper's def line: it exists nowhere in a pristine
    # convert_anthropic.py, and unlike a fragment such as "reasoning_content"
    # it cannot be matched by anything this patch did not write.
    _apply(root / CONVERT_REL, CONVERT_REL,
           [(HELPER_ANCHOR, HELPER + HELPER_ANCHOR, 1),
            (REPLY_OLD, REPLY_NEW, 1),
            (REPLY_TAIL_OLD, REPLY_TAIL_NEW, 1)],
           marker="def _anthropic_stop_reason(")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
