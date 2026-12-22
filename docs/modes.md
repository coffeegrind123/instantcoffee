# Modes: local coding tiers, prose, and hosted Anthropic

The local regimes, the model behind each, and every sampler knob they set,
plus the hosted Anthropic profile. Applied with `./scripts/mode.sh`,
`/stack mode`, `/anthropic on`, or `/anthropic off` inside pi.

Nothing in this stack filters content. That was checked rather than assumed, on
2026-08-13:

| Layer | Finding |
| --- | --- |
| forge | No content filtering. Its `guardrails/` are tool-call plumbing — response validation, retry nudges, step enforcement. Removing them breaks tool calling and unlocks nothing. |
| pi | Its system prompt is mechanical: tool list, "show file paths", "be concise", cwd. **Zero** safety, refusal, or content language. `--system-prompt` replaces it wholesale anyway. |
| chat template | No refusal text, no injected default system prompt. |
| llama.cpp | No such feature exists. |

So if an uncensored model is behaving timidly here, the cause is configuration,
not a filter. Four things constrain output, and **`prose` mode already fixes the
first three** — they are listed so the reasoning is inspectable, not as a to-do:

1. **A sampler profile tuned for code.** The current Qwen3.8 profiles use
   temperature 1.0; `prose` differs by enabling DRY and turning the reasoning
   language fragment off.
2. **The MTP quant caps your sampling range.** DavidAU's card asks for
   `temp <= 1` and `repeat pen 1.0` on MTP quants, then separately recommends
   `repeat pen 1.1-1.15` for chat/roleplay and regular GGUFs "for creative/
   complex and/or temps over 1". Those conflict, and the card resolves it: use
   a non-MTP quant if you want to go above temp 1. `prose` sits at exactly 1.0,
   which is the highest the MTP quant tolerates.
3. **`THINK_LANG=zh`** appends a page of instructions about reasoning language,
   verbatim tool arguments and code identifiers. Not a filter, but dead weight
   in a fiction session. `prose` sets it `off`.
4. **pi loads the project's `AGENTS.md`/`CLAUDE.md` by default** — in a code
   repo that injects coding conventions into a writing session. This one is
   per-session, not per-mode: pass `-nc`, or `PI_CONTEXT_FILES=0`.

For a writing session, drop pi's coding tools too — it is an agent, and will
otherwise reach for `read`/`bash`/`edit`/`write`:

```bash
qpi -nt -nc --system-prompt "You are a literary fiction writer. Return only prose."
```

## Local modes

The stack ships seven local mode files, and `coding` comes in three context-window tiers
(see "Context-window tiers" below). A mode is just a file of `KEY=VALUE` lines in
`modes/`. `scripts/mode.sh` and pi's `/stack mode` both discover it at runtime.
Every mode declares `STACK_BACKEND`; local mode files also retain an identical
set of model keys so a switch cannot leave a stale window, model, or sampler.

- **`coding`** — the reference profile. Stock unsloth weights, Qwen's thinking
  preset, 96K. The checked-in `.env` currently matches `uc-coding`.
- **`coding-128k`**, **`coding-192k`** — `coding` at bigger windows (same
  weights at 128K; GSQ IQ3_S at 192K). See "Context-window tiers".
- **`uc-coding`** — `coding`'s exact sampler profile on the decensored
  orcarouter model instead of the stock weights, at 128K. For coding work that
  the stock model would deflect on. Shares prose's GGUF, so it costs no extra disk.
- **`prose`** — the same decensored model tuned for fiction (DRY on,
  `THINK_LANG` off).
- **`muse`** — a different model family: Meta's Muse Glimmer 1.5 30B in Meta's
  own INT4 GGUF, Meta's preset. See "Muse Glimmer 1.5" below.
- **`uc-muse`** — `muse` plus an uncensoring LoRA over the same weights.

```bash
./scripts/mode.sh                    # which preset .env matches, and what differs
./scripts/mode.sh --list
./scripts/mode.sh prose              # rewrite .env
./scripts/mode.sh prose --restart    # ...and recreate llama
./scripts/mode.sh anthropic          # hosted mode; no llama/forge restart
./scripts/mode.sh local              # return to STACK_LAST_LOCAL_MODE
```

From inside pi, the same thing — the extension shells out to that script rather
than carrying a second definition of what "prose mode" means:

```
/stack mode                 # status
/stack mode prose           # switch, then offer the restart it needs
/stack mode anthropic       # switch backend, then relaunch pi
/stack mode local           # restore STACK_LAST_LOCAL_MODE
```

| | `coding` | `uc-coding` | `prose` |
| --- | --- | --- | --- |
| model | unsloth `UD-Q4_K_XL` | orcarouter `Q4_K_M` | orcarouter `Q4_K_M` |
| window | 96K (128K / 192K tiers below) | 128K | 128K |
| temperature | 1.0 | 1.0 | 1.0 |
| DRY | off | off | 0.8 |
| `REASONING_EFFORT` | medium | medium | medium |
| `THINK_LANG` | zh | zh | off |
| speculative decoding | DFlash2 drafter, draft length 7: 170 tok/s on code (MTP: 102) | same: 179 (101) | same: 113 (80) |

`coding-192k` uses the drafter too (196 against 125 tok/s, and 64 against 39 near
a full window). `coding-128k` is still on MTP.

## Muse Glimmer 1.5

`modes/muse.env`. Meta Superintelligence Labs' 30B dense multimodal model
(2026-12-18, Apache 2.0). The full record, with every measurement, is
`context/design/muse-glimmer-1.5.md`; what an operator needs is here.

| | `muse` |
| --- | --- |
| model | `meta-models/Muse-Glimmer-1.5-30B-GGUF` `Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf` (15.69 GB) |
| window | 256K (KV grows in 13 of 52 layers only: 1.8 GiB at q8_0; with the drafter and vision ~0.8 GiB of VRAM stays free) |
| temperature / top_p / top_k / min_p | 1.0 / 0.95 / 64 / 0.0 (Meta's preset; min_p explicit because llama-server's default is 0.05) |
| `REASONING_EFFORT` | medium (low / medium / high / xhigh; the template raises on anything else). On our agent benchmark `medium` and `high` passed as many checks (325 and 326 of 330) and `high` took twice the time; set `high` for harder work |
| `THINK_LANG` | off |
| speculative decoding | DFlash drafter, draft length 6, probabilistic draft sampling: ~123 tok/s decode against 47 without it (100-217 tok/s on 256-token answers, against 74-96 for `coding`) |
| vision | on, in `muse` and `uc-muse`: images through pi, forge or llama directly, 1-4 s each, 6-7 s at 2560x1440. `IMAGE_MAX_TOKENS=4096` lets it read 12-16 px text in a full-HD screenshot, which it could not at llama.cpp's default of 1,024. The projector takes ~3.1 GiB of VRAM, ~0.8 GiB stays free |

Differences from the Qwen modes that change how you drive it:

- **`uc-muse`** loads MuXodious' SCA adapter with `--lora` (`LORA_REPO`,
  `LORA_FILE`; `download-model.sh` fetches it). It refused 0 of 16 borderline
  prose, security and advice requests where `muse` refused 8, at low and at
  high effort, and barely moves the model otherwise (KLD 0.003 prose, 0.0015
  code; same drafter acceptance). Switching between the two reloads the model.
- **It always reasons.** `low` is the floor; there is no thinking-off. A client
  sending top-level `reasoning_effort: "none"` gets the template's default,
  `xhigh`, the MOST reasoning (measured; llama.cpp #35191).
- **`REASONING_BUDGET` is 6144** (Qwen modes: 4096). It leaves 2,048 tokens of
  the 8,192 output cap for the answer. It needs llama.cpp b13580 or later; on an
  older build the key is ignored for this model.
- **No date in the prompt.** The template would write today's date ahead of
  the system prompt, so the first request after midnight would re-read the
  whole prompt. Compose passes `"current_date": ""`, which drops that line; the
  client's system prompt carries the date. A request's own
  `chat_template_kwargs.current_date` still puts it back.
- **Tool calls are ATEM XML** (`<atem:function_calls>`), one per message.
  llama.cpp parses them natively; `patches/forge_atem_rescue.py` recovers one
  the model writes as plain text.
- **Against `coding`** (same coding task, same effort): Muse passes as many
  tests in about a third of the time (medium: 80/80 in 116 s, `coding`
  386 s). Both drop tests at `xhigh`.
- **Weights.** Meta trained the model for 4-bit, and its GGUF stores the
  trained codes losslessly in Q4_K. unsloth's `UD-Q4_K_XL` has the identical
  tensor table (same 731 tensors, shapes and types), so there is no quant
  choice to make at this size.

## Anthropic mode

`modes/anthropic.env` sets `STACK_BACKEND=anthropic`. pi uses its built-in
Anthropic provider and the launcher writes three role models plus prompt-cache
policy into pi's agent directory:

| seat | default |
| --- | --- |
| main/orchestrator | `claude-opus-5-5` |
| every subagent | `claude-haiku-5-5` |
| advisor | `claude-fable-5-2` |

The launcher's compaction, banner, and status accounting use
`PI_CONTEXT_WINDOW=1000000`; the actual model window still comes from pi's
catalog. Compaction fires around 280,000 and keeps roughly 150,000. Prompt-cache
tiers are 300 s and 3600 s, retention defaults to the long tier, and idle
warming is enabled. These are launch-time settings; restart pi after changing
them.

The key is required and belongs in `.env.local`:

```bash
ANTHROPIC_API_KEY=sk-ant-...
```

Anthropic mode never invokes `up.sh`, `down.sh`, Docker Compose, a model loader,
or a GPU probe. `/stack up`, `down`, `restart`, `smoke`, `bench`, `logs`, and
`slots` therefore report that they are local-only instead of failing against
the wrong backend.

The complete hosted setup and switching guide is
[anthropic.md](anthropic.md).

Local team settings (`ORCHESTRATOR`, `SUBAGENTS_ENABLED`, `SUBAGENT_MODEL`,
`ADVISOR_MODEL`, and `PI_OFFLINE`) are snapshotted when entering Anthropic mode
and restored on return. Local model profiles do not overwrite them.
An exported value or `.env.local` entry that would keep a mode key at another
value makes the switch fail before anything is written; `STACK_BACKEND` alone is
not the only pin that matters. The switch also snapshots `.env`, `models.json`,
and `settings.json`, and restores all three if provider configuration fails.

`uc-coding` differs from `coding` in its model and, since 2026-10-31, its window
(128K against `coding`'s 96K; `coding-128k` is the like-for-like), and from
`prose` in two (DRY off, `THINK_LANG` on). Because it shares `prose`'s GGUF,
switching between `uc-coding` and `prose` is a sampler-only change with no
download; only the sampler keys differ.

## Context-window tiers

Added 2026-10-31, measured on llama b12019 (`context/bench/capacity/*-b12019*`,
`decisions.md` 2026-10-31 "window tiers"). Same sampler profile in every
`coding*` mode; they differ in window and weights.

| mode | weights | window | GPU used / free | prefill at depth | decode | KLD vs Q8_0 code / prose |
| --- | --- | --- | --- | --- | --- | --- |
| `coding` | UD-Q4_K_XL | 96K | 23.2 / 1.3 GB | ~2030 t/s @ 90K | 50-53 | 0.0060 / 0.0185 |
| `coding-128k` | UD-Q4_K_XL | 128K | 23.3 / 1.3 GB | ~1150 t/s @ 125K | 33-45 | 0.0060 / 0.0185 |
| `coding-192k` | GSQ-RCO IQ3_S (D:) | 192K | 22.8 / 1.8 GB | ~1620 t/s @ 155K | 40-45 | 0.0332 / 0.0846 |
| `uc-coding`, `prose` | orcarouter Q4_K_M | 128K | 23.7 / 0.8 GB | ~1770 t/s @ 125K | 44-48 | 0.0168 / 0.0463 |

GPU figures are device-wide with a quiet desktop (Windows holding ~1.4-1.9 GB).

The stack has run b13499 since 2026-12-22. Re-measured there: `coding-128k` at
125K deep prefills ~1,770 t/s (746 on b12019 in the same paired run, desktop at
~1 GB) and decodes 35-48 t/s. GSQ IQ3_S at a 200K window ran ~1,390 t/s at 195K
deep. UD-Q4_K_XL does not fit at 160K or 200K. The other rows, and the KLD
column, are the b12019 figures.

- **Close GPU-heavy desktop apps for long sessions.** Every slow run on
  2026-10-31 coincided with the desktop holding ~2.2-2.4 GB instead of
  ~1.4-1.9 GB. With the card that full, Windows evicts llama's allocations and
  prefill drops to a half or a third: `coding` at 96K fell to 595-938 t/s,
  `coding-128k` to 300-480 t/s and 11-23 t/s decode. Re-run with a quiet desktop,
  the same configs gave ~2030 and ~1150 t/s.
- **`coding-128k` trades speed for quality.** It keeps `coding`'s weights (a fifth
  of GSQ's divergence) and pays ~45% of 96K prefill speed at depth and the
  thinnest headroom of any tier. Chosen by the operator over GSQ at 128K, which
  ran ~1800 t/s with 4 GB free.
- **`coding-192k` is the only GSQ mode.** 192K rather than 200K: at 155K deep a
  192K window ran at full speed, while a 200K window left ~1.1 GB free and
  slowed when the desktop was busy. GSQ is stock-weights only, so the
  uncensored modes stop at 128K. Its GGUF is on D: (spinning disk) because C:
  had 8 GB free; a cold switch can take a long time until it is copied to C:
  and `MODELS_DIR` in `modes/coding-192k.env` points at `//d/llm-models`.
- **Every mode file declares `CTX_SIZE`, `DRY_PENALTY_LAST_N` and
  `MODELS_DIR`**, because `mode.sh` only rewrites keys the target names
  (`scripts/test_mode_switch.py` enforces identical key sets). A switch that
  changes the window rewrites pi's `models.json`; **restart any running pi
  session** afterwards, since pi reads its window only at launch.

All three modes now sit at temperature 1.0. On 3.6 `coding` ran at 0.6, which was
Qwen3.6's separate "precise coding" preset; the 3.8 card publishes a single
thinking preset and it is 1.0, and the GGUF metadata says the same
(`general.sampling.temp=1.0`). The old **0.913 / 27-27** scorecard was measured
on 3.6 at 0.6; it described neither this model nor this temperature, and it was
deleted along with the rest of the eval harness rather than left to rot.

`prose` moved model as well as version. There is no 3.8 Fable-Fusion — DavidAU
had published one 3.8 model at migration time, with no GGUF — so the whole
Fable-Fusion card, including its `temp <= 1` MTP ceiling and its rep-pen ban,
is gone with it.

**Current model: the same GGUF as `uc-coding`**,
[`orcarouter/Qwen3.8-27B-Uncensored-GGUF`](https://huggingface.co/orcarouter/Qwen3.8-27B-Uncensored-GGUF)
(`Q4_K_M`). It moved there when `uc-coding` did. The reasons are `uc-coding`'s:
it is the best-evidenced decensored 3.8 build here, and the only one publishing
refusal numbers with thinking on. Prose has a reason of its own: one ~16.8 GB
file backs both modes again, so switching regimes needs no download. What the
move has **not** answered is prose's own selection criterion, soft deflections:
orcarouter reports benign over-refusal falling, which is adjacent but not the
same measurement. `modes/prose.env` holds the full reasoning and the two lines
that revert it.

The OBLITERATUS selection below is kept because it is how you revert, and
because its source-GGUF autopsy is why this repo checks a chat template before
trusting a model card.

**Previously (2026-08-25, superseded):**
[`mradermacher/Qwen3.8-27B-OBLITERATED-i1-GGUF`](https://huggingface.co/mradermacher/Qwen3.8-27B-OBLITERATED-i1-GGUF)
(`i1-Q4_K_M`), an imatrix requant of
[`OBLITERATUS/Qwen3.8-27B-OBLITERATED`](https://huggingface.co/OBLITERATUS/Qwen3.8-27B-OBLITERATED).
It was picked over five candidates because it is
the only 3.8 decensored build that removes **soft deflections** — the
safety-lecture-instead-of-substance answer — and not just hard refusals, while
still measuring what that cost: MMLU **84.5 -> 82.3**, a real **-2.1pp** that
sits outside the reported stderr. The damage is not uniform, and that is the
whole reason it is acceptable here: **STEM -3.3pp** against **humanities
-1.0pp**. A fiction regime spends its capability in humanities and pays in STEM,
which is the cheapest place on this model to take the hit — and exactly why it
must not be promoted to `coding`. It is also 714 MiB *smaller* than the coding
model, so it improves VRAM headroom rather than eating it. Weaker part of the
evidence, stated plainly: its refusal claim rests on manual auditing, not on a
held-out prompt set with a published count.

**Why the mradermacher requant and not the author's own GGUF.** The source repo
(`OBLITERATUS/Qwen3.8-27B-OBLITERATED`) began shipping its own GGUFs on
2026-08-24. Prose was briefly switched to the author's static `Q4_K_M` for
provenance on 2026-08-26, then rolled straight back: that file bakes a stripped
506-char chat template with **no** tool-calling or `reasoning_effort` support,
which breaks native function calling — the one thing `uc-coding` most needs.
mradermacher's requant of the same V3 weights carries the full 8952-char Qwen3
template *and* is the better quant (imatrix vs the source's static), so it wins
on every axis. The autopsy lives in `modes/prose.env`; the lesson is that a
baked chat template is metadata worth dumping and checking, not trusting.

The runner-up is kept documented in `modes/prose.env` and `.env` rather than
discarded:
[`JonathanColetti/Qwen3.8-27B-Uncensored-GGUF`](https://huggingface.co/JonathanColetti/Qwen3.8-27B-Uncensored-GGUF),
which has the best *evidence* of the field — Heretic refusal-direction removal
merged at bf16 (no quantized round trip), **12/100 refusals against the base
model's 98/100** at KL 0.1191 off a published 23-point Pareto front, and a mean
0-shot capability delta of **-0.5** across MMLU/ARC-C/HellaSwag/Winogrande, every
delta inside stderr. It keeps more capability and refuses more often. **If one
model ever has to serve both regimes, use that one, not OBLITERATUS.**

Operationally the thing to check in any replacement is the MTP head: abliteration
re-saves through transformers, which silently drops `blk.64` while `config.json`
still advertises it, and `--spec-type draft-mtp` then dies on a file that looks
correct. Read the GGUF header off the Hub *before* downloading — 866 tensors,
`block_count=65`, `nextn_predict_layers=1`, `blk.64.nextn.*` present. This README
used to claim most decensored 3.8 GGUFs fail that check; re-measured on
2026-08-25 across the five most popular (JonathanColetti, huihui `UD-Q4_K_XL`,
huihui `Q4_K`, HauhauCS `Q4_K_P`, mradermacher OBLITERATED `i1-Q4_K_M`), **all
five passed**. The check is still worth running on anything new — the failure is
silent — but it is not the common case it was written up as.

DRY stays at 0.8 in `prose` as a preference now, not as a card requirement: it
penalises repeated *sequences* rather than repeated tokens, which is what keeps
long fiction from collapsing into the same phrasing without flattening style the
way a flat repeat penalty does. `DRY_MULTIPLIER=0.0` gives Qwen's preset
unmodified.

Known cost of the prose model, stated by its publisher: the draft head was
trained against the unmodified weights, so MTP acceptance may fall. Speculative
decoding verifies every drafted token against the target, so that is a decode-
speed risk and never a quality one.

> **`max_tokens` bites in prose mode.** This is a thinking model with
> `REASONING_BUDGET=4096`, so a request must leave room for the thinking block
> *and* the prose. Measured: a "150 word noir scene" used 4212 chars of
> reasoning and returned 913 chars of story — 1286 completion tokens. Ask for
> `max_tokens=400` and you get an **empty** `content` and
> `finish_reason=length`, because llama's `--reasoning-format deepseek` puts the
> thinking in `reasoning_content` where a naive client never looks. Keep
> `max_tokens` well above the reasoning budget, or set `REASONING_BUDGET=0` and
> switch to Qwen's non-thinking preset (`temp 0.7, top_p 0.80, presence 1.5`).

## The knobs

Every sampler this build supports is wired through `.env`, and each ships at
llama.cpp's **disabled** value, so `coding` is Qwen's published preset and
nothing else. The chain runs:

```
penalties -> dry -> top_n_sigma -> top_k -> typ_p -> top_p -> min_p -> xtc -> temperature
```

`prose` mode sets the first four already. The remaining dial worth reaching for
is **XTC** ("exclude top choices"), which drops the most-probable tokens when
several are plausible — the one sampler here aimed squarely at stopping prose
collapsing into the same phrasings. Neither card mentions it, so it is left off:

```bash
XTC_PROBABILITY=0.5
XTC_THRESHOLD=0.1
```

Prefer **DRY** over `REPEAT_PENALTY` for prose. A flat repeat penalty also
punishes ordinary function words and flattens style — which is the problem
`smoothing_factor` is usually reached for.

> The model itself is not the limiter: Heretic took refusals from **98/100 to
> 12/100** on the 3.8 base, per the card's own measurement. (The 3.6 prose model
> this replaces measured 99/100 → 4/100 by the same method — a different weight
> edit on a different base, so the two numbers are not a regression, they are
> different experiments.)

---

[← back to the README](../README.md)
