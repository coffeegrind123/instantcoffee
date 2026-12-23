# forge 0.10.0 -> 0.11.1 -> 0.11.4: the build-time patches, re-judged

Two passes. The 0.11.4 one is first; everything from "The 0.11.1 pass" on is the
2026-12-19 record as written, and its file:line references are to 0.11.1.

## The 0.11.4 pass

2026-12-23. Five files on the proxy's path changed between the versions
(`clients/llamafile.py`, `core/codecs.py`, `proxy/convert*.py`,
`proxy/handler.py`; `context/strategies.py` is compaction, which the proxy never
does). 0.11.2 keeps reasoning out of visible text and returns it as
`reasoning_content` or a `thinking` block under `keep-last` and `full`. `.env`
runs `FORGE_REASONING_REPLAY=full`, so that applies here. Its own notes say
"successful replies", and two things fall outside that:

- A text reply to a request with tools. forge raises on it and, with
  `FORGE_MAX_RETRIES=0`, answers from the `except ToolCallError` branch, which
  still sends the bare text. That is most turns of an agent loop.
- `finish_reason`. Still read nowhere, on any path.

Method as before: read the code, then run `test_forge_patches.py` against
pristine 0.11.4. This time in a venv (Python 3.13, the wheel from PyPI, the
scripts applied in Dockerfile order), not in the image.

| # | patch | verdict | evidence at 0.11.4 |
|---|---|---|---|
| 2 | cached_tokens | keep, unchanged | `clients/llamafile.py` `_record_usage` still builds three counters |
| 3 | reasoning_passthrough | **SHRINK** to `finish_reason` | reasoning of a plain chat survives (`proxy/handler.py:448-452`, `proxy/convert.py:134-139`); `"stop"` still hardcoded at `convert.py:42` |
| 4 | toolcall_content | **DROP** | `proxy/convert.py:134-139`: `reasoning_content` under both policies, `content` is the text. 11/11 checks pass unpatched |
| 5 | merge_across_tools | keep, unchanged | function untouched |
| 6 | anthropic_reasoning | **SHRINK** to one function | reasoning is never a `text` block now, but `core/codecs.py:306-310` returns no block for reasoning without a signature, so llama's is dropped; `end_turn` still hardcoded |
| 7 | toolcall_passthrough | **RE-ANCHOR**, takes over 9 | `core/inference.py` identical; `proxy/handler.py:471-486` still text only |
| 8 | empty_turn | **RE-ANCHOR** | only the handler's second empty exit moved |
| 9 | text_sse_passthrough | **DROP** | its one caller, `_emit_text`, now renders through `_emit_reply` (patch 7) |
| 11, 12, 13, 15, 16 | the rest | keep, unchanged | their code did not change; each one's checks fail without it |

Eleven scripts remain. Leaving any one of them out fails the suite.

`_emit_text` used to need the two fields in four separate builders (patches 3, 6
and 9). 0.11.2's `_emit_reply` is already one renderer for both wires, so patch 7
builds a reply and hands it over.

What a client sees, from a 240-cell comparison of patched 0.11.1 and patched
0.11.4 (wire, tools, streaming, policy, ten reply shapes), and from pi 1.11's own
stream parser against both over loopback:

- `full`, request with tools: the same text, reasoning, calls, finish_reason and
  usage. Reasoning and text now share one SSE delta instead of two. pi reads
  reasoning before content within a delta, so its blocks are unchanged.
- `full`, request without tools, model calls one anyway: forge strips the call.
  finish_reason is now `stop`; it was `tool_calls`, with no calls to act on.
- `none`: reasoning is hidden from the client on every branch. Our patches used
  to show it on text turns regardless. Upstream's documented policy; not ours.

Test file: no check was deleted. Two groups called builder signatures that patches 3
and 6 no longer add (`text_response_to_openai(reasoning=...)` and the Anthropic
pair); they make the same assertions through `reply_to_openai` /
`reply_to_anthropic*`, which is what the proxy calls. New checks: replay policy
on both text branches, stripped calls, the streamed no-tools path, plain chat on
`/v1/messages`, signed native thinking.

Pristine 0.11.4: `104/171 passed, 67 FAILED`. Patched: `238/238 passed`. A failed
group stops at its first exception, so the totals differ.

Not done: an image build, and a run against a real llama-server.

## The 0.11.1 pass

2026-12-19. forge-guardrails 0.11.0 (2026-11-24) replaced forge's message model
with "canonical conversation primitives": `RichMessage` with ordered parts
(`TextPart`, `ReasoningPart`, `ToolCallPart`, `ToolResultPart`),
`ConversationState`, `ToolDefinition` carrying the raw JSON Schema, and an
explicit `render_request` / `send(request)` client boundary. `TextResponse`,
`ToolCall`, `Message`, `ToolSpec` are gone with no aliases. 0.11.1 (2026-12-13)
adds one fix: a call forge rejected is replayed with `{}` arguments (#175).

All 13 patches applied to 0.10.0 and all 13 failed their source check on
0.11.1. That says the text moved, not whether the defect did. Each was
re-judged by reading the 0.11.1 code path the proxy actually takes
(`proxy/server.py` -> `proxy/handler.py` -> `core/inference.py` ->
`clients/llamafile.py` -> `clients/replies.py` / `core/codecs.py` ->
`proxy/convert*.py`), and by running `scripts/test_forge_patches.py`, ported to
the 0.11 API, against an UNPATCHED 0.11.1 image
(`instantcoffee/proxy:0.11.1-unpatched`: Dockerfile.forge with the patch
COPY/RUN removed). A check that fails there is a live defect; a check that passes
there is upstream's own behaviour, and stays as a pin.

File:line references are to the 0.11.1 wheel (`forge_guardrails-0.11.1-py3-none-any.whl`).

## Verdicts

| # | patch | verdict | evidence at 0.11.1 | unpatched 0.11.1 |
|---|---|---|---|---|
| 1 | merge_consecutive | **DROP** | 0.10.1 (#151 via #163) fixed it: `clients/llamafile.py:260-278` joins str+str as before and anything structured as blocks, non-text blocks kept | 8/8 checks pass |
| 2 | cached_tokens | **PORT** | `clients/llamafile.py:533-537` builds `TokenUsage` from three counters; `proxy/convert.py:48-53,113-118` rebuild usage with three keys | 3 of 4 fail (the "no key when no cache read" control passes) |
| 3 | reasoning_passthrough | **PORT** | reasoning now survives the client as `ReasoningPart`, but `proxy/handler.py:448` keeps only `TextPart`s for `_emit_text`; `finish_reason` is read nowhere (`clients/llamafile.py:633-636`, `clients/replies.py:148-199`) and `proxy/convert.py:42` hardcodes `"stop"` | 6 of 8 fail |
| 4 | toolcall_content | **PORT (half fixed)** | text now reaches `content` (`proxy/convert.py:131,137`), so the `ToolCall.content` field and client sites are gone; but under `full` `proxy/convert.py:150-151` prepends the reasoning INTO `content`, and `.env` runs `FORGE_REASONING_REPLAY=full` | 6 of 11 fail (all `full` cells; `keep-last`/`none` pass) |
| 5 | merge_across_tools | **PORT** | `clients/llamafile.py:254-257` merges on "same role as the last visible message" with no adjacency test | 4 of 7 fail; end to end the backend got `[user, assistant, tool]` — the newest instruction folded into the first |
| 6 | anthropic_reasoning | **PORT** | `proxy/convert_anthropic.py:146-147` emits reasoning as a `text` block under `full`; `:71-86` and `:92-131` take no reasoning and hardcode `end_turn` | 9 of 11 fail |
| 7 | toolcall_passthrough | **PORT** | `core/inference.py:31-36` carrier has message/raw/usage only; `:141-145` raise site; `proxy/handler.py:474-489` passthrough emits text alone | 4 of 7 fail |
| 8 | empty_turn | **PORT** | `core/inference.py:146-149` `if attempt + 1 == limit: return None`; `proxy/handler.py:491-493` empty 200, silent. #175 does not reach it: with `FORGE_MAX_RETRIES=0` there is no retry to replay into | 8 of 12 fail; end to end: `content ""`, `finish_reason "stop"`, usage all zero |
| 9 | text_sse_passthrough | **PORT** | `proxy/convert.py:61-121` takes neither field; `:108` hardcodes `"stop"` | 3 of 6 fail (defaults pass) |
| 10 | stream_timeout | (dropped at 0.10.0) | still native: `clients/openai_compat.py:238,268` | 5/5 pass |
| 11 | llamafile_timeout | **PORT** | zero `ReadTimeout` handlers in `clients/llamafile.py`; `send` `:614`, `send_stream` `:638-660` now take one `InferenceRequest` | 6/6 fail (raw `httpx.ReadTimeout`) |
| 12 | sse_error_shape | **PORT** | `proxy/server.py:817` `error_msg = str(exc)` (empty for ReadTimeout); `:838-842` sends OpenAI a bare `{"error": ""}`, no finish_reason. The Anthropic half was fixed upstream (named `error` event), but every status is `api_error` | 5 of 5 fail (OpenAI wire) |
| 13 | backend_error_detail | **PORT (applies unchanged)** | `errors.py:198-220` still keeps the body off the message; anchors on patch 12's line, so no edit was needed | 3 fail (helper missing) |
| 14 | tool_schema | **DROP** | no Pydantic rebuild any more: `ToolDefinition` keeps the dict (`proxy/handler.py:237-246`, `proxy/convert_anthropic.py:44-53`), `format_tool` forwards it (`clients/base.py:234-244`) | 24/24 pass, OpenAI and Anthropic wires |
| 15 | atem_rescue | **NEW** | `prompts/templates.py:248-292` knows four text formats, not ATEM; `clients/llamafile.py:88-89` gate knows `<tool_call`/`<function=` | 8 of 11 fail (Qwen-XML control and gate controls pass) |

No MERGE: 3, 6, 7 and 9 still touch `_emit_text` in sequence and each verifies
the one before it, which keeps every patch's history and measurement attached
to the code it justifies.

Totals on the unpatched 0.11.1 image: **66/130 passed, 64 FAILED** (every
failure is in a ported or new patch's group; the merge_consecutive,
stream_timeout and tool_schema groups pass in full).

## What changed in how the ports work

**finish_reason is a `RichMessage` field, not an `extra_fields` entry.**
`render_openai` (`core/codecs.py:234-247`) copies `extra_fields` into every
history message it replays, so `finish_reason` there would be sent back to
llama-server on the next retry. A plain dataclass field is read by no renderer.
Pinned: "finish_reason is never replayed to the backend as a message field"
drives a real retry and inspects the second request body.

**Reasoning on a tool-call turn is `reasoning_content` under `full` AND
`keep-last`.** 0.11 implements replay on the rendered backend request
(`core/codecs.py:189-206`), and inbound `reasoning_content` round-trips to a
`ReasoningPart` (`core/codecs.py:95-102`), so the old argument holds unchanged:
merging reasoning into `content` was never needed for replay.

**empty_turn keys on the retry budget, not the loop bound.** The loop bound is
`min(max_retries + 1, max_attempts)`; the Runner passes `max_attempts` and checks
for the `None` return (`core/runner.py:213-220`). The patch now raises only when
`attempt == max_retries`, which leaves the Runner's contract alone. The proxy
never passes `max_attempts`, so its behaviour is identical to before.

**A rejected tool call's finish_reason.** The exhaustion carrier passes the
backend's finish_reason for a text reply. For a reply with calls (passed through
as text) it passes only `"length"`: that is the backend saying the turn was cut
off, which is usually why the arguments did not decode; `"tool_calls"` would
describe calls the client is not given.

**llamafile_timeout's streaming message** is `"Read timeout during streaming"`,
matching `openai_compat.send_stream` at 0.11.1.

## Patch 15: ATEM rescue (Meta Muse Glimmer 1.5)

Strategy 0 in `rescue_tool_call`, used only when the text contains `<atem:`.
The other strategies mine text for fragments (strategy 1 accepts any JSON object
whose "name" is a tool), and an object-valued ATEM parameter is such a fragment;
a truncated ATEM block must come back empty, not as a call found inside one of
its arguments.

- Values: schema type `string` -> raw text, unstripped, even if it looks like
  JSON. Declared non-string types (incl. type lists, anyOf, oneOf) -> JSON-decoded
  if the result is one of them, else the raw string. No schema -> `json.loads`
  or raw.
- Schemas reach the rescue through a new keyword-only `tool_schemas` on
  `ResponseValidator`, filled by the proxy handler from the request's
  `ToolDefinition`s. Runner/Guardrails callers do not pass it and get the
  no-schema rule.
- Refused: unknown tool names (skipped); any unclosed invoke/parameter or stray
  ATEM markup (the whole text yields nothing). Tolerated: llama.cpp's
  ` to=TOOL<|message|>` / `<|start|>assistant to=TOOL<|message|>` header leak,
  and a missing outer `</atem:function_calls>` when the text ends right after a
  complete `</atem:invoke>` (a stop sequence is trimmed from the output).
- 500 gate: `<atem:function_calls` / `<atem:invoke` are malformed-call markers,
  EXCEPT in a body that is a minja template exception ("While executing" /
  "Jinja Exception"): minja echoes the template source, Glimmer's template
  contains that markup literally, and a template refusal would otherwise become
  a "re-emit your call" nudge with its real cause hidden. The Qwen markers do
  not have this exclusion upstream; it was not added to them.
- Not done: re-parsing complete ATEM calls OUT of a 500 body
  (`_rescue_tool_calls` stays Qwen-only). From llama.cpp b9656 the body no
  longer carries the generation, so it would not fire on this stack's llama.

Glimmer's chat template and its llama.cpp parser were not available to test
against; the format is as specified in the task, not measured from a live model.

## Findings outside the 13

- **0.11 refuses non-text content blocks at ingress.** `core/codecs.py:59-67`
  raises on any block that is not `text`, so an `image_url` part was a 400
  (0.10.0 forwarded it). Fixed 2026-12-22 by `patches/forge_image_ingress.py`:
  images pass in place on both wires, unknown block kinds are still refused.
- On the passthrough branch, a rejected tool call reaches the client as the
  text `[('bash', '{"command": ...')]` (`core/inference.py:132-138`). Unchanged
  from 0.10; now at least carries reasoning, usage and `length`.

## Verification

- Source: the 0.11.1 wheel's patched files are byte-identical to
  `src/forge/...` at tag `v0.11.1` (checked file by file with `gh api`).
- Every patch applies to the v0.11.1 tree with
  `python3 -I patches/forge_X.py <site>`, in Dockerfile order, exit 0 for all
  twelve; a second run of the sequence leaves the tree byte-identical. The order
  guards refuse when 7, 6, 9 or 13 run before their prerequisite.
- `docker build -f Dockerfile.forge --build-arg FORGE_VERSION=0.11.1 -t instantcoffee/proxy:0.11.1 .`
  succeeds; in that image `test_forge_patches.py` prints
  **`204/204 passed — all good`**. Unpatched image: `66/130 passed, 64 FAILED`.
- The image's `--help` still lists every flag docker-compose.yml passes
  (`--backend-capability --backend-timeout --backend-url --budget-tokens
  --max-retries --max-tool-errors --reasoning-replay`).
- Not done: a live run against llama-server and pi. The behavioural tests drive
  the real proxy path with a fake transport; update.sh's smoke gate is the live
  check.
