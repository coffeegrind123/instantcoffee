#!/usr/bin/env python3
"""Stop forge destroying the model's own words on a TOOL-CALL turn.

THE BUG (forge-guardrails 0.9.0; STILL PRESENT ON 0.9.5, re-verified
2026-08-30 by a clean build plus test_forge_patches.py inside the image):

A forge ``ToolCall`` carries ``tool``, ``args`` and ``reasoning``. It has no
field for the assistant text that came WITH the call — so on a turn where the
model says something and then calls a tool, the something is not dropped at the
last step, it has nowhere to live in forge's own data model and never survives
the client that parsed it.

``forge/proxy/convert.py::tool_calls_to_openai`` then fills the hole with the
reasoning:

    reasoning = tool_calls[0].reasoning if tool_calls else None
    message = {
        "role": "assistant",
        "content": reasoning if reasoning_replay == "full" else None,
        "tool_calls": tc_list,
    }
    if reasoning and reasoning_replay == "keep-last":
        message["reasoning_content"] = reasoning

Measured 2026-08-23, matched control pair, identical request, no proxy of ours
in the path:

    llama-server :8080   content   "I'm going to look up the current weather in Paris for you."
                         reasoning "The user wants me to say one sentence about what I'm…"
                         tool      weather {"city":"Paris"}

    forge        :8081   content   "The user wants me to say one sentence about what I'm…"
                         reasoning  (no reasoning_content key at all)
                         tool      weather {"city": "Paris"}

The model said a sentence; the client got its private deliberation instead, and
the sentence is gone. On an agent loop the tool-call path is nearly every turn.

WHY IT MATTERS HERE, TWICE OVER:

1. pi renders assistant text as the assistant's answer. Every tool-calling turn
   of every session on this stack has been showing the model's thinking in that
   position, and never showing what it actually said.
2. ``patches/forge_reasoning_passthrough.py`` — the third patch in this image —
   fixed exactly this for ``TextResponse`` and its docstring is explicit about
   why reasoning must NOT go into content: pi maps ``reasoning_content`` onto a
   *thinking* block, and downstream consumers that forward assistant output (the
   Matrix channel in vendor/prinny-channel) allowlist ``text`` blocks only. With
   ``FORGE_REASONING_REPLAY=full``, the tool-call path makes the reasoning a
   text block. It is the leak that patch exists to prevent, on the path that
   patch does not cover.

THE REPLAY POLICY DOES NOT NEED THIS, AND THAT IS THE KEY POINT.
``reasoning_replay`` is really implemented in
``forge/core/reasoning.py::filter_openai_reasoning_messages``, on the INBOUND
path, by deciding how many assistant messages keep their ``reasoning_content``
field before the request goes to the backend — ``full`` keeps all, ``keep-last``
keeps the newest, ``none`` strips them. That mechanism is untouched here and
keeps working. Putting the reasoning into ``content`` on the way OUT is a
second, redundant route to the same replay, and it is the one that costs the
model's text. After this patch ``full`` still means "replay every turn's
reasoning to the backend"; it stops also meaning "and tell the client that
reasoning is what the model said".

AT 0.11.1 (re-read 2026-12-19; HALF FIXED UPSTREAM, the other half PORTED).
0.11.0's ordered parts keep the model's text and its reasoning apart all the way
through the client, and ``reply_to_openai`` now emits the text as ``content``
(``proxy/convert.py:131,137``). The sentence is no longer destroyed; that half of
this patch, the ``ToolCall.content`` field and the llama.cpp client sites, is
gone. What is left is the replay-policy coupling, still there in a new form:

    proxy/convert.py:150   if reasoning and mode == "full":
    proxy/convert.py:151       message["content"] = "\n".join(filter(None, [reasoning, text]))
    proxy/convert.py:152   elif reasoning and mode == "keep-last":
    proxy/convert.py:153       message["reasoning_content"] = reasoning

so with this stack's ``FORGE_REASONING_REPLAY=full`` the reasoning is PREPENDED
to the model's text inside ``content`` on every tool-calling turn: the leak
described above, through the field pi renders as the answer. The streaming
builder (``reply_to_sse_events``) is built from the same dict, so it inherits it.
The test_forge_patches.py checks "content is the model's text, not its
reasoning" and "reasoning goes in reasoning_content" fail on an unpatched 0.11.1
image under ``full``.

THE REPLAY POLICY STILL DOES NOT NEED IT. In 0.11.0 the policy is implemented
where it belongs, on the rendered backend request (``core/codecs.py:189-206``
``replay_messages``, called from ``LlamafileClient.render_request``), not by what
the proxy tells its client. The caller replays whatever it was told, and
``reasoning_content`` round-trips through ``openai_message`` as a
``ReasoningPart`` (``core/codecs.py:95-102``), so ``full`` keeps replaying every
turn's reasoning without the reasoning ever being labelled as the model's words.

THE FIX, at 0.11.1: ``reply_to_openai`` emits the reasoning as
``reasoning_content`` whenever the policy is not ``none`` — ``full`` and
``keep-last`` identically — and leaves ``content`` as the model's text. One
block, one file; ``reply_to_sse_events`` picks it up because it copies
``reasoning_content`` out of the same message dict.

Applied at image build time rather than vendored, so the upstream package stays
a pinned dependency. It verifies the exact source text before rewriting and
exits non-zero if it is absent, so a forge upgrade that touches these lines
fails the build loudly instead of quietly shipping unpatched.

See context/design/forge-on-the-tool-call-path.md for the measurements and
context/design/forge-0.11-port.md for the port.
"""

from __future__ import annotations

import sys
from pathlib import Path

MARKER = "patches/forge_toolcall_content.py"

CONVERT_REL = "forge/proxy/convert.py"

CONVERT_OLD = """        if reasoning and mode == "full":
            message["content"] = "\\n".join(filter(None, [reasoning, text]))
        elif reasoning and mode == "keep-last":
            message["reasoning_content"] = reasoning
"""

CONVERT_NEW = """        # Reasoning is NEVER content, whatever the replay policy: `full` used to
        # prepend it to the model's own text, which is the field a client renders
        # as the answer and a chat channel forwards. Replay is the rendered
        # request's job (core/codecs.py replay_messages), not this one.
        # patches/forge_toolcall_content.py.
        if reasoning and mode != "none":
            message["reasoning_content"] = reasoning
"""


def fail(message: str) -> None:
    print(f"forge_toolcall_content: {message}", file=sys.stderr)
    raise SystemExit(1)


def patch_convert(root: Path) -> None:
    path = root / CONVERT_REL
    if not path.is_file():
        fail(f"{path} not found — is this a forge install?")
    source = path.read_text()
    if MARKER in source and "if reasoning and mode != \"none\":" in source:
        print(f"forge_toolcall_content: {CONVERT_REL} already patched")
        return
    count = source.count(CONVERT_OLD)
    if count != 1:
        fail(
            f"expected exactly 1 occurrence of the reply_to_openai reasoning block in "
            f"{CONVERT_REL}, found {count}. forge changed it — re-read the file before "
            "shipping."
        )
    path.write_text(source.replace(CONVERT_OLD, CONVERT_NEW, 1))
    print(f"forge_toolcall_content: patched {CONVERT_REL} (reasoning never in content)")


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        fail("usage: forge_toolcall_content.py <site-packages-dir>")
    root = Path(argv[0])
    if not root.is_dir():
        fail(f"{root} is not a directory")
    patch_convert(root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
