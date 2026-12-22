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

AT 0.11.1 (re-read 2026-12-19; all three defects STILL PRESENT, PORTED):

    proxy/convert_anthropic.py:146-147  reply_to_anthropic, mode == "full":
                                        blocks.append({"type": "text", "text": part.text})
                                        for every ReasoningPart — defect 1, now
                                        driven off the reply's parts
    proxy/convert_anthropic.py:71-86    text_response_to_anthropic(text, model, usage)
                                        — no reasoning, "stop_reason": "end_turn"
    proxy/convert_anthropic.py:92-131   text_to_anthropic_sse(text, model, usage)
                                        — same, streaming
    proxy/convert_anthropic.py:169-183  reply_to_anthropic_sse builds message_start
                                        from reply_to_anthropic's dict, so it
                                        inherits whatever that one does

The test_forge_patches.py checks on all three fail on an unpatched 0.11.1 image.

0.11.0 does one thing differently that matters here: Anthropic-BOUND requests
now replay native thinking with its signature (``core/codecs.py:334-344``) and
drop OpenAI-origin reasoning rather than inventing an unsigned block. That is the
backend direction and is untouched. This patch is the CLIENT direction, where
forge still has no signature to give and still says "text".

DEPENDS ON patches/forge_reasoning_passthrough.py: ``_emit_text`` must already
take ``reasoning`` and ``finish_reason``. Checked, not assumed.
"""

from __future__ import annotations

import sys
from pathlib import Path

CONVERT_REL = "forge/proxy/convert_anthropic.py"
HANDLER_REL = "forge/proxy/handler.py"


# ── the stop-reason table and the reasoning carrier, above the first emitter ──

HELPER_ANCHOR = "def text_response_to_anthropic(\n"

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


def _attach_reasoning(payload: dict[str, Any], reasoning: str | None) -> dict[str, Any]:
    """Put reasoning on the response, NEVER into ``content``.

    ``content`` is what downstream forwards. vendor/prinny-channel allowlists
    ``text`` blocks, so anything placed there can reach a Matrix room; a
    ``thinking`` block would avoid that today but needs a ``signature`` this
    proxy cannot mint, and a fabricated one is a forged attestation in a durable
    transcript. A top-level key is the shape that is safe without depending on
    another repo's allowlist. Mirrors ``reasoning_content`` on the OpenAI wire.
    """
    if reasoning:
        payload["reasoning_content"] = reasoning
    return payload


'''

# ── defect 2: the non-streaming text builder ─────────────────────────────────

TEXT_OLD = '''def text_response_to_anthropic(
    text: str,
    model: str = "forge",
    usage: Any | None = None,
) -> dict[str, Any]:
    """Convert a text response to an Anthropic Messages API response object."""
    return {
        "id": f"msg_{uuid.uuid4().hex[:24]}",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": [{"type": "text", "text": text}],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": _anthropic_usage(usage),
    }
'''

TEXT_NEW = '''def text_response_to_anthropic(
    text: str,
    model: str = "forge",
    usage: Any | None = None,
    reasoning: str | None = None,
    finish_reason: str | None = None,
) -> dict[str, Any]:
    """Convert a text response to an Anthropic Messages API response object.

    ``reasoning`` goes on a top-level ``reasoning_content`` key, never into
    ``content``; ``finish_reason`` is the backend's, mapped onto stop_reason.
    See patches/forge_anthropic_reasoning.py.
    """
    return _attach_reasoning({
        "id": f"msg_{uuid.uuid4().hex[:24]}",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": [{"type": "text", "text": text}],
        "stop_reason": _anthropic_stop_reason(finish_reason),
        "stop_sequence": None,
        "usage": _anthropic_usage(usage),
    }, reasoning)
'''

# ── defect 3: the streaming text builder ─────────────────────────────────────

SSE_TEXT_OLD = '''def text_to_anthropic_sse(
    text: str,
    model: str = "forge",
    usage: Any | None = None,
) -> list[dict[str, Any]]:
    """Build the Anthropic SSE event sequence for a text response."""
    au = _anthropic_usage(usage)
    msg_id = f"msg_{uuid.uuid4().hex[:24]}"
    return [
        {
            "type": "message_start",
            "message": {
                "id": msg_id,
                "type": "message",
                "role": "assistant",
                "model": model,
                "content": [],
                "stop_reason": None,
                "stop_sequence": None,
                "usage": {"input_tokens": au["input_tokens"], "output_tokens": 1},
            },
        },
'''

SSE_TEXT_NEW = '''def text_to_anthropic_sse(
    text: str,
    model: str = "forge",
    usage: Any | None = None,
    reasoning: str | None = None,
    finish_reason: str | None = None,
) -> list[dict[str, Any]]:
    """Build the Anthropic SSE event sequence for a text response.

    Reasoning rides on ``message_start`` as ``reasoning_content`` — never in a
    content block or a delta. See patches/forge_anthropic_reasoning.py.
    """
    au = _anthropic_usage(usage)
    msg_id = f"msg_{uuid.uuid4().hex[:24]}"
    return [
        {
            "type": "message_start",
            "message": _attach_reasoning({
                "id": msg_id,
                "type": "message",
                "role": "assistant",
                "model": model,
                "content": [],
                "stop_reason": None,
                "stop_sequence": None,
                "usage": {"input_tokens": au["input_tokens"], "output_tokens": 1},
            }, reasoning),
        },
'''

SSE_TEXT_STOP_OLD = '''        {
            "type": "message_delta",
            "delta": {"stop_reason": "end_turn", "stop_sequence": None},
            "usage": {"output_tokens": au["output_tokens"]},
        },
'''

SSE_TEXT_STOP_NEW = '''        {
            "type": "message_delta",
            "delta": {
                "stop_reason": _anthropic_stop_reason(finish_reason),
                "stop_sequence": None,
            },
            "usage": {"output_tokens": au["output_tokens"]},
        },
'''

# ── defect 1: reasoning as a `text` block on the tool-call reply ─────────────
#
# reply_to_anthropic_sse copies this dict into message_start, so fixing it here
# fixes the streaming tool-call shape too: no text block, and the key rides on
# message_start.

REPLY_OLD = '''        if isinstance(part, TextPart) and part.text:
            blocks.append({"type": "text", "text": part.text})
        elif isinstance(part, ReasoningPart) and mode == "full" and part.text:
            blocks.append({"type": "text", "text": part.text})
        elif isinstance(part, ToolCallPart):
'''

REPLY_NEW = '''        if isinstance(part, TextPart) and part.text:
            blocks.append({"type": "text", "text": part.text})
        elif isinstance(part, ToolCallPart):
'''

REPLY_TAIL_OLD = '''    response["content"] = blocks
    if reply.tool_calls:
        response["stop_reason"] = "tool_use"
    return response
'''

REPLY_TAIL_NEW = '''    response["content"] = blocks
    if reply.tool_calls:
        response["stop_reason"] = "tool_use"
    # Reasoning used to be a `text` block here under "full" — the one block type
    # a chat channel forwards. It is a top-level key under any policy but
    # "none". patches/forge_anthropic_reasoning.py.
    if mode != "none":
        _attach_reasoning(
            response,
            "\\n".join(
                p.text for p in reply.parts if isinstance(p, ReasoningPart) and p.text
            ) or None,
        )
    return response
'''


HANDLER_OLD = '''    """Protocol-aware text response emitter.

    ``reasoning`` and ``finish_reason`` are only carried on the non-streaming
    OpenAI path by patches/forge_reasoning_passthrough.py; the other three
    routes are patched separately.
    """
    if protocol == "anthropic":
        if is_stream:
            return text_to_anthropic_sse(text, model=model, usage=usage)
        return text_response_to_anthropic(text, model=model, usage=usage)'''

HANDLER_NEW = '''    """Protocol-aware text response emitter.

    ``reasoning`` and ``finish_reason`` are carried on both protocols. On the
    Anthropic wire reasoning lands on a top-level ``reasoning_content`` key
    rather than in ``content``; patches/forge_anthropic_reasoning.py has the
    argument for why not a ``thinking`` block.

    The OpenAI SSE path is still the one place neither is carried.
    """
    if protocol == "anthropic":
        if is_stream:
            return text_to_anthropic_sse(
                text, model=model, usage=usage,
                reasoning=reasoning, finish_reason=finish_reason,
            )
        return text_response_to_anthropic(
            text, model=model, usage=usage,
            reasoning=reasoning, finish_reason=finish_reason,
        )'''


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

    handler_src = (root / HANDLER_REL).read_text() if (root / HANDLER_REL).is_file() else ""
    if "def _forge_reply_reasoning(" not in handler_src:
        fail(
            "_emit_text does not carry reasoning/finish_reason yet — apply "
            "forge_reasoning_passthrough.py before this patch (see the COPY/RUN "
            "order in Dockerfile.forge)."
        )

    # The marker is the helper's def line: it exists nowhere in a pristine
    # convert_anthropic.py, and unlike a fragment such as "reasoning_content"
    # it cannot be matched by anything this patch did not write.
    _apply(root / CONVERT_REL, CONVERT_REL,
           [(HELPER_ANCHOR, HELPER + HELPER_ANCHOR, 1),
            (TEXT_OLD, TEXT_NEW, 1),
            (SSE_TEXT_OLD, SSE_TEXT_NEW, 1),
            (SSE_TEXT_STOP_OLD, SSE_TEXT_STOP_NEW, 1),
            (REPLY_OLD, REPLY_NEW, 1),
            (REPLY_TAIL_OLD, REPLY_TAIL_NEW, 1)],
           marker="def _anthropic_stop_reason(")
    _apply(root / HANDLER_REL, HANDLER_REL, [(HANDLER_OLD, HANDLER_NEW, 1)],
           marker="patches/forge_anthropic_reasoning.py has the")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
