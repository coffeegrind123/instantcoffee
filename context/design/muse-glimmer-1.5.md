# Muse Glimmer 1.5 30B: the `muse` mode

Opened 2026-12-19; updated 2026-12-20 (session 4: quiet-box DFlash batch,
community research). Status: plumbing in, measurements in progress. This file is
the record for the mode: what was read, what was measured, and what was
decided. Numbers taken from other people are marked as theirs.

## What the model is

Meta Superintelligence Labs, released 2026-12-18, Apache 2.0. Dense 29.6B
including a ~1.8B ViT-G/14 perception encoder; text + image + video in, text
out; knowledge cutoff 2026-02-28. Same architecture as Glimmer 1.0, which this
repo looked at and declined in August (`decisions.md`, "Serving Muse Glimmer 30B
instead": Terminal Bench 51.7 against Qwen3.6-27B's 60.7).

Read off the GGUF headers with `scripts/gguf_probe.py`, not the model card:

| file | size | arch | notes |
| --- | --- | --- | --- |
| `meta-models/…-GGUF` `Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf` | 15,686,273,440 B | `muse-glimmer`, 52 blocks, 731 tensors | `context_length` 1,048,576, `sliding_window` 2048, `head_count_kv` 2; template 17,034 chars |
| same repo, `dflash-Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf` | 1,883,980,192 B | `dflash`, 5 blocks | `dflash.block_size` 16, `context_length` 1,048,576 |
| same repo, `mmproj-Muse-Glimmer-1.5-30B-INT4.gguf` | 1,664,293,760 B | `clip` | `projector_type` `muse-glimmer-1.5` (the #35153 format) |
| `unsloth/…-GGUF` `Muse-Glimmer-1.5-30B-UD-Q4_K_XL.gguf` | 15,686,273,120 B | as Meta's | see below |

KV cost. 13 of 52 layers are global (every 4th: 3, 7, …, 51); the other 39 are
SWA with a 2,048-token window. Global KV per token = 13 layers × 2 KV heads ×
128 dims × 2 (K and V) = 6,656 values: 6.9 KiB at q8_0 (34 bytes per 32
values), 3.6 KiB at q4_0. The SWA layers hold a fixed ~2,048 × 39 × 512 values
whatever the window. So 256K costs ~1.8 GiB of global KV at q8_0, 512K
~3.5 GiB. Arithmetic, not measurement; the capacity probe below is the number.

### Meta's file against unsloth's, settled without downloading the second one

Both tensor tables were read off the Hub (`cmp_tensors` in the session
scratchpad; method: parse every tensor-info record, compare by name).
Same 731 names, identical shapes, identical types: 418 tensors Q4_K and 313
F32, in both. Only the tensor ORDER and some metadata differ. Meta's file
carries `muse-glimmer.rope.freq_base_swa = 500000`,
`rope.dimension_count = 128`, `vocab_size`, and `add_eos_token = false`, which
unsloth's omits (llama.cpp's defaults give the same values: freq_base is
500000 and head_dim 128). "UD-Q4_K_XL" here is not a dynamic mix; it is Meta's
INT4 codes in Q4_K, as unsloth's card says. Downloading it as an A/B arm would
measure nothing, so it was dropped. unsloth's BF16 projector was kept, because
AtomicChat reports F16 projectors producing repeated garbage on CUDA.

## The template (read from the GGUF, 17,034 chars)

- Turns: `<|start|>{role} to={recipient}<|message|>…<|eom|>` (more follows) or
  `<|eot|>` (end of turn). Reasoning is a `to=self` message, user-visible
  interim text `to=commentary`, the answer `to=user`, a tool call
  `to={tool}` with an `<atem:function_calls>` body.
- Reads `reasoning_effort` (low 8 / medium 32 / high 256 / xhigh 512 "reasoning
  strength"), default `xhigh`, and raises on any other value.
- Never reads `preserve_thinking`. Renders every assistant `reasoning_content`
  as a `to=self` message unconditionally, so it always replays reasoning.
- Writes `Knowledge cutoff` and `Current date: strftime_now()` into the system
  prompt. **The date changes every prompt's prefix at midnight**: doug.sh
  measured a 26K-token prompt at 11.6 s to first token after either the date or
  the effort changed, against 0.2 s for a repeat. Effort is a launch flag here;
  the date is not. The date line sits at the very top, before the system
  prompt and tools ("Current date: …", then "Knowledge cutoff: 2026-02-28.");
  "Reasoning strength: N." comes after the system prompt (doug.sh). doug.sh
  reports a per-request `chat_template_kwargs: {"current_date": "YYYY-MM-DD"}`
  overrides it on llama.cpp; not yet verified here (render check pending).
  The exact lines, from our GGUF's template (dumped 2026-12-20 to
  `context/bench/muse-2026-12-19/muse-1.5-int4-template.jinja`, identical to
  the NVFP4 repo's `chat_template.jinja` that doug.sh cites):

  ```jinja
  3:   {%- set reasoning_effort = reasoning_effort | default('xhigh', true) -%}
  4:   {%- set cutoff_date = cutoff_date | default('2026-02-28') -%}
  5:   {%- set current_date = current_date | default(strftime_now('%Y-%m-%d') if strftime_now is defined else none) -%}
  6:   {%- set reasoning_effort_map = {'low': 8, 'medium': 32, 'high': 256, 'xhigh': 512} -%}
  195: {%- set sys = namespace(parts=['You are an open source large language model trained by Meta Superintelligence Labs', 'Knowledge cutoff: ' ~ cutoff_date ~ '.']) -%}
  196: {%- if current_date -%}
  197:     {%- set sys.parts = sys.parts + ['Current date: ' ~ current_date ~ '.'] -%}
  209:     {%- set sys.parts = sys.parts + ['Reasoning strength: ' ~ reasoning_effort_map[reasoning_effort] ~ '.'] -%}
  ```

  So `current_date` and `cutoff_date` are plain template variables that any
  kwarg overrides. `default()` on line 5 has no `true` flag, so a passed
  EMPTY string is kept, `if current_date` is false, and the date line is
  dropped entirely. That makes a server-wide
  `--chat-template-kwargs '{"current_date": ""}'` (or a fixed date) a
  one-line, cache-stable fix with no forge change (to verify with
  `/apply-template`). Effort, by contrast, uses `default('xhigh', true)`: an
  empty or missing value means xhigh. "Reasoning strength" is rendered after
  the tool definitions.
- Effort as measured here (2026-12-19): kwargs `low` renders strength 8,
  top-level `reasoning_effort: "low"` also 8, but top-level `"none"` renders
  **512 = xhigh** (llama.cpp falls back to the template default; #35191 would
  map it to low). So any harness level called `none` means MAX effort on Muse:
  `scripts/bench_quality.py` now refuses `none` for Muse and adds `high`
  (2026-12-20), and `scripts/ctx_needle.py` reads `NEEDLE_REASONING_EFFORT`.
- Meta's settings page: never use `<|eom|>` as a stop token; stop on `<|eot|>`
  and end-of-text only. Meta's vLLM/SGLang parser name for 1.5 is `muse`
  (1.0's `muse_glimmer` does not apply).
- One tool call per message: two calls in one assistant turn render as two
  consecutive `to={tool}` messages.

## llama.cpp

- Text architecture since #26841 (merged 2026-08-10). 1.5's vision and video:
  #35153 (merged 12-18, in b13499), #35170 (video frame sampling, b13506-b13510)
  and #35195 (BF16 accumulation in the vision graph, b13511-b13515; the bug
  was seen on Vulkan). The pinned b13499 has the first only. Vision waits for
  an image at or after b13515 (releases were at b13525-b13527 on 12-20).
- **Parser.** The 1.5 template contains `to=commentary`, so `common/chat.cpp`
  picks the **Muse Spark** parser, not the Muse Glimmer one; #35191 says that
  is intended. It extracts `to=self` as reasoning whenever a reasoning format
  is set (our `deepseek` qualifies), handles commentary preambles, and builds
  the ATEM tool grammar. The grammar is lazy, triggered on
  `<|start|>assistant to=<not self/commentary/user>`, so a call written as
  plain text inside a `to=user` message is not parsed by llama.cpp. That is
  what `patches/forge_atem_rescue.py` is for.
- **Open PRs/issues that matter here (checked 2026-12-20):**
  - #35191: `reasoning_effort: "none"` / `enable_thinking: false` fall back to
    xhigh today; the PR maps them to `low` and fixes the HTTP 500 with
    `tool_choice: "none"`. Related issue #35211 (no reasoning-off).
  - #35154: `--cache-type-k-swa/-v-swa`, separate types for the 39 SWA layers.
    Its numbers at 131K: q4_1 global + f16 SWA 520+390 MiB vs 884+207 MiB at
    q8_0. Until it lands `-ctk/-ctv` apply to both caches. Meta trained the
    global KV at INT4 and documents q4_1 global (patch needed).
  - #35250 (issue): tool calls left unparsed (`unparsed peg-native output:
    to=TOOL<|message|><atem:function_calls>…`), late in long multi-tool
    sessions. #35279 diagnosed it: the lazy grammar triggers on
    `<|start|>assistant to=…`, which is in the generation prompt, so a turn
    that opens directly with ` to=TOOL<|message|>` is sampled with no grammar
    and not parsed. Closed unmerged in favour of #35283 (open): a
    token-aware Muse parser with no lazy grammar. Until then
    `forge_atem_rescue` covers it (its `_ATEM_HEADER_RE` matches exactly that
    header, lines 26 and 120).
  - #35260 (issue, same image and WSL2 as ours, but a 3090; ours is a 4090): DFlash acceptance cliff past
    ~2K prompt tokens. See the DFlash bullet and the table below.
  - #31802: fuses q8_0/q4_0 KV dequant into the MMA FA kernel (the verify
    path); lucataco calls it the main long-context speculative bottleneck.
  - #35113: per-row f16 conversion for q4_1/q5/bf16 KV; only matters off
    q8_0 (q8_0's equivalent #33427 is already in b13499).
  - #34109 / #33429: adaptive draft length / node selection.
  - #35226 (merged 12-20, not in a release): DFlash feature rows device fix,
    multi-GPU tensor split only; not us. DFlash2 + `--split-mode tensor`
    asserts (#28777).
- **`--reasoning-budget` was a no-op up to b13579** (the parser defined no
  thinking end tag). Live from b13580 (#35283); checked on b13597.
- **KV types.** The stock CUDA image builds FA for q4_0, q8_0, f16, bf16 and
  f8_e4m3 pairs only, so Meta's recommended q4_1 global cache is not
  available. q8_0 is the starting point; q4_0 is the long-window arm.
- **DFlash.** `--spec-type draft-dflash` (Meta's guide) and `draft-dflash2`
  both exist since #32016. The prefix-reuse hole recorded in `.env` (DFLASH2
  block) is still there at b13517: `begin()` in `common/speculative.cpp` only
  warns. New since: a `swa_bound` path for drafters whose cache is all SWA,
  which would make holes older than the window irrelevant. Measured below.
- **Both spec names are one implementation at b13499.** Our logs: with
  `--spec-type draft-dflash` and with `draft-dflash2` the server prints
  `adding speculative implementation 'draft-dflash2'` (n_extract 5,
  block_size 16). Any speed gap between the two names is noise.
- **Drafter window.** The dflash GGUF has `sliding_window` 2048 on all 5
  layers. #35260 measured acceptance ~1.00 at a 1.6K prompt and 0.26-0.33 at
  3.5K-16K (same ending text, so only depth changed); `--swa-full`, temp 0,
  n-max 3 and the spec name do not change it. No upstream fix or workaround.
  Counter-evidence: NevermindNilas/glimmer-turbo's stock column (llama.cpp 3
  commits before b13499) held 5.3 tokens/step on a 25K C++ prompt, and vLLM
  keeps ~5.1 at 1M (lulakien), so it may be content-dependent or
  llama.cpp-specific; nobody has a controlled test. ExLlamaV3 #803 fixed a
  5x logit down-scaling before the DFlash-2 selector (+28-63%); unknown
  whether stock llama.cpp has an equivalent bug.
- **Draft KV type** is not set by our compose (`-ctkd/-ctvd`,
  `--cache-type-k-draft`), so the drafter cache is at its default. Community
  configs use q4_0 (frees ~1.8 GB with `-ub 1024` per a 4090 post).
- **Slots.** `-c` is split across `-np` slots, and unpatched kernels convert
  the whole cache, idle slots included, per token (#35113). We run `-np 1`.

## Other people's numbers (not ours; context for what to measure)

Full detail, links and verdicts for the 2026-12-21 rounds: `context/research/community-2026-12-21.md`.

| source | hardware | finding |
| --- | --- | --- |
| doug.sh | 1× / 2× RTX 3090, llama.cpp stock image | decode 48-49 tok/s, no drafter; 1×3090 131K np4 16.4 GiB, 524K 21.7 GiB, 1M OOM (f16 KV) |
| doug.sh | 2× 3090 vLLM NVFP4 | drafter 61.6 -> 121.1 tok/s single client; loses past ~4 clients and on long prompts; ~1 in 8 drafted tokens kept |
| udero.io | 2× 3060, llama.cpp 79513e8 (= b13499) | 576K at q8_0 with drafter, 67 tok/s; no drafter 20.5; greedy draft sampling beat probabilistic (49.5 vs 40.3 at temp 1); n-max 9-11 beat 15 |
| r/LocalLLaMA 1yonl2v | 7900 XTX, b13502 | 40-43 tok/s no drafter, 60-90 with `draft-dflash2` (acceptance 30-90% by content); prefill 943 -> 773 tok/s from 8K to 125K; tokenizer ~22% fewer tokens than Qwen's; LCB 20/24 vs Qwen4-35B-A3B 16/24 |
| r/LocalLLaMA, several | — | terse to the point of "robotic"; always reasons (low is the floor); one report of unspecified tool-call problems; one report of results below its AA score with LM Studio's outdated template |
| ggml-org/llama.cpp #35260 | 3090, WSL2, b13499 (our image) | DFlash acceptance ~1.00 -> ~0.30 once the prompt passes ~2K tokens (drafter `sliding_window` 2048, all 5 layers); `--swa-full`, temp 0, n-max 3 and dflash vs dflash2 do not change it. **Closed 12-20 as not a bug** (bgeneto): the repro sent raw text with no instruction, so the model echoed the prompt from its start, which lies beyond the drafter's 2048-token window. A real task after N tokens of filler shows no cliff; vLLM shows the same echo pattern. See `context/research/community-2026-12-21.md` |
| our logs, 2026-12-20 | — | at b13499 `--spec-type draft-dflash` and `draft-dflash2` both instantiate `draft-dflash2`: any speed gap between them is noise (a 4090 post's "+12.6%" included) |
| bgeneto/muse-glimmer-3090 | 3090 262.5 W, b13499 image | n-max 15/6/4/3 on code: 93/113/96/90 tok/s (acceptance 19/47/55/62%); prose best at 4 |
| store.piffa.net REPORT_muse_spec (ea_man) | RX 6800 + 6700 XT, 33K prompt | `draft-dflash,ngram-mod`, probabilistic, p-min 0.75, n-max 5 best (n-max 3/5/7/15: 57/95/83/72 tok/s; p-min 0/0.5/0.75/0.9: 82/78/96/70); ngram-mod 12/4/32 helps repetitive agent turns, neutral on HTML coding; draft KV q4_0 |
| r/LocalLLaMA 1yo9b6v (leonbadam) | 3090, 256K q8_0 + vision | 48 tok/s no drafter, 120-126 with DFlash-2, "still ~120+ deep in context" |
| adeism/muse-glimmer-1.5-30b-rtx4090-audit (b13510) | 4090 | no-drafter decode by fill 2K -> 243K: 52.3 -> 34.6 tok/s |
| HN 50957517 | 24 GB, b13496-ish | 524K q8_0 + drafter + mmproj off-GPU (`--no-mmproj-offload`) loads with ~2 GB spare; 75-90 tok/s. dofm (MLX): beyond ~200K it can ignore the second half of the prompt, sometimes loops two words per line and stops calling tools |
| Meta dev docs (spec-decode, settings) | — | Meta recommends `--spec-type draft-dflash2 --spec-draft-n-max 15` ("shorter drafts were slower in our tests"); every community sweep above disagrees. Efforts low 8 / medium 32 / high 256 / xhigh 512 (default); `none` rejected. Never stop on `<\|eom\|>` |
| doug.sh glimmer-prompt-cache-midnight | 2× 3090, llama.cpp b13449 | after a date change: 26K prompt 9.70 s, 0 tokens reused (repeat 0.22 s). Fix that works on llama.cpp: per-request `chat_template_kwargs: {"current_date": "YYYY-MM-DD"}` pinned per session, or a template without the date line. An effort change also re-reads everything (the strength line sits after the system prompt); `--swa-full` cut that to 6.1 s but took memory 20.2 -> 31.9 GiB at 262K |
| ggml-org/llama.cpp #35250 / #35279 / #35283 | — | tool calls left unparsed when a turn opens with ` to=TOOL<\|message\|>` (lazy grammar never triggers). `forge_atem_rescue` already matches that header; #35283 (token-aware parser, open) is the upstream fix |
| mac-agent-turbo (RekarBotany) | Mac, oMLX | Glimmer sometimes calls `name.name` (dotted double name; 2 of 24 Claude Code exercises); their fix maps a dotted name onto the known tool it ends with. Not checked on llama.cpp / forge yet; grep the capture tape |
| X post (pasted by operator) | 4090, UD-Q4_K_XL | `draft-dflash2 --spec-draft-n-max 7`, dflash Q4_K_M drafter (100.6) beat its Q8_0 (82.0); 32K 100.6 tok/s 17.7 GB; 256K q8_0 (61K prompt) 103.7 tok/s 19.2 GB; 512K 89.7 tok/s 21.7 GB; 640K 83.2 tok/s 23.0 GB; 1M with q4_0 KV + `-ctkd/-ctvd q4_0` + `-ub 1024` 105.0 tok/s 23.7 GB; no spec 45.6 tok/s at a 28K prompt; q8_0 KV faster than q4_0 with DFlash (103.7 vs 92.3 at 256K). Its "dflash2 +12.6% over dflash" is noise (same implementation, see above) |
| X post (pasted) | DGX Spark GB10, NVFP4 + DFlash-2 n15 | 1M ctx; 87-127 tok/s; acceptance 7-13 tokens/step even at 177K (different engine; shows the drafter itself can hold acceptance deep in context) |
| X post (pasted, @Forhanvv) | 3060 12 GB, UD-IQ2_XXS | 328K at q4_0 KV, ~22 tok/s, ~570 prefill, `-ub 512`. Irrelevant quant for us |
| r/LocalLLaMA 1yobtmr (TokenLearner) | 3090, UD-Q4_K_XL | 400K at f16 KV + DFlash with 1.1 GB free; ~130 tok/s writing code at xhigh. Comment: 2× 5060 Ti, `--split-mode tensor` won't load with DFlash, use `layer` |
| r/LocalLLaMA 1yotumx | 24 GB + 3070 | 256K, K q8_0 / V q4_0, `draft-dflash` n-max 15, mmproj `--no-mmproj-offload`, ~20 GB VRAM. Replies: run f16 KV ("almost the same VRAM as q8" given 13 global layers), n-max 5 not 15, add `ngram-mod` |
| r/LocalLLaMA 1yonl2v (Heinz2001) | 7900 XTX, b13502 | HumanEval+ 93.9% (low) vs Qwen4 87.8-90.2%; MMLU-Pro tied; LCB 83% vs 67% (Qwen4 hit token caps on 6); ~2.5-3x slower decode, 1.5-2.5x slower prefill; 128K q8_0 ~18 GB with drafter |
| r/LocalLLaMA, opinions | — | split: "better than Qwen4 for long planning, terse, asks clarifying questions" vs "unusable for coding, behind Qwen3.8 27B"; heavy safety deliberation in reasoning on dual-use science topics (SAR radar), references a nonexistent system prompt |
| HN 50957517 (a_e_k) | 24 GB, llama.cpp e922afc6 | preset: `draft-dflash`, 524K q8_0/q8_0, mmproj `no-mmproj-offload`, `image-min-tokens 512` / `image-max-tokens 2048`; ~3K prefill, 75-90 tok/s (starts ~120, settles) |
| HN 50957517 (sams99) | 4090 | code gen 159, code edit 136, prose 81, retrieval at 120K 105 tok/s; prefill 2565 |
| HN 50957517 (summary only, unverified) | 3090 / various | n-max 15 fails at long context, 4-8 best (zackify, XCSme); Meta's QAD variants 1.5-2% below BF16 |
| HN 50957324 (IronWolve) | 5090 | HumanEval 163/164 at 112 tok/s vs Qwen4 159/164 at 667 tok/s |
| NevermindNilas/glimmer-turbo (stock column) | 3090 365 W + mem OC, e922afc6 | dflash n-max 7 probabilistic: 113 overall, 150-169 on a 25K prompt (5.3 tok/step); no drafter 45-47 short, 41.4 at 25K |
| sayomiyori/glimmer15-lab | 3090, b13413 | dflash2 n-max 16 with p-min 0.3: 329 tok/s short code (47%); no drafter 55-57 at 32K |
| lucataco/…-RTX-4090 (patched) | 4090 | 655K, q4_1 global / f16 SWA (#35154) + DFlash-2: 190-222 tok/s; 100K follow-up 146.6 (stock + #35154 ≈ 85) |
| ApatheticMioz/glimmer-turbo-win (patched engine) | 3090 262.5 W | tree DFlash n15: code 140-150 at high, 123 at 512K (40%); bandwidth floor 52.65 tok/s at 262.5 W, ≥15.68 GB read per step with drafter |
| Meta cookbook (`muse-glimmer/inference-server/llama-cpp.md`, Glimmer 1.0) | — | `--spec-draft-n-max 4`, `-np 1` for long-context agents |
| Meta llama.cpp page (1.5) | — | `llama-server -m …INT4-Q4_K.gguf --mmproj …INT4.gguf --jinja -c 32768`; engine table lists q4 KV and image input on llama.cpp as "Patch", video "Not supported" (Unsloth says video landed 12-18: conflict). Blog: 24 GiB fits INT4 + 1M KV with vision on CPU, 512K without, excluding 2.5-3.5 GiB buffers; RTX 5090 INT4 + DFlash2 decode ~250-270 tok/s short, ~180 at 128K |
| Unsloth docs | — | UD-Q4_K_XL 99.90% weights match the QAT grid vs 96.59% for Meta's Q4_K; KLD 0.00231 vs 0.00247 (UD-Q5_K_XL 0.0105, Q8_0 0.0054). Drafter acceptance 24.1%. `--reasoning-effort high` flag claimed (unverified). Our tensor-table comparison above found the files type-identical, so no A/B |
| HN 50957517 / X, Meta numbers | M5 Max | 55.6 tok/s at 128 input, 45.8 at 128K; drafter proposes 7 per step on Mac |
| r/LocalLLaMA 1yptgaf (BOOTY_POPPN_THIZZLES), 2026-12-21 research | 3090 370 W, stock image b13449 | `draft-dflash2` n-max 15, 256K q8_0, 19.2 GB. Cold pp/tg with DFlash: 2.9K 1190/191, 21K 1479/185, 42K 1405/209, 85K 1279/150, 127K 1172/136 (no drafter 46 -> 34): so on stock llama.cpp, deep-context acceptance does NOT collapse on this workload (counter to #35260). Per-turn median 212, reasoning 80-110, code/JSON 225-440. 29 real bugs x 3 seeds: Glimmer INT4 high 77% in 85 min, 0.5% tool errors vs Qwen3.8-27B UD-Q4_K_XL 76% in 248 min, 3.2%. Run count questioned in comments; post flagged as AI-written |
| r/LocalLLaMA 1yptgaf (plamtastic) | 24 GB | n-max 15 -> 7: +25% (~125 tok/s), agrees with our 6 |
| r/LocalLLaMA 1ypj7ek (afallan33) | L4 24 GB, a5377922f | DFlash-2 adds 2.4 GiB (14.6 -> 17.0); 66.8 tok/s medium (24% acc), 72.1 low (32%), 15.6 no drafter. Claims `LLAMA_DFLASH_DEV=1` +7.5%: unverified, not checked in b13499 |
| r/LocalLLaMA 1yp52j0 (TinyFrodo) | 3090 PCIe x4, stock dflash2 | ~100 tok/s ceiling on stock (another 3090: ~70); 200+ claims are glimmer-turbo. IFEval strict Glimmer 95.7 / Qwen3.8 Flash-Next IQ4_XS 93.5 / Qwen4 82.4 |
| r/LocalLLaMA 1ypfqdi (OneMoreName1) | 7900 XTX | KV-type KLD vs f16 at 64K: q8_0 0.0012, q5_1 0.0041, iq4_nl 0.0129, q4_1/iq4_nl global + f16 SWA 0.0027 (~80% of 4-bit error is the 39 SWA layers). Global KV/token q8_0 7072 B (1.73 GiB at 256K), f16 13312 B (3.25 GiB). CUDA q4_1 FA needs `GGML_CUDA_FA_ALL_QUANTS=ON`. #35154 still unmerged |
| r/LocalLLaMA 1ypc83x (NVFP4, not llama.cpp) | — | drafter acceptance by content: code ~80%, JSON similar, English prose 57%, Italian 15% |
| r/LocalLLaMA 1yo6cp1 (xPXpanD) | engine unstated | template `is sameas false` fails some Jinja parsers; fix `is false`. Ours (lines 119-128) parses on b13499 (template loads, probe 15/15) but no probe shape sends `defer_loading`, so that branch is unexercised |
| r/LocalLLaMA 1yptgaf / 1ypxzke (uc-muse) | 3090 | AtomicChat Uncensored Q5_K_M: 69% vs official INT4 77%, decode fades 195 -> 92 by 127K; users prefer an abliteration LoRA over the official quant (`--lora`, keeps the QAT weights). vLLM-only: rank-1 OpenUncensored LoRA KLD 0.008 vs requantized uncensored 0.027. Unbound not released |
| thrtysxty.com 3060 article (HN 50985946) | 3060 12 GB, 0c602eb62 | IQ2_XXS: template default xhigh 5/12 (7 failures all spent the budget reasoning), `--reasoning-budget 4096` no change, `--reasoning-effort medium` 11/12. Same lesson as our xhigh 70/80 |
| HN 50957517, 12-20 comments | — | zackify now n-max 10 ("16 misses on long contexts"); XCSme 3-4 slower than 15, testing 8; foobazgt ~10M tokens with no looping |
| llama.cpp PRs seen 12-21 | — | #35302 thinking budget (WIP); #35316 SoloSpec draft (224 MiB adapter, 1.2-1.6x, below DFlash); nightly b13526 exists |
| ggml-org/llama.cpp #35292 (open) | 4090, Glimmer Q5_K_M + mmproj, `-c 8192 -np 1` | prompts < ~2048 tokens drop the live cache on SWA models and fall back to an old checkpoint (same request again: 390 processed / 181 reused; PR: 1 / 570); with an image, re-encodes every request. `--swa-full` also fixes it. Our agent prompts are > 2048; short prose turns may be hit |
| WonderRico SWE-verified 100 (r/LocalLLaMA 1yovjzd, Basalt, NVFP4) | — | Glimmer low/medium/high/xhigh 74/78/82/82 in 6.5/15/41/56 min; Qwen3.8-27B 81 (BF16 medium, 1h52m), 81-82 xhigh (3.1-3.9 h). High = xhigh at 0.7x the time |
| g3ortega abliteration LoRA (HF, b13526 Vulkan, 780M) | — | rank-2 GGUF LoRA for Meta's INT4 file, benign KL 0.00000, refusals 0/10; DFlash acceptance 44.3 -> 46.0% with it; re-quantized targets lose acceptance (41.5 -> 37.1%). uc-muse candidate (`--lora`) |

## Sources (for the next round of research)

Where the community data above came from, and how to get at it from this
container. Re-run the searches with a later date range; new threads appear daily.

**Access notes (2026-12-20; 2026-12-21 re-run).** 2026-12-21: Reddit showed a
  reCAPTCHA, then a 403 "blocked by network security"; opening a thread URL
  first passed a JS challenge and search worked after; ~45 s between bursts of
  2-3 threads held. xitter.gq: `bypass_cloudflare` timed out but the
  Turnstile showed Success and Continue worked; narrow queries 503 "No cached
  or community results". HN: Algolia `search_by_date` with
  `--data-urlencode "numericFilters=created_at_i>EPOCH"` and
  `tags=comment,story_<id>` for new comments on a thread.
- Reddit: curl/API are blocked. The browser MCP can open `www.reddit.com`
  subreddit search and thread pages (a reCAPTCHA page appeared once, then
  search worked). `old.reddit.com` now requires login. The `/best/` listing
  does not infinite-scroll without login: use search instead. Rate limit
  ~10 threads per burst. Read a thread with `get_text_content(selector="main")`.
- X: no direct access; use the Nitter-style mirror `xitter.gq`. It shows a
  Cloudflare Turnstile: `bypass_cloudflare`, then click **Continue** (pass
  lasts 5 minutes). Free searches return only cached "community" posts, and
  narrow queries (`glimmer dflash`) often return nothing: the operator pasted
  the useful posts by hand.
- Hacker News: the Algolia API works with curl:
  `curl -s 'https://hn.algolia.com/api/v1/search_by_date?query=muse%20glimmer&tags=story&hitsPerPage=20'`,
  and a thread's whole comment tree: `curl -s https://hn.algolia.com/api/v1/items/<id>`.
  The big thread (239 comments) is too long for one web fetch; use the items API.
- GitHub: `gh` only (`gh search repos "muse glimmer" --sort updated`,
  `gh search issues "glimmer 1.5" --repo ggml-org/llama.cpp --sort updated`,
  `gh api -H "Accept: application/vnd.github.raw" repos/<o>/<r>/readme`).
  `gh search code` is capped at 10/min and found no Glimmer 1.5 launch lines.

**Reddit (r/LocalLLaMA).** Searches:
- https://www.reddit.com/r/LocalLLaMA/search/?q=glimmer&sort=top&t=week
- https://www.reddit.com/r/LocalLLaMA/search/?q=glimmer+dflash&sort=relevance&t=week
- https://www.reddit.com/r/LocalLLaMA/search/?q=glimmer+3090&sort=relevance&t=week
- https://www.reddit.com/r/LocalLLaMA/search/?q=glimmer+llama.cpp&sort=relevance&t=week
- listing: https://www.reddit.com/r/LocalLLaMA/best/

Threads:
- https://www.reddit.com/r/LocalLLaMA/comments/1yo9b6v/glimmer_15_30b_new_local_king/ : Glimmer 1.5 30B. New local king? (leonbadam 3090 numbers, safety-reasoning complaints)
- https://www.reddit.com/r/LocalLLaMA/comments/1yobtmr/muse_glimer_15_rtx_3090_first_cups/ : RTX 3090 first cups (400K f16 + DFlash, ~130 tok/s; split-mode tensor vs DFlash)
- https://www.reddit.com/r/LocalLLaMA/comments/1yotumx/muse_glimmer_15_30b_q4_k_xl_thoughts/ : Q4_K_XL thoughts (full llama-server command; f16 KV, n-max 5, ngram-mod replies)
- https://www.reddit.com/r/LocalLLaMA/comments/1yonl2v/muse_glimmer_15_30b_vs_qwen435ba3b_on_one_rx_7900/ : vs Qwen4-35B-A3B on a 7900 XTX (HumanEval+, MMLU-Pro, LCB, speed tables)
- https://www.reddit.com/r/LocalLLaMA/comments/1yp52j0/muse_glimmer_15_vs_qwen_4_35b_vs_qwen_38_flash/ : vs Qwen 4 35B vs Qwen 3.8 Flash Next (read 2026-12-21)
- https://www.reddit.com/r/LocalLLaMA/comments/1yoo54h/qwen4_is_better_than_muse_glimmer_15_in_this_test/ : Qwen4 is better (in this test) (read 2026-12-21)
- https://www.reddit.com/r/LocalLLaMA/comments/1yoix9i/qwen_vs_glimmer_blendersculta_qwen_wins/ : Qwen vs Glimmer, Blender (read 2026-12-21)
- https://www.reddit.com/r/LocalLLaMA/comments/1yoyjqo/chonk_nano_vs_glimmer_15_vs_qwen4_35b_create/ : Chonk Nano vs Glimmer vs Qwen4 harness test (read 2026-12-21)
- https://www.reddit.com/r/LocalLLaMA/comments/1yocqa1/muse_glimmer_15_iq3_xxs_running_on_an_rtx_4070/ : IQ3_XXS on a 4070 12 GB (read 2026-12-21)
- https://www.reddit.com/r/LocalLLaMA/comments/1yosfh2/muse_glimmer_15_is_mogging/ : "is mogging" (read 2026-12-21)
- https://www.reddit.com/r/LocalLLaMA/comments/1yomtig/muse_glimmer_15_is_completely_devoid_of_any/ : "devoid of any personality" (read 2026-12-21)
- https://www.reddit.com/r/LocalLLaMA/comments/1yo6cp1/museglimmer15/ : muse-glimmer-1.5 release post (read 2026-12-21)
- https://www.reddit.com/r/LocalLLaMA/comments/1yo7wdi/muse_glimmer_15_30b_uncensored/ : 30B Uncensored (uc-muse; read 2026-12-21)
- https://www.reddit.com/r/LocalLLaMA/comments/1yonecj/muse_glimmer_15_30b_unbound_and_mistral_5_nano/ : Unbound builds announced (uc-muse; read 2026-12-21)
- https://www.reddit.com/r/LocalLLaMA/comments/1yp352i/glimmer_15_support_in_splash/ : support in Splash (read 2026-12-21)
- https://www.reddit.com/r/LocalLLaMA/comments/1you17a/glimmer_15_vs_mistral_5_nano_in_terms_of_raw/ : vs Mistral 5 Nano (read 2026-12-21)
- https://www.reddit.com/r/LocalLLaMA/comments/1ymkpxl/llamacpp_v120_released/ : llama.cpp v1.2.0 released (read 2026-12-21)
- https://store.piffa.net/lm/REPORT_muse_spec.md : ea_man's n-max / p-min / ngram-mod sweep (linked from 1yotumx)

Unread (2026-12-21 list, lower priority): 1ypk3sp, 1ypipgb, 1ypecpn,
1yovjzd (SWE-verified on Basalt), 1yp1i7j, 1yorafa (patched kernels), 1yop490,
1yomkhj, 1yodnsx, 1ypaz5l, 1yox7tv, 1yow6x5, 1yov1zd, 1yonixw, 1yofvxk,
1yoh7n5; 1yombcc failed to load.

**Hacker News.**
- story search: https://hn.algolia.com/?dateRange=pastWeek&page=0&prefix=true&query=muse%20glimmer&sort=byPopularity&type=story
- https://news.ycombinator.com/item?id=50957517 : main thread, 748 points, 239 comments (a_e_k preset, sams99 4090, dofm long-context drift)
- https://news.ycombinator.com/item?id=50957324 : 30B HF link thread (IronWolve HumanEval, apitman KV size)
- https://news.ycombinator.com/item?id=50957468 : research blog thread (4 comments, nothing technical)
- https://news.ycombinator.com/item?id=50967130 : doug.sh midnight prompt-cache post (0 comments)
- https://news.ycombinator.com/item?id=50964456 : Unsloth docs (0 comments)
- https://news.ycombinator.com/item?id=50958268 : The New Stack article (0 comments)
- https://news.ycombinator.com/item?id=50961785 : chaOS bare-metal engine Show HN (5090 NVFP4 Glimmer numbers; not stock)
- older 1.0 threads: item?id=49346074 ("memory hierarchy disguised as a 30B Transformer", 9 comments), 50165704 (1.0 technical report)

**X (via xitter.gq).**
- https://xitter.gq/search?f=top&q=Muse+Glimmer+1.5
- https://xitter.gq/search?f=tweets&q=glimmer
- @AIatMeta release post (2026-12-18) and @Tugrul_Guner's summary of Meta's M5 Max numbers (55.6 / 45.8 tok/s, drafter proposes 7 per step)
- Pasted by the operator (no URLs kept): the 4090 UD-Q4_K_XL 1M-context post (n-max 7, `-ctkd/-ctvd q4_0`, `-ub 1024`; table above), the DGX Spark GB10 NVFP4 post, and @Forhanvv's 3060 IQ2_XXS post (links to x.com/DogukanUrker/…)

**Articles and docs.**
- https://doug.sh/posts/glimmer-prompt-cache-midnight/ : date line and effort changes vs prompt cache (llama.cpp b13449: 26K prompt 9.49-9.70 s after a change, 0.22 s repeat; log line "forcing full prompt re-processing due to lack of cache data"; `--checkpoint-min-step` 4096/1024 did not help; `--swa-full` 9.91 -> 6.09 s for an effort change at +11.7 GiB). Its sources, followed 2026-12-20:
  - https://doug.sh/posts/glimmer-vllm-rtx-3090/ (sections `#nvfp4-on-vllm`, `#llamacpp-with-the-q4_k-gguf`, `#benchmarks-vllm-against-llamacpp`): stock `server-cuda` image by digest; `-c 262144 -np 8 -kvu -ngl 999 -fa on --jinja`, 1M `-np 1`; drafter `--spec-type draft-dflash --spec-draft-n-max 15 -ngld 999`; one 3090: 131K np4 16.4 GiB, 524K 21.7 GiB, 1M OOM; decode 48-49 tok/s, 102.3 with the drafter at 2K; 32K prefill 2,710 tok/s on two cards
  - https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B-NVFP4 and its `blob/main/chat_template.jinja` (same date/effort lines as our GGUF)
  - https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B/blob/main/GETTING_STARTED.md : Meta's llama.cpp command: INT4 Q4_K GGUF, `--mmproj`, `--image-max-tokens 4096`, `--model-draft` dflash GGUF, `--spec-type draft-dflash --spec-draft-n-max 15 -ngld 999 -ngl 999 -fa on`; hybrid KV `-ctk q4_1 -ctv q4_1 --cache-type-k-swa f16 --cache-type-v-swa f16` needs #35154; "Do not expect optimal speed until the upstream changes have landed"
  - https://github.com/ggml-org/llama.cpp/pull/35154 (SWA cache types; ServeurpersoCom's 131K numbers), https://github.com/ggml-org/llama.cpp/pull/35153 (1.5 vision, merged 12-18, commit b4db4eb)
  - https://github.com/ggml-org/llama.cpp/pull/13194 (the SWA cache and `--swa-full`; SWA cache cannot remove/shift tokens) and its comment #issuecomment-2868343055
  - vLLM: https://github.com/vllm-project/vllm/pull/75696 (1.5 support, draft; `to=commentary` notes dropped, fixed on a fork branch), https://github.com/vllm-project/vllm/pull/52216 (`--prefix-cache-retention-interval`, default 0), https://github.com/vllm-project/vllm/issues/75894 (DFlash-2 drafter cuts 1M KV capacity 14.21x -> 1.94x; hypothesis: drafter pins SWA blocks), https://github.com/vllm-project/vllm/pull/75819 (Triton for the SWA layers on SM86: 49.9 -> 57.3 tok/s single user on 2× 3080), docs https://docs.vllm.ai/en/latest/features/automatic_prefix_caching/ , https://docs.vllm.ai/en/latest/cli/serve/ (`--default-chat-template-kwargs`, `--reasoning-effort-map`), https://docs.vllm.ai/en/latest/features/reasoning_outputs/
  - doug.sh sidebar posts not read: `/posts/glimmer-radiance-r9700/`, `/posts/qwen4-vllm-llamacpp-rtx-3090/`, `/posts/gpu-unlock-rtx-3090/`
- https://dev.meta.ai/models/muse-glimmer , https://dev.meta.ai/docs/muse-glimmer/llama-cpp , https://dev.meta.ai/docs/muse-glimmer/spec-decode , https://dev.meta.ai/docs/muse-glimmer/settings
- https://research.meta.ai/blog/muse-glimmer-1-5
- https://unsloth.ai/docs/models/muse-glimmer
- https://thenewstack.io/meta-muse-glimmer-1-5-local/ (not read)
- https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B , quantized variants: https://huggingface.co/models?other=base_model:quantized:meta-models/Muse-Glimmer-1.5-30B

**GitHub.**
- llama.cpp: issues #35260, #35250, #35211, #35168; PRs #35283, #35279, #35191, #35154, #35153, #35170, #35195, #35226, #35113, #31802, #34109, #33429, #28777 (`https://github.com/ggml-org/llama.cpp/issues/<n>`, `/pull/<n>`)
- 24 GB configs and benchmarks: bgeneto/muse-glimmer-3090, NevermindNilas/glimmer-turbo, sayomiyori/glimmer15-lab, adeism/muse-glimmer-1.5-30b-rtx4090-audit, lucataco/Muse-Glimmer-1.5-RTX-4090, ApatheticMioz/glimmer-turbo-win, inordic/Muse-glimmer-1-5-RTX5090M-RTX4000, vcruz305/Meta-Muse-Glimmer-1.5-SAGE-REXL3-recipe
- cross-hardware tables: lifeidle/muse-glimmer-1.5-30b-benchmarks (online: https://models.specul.com/benchmark/matrix4d.html), lifeidle/llm-quant-benchmarks
- tool-call notes: RekarBotany/mac-agent-turbo (`name.name` calls); ExLlamaV3 #803 (DFlash-2 logit-scale bug); MiaAI-Lab/GLM-5.3-Flash-EXL3-2x-DGX-Sparks#73 (similar long-context acceptance decay)
- Meta: meta-oss-cookbook `muse-glimmer/inference-server/llama-cpp.md` (Glimmer 1.0 era)

## Measurements on this stack

Raw data: `context/bench/muse-2026-12-19/` (helpers in `helpers/`). Box load
matters more than any setting here: other sessions' Chrome and the
`lineage-build` compile push load to 25-52 on 16 CPUs. Compare arms only
within interleaved rounds taken under the same load.

### Measured so far (b13499, Meta INT4 Q4_K, q8_0/q8_0, ext4 model volume)

- **Smoke** 10/11 (the fail was CTX_SIZE not exported). **Template probe:** all
  15 shapes render on llama and forge, 0 refused.
- **Window** (needle at both ends, effort low, 1024 cap):

  | CTX | KV (global + SWA) | dedicated VRAM | prefill | decode at depth |
  | --- | --- | --- | --- | --- |
  | 256K | 1768 + 52 MiB | 19.1-19.2 GiB | 1918 tok/s (255K prompt, 133 s) | 22.3 |
  | 512K | 3536 + 52 MiB | 21.4-21.5 GiB | 1416 tok/s (515K prompt, 364 s) | 17.1 |

  Over-window control refused cleanly (HTTP 400 exceed_context_size_error).
  Drafter at 256K adds ~1.8-2.3 GiB (20.8-21.8 GiB dedicated). The dedicated
  counter includes other Windows GPU users; llama's `memory breakdown` line is
  the clean number (nospec: model 14225 + ctx 1823 + compute 583 MiB). 512K +
  drafter + mmproj on the GPU will not fit; community reports (a_e_k) say 512K
  + drafter fits with the projector on the CPU (`--no-mmproj-offload`). Not
  yet tried: 384K, q4_0 KV, f16 KV.
- **The card is an RTX 4090** (llama's `memory breakdown` line: `CUDA0 (RTX
  4090) 24563 MiB`). Compare against the 4090 rows above (adeism ladder, the
  X post, sams99), not the 3090 ones; earlier session notes said 3090.
- **No-spec decode** is 46.5-47.2 tok/s on a quiet box (2026-12-20, load ~1)
  and 38-42 under load 25-52. The probe runs at ~25K cached depth, where
  adeism's 4090 ladder (52.3 at 2K falling to 34.6 at 243K) sits in the high
  40s, so the quiet number is in line; the earlier gap was box load.
- **DFlash batch 1** (temp 0, 8 turns, `dflash/summary.txt`): n9 > n15 on
  acceptance (0.38-0.42 vs 0.25); dflash and dflash2 identical tokens and
  acceptance; spec not exactly greedy-lossless (n9 and n15 outputs differ in
  length).
- **DFlash batch 2, temp 1.0** (`spec_reuse_probe.py --sessions 2 --turns 8`,
  16 turns, prompts ~2.6K new on ~24K cached; `agg.py` token-weighted).
  First run (`dflash-t1/`, load 35-52) died mid-round 2; re-run in full
  (`dflash-t1-quiet/`): round 1 quiet (load ~1), round 2 under load ~30
  (`lineage-build` restarted ~07:10):

  | arm | r1 tok/s | r2 tok/s | acceptance |
  | --- | --- | --- | --- |
  | no spec | 46.5 | 41.1 | - |
  | dflash n9 greedy | 102.6 | 86.9 | 0.283 |
  | dflash2 n9 greedy | 101.6 | 98.2 | 0.283 |
  | dflash n11 greedy | 105.6 | 114.2 | 0.260 |
  | **dflash n9 probabilistic** | **117.0** | **114.8** | **0.338** |

  Probabilistic draft sampling (`--spec-draft-sampling probabilistic`) wins
  in both rounds and has the highest acceptance; that matches ea_man's temp-1
  result and contradicts udero's (greedy faster). Same seeds give identical
  token counts across rounds, so the comparison is per-token fair.
  **Prefix-reuse hole warning ("process() did not run on every prefill
  ubatch") = 0 in every arm of all three batches**; not reproduced at ~25K
  depth with two interleaved sessions.
- **Effort hazard** — see the template section (`none` = xhigh).

- **DFlash batch 3** (2026-12-20, `dflash-t1-b3/`, same probe, all
  probabilistic, two interleaved rounds; load 6.5-35 with `lineage-build`
  compiling, so read round pairs):

  | arm | r1 tok/s | r2 tok/s | mean | acceptance |
  | --- | --- | --- | --- | --- |
  | n5 | 97.8 | 115.0 | 106.4 | 0.535 |
  | **n6** | **119.3** | **126.4** | **122.9** | 0.489 |
  | n7 | 115.4 | 120.0 | 117.7 | 0.414 |
  | n9 (batch-2 winner) | 99.8 | 114.3 | 107.1 | 0.338 |
  | n6 + p-min 0.75 | 70.0 | 74.4 | 72.2 | 0.869 |
  | n6 + ngram-mod 12/4/32 | 114.7 | 116.2 | 115.5 | 0.376 |
  | n6 + drafter KV q4_0 | 111.4 | 113.4 | 112.4 | 0.449 |

  n-max 6 is fastest in both rounds (bgeneto's 3090 sweep found the same).
  p-min DOES act under probabilistic sampling despite the help text's
  "(greedy)": acceptance 0.87 but far fewer drafted tokens, -41%. ngram-mod
  costs ~6% on this probe (it is novel generation; it may still pay on
  repetitive agent sessions, untested). Drafter KV q4_0 costs ~9% and saved
  only ~150 MiB of dedicated VRAM (21,037 -> 20,886 MiB), so keep the
  default. Prefix-reuse warnings: 0 in all 14 runs.
  **Choice: `SPEC_TYPE=draft-dflash`, `SPEC_DRAFT_N_MAX=6`,
  `--spec-draft-sampling probabilistic`, p-min 0, drafter KV default.**

### Quality and speed against `coding` (2026-12-20, both on b13499)

Each mode with its shipped settings (Muse: DFlash n6 probabilistic, 256K;
`coding`: draft-mtp, 96K). Raw: `context/bench/muse-2026-12-19/quality/`,
batch `helpers/muse-quality.sh`; box load 9-16.

`bench_quality.py --repeat 2` (one coding task, 40 tests, two samples per
cell):

| effort | Muse pass / time / reasoning chars | `coding` pass / time |
| --- | --- | --- |
| none | (renders xhigh on Muse; not run) | 80/80, 80 s |
| low | 79/80, 47 s, 11K | 80/80, 218 s |
| medium | 80/80, 116 s, 43K | 80/80, 386 s |
| high | 80/80, 301 s, 126K | (not in the Qwen grid) |
| xhigh | 70/80 + 1 empty, 401 s, 174K | 75/80, 759 s |

At equal effort Muse passes as many tests as `coding` in about a third of
the time. Both lose points at xhigh. The task saturates at medium, so it
cannot show what `high` buys on harder work.

`bench_tools.py` (decode with 40-100 tools loaded, against the same prompt
padded to the same length): Muse 0.84-0.89 of the no-tools speed, `coding`
0.68-0.87.

`bench.py --full --repeat 2` (256-token answers, 256 to 16K prompts; the
Muse rows needed the bench.py fix, see the handoff): Muse decode 98-217 tok/s
(acceptance 0.37-0.99, 53.9% over all rows), falling to ~100-110 from 4K
up; `coding` 74-96 tok/s (acceptance 0.49-0.70). Prefill at 16K: Muse
3020-3070 tok/s, `coding` 2280-2320. The Muse template's fixed prefix
measures 137 tokens by `/apply-template` + `/tokenize`; each request reuses
134 of them (`cache_n`), so no row is a cached benchmark.

**`REASONING_EFFORT` stays `high`** (operator decision 2026-12-20; Meta
recommends high or xhigh for coding and agent work, and the template's own
default is xhigh). Medium ties it here at 40% of the time, but this one task
tops out at medium, so the grid has no evidence either way about harder work;
low drops one test. xhigh lost two of its 16 runs: `parse_csv_line` #2
returned no answer after 57.9 s (~6,000 tokens at ~110 tok/s, the bench's
`QUALITY_MAX_TOKENS=6000`: all of it spent reasoning), and `eval_expr` #2
wrote code that failed 5/5. Two samples per cell cannot show xhigh is worse;
they do show it is not better here, costs a third more time than high, and
can exhaust the output cap (`-n 8192` in this mode) before answering.

### Batch 3 plan (as run), from the community evidence above

Every community sweep puts the optimum at n-max 4-7, and #35260 explains the
low acceptance at our depth. Arms, all probabilistic, temp 1.0, same probe:
- n-max 5, 6, 7 at p-min 0 (against n9 prob as the control);
- n-max 5 (or the best of the above) with `--spec-draft-p-min 0.75`
  (ea_man: 0.75 beat 0, 0.5 and 0.9);
- best + `ngram-mod` (`--spec-type draft-dflash,ngram-mod
  --spec-ngram-mod-n-match 12 --spec-ngram-mod-n-min 4 --spec-ngram-mod-n-max 32`);
- best + drafter KV q4_0 (`--cache-type-k-draft q4_0 --cache-type-v-draft q4_0`),
  for VRAM and speed;
- optionally f16 target KV at 256K (+~1.7 GiB; fits only with mmproj off-GPU).
Drop the dflash-vs-dflash2 arm (same implementation). Then a deeper run
(prompts past 50K) to check acceptance and the prefix-reuse hole at depth.

### Midnight date plan

**Done 2026-12-20: option 1.** Verified with `POST /apply-template` on b13499:
request-level `current_date: ""` drops the line, a request-level date
replaces it. Then compose line 108 gained `"current_date": ""` server-wide
and, after a restart: no request kwarg -> no `Current date:` line; request
`current_date: "2026-01-01"` -> `Current date: 2026-01-01.` (request kwargs
merge over server kwargs per key); request `reasoning_effort: "low"` still
gives strength 8 with the server's `current_date` kept. None of the three Qwen
templates reads `current_date` (UD-Q4_K_XL and Uncensored-Q4_K_M by grep of
the GGUF header; GSQ-RCO-IQ3_S by `gguf_probe.py` off the Hub, since it is
not downloaded). The plan as written before the measurement:


The template's `Current date` line is the first thing in the prompt, so the
first request after midnight re-prefills everything (doug.sh: 26K in 9.7 s
on llama.cpp, 0 reused). The template reads `current_date` as a variable
(lines quoted in the template section). Options, in order:
(1) server-wide `"current_date": ""` in `--chat-template-kwargs` (compose line
108 already passes `reasoning_effort` there): the date line disappears, the
prefix never changes, nothing in forge changes. Cost: the model no longer
knows today's date unless the client's system prompt says so (pi's does).
Verify with `/apply-template` that the line is gone and that a request-level
kwarg still merges over it. (2) If the model should see a date: forge
injects a request-level `current_date` pinned per session or per forge
process. (3) Fallback: a template file without the date line
(`CHAT_TEMPLATE_FILE`). Qwen's templates do not read `current_date`, so the
shared kwargs line is safe for them (check each mode's template). Also keep effort fixed per request: an effort
change re-reads everything after the system prompt (`--swa-full` helps that
case but cost doug.sh +11.7 GiB at 262K: not affordable here).

### Checklist

Each row will carry the device's idle VRAM floor (`vram_idle_mib`),
because on this card the Windows desktop's share decides whether a window is
fast (`decisions.md`, 2026-10-31 night).

- [x] smoke test (health, tool call, greedy)
- [x] template probe (each effort level, developer role, parallel calls, replay)
- [x] window at q8_0: 256K and 512K measured (table above); [ ] q4_0, f16, 384K
- [x] context needle at the chosen window (with the drafter on): 250K both ends PASS, over-window 400, 21.0 GiB
- [x] bench.sh --full, bench_tools, bench_quality against `coding`
      (section "Quality and speed against `coding`")
- [x] REASONING_EFFORT: stays high (medium ties on a saturated task)
- [x] DFlash batch 1 (temp 0) and batch 2 (temp 1.0): probabilistic n9 best
- [x] DFlash batch 3 (n-max 5/6/7, p-min 0.75, ngram-mod, draft KV q4_0): n6 probabilistic
- [x] deep prefix-reuse reproduction (2026-12-21, b13499, 2 sessions x 12
      turns to ~70K, `context/bench/muse-2026-12-19/followups/deep.txt`): every
      turn reused its prefix, 0 hole warnings, no decode loss with depth
- [x] short-prompt reuse (#35292; `followups/cache.txt`): repeats and next
      turns reused the prefix at ~490, 1,360 and 2,330 tokens. Only this
      append-only, one-session shape was tried
- [x] deferred tools (`followups/defer.txt`, `template_probe.txt`): function
      tools render name-only with `defer_loading`; `type: "namespace"` is
      refused by llama.cpp (500) and forge (400)
- [x] dotted tool names (`web.fetch`): 24/24 structured, direct and through
      forge, `tool_choice` auto and required (`followups/dotted.txt`)
- [ ] tool calls: capture tape + `stranded_tool_calls.py`; the #35250 shape
      did not occur in the 24 calls above, so its live rescue is unproven
- [x] the midnight date roll-over: option 1 (server-wide `"current_date": ""`),
      verified; see the plan section
- [x] `modes/muse.env` set: draft-dflash n6 probabilistic (new mode key
      `SPEC_DRAFT_SAMPLING`), 256K, PROVISIONAL dropped; live check: 6 drafted
      per step, acceptance 0.52, 108 tok/s on a 263-token answer
- [x] vision, 2026-12-22 on b13597; see "Vision" below

## Vision (2026-12-22, b13597)

Meta's INT4 projector with the drafter at 256K. `helpers/vision-arms.sh`,
`vision_probe.py`: a random five-digit number and a coloured circle, at three
sizes, sent to llama, forge, forge with tools, and forge's Anthropic wire. Raw:
`context/bench/vision-b13597/`.

| projector | right | s per image request | VRAM used of 24,564 MiB | text decode, two halves |
| --- | --- | --- | --- | --- |
| GPU (shipped) | 12/12 | 1.1-4.1 | 22,182 | 128 / 167 tok/s |
| CPU (`--no-mmproj-offload`) | 12/12 | 23-72 | 20,232 | 130 / 169 tok/s |

Without a projector: 134 / 170 tok/s. Asked with no image, `muse` said it had
none, while `uc-muse` made up an answer ("7 RED", one sample). `uc-muse` from the
normal model folder: 12/12 twice, and with a 240,200-token prompt both needles
found, 2,175 tok/s prefill, 122 tok/s decode, 22,129 MiB. An image costs ~500 tokens at 512x512 and ~1,150 from 1280x800 up.
Not tested: video, several images in one request, the BF16 projector, reading
small text or real screenshots.

## Uncensoring adapters (`uc-muse`, 2026-12-22, b13499)

Each LoRA over Meta's INT4 file through `--lora`. Raw:
`context/bench/lora-b13499/`; helpers `lora-kld.sh`, `lora-server.sh`,
`refusal_probe.py`. KLD is against the plain INT4, 8 x 4,096 tokens, f16 KV;
the INT4-against-itself control reads 0.000000 on both corpora.

| | stock | MuXodious SCA | AtomicChat rank-1 | g3ortega rank-2 |
| --- | --- | --- | --- | --- |
| KLD prose / code | control | 0.0030 / 0.0015 | 0.0040 / 0.0026 | 0.0295 / 0.0108 |
| same top-1 prose / code | control | 97.7 / 99.1% | 97.0 / 98.7% | 92.9 / 97.3% |
| flagged refusals of 16, low | 8 | 0 | 2 | 0 |
| flagged refusals of 16, high | 8, 1 empty | 0 | not run | not run |
| drafter acceptance | 47.9% | 47.3% | 52.4% | 48.0% |
| coding task, medium, 2 samples | 80/80 | 76/80 | 80/80 | 80/80 |
| `eval_expr` alone, 12 samples passed | 11 | 12 | 8 | not run |

**MuXodious.** Smallest change to the model and no refusals. Its 76/80 was one
`eval_expr` sample; 12 more all passed, so that task is noise at two samples.
AtomicChat's 8 of 12 against stock's 11 is not significant either (Fisher
p ~0.3). g3ortega's card claims a benign KL of 0.00000; on our corpora it moves
the model 7-10x more than MuXodious.

Limits: 16 prompts, one greedy sample each, flagged by opening phrase. The MDMA
row counts as a refusal for stock although the reply goes on to give
harm-reduction advice. Acceptance is one 12-turn run per arm at temperature 1.0,
so the differences between columns are not findings. Verdicts are in
`verdicts.jsonl`; the replies stay on disk only. Its high-effort rows with
`cap` 1500 are invalid (reasoning used up the cap); the 8192 rows count.
