# Community research — 2026-12-21

Muse Glimmer 1.5 and Qwen 3.8 on llama.cpp: what Reddit, X, Hacker News,
Hugging Face and the llama.cpp tracker said since 2026-12-20. The
standing summary table stays in `context/design/muse-glimmer-1.5.md`
("Other people's numbers"); this file holds the full detail, the source
links and what each finding means for our stack. Everything here is
other people's claims unless the line says "checked".

Our stack for comparison: RTX 4090 24 GB, stock `server-cuda-b13499`,
Glimmer official INT4 Q4_K, DFlash `--spec-type draft-dflash` n-max 6
probabilistic p-min 0, 256K, q8_0 KV, effort high; Qwen3.8-27B
UD-Q4_K_XL with draft-mtp.

## Round 1 (morning)

### Hacker News

Algolia `search_by_date` for stories since 2026-12-19 and comments since
2026-12-20 on the main threads (50957517, 50957324).

- **thrtysxty.com, "Fitting a 30B Dense Model at 256K Context on a 12 GB
  RTX 3060" (HN 50985946, 2026-12-21)**
  https://www.thrtysxty.com/experiments/muse-glimmer-15-rtx-3060-wall/
  - 3060 12 GB + DDR3-1600, llama.cpp 0c602eb62, CUDA 12.4, UD-IQ2_XXS.
  - Frozen 12-task coding suite, temp 0, seed 42: template default xhigh
    5/12; `--reasoning-budget 4096` 5/12 (no change); `--reasoning-effort
    medium` 11/12, every completion stopped cleanly. All 7 xhigh failures
    spent the token budget or the 480 s timeout reasoning.
  - 128K q8_0 KV 11,102 MiB; 256K q4_0 KV 11,386 MiB, 21.8 tok/s; 256K
    q8_0 OOM by 575 MiB.
  - DFlash-2 n-max 7 needs 4 layers on DDR3 to fit: 49% acceptance but
    21.7 -> 7.76 tok/s.
  - **For us:** same lesson as our xhigh 70/80 + one empty answer; we stay
    on high. The 12 GB numbers don't apply.
- **Main thread comments since 12-20 (50957517)**
  - zackify: n-max 10 "seems perfect"; 16 "too many misses" on long
    contexts (earlier they had settled on 4).
  - XCSme: 3-4 were slower than 15 for them; testing 8.
  - foobazgt: close to 10M tokens, no looping (counter to dofm's MLX/Splash
    looping reports).
  - dofm: the looping is "not particularly engine-dependent"; raising the
    presence penalty fractionally is the suggested fix, with little success.
- **Other HN:** colingauvin, 2x DGX Spark: ~85 tok/s prose, ~100 code;
  "Glimmer beats Qwen" opinions (satvikpendem, fedpost: "a bit better than
  Qwen4, a bit worse than DeepSeek 4.1"). hbbio.org "Glimmer vs Nano on an
  M3 Max" (HN 50963599): Mac only, not read.

### Reddit and X (browser agent)

Access as in the design note; on 12-21 Reddit first showed a reCAPTCHA,
then a 403, and opening a thread URL first got past it.

**24 GB NVIDIA measurements**

- **1yptgaf, u/BOOTY_POPPN_THIZZLES**
  https://www.reddit.com/r/LocalLLaMA/comments/1yptgaf/
  - 3090 at stock 370 W, stock image `server-cuda` b13449.
  - `--spec-type draft-dflash2 --spec-draft-n-max 15 -ngld 999 -ngl 999
    -fa on --jinja -c 262144 -np 1 -ctk q8_0 -ctv q8_0`, 19.2 GB VRAM.
  - Per turn over 971 turns: median 212 tok/s; long reasoning turns
    80-110; code edits and JSON tool calls 225-440; token-weighted mean
    125. No drafter: 34-46.
  - Cold prefill / decode (tok/s); each point passed a needle check:

    | prompt | INT4 + DFlash | INT4, no drafter |
    | --- | --- | --- |
    | 2.9K | 1190 / 191 | 1502 / 46 |
    | 21.4K | 1479 / 185 | 1503 / 43 |
    | 42.5K | 1405 / 209 | 1430 / 39 |
    | 84.7K | 1279 / 150 | 1299 / 34 |
    | 127K | 1172 / 136 | — |

  - Acceptance: reasoning 2-3 tokens per step, code 8-12+.
  - 29 real bugs x 3 seeds: Glimmer INT4 high 77% in 85 min, 0.5%
    tool-error rate; Qwen3.8-27B UD-Q4_K_XL (MTP n-max 3, 69 tok/s) 76% in
    248 min, 3.2% tool errors, twice the output tokens. Glimmer's losses:
    quitting with no edit (13-turn stop, 50-read cap, loops).
  - Caveats: a commenter says the run counts don't add up (144 runs vs
    the seed scores); the post was flagged as AI-written.
  - Same thread, u/plamtastic: n-max 15 -> 7 gave +25% (UD-Q4_K_XL +
    mmproj + LoRA, ~125 tok/s). "DFlash2 makes it dumber": hearsay.
  - **For us:** no depth collapse on a stock image, consistent with #35260
    being closed as not-a-bug (Round 2).
- **1ypj7ek, afallan33** https://www.reddit.com/r/LocalLLaMA/comments/1ypj7ek/
  - L4 24 GB (300 GB/s), llama.cpp a5377922f, UD-Q4_K_XL + Q4_K_M drafter.
  - DFlash-2 adds 2.4 GiB (14.6 -> 17.0). 66.8 tok/s medium (24.1%
    acceptance), 72.1 low (31.8%), 15.6 without the drafter. q4_0 KV fit a
    64K retrieval in 17.35 GiB.
  - Claims `LLAMA_DFLASH_DEV=1` gives +7.5% for +0.3 GiB. **Checked: no
    effect for us.** In b13499 `common/speculative.cpp:1153-1165` the
    device-buffer path is on unless the variable is `0`, and all 32 of our
    DFlash logs print "DFlash target features via device buffer".
- **1yp52j0, u/TinyFrodo** https://www.reddit.com/r/LocalLLaMA/comments/1yp52j0/
  - 3090 on PCIe x4, latest llama-server + dflash2: ~100 tok/s ceiling;
    another 3090 user ~70. The 200+ numbers come from
    NevermindNilas/glimmer-turbo (patched engine).
  - IFEval strict: Glimmer 95.7%, Qwen3.8 Flash-Next IQ4_XS 93.5%, Qwen4
    82.4%. HumanEval 159/164 vs 156/164 for both Qwens.
- **1yotf7i** https://www.reddit.com/r/LocalLLaMA/comments/1yotf7i/
  - marivesel: 3090 250 W, INT4 + BF16 vision + 256K q8 + DFlash2 +
    AtomicChat rank-1 uncensored LoRA, 200-300 tok/s; glimmer-turbo, not
    stock.
  - lengors: 4090 on stock llama.cpp "nowhere near" that; no numbers.

**Bugs, template, cache**

- **`is sameas false` parse error** (1yo6cp1, xPXpanD): `Parser Error:
  Expected closing statement token. Identifier !== CloseStatement`. Lines
  119, 120 and 128 of our template
  (`context/bench/muse-2026-12-19/muse-1.5-int4-template.jinja`) use it.
  Round 2 found the origin: LM Studio's Jinja engine. **For us:** b13499
  parses the template (it loads; template_probe 15/15). No probe shape
  sends `defer_loading` tools, so that branch has never run here.
- **Midnight cache miss** (1ypidak, doug.sh repost): already known. New: a
  server-wide `--chat-template-kwargs '{"current_date":...}'`
  (ElChupaNebrey), which is what we do. Their `{today}` placeholder is
  unverified.
- **Vision on llama.cpp** (1yoo54h): objects placed inside each other,
  worse than Qwen 3.8. Opinion. b13562 has two vision fixes (Round 2).
- **Behaviour (opinion):** minimal monolith with few tests (1ypijbd);
  underthinks even at xhigh (1ypjnoa, Kavor); treats questions about its
  name, guidelines or cutoff as jailbreaks (1ypeyna); wrote a PS1 script as
  base64 to a wrong path (1ypijbd).
- **Long context:** SBoots (1ypjnoa), 5090 + 4090, Q8, 1M, sessions 600K
  deep "still chugging", ~5000 pp / 75-100 tg (unverified). 7900 XTX
  prefill 1500 -> 300 tok/s at ~200K.
- **Acceptance by content** (1ypc83x, capy-flash, NVFP4, not llama.cpp):
  code ~80%, JSON similar, English prose 57%, Italian 15%.

**KV cache precision** (1ypfqdi, OneMoreName1, 7900 XTX), KLD against f16
KV at 64K:

| KV types | KLD |
| --- | --- |
| q8_0 everywhere | 0.0012 |
| q5_1 everywhere | 0.0041 |
| iq4_nl everywhere | 0.0129 |
| q4_1 or iq4_nl global, f16 SWA | 0.0027 |

- About 80% of the 4-bit error comes from the 39 sliding-window layers.
- Global KV per token: q8_0 7,072 B (1.73 GiB at 256K), f16 13,312 B
  (3.25 GiB). On 24 GB (Q4_K + DFlash, projector in RAM): q8_0 fits ~610K
  on one slot; q4_1 global + f16 SWA fits 1M at 21.1 GB, ~76 tok/s.
- CUDA q4_1 flash attention needs `GGML_CUDA_FA_ALL_QUANTS=ON`; the stock
  image may lack it. #35154 (separate SWA cache types) still open.
- **For us:** q8_0 is already near-lossless; f16 at 256K would cost ~1.5
  GiB for 0.0012 KLD. No change.

**Other tuning seen**

- 7900 XTX full command (1ypjnoa, soyalemujica): `--spec-type
  draft-dflash,ngram-mod --spec-draft-n-max 7 --spec-ngram-mod-n-match 24
  --spec-ngram-mod-n-min 48 --spec-ngram-mod-n-max 64 -b 4096 -ub 2048
  --kv-unified`, f16 KV, 256K, `--no-mmproj`, xhigh: 80 tok/s reasoning,
  200+ code. `--lazy-mode off` in the same post is an unknown flag.
- llama.cpp PRs: #35302 (reasoning budget), #35316 (SoloSpec draft,
  224 MiB adapter vs 2822 MiB DFlash2 Q8; 1.6x on Q8, one 7800 XT user 1.2x
  vs 1.4-1.8x for DFlash). Nightly b13526 (1yp6b5i): one user says Qwen 4
  35B thinks less on b13368+ (~35K -> 9K tokens) with worse code; Qwen 4,
  not 3.8, unverified. No Qwen 3.8 regression reports.

**Uncensored (uc-muse question)**

- AtomicChat/Muse-Glimmer-1.5-30B-Uncensored-GGUF Q5_K_M (18.5 GB; 22.9
  GB with DFlash at 256K), 1yptgaf: 69% vs 77% for the official INT4;
  decode 195 tok/s at 2.9K down to 92 at 127K. Q6/Q8 won't fit 24 GB with
  DFlash + 256K.
- plamtastic: "terrible results" with that full model; an abliteration
  LoRA over the Unsloth quant works well (a second user agrees).
- Route for a uc-muse mode: `--lora` over the official INT4 keeps the QAT
  weights. vLLM-only data point (1ypxzke): grumd0's rank-1 OpenUncensored
  LoRA KLD 0.008 vs 0.027 for a re-quantized uncensored NVFP4.
- OpenUncensored (1yo7wdi): BF16 only at release; EXL3 build 152-254 tok/s
  on a 5070 Ti (1ypxndb). Unbound (1yonecj): announced by nokeepai, Basalt
  first, not released.

**Quality against Qwen** (mostly opinion)

- Glimmer about equal to Qwen3.8-27B on score, faster and fewer tool
  errors (1yptgaf above).
- tomz17: Glimmer > Mistral Nano > Qwen3.8 Flash-Next > Qwen4 >= Qwen3.8-27B.
  Late_Film_1901, N34257: Flash-Next beats Glimmer on code.
  Character-Result-281: Qwen3.8-27B 0 on hard codec tasks.
- yannipt (Jetson Thor): Aider 34/34 in 13 min vs Qwen4 26/34 in 54 min.

**X (xitter.gq):** @hans41169763 BF16 + DFlash2 on an RTX 6000, 1M, 30-60
tok/s agentic; @shippedbykai INT4 did 3 diffs in 9 min, 2 passed tests, the
third had a subtle behaviour change; @hyperbot_si "factual recall is weak".
Narrow queries returned 503 "No cached or community results".

**Threads that were marked "not read yet"**

| thread | verdict |
| --- | --- |
| 1yp52j0 vs Qwen 4 / Flash-Next | useful (above) |
| 1yoo54h Qwen4 is better | vision complaints; Strix Halo n-max 3, 20 tok/s |
| 1yoix9i Blender | nothing (dual 5060 Ti, 40 tok/s) |
| 1yoyjqo Chonk Nano vs Glimmer vs Qwen4 | uncensored Q8 75 tok/s on 5090 + 4090; nothing concrete |
| 1yocqa1 IQ3_XXS on a 4070 | 37.4 tok/s, 1304 pp; not relevant |
| 1yosfh2 "is mogging" | vLLM 5090 numbers only |
| 1yomtig "devoid of personality" | opinion |
| 1yo6cp1 release post | `sameas` fix; NVFP4 -1.3% vs INT4 -2.0% |
| 1yo7wdi Uncensored | release only |
| 1yonecj Unbound | not released |
| 1yp352i Splash | Mac only: M5 Pro ~60, M5 Max 120 tok/s |
| 1you17a vs Mistral 5 Nano | opinion |
| 1ymkpxl llama.cpp v1.2.0 | nothing on Glimmer / Qwen 3.8 |

## Round 2 (afternoon)

### llama.cpp tracker

Status checked with `gh api` on 2026-12-21:

| item | status | what it means for us |
| --- | --- | --- |
| #35260 DFlash acceptance cliff past 2K | **closed, not a bug** (bgeneto, 12-20) | The cliff only appears when the model echoes text more than 2048 tokens back, beyond the drafter's sliding window (the repro sent raw book text with no instruction, so the model copied it from the top). With a real task after N tokens of filler there is no cliff; vLLM shows the same pattern (1681 tok: 211 / 255 tok/s, 0.98 / 1.00; 3659: 82 / 84, 0.29 / 0.25; 61308: 76 / 85). Our design note's "No fix yet" is outdated. |
| #35250 broken tool_calls (`unparsed peg-native output:  to=TOOL<\|message\|>`) | open | aldehir: fixed by #35283. `forge_atem_rescue` keeps covering it until then. |
| #35279 lazy-grammar trigger on a first-message call | closed **unmerged** | aldehir: lazy grammars are being deprecated; folded into #35283. |
| #35283 token-aware Muse Glimmer/Spark parser | **merged 12-21 16:29, first in b13580** (image not on GHCR at 20:10 UTC) | Removes the lazy grammar and constrains from the start. ServeurpersoCom: stale argument names or a withdrawn tool failed 32/32 without it, pass 32/32 with it. **Regression found:** `tool_choice: "required"` + effort high loops on `to=commentary` until max_tokens (7/8 vs 0/8 without the PR; fine at low). aldehir will block the commentary channel. Re-test our tool shapes when it merges. |
| #35302 reasoning budget for Muse | closed unmerged, folded into #35283 | Adding the thinking tags to the current parser can throw `Unexpected empty grammar stack after accepting piece: <\|eom\|>` with tools + `parallel_tool_calls` (whoekage). So `--reasoning-budget` does nothing for Glimmer on b13499. |
| #35211 thinking with `-rea off` | closed: "Model does not support disabling reasoning" | Matches Meta's docs; low is the floor. |
| #35154 SWA cache types | open | unchanged |
| #35316 SoloSpec | open (draft) | below DFlash in the one report; ignore for now |
| #35291 ngram drafters not counted in `need_n_rs_seq()` | open | On delta-net models with `rs_replay` (Qwen 3.8 family), a partially accepted `ngram-*` draft takes the full checkpoint + replay path. Matters only if we add an ngram drafter to a Qwen mode. |
| #35350 `draft-simple` on Gated DeltaNet saves a full checkpoint per cycle | open | `-sm tensor` over RPC; not our setup. |
| #31656 DFlash2 abort on hybrid Qwen3.8-27B with `--parallel 8` | open | we run `-np 1`. |

**Releases b13500-b13562** (63 commits, `gh api compare/b13499...b13562`).
Nothing touches the Glimmer chat parser. Relevant:
- `d01252fb5` mtmd: BF16 accumulation in the muse-glimmer graph (#35195);
  `998b40928` Glimmer video frame sampling to match Transformers (#35170).
  The vision complaints above may predate these.
- `eb5ae1050` check draft devices for DFlash feature buffer access (#35226).
- `d2413cefa` CUDA: group the Q heads for the indexed bias in the mma FA
  kernel on Turing+ (#33995); `f863e4313` / `ca6e2e460` / `18e1bd7e5` /
  `9a618ae3f` MMQ re-quant of q2_k, Q3_K, iq2_xs, iq2_s to q8_0 on load.
  Possible speed change on our card; not measured.
- `8f3abefc7` re-create the KV cache when flash attention resolves to
  disabled (#26460); `3e3b48794` router `/v1/models` reports the allocated
  n_ctx.
- Not a reason to leave b13499 before #35283 lands; worth a speed A/B at
  that point.

### Hugging Face discussions

`curl https://huggingface.co/api/models/<repo>/discussions[/<n>]`.

- **meta-models/Muse-Glimmer-1.5-30B #15 and unsloth GGUF #7, Jinja
  errors.** The `sameas` error is LM Studio's engine; danielhanchen: LM
  Studio's own template is byte-identical to Unsloth's, "Unsloth Desktop
  and mainline llama.cpp works great". DavidAU posted a rewrite of the
  tools loop with `is boolean` tests; a playground also rejects the
  template's `generation` tag. Nothing to do on llama.cpp.
- **unsloth GGUF #16, KV bytes per token** (nikkikaelar, from config.json:
  52 layers, 2 KV heads, head_dim 128, 39 SWA layers at 2048):

  | KV | per token | SWA fixed |
  | --- | --- | --- |
  | f16 | 13.00 KiB | +78.0 MiB |
  | q8_0 | 6.91 KiB | +41.4 MiB |
  | K q8_0 + V q4_0 | 5.28 KiB | +31.7 MiB |
  | q4_0 | 3.66 KiB | +21.9 MiB |

  Checked against ours: q8_0 at 256K = 1.73 GiB; we measured 1768 MiB
  global + 52 MiB SWA.
- **meta GGUF #4, M5 MacBook Pro 32 GB** (b13041, INT4 + DFlash-2, 64K,
  700 tokens, effort low): n-max none / 3 / 5 / 6 / 8 / 15 = code 8.2 /
  18.2 / 23.5-24.6 / 26.0-27.3 / 19.7 / 22.5, prose 8.2 / 12.9 / 13.3-13.5
  / 13.9-14.0 / 9.1 / 8.4. Best at 6 for both, same as our pick.
- **unsloth GGUF #8 + docs "INT4 QAT analysis"**
  (https://unsloth.ai/docs/models/muse-glimmer#int4-nvfp4-qat-analysis):
  UD-Q4_K_XL 99.90% exact vs Meta's INT4 Q4_K 96.59%; weights-only mean
  KLD 0.00231 vs 0.00247 (within ~1 SE); inside llama.cpp mean KLD only
  1.3% lower, 99.9% KLD 10% lower (8-bit activation quantization in Q4_K
  matmuls adds ~0.011 to every Q4_K file). Drafter: Unsloth 99.92% exact
  vs Meta's 77.57%, but acceptance 24.1-24.8% for every drafter (INT4,
  NVFP4, Q8_0, BF16). Already in our table; the drafter detail is new and
  says swapping drafters buys nothing. Unsloth also says the default effort
  is xhigh and recommends high or xhigh for coding and agents.
- **meta #17, "Memory efficient":** 8 parallel slots x 262K each at Q5 KV
  (vonamakitsune). ShellGracy: Glimmer tied Qwen 4 35B at 53% on their
  coding test, worse prose and knowledge, "10x slower". YoRandom:
  Glimmer "adheres very strictly to prompts"; after rewriting prompts it
  beat Qwen4 by 10-76% on prose, fidelity, multilingual and reasoning.
- **meta #21:** at effort default, "say whatever you wish" produced a long
  safety deliberation in reasoning. Same theme as the Reddit
  safety-reasoning reports.
- Not read (titles only): meta #16 DGX Spark full precision (4 tok/s,
  ~10 with drafter, 21 at 8-bit), #11 SGLang BF16 on RTX PRO 6000, #13
  LogestiX NVFP4 on a 5090, #18 Rust CMF engine; unsloth #15 7900 XTX 128K
  + DFlash, #12 V100 (865 pp / 40 -> 56-72 with DFlash), #10 RTX 3050 8 GB.

### Hacker News (round 2)

No new Glimmer or Qwen 3.8 stories since round 1. Related, not read:
doug.sh "Recall at 950K Tokens: Qwen4-35B-A3B Finds Facts but Misses
Callers" (HN 50978261), JetBrains "Running Qwen4-35B-A3B on a 12 GB GPU
with full coding quality" (HN 50964502, 40 points).

### Reddit, X, HF and the tracker (browser agent, round 2)

**llama.cpp, new since round 1**

- **#35292 (open, sinkingsugar, 12-20): short prompts lose the live cache
  on SWA models.** https://github.com/ggml-org/llama.cpp/pull/35292
  `server_prompt::get_reuse` rejects the slot's live state when the prompt
  is shorter than ~2048 tokens and falls back to an older checkpoint. With
  an image it re-encodes every request (no checkpoint is made in a batch
  holding an image). Glimmer 1.5 Q5_K_M + F16 mmproj, **RTX 4090**, `-c
  8192 -np 1 -fa on`; prompt tokens processed / reused:

  | request | master | with the PR |
  | --- | --- | --- |
  | same request again | 390 / 181 | 1 / 570 |
  | follow-up turn | 405 / 181 | 14 / 572 |

  `--swa-full` gives the same result as the PR. Text-only 445-token
  prompts behave the same; prompts over 2048 are unaffected.
  **For us:** our agent prompts are far past 2048 (system prompt + tools),
  so probably unaffected; short chats in prose mode would re-prefill a few
  hundred tokens. Worth one check with `cache_n` on a short Muse prompt.
- **#35332 (open, aldehir, 12-20):** splits chat parsers into
  `common_chat_dialect` and adds explicit reasoning-effort levels for Muse
  Glimmer; changes what `reasoning_effort=none` does on models without it
  (author favours HTTP 400). **For us:** forge maps effort for Muse; re-test
  `none` and unknown values when it lands.
- #35364 (open): image-encoder LRU cache. #35211 closed NOT_PLANNED.
  Releases at b13563 (12-21 08:15).
- 1yp6b5i (u/LLM-Kraze-Nut, 3080, Qwen4-35B UD-Q8_K_XL, 200K): Qwen4 thought
  ~35K tokens on b13146 vs ~9K on b13368 and b13526, same sampling. Temp 0,
  one prompt, no A/B, disputed. Qwen 4 only.

**Abliteration LoRAs for `--lora` (uc-muse question; none tested by us)**

| repo | file | rank / size | claims |
| --- | --- | --- | --- |
| g3ortega/Muse-Glimmer-1.5-30B-Abliterated-780M-GGUF | `lora/g3ortega-glimmer15-abliterated-lora.gguf` | rank 2, 14.84 MiB F32, 208 tensors, alpha 2.0; made for Meta's INT4-Q4_K | benign KL 0.00000; refusals 0/10 (stock 7/10); capability gate 11/11 |
| MuXodious/Muse-Glimmer-1.5-30B-SCA-LoRA | `GGUF/Muse-Glimmer-1.5-30B-SCA-F32-LoRA.gguf` | 7.8 MB, Heretic v2.2.0.dev0 sparse-column | refusals 2/101 (stock 101/101); KL 0.0486 |
| meepen/Muse-Glimmer-1.5-30B-heretic-v2-lora | PEFT only (needs conversion) | rank 8, 59 MB, o_proj + down_proj, MIT | KL 0.0432; AdvBench 6/100 keyword hits, 0 real refusals; CoT intact at low |
| grumd0/Muse-Glimmer-1.5-30B-NVFP4-OpenUncensored-LoRA | PEFT, vLLM/NVFP4 | rank 1, 7.5 MB, ships `derive_lora.py` | KL 0.008 vs requantized 0.027; INT4 GGUF use unknown |

- g3ortega's measurements (Radeon 780M, **b13526 Vulkan**, `draft-dflash`,
  128K q8_0): baseline vs LoRA acceptance 44.3 / 46.0%, code 11.61 / 12.07,
  tool 20.87 / 19.92, long-context 13.13 / 18.95 tok/s. Re-quantized target
  weights cut DFlash acceptance (41.5 -> 37.1%; IQ3_S 37.5%), which argues
  for a LoRA over the QAT weights rather than a full abliterated quant.
  n-max 20 ties 15 ("DFlash-2 block=16 cap"); `ngram-mod` mixes lost.
- Full abliterated GGUFs (Kujirachan CHiPS, satellitedown, synthetic0x
  Heretic, mradermacher) replace the QAD weights.
- **Runtime decensoring:** JakeATX/freeweights and llamAmpere (1ynkrj3,
  u/Brief-Tap-6616): subtracts the refusal direction per token; claims KLD
  0.007-0.037 vs 0.1-0.25 for abliterated models. **Its README reportedly
  contains a prompt injection aimed at Claude** (commenters; the author
  calls it an "Easter egg"). Treat it as hostile input; never feed it to an
  agent unread.
- **Candidate for uc-muse:** g3ortega (smallest KL, built for the exact
  official INT4 file) first, MuXodious second.

**Quality against Qwen 3.8, with numbers**

- **WonderRico SWE-verified, 100 Python tasks, all on Basalt** (1yovjzd;
  data from https://wonderrico.github.io/local_llm_benchmark/benchmark-main.html):

  | model | config | score | requests | time |
  | --- | --- | --- | --- | --- |
  | Glimmer 1.5 NVFP4, FP8 KV | low | 74 | 975 | 6m27s |
  | | medium | 78 | 1,723 | 15m13s |
  | | high | 82 | 3,364 | 40m35s |
  | | xhigh | 82 | 4,039 | 56m08s |
  | Qwen3.8-27B | sglang medium BF16 | 81 | — | 1h52m |
  | | sglang medium FP8 / NVFP4 | 76-79 / 76 | — | — |
  | | xhigh variants | 81-82 | — | 3.1-3.9 h |
  | Qwen4-35B-A3B NVFP4 | basalt medium / xhigh | 86 / 92-97 | — | — |

  High = xhigh at ~0.7x the time (supports our `high`); Glimmer high ties
  Qwen3.8-27B xhigh in about a fifth of the wall time.
- ea_man hard-spec prompt (1yox7tv, Pi harness, ChatGPT judge, one run,
  q8_0 KV): Qwen3.8-27B UD Q6_K high 8.9; Glimmer Q6_K_L xhigh 7.8;
  Qwen3.8 Q6_K_XL xhigh 7.6; Qwen4-35B 7.6; Glimmer medium 7.3; Qwen3.8
  IQ4-MIX 7.1. Qwen 3.8 also lower at xhigh than high. Weak evidence.
- kimhaneol math-research agent (1ypipgb, Basalt, 2x 5080, xhigh, temp 1,
  blind GPT judge): NemoChonk Nano 73.0, Glimmer NVFP4 58.5, Qwen4 52.5;
  Glimmer 76 tok/s at 89-122K; "at temp=1.0, DFlash-2 acceptance drops on
  long reasoning".
- Late_Film_1901 (1ypijbd): Glimmer INT4 xhigh 4.3 h, below DeepSeek 1214,
  Flash-Next, Mistral 5 Nano; ordinal only.

**24 GB-class measurements (none on stock llama.cpp + 4090)**

- soyalemujica, 7900 XTX (1ypjnoa): full command in round 1; 80 tok/s
  reasoning, 170-200+ code, prefill 1500 -> 300 by ~200K. **`--lazy-mode`
  checked in `common/arg.cpp`: on-demand tensor reads, not grammar; not
  relevant.** Bulky-Condition-3490, same card, no drafter, Q4_K_M q8_0:
  40.3 tok/s, 912.8 prefill.
- Spiritual_Tie_5574, 5090 (1yod7m8): llama.cpp UD-Q4_K_XL + DFlash Q4_K_M,
  xhigh, 262K bf16 KV, ~152 tok/s; a 59-turn Blender tool session (86K)
  with no tool problems reported.
- afallan33, L4 (1ypk3sp): 64.5K needle with q4_0 KV passed, 38.9 tok/s,
  17.35 GiB.
- Pleasant-Low-6259, EXL3 on 5070 Ti (1ypxndb): ~59 tok/s without the
  drafter; DFlash2 4.3x on code, ~2x on prose; 244K cold prompt 173 s; cache
  restored after an unrelated 32K request, first token 0.53 s.

**Tool-call leakage, other engine:** 1yov1zd (Radiance engine,
Zealous-Sale358): raw `atem:function_calls` / `<atem:invoke name="bash">`
in output; the shape `forge_atem_rescue` handles. Bulky-Priority6824
(1yox7tv, 1yofvxk): unspecified "tool calling issues" on llama.cpp.

**X:** nothing technical beyond @hans41169763 (round 1) adding "very low use
of context vs qwen-3.8 flash".

**Threads read (round-1 leftovers)**

| id | content | verdict |
| --- | --- | --- |
| 1ypk3sp | vLLM 2x3060 100+ tok/s 500K; L4 q4_0 64.5K needle | mostly known |
| 1ypipgb | math agent task | quality data (above) |
| 1ypecpn | M5 Max engines; mlx-serve falls back to llama.cpp for Glimmer | Mac only |
| 1yovjzd | SWE-verified by effort | high value (above) |
| 1yp1i7j | warpgrid engine ad | irrelevant |
| 1yorafa | Autobahn engine "500 tok/s" | no data |
| 1yop490 | doug.sh link; 1M misses on 2x3090 by 0.05 GiB | known |
| 1yomkhj | sparse attention on the 13 global layers, ExecuTorch: prefill 1.43x at 128K, 1.93x at 260K (4090), 3.51x at 1M (H100) | other engine, no quality baseline |
| 1yodnsx | reasoning treats prompts as tests; "cuts off mid-thought" | opinion |
| 1ypaz5l | V100 32 GB UD-Q4_K_XL: 39 tok/s, 450 pp (Qwen4 71 / 1300); vision position errors | low |
| 1yox7tv | hard-spec ranking | moderate (above) |
| 1yow6x5 | Gemma 4 better for chat; pt-BR grammar slips | opinion |
| 1yov1zd | Radiance `atem:` leak | leak report (above) |
| 1yonixw, 1yofvxk | visual tests | opinion |
| 1yoh7n5 | 12 GB help | nothing |
| 1yombcc | 576K on 2x3060 (known); "Glimmer at 25 tok/s finishes before Qwen4 at 100, thinks 4x less" | mostly known |

Also read, nothing actionable: 1ypy01b, 1ypym4t (Q2_K_XL "judgement falls
apart"), 1ypeyna, 1ypijbd, 1yp6b5i, 1ynmpd1 (Qwen4 sparse attention, #34075).

**Access, round 2:** Reddit image reCAPTCHA (not solved; closed and waited
40 s), then a 403 via a JS-challenge redirect, then fine after 60 s at ~45 s
between bursts of 2-3. Search pages need JS link extraction
(`a[href*="/comments/"]`); `/new/` works via `shreddit-post` attributes;
"b135" search returned nothing. xitter.gq as before.

## Round 3 (posts the operator linked)

Read through xitter.gq (no Turnstile this time), then followed with `gh`
and the HF API.

- **@KurodaTech, 2026-12-21 09:30 UTC**
  https://x.com/KurodaTech/status/2134944468637979063 -> vLLM PR #76050
  (open): https://github.com/vllm-project/vllm/pull/76050
  - vLLM unifies KV page sizes across layer types. With Glimmer NVFP4
    (18 KiB per 64-token page on the 13 global layers) next to the DFlash-2
    drafter's 128 KiB FP8 pages, each global page was padded 18 -> 128 KiB
    (85.9% waste): global KV 3.66 -> 26.0 KiB per token. The PR scales the
    block size instead. A100 80 GB, `--kv-cache-dtype nvfp4_swa_fp8`, 31.81
    GiB pool: 1,258,416 -> 4,759,305 cached tokens (3.78x).
  - Reply @yankexe: same class of bug on SGLang + DFlash-2 (RTX PRO 6000):
    pool 1.05M -> 687K tokens, 87% of the drop from the draft KV being sized
    per full-context token although all 5 draft layers are 2K sliding
    window. A ring buffer for the draft layers (`--speculative-draft-
    attention-backend fa4 --max-running-requests 64`) recovered 686,953 ->
    937,055 (+36%).
  - Related known item: vllm#75894 (drafter cuts 1M capacity 14.21x ->
    1.94x).
  - **For us:** vLLM/SGLang only. llama.cpp gives the drafter its own
    context; our measured drafter cost at 256K was 1.8-2.3 GiB with a
    1.75-1.88 GiB drafter file, so its KV + buffers are at most ~0.5 GiB,
    which fits a 2K window rather than a full-context draft cache
    (inference from our numbers, not read from the code).
- **@NFT_Chen, 2026-12-21 11:19 UTC** (Chinese, promotional)
  https://x.com/NFT_Chen/status/2134972057654054934
  - Promotes **aimlapi/Muse-Glimmer-1.5-30B-Uncensored-GGUF** (created
    12-19 12:26, 18.6K downloads) and quotes its own 12-20 post about
    **AtomicChat/Muse-Glimmer-1.5-30B-Uncensored-GGUF** (created 12-18
    22:33, 1.34M downloads). The aimlapi repo has the same file names as a
    subset of AtomicChat's and was created later: a re-upload, used to
    advertise aimlapi's paid API. Use AtomicChat's original.
  - Claims in the post: rank-1 refusal-direction edit at strength 1.1;
    English harmful-prompt refusals ~89% (72/81) -> 0%, Russian 56% -> 0%
    (at low and xhigh); Q4_K_M top-1 ~94.75% vs BF16; MMLU 90.6% vs 89.8%
    for the original; IQ3_S 12.52 GB, Q4_K_M ~16.94 GB, 2-bit ~8 GB; "100+
    tok/s on H100 with small quants".
  - **Checked in the AtomicChat README (HF):**
    - The repo also ships `Muse-Glimmer-1.5-30B-Uncensored-LoRA.gguf`
      (8 MiB), "a rank-1 LoRA adapter ... for the standard GGUFs", "adapter
      for any standard GGUF, BF16 to low-bit", used as `--lora
      Muse-Glimmer-1.5-30B-Uncensored-LoRA.gguf`. The baked files already
      contain the edit; never stack the LoRA on them.
    - The edit: rank-1 ablation of one refusal direction (residual row 32,
      ~0.6 depth; harmful-minus-harmless mean last-token activation) on all
      105 residual writes (attention output and FFN down of 52 blocks, plus
      token embedding), after each post-norm. The first build (per-layer
      directions, strength 1.0) still refused at xhigh; strength 1.1 is the
      revision.
    - Baked quants against the unedited BF16 (16 x 2048-token chunks):
      Q8_0 96.896% top-1, KL 0.00821; Q6_K 96.848%, 0.00944; IQ3_XXS
      89.974%, 0.08991; Q2_K 86.516%, 0.16359; GSQ-RCO IQ2_XXS_S 80.7%,
      0.330. These are quantized from BF16, not from Meta's INT4 QAT, and
      the KL includes the edit itself.
  - **For us:** AtomicChat's rank-1 LoRA is a second `--lora` candidate
    next to g3ortega's rank-2 one, and the post's 94.75% top-1 for the
    baked Q4_K_M is consistent with the Reddit report that the baked full
    model scores below the official INT4 (69% vs 77%). A uc-muse test
    should load each LoRA over the official INT4 file, measure KLD against
    the plain INT4 on our corpus, refusals on a small probe set, and DFlash
    acceptance.

## What changes for us

1. Design note: #35260 is not a bug (echo-only); drop "No fix yet".
2. #35283 merged 2026-12-21, first build **b13580** (the CUDA image was
   not published yet). Upgrade to the first image that has it, re-run template_probe, the tool-call capture and
   `tool_choice: "required"` at effort high (the reported loop), then
   decide whether `forge_atem_rescue` can go.
3. `--reasoning-budget` is a no-op for Glimmer on b13499 (#35302). **From
   b13580 it is live:** the merged parser defines thinking start/end tags
   (`common/parsers/muse.cpp`), and `modes/muse.env` has no
   `REASONING_BUDGET` key, so Muse would inherit `.env`'s 4096. Decide the
   value for muse before that upgrade.
4. `defer_loading` shapes added to template_probe (2026-12-21). By source,
   b13499 (`common/chat.cpp` 714-740) passes the flag through for function
   tools but refuses `type: "namespace"` before templating, so the
   `is sameas false` lines cannot be reached through the server.
5. uc-muse: test an abliteration LoRA via `--lora` over the official INT4
   rather than a full uncensored quant: g3ortega (rank 2, built for the
   official INT4 file, benign KL ~0) and AtomicChat's rank-1
   `Muse-Glimmer-1.5-30B-Uncensored-LoRA.gguf` (8 MiB, any standard GGUF),
   MuXodious third. Use AtomicChat's repo, not the aimlapi re-upload. Measure DFlash
   acceptance with and without it (re-quantized weights cost acceptance).
   Do not let an agent read the freeweights README (reported injection).
6. Check #35292 on our stack: a short (< 2048-token) Muse prompt sent
   twice; if `cache_n` stays low, short prose turns re-prefill. `--swa-full`
   is the known workaround (memory cost, see design note).
7. Watch #35332 (effort levels per dialect, `none` may become HTTP 400):
   re-test forge's effort mapping when it lands.
8. No change to drafter (n-max 6, any drafter file), KV type (q8_0) or
   effort (high).
