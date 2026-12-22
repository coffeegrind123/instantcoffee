# Handoff — tuning after the Muse work (2026-12-22, 10:45 UTC)

## Queue (updated 2026-12-22, 21:30 UTC) — read this first

The operator wants ALL of this done, nothing skipped, in this order. It replaces
"Next steps" below, which keeps the detail for each older item.

| | item | state |
| --- | --- | --- |
| 1 | unsloth V3.1 against V3 (`helpers/ud-v31.sh`, results in `context/bench/ud-v31-b13597/`) | running. Coding task done: 80/80 both, 169 s against 248 s, 22,777 against 22,624 MiB idle. Left: 20 min of `coding-128k`, then KLD of both files. The Q8_0 reference is current (hash checked). Adopt only if KLD is no worse and `coding-128k` holds its speed. The new file is `//c/llm-models/unsloth-v3.1/`; V3 stays until then |
| 2 | Muse at long context, `-ub 512` against 128 and 64 (llama.cpp #35562) | 32 look-alike records at 100K and 200K, ordinary text as control, prompt speed. `UBATCH_SIZE` is a mode key |
| 3 | `coding-128k` with DFlash at `-b 512 -ub 256` | 25 min soak, logging Windows' `GPU Adapter Memory \ Shared Usage` (`windows-host` skill). Slow run to beat: `soak-b13597/qwen-128k-ub256.jsonl`. Needs a `BATCH_SIZE` key if it works. If it still slows: `GGML_CUDA_DISABLE_GRAPHS=1`. Else stays on MTP |
| 4 | Pi-Agent v4 LoRA for Muse, `//c/llm-models/pi-agent-lora/` (hash checked, Apache 2.0) | agent_bench at medium against plain Muse (325/330, `agent-muse-b13597-newmsg`), drafter acceptance, VRAM (~0.8 GiB free; lower `IMAGE_MAX_TOKENS` for the test if it does not fit), then together with the uncensoring LoRA. Never copy from the recipe's GitHub repo: "MIT + NO CLAUDE" |
| 5 | Wrap up: decisions, docs, versions.lock, this table | |

Done today: fixes 1-3, the effort test (Muse at medium), the soaks, DFlash on four
Qwen modes, `CACHE_RAM` 6144, prose draft length (stays 7), template crash,
research round 5 (`context/research/community-2026-12-22-evening.md`).
Dropped by the operator: Amuse-Glummer. Open, unexplained: DFlash on `coding` ran
8-9% slower in the last 30 of 90 minutes.
From round 4, never approved or run: RedHatAI's drafter against incoai's, and
Muse `UD-IQ4_XS` against INT4.

Start here. Earlier work (Muse modes, b13597, forge 0.11.1, vision, uc-muse) is
finished and is in `HANDOFF-muse-2026-12-19.md`, session 9.

## Operator decisions

- Everything below is approved: the three fixes and tests 1-6. Commit and push
  to `main` as each part passes; no need to ask per step.
- DFlash ships for Qwen only if the soak is clean.
- Muse effort stays `high` unless the effort test says otherwise; the operator
  has asked twice whether `medium` is as good, so report that result plainly.
- The home path in tracked files is fine; leave it, and do not raise it again.
- "Run the research protocol" means `context/research/PROTOCOL.md`. Reddit and X
  are the sources the operator cares about most; also survey projects like this.

- 2026-12-22, later: Muse is the priority model, but the Qwen work finishes
  first. Order: soak, ship DFlash, `CACHE_RAM`, unsloth V3.1, Qwen prose draft
  length, then the Pi-Agent LoRA for Muse. Amuse-Glummer (test 6) is dropped
  for now. Muse runs at `medium` (63e7c87).
- Done: fixes 1-3 (commits up to 4e9b8fc), test 4 (1ae46b2), effort test.

## Live state

- `main` = 225ea82 or later. `.env` is in anthropic
  mode, `LLAMA_TAG=server-cuda-b13597`. No mode uses DFlash on Qwen yet.
- The DFlash comparison is complete. **Running when this was written:**
  `helpers/agent-effort.sh` (Muse medium, then high; 7 tasks x 3 runs each).
  It belongs to the old session and may have died with it. Check:
  `pgrep -af agent-effort` and
  `context/bench/agent-muse-b13597/results.jsonl` (42 rows when complete).
  To continue, run `context/bench/muse-2026-12-19/helpers/agent-effort.sh`
  again: finished runs are skipped. `EFFORTS=high` does one level.
- If `instantcoffee-llama` is up and nothing is running, it is a leftover test
  server on port 18080: remove it.
- The Qwen drafter `Qwen3.8-27B-DFlash2-Q4_K_M.gguf` (sha256 `d169ad33...`,
  matches the Hub) is on disk in both `//c/llm-models` and `//d/llm-models`.
- Docker volume `instantcoffee-kld-logits` belongs to `kld-run.sh`; leave it.

Helpers are in `context/bench/muse-2026-12-19/helpers/`. They use ports
18080/18081 and the normal model folders. A server start takes 3-7 minutes
(9p), so put as many checks as possible behind one start. One GPU: never run
two of them together.

## Results so far: DFlash against ngram + MTP on Qwen (b13597)

`qwen-dflash.sh`, raw in `context/bench/qwen-dflash-b13597/`. Draft length 7,
probabilistic. Decode tok/s, MTP -> DFlash; two values are two rounds.

| mode | coding turns | prose | near a full window | VRAM MiB, idle |
| --- | --- | --- | --- | --- |
| `coding` 96K | 102 -> 170 | - | 85 -> 142 at 60-80K | 21,969 -> 22,614 |
| `uc-coding` 128K | 101 -> 179 | 63 -> 81 | 50 -> 96 | 22,708 -> 23,239 |
| `coding-128k` | 91 -> 159, 105 -> 176 | 60 -> 64, 65 -> 93 | 48 -> 71, 50 -> 88 | 23,413 -> 23,666 |
| `coding-192k` | 125 -> 196 | 73 -> 95, 66 -> 90 | 39 -> 64 (prefill 1,396 -> 1,667) | 21,245 -> 21,438 |
| `prose` | 80 -> 113 | 63 -> 77 | no usable result | 22,663 -> 23,214 |

- Coding task (`bench_quality` medium x2): 80/80 both, 336 s -> 205 s.
- No hole warnings. One session to ~80K: no decode collapse.
- Draft length 5: 134 tok/s. `ngram-map-k` in front of DFlash: 130.
- **`coding-128k` is too full.** Prefill at 120-130K falls from 1,732-1,869 to
  926-1,265 tok/s. `-ub 256` restores it to 1,622 with decode at 85. A q8_0
  drafter cache does not help.
- With two sessions DFlash re-read the prompt in 6 of 20 turns, MTP in 2:
  checkpoints are 216.8 MiB against 166.6, so `CACHE_RAM=4096` overflows.
- Ignore the `prose` depth row: the prompt left no room for an answer.

## Next steps, in order

### Fixes

1. **Image cap.** b13597 limits an image to 1,024 tokens for Muse; Meta's command
   uses 4096. Add a mode key (for example `IMAGE_MAX_TOKENS`, empty elsewhere)
   that renders `--image-max-tokens`, set 4096 in `muse` and `uc-muse`. Before
   and after: `vision_probe.py`, a new small-text image (the reason for the
   change; it must be shown to help), seconds per image, VRAM (22,182 MiB now).
   Every local mode needs the key: test_mode_switch enforces it, CI lists it.
2. **Budget message** (`REASONING_BUDGET_MESSAGE`, `.env`). Start it with a blank
   line and let the model call a tool next. Check that compose passes real
   newlines. Test with the budget-64 block of `muse-next.sh`, more than its
   3 + 3 requests: tool called (was 2 of 3), text no longer cut mid-word. Same
   check on a Qwen mode, since the key is shared.
3. **Hang detection.** `/health` never touches the inference queue, so a hung GPU
   stays 200. **Do not simply generate a token in the healthcheck:** there is one
   slot, a 240K prompt takes ~110 s, and the probe can kill the container
   (`LLAMA_HEALTH_KILL_AFTER`), so it would kill a busy server. Decide from
   progress instead: a slot that is processing while its token counters stand
   still across several probes. Test both ways: a long prefill must survive, a
   stopped server (`kill -STOP` on llama-server) must be caught.

### Tests

1. **Crash soak; decides DFlash for Qwen.** CUDA illegal memory access with
   small verify batches on RTX 40 cards, open upstream: #35476, #33871 (4090,
   3 faults in 73 requests, can hang), #33673. MTP takes the same kernel, so run
   MTP as the control. 1-2 h each for Muse and Qwen `coding` with DFlash: real
   prompt-cache reuse past 35K tokens, tool calls, two sessions. Watch for
   `illegal memory access`, a slot that stops, and decode falling over time
   (one user saw 25 -> 6 tok/s after 20 min; log speed per turn).
2. **`CACHE_RAM` 6144 or 8192** with DFlash, two sessions
   (`PHASE=deep ARMS=dflash7p qwen-dflash.sh`): re-reads and free host RAM. The
   VM has 22 GB, shared. 4096 was an operator decision (2026-12-20), so report
   the numbers with the change.
3. **unsloth `UD-Q4_K_XL` V3.1** (2026-11-11, sha256 `2a5f3565...`,
   17,659,407,264 B; ours is V3, `3f227079...`). Same file name: download it to
   its own directory and keep the old file until this passes. C: had ~120 GB
   free. KLD with `kld-b13499.sh` (quiet box, 45 min), coding task, VRAM: it is
   100 MB larger and `coding-128k` has no room. Note that its KLD reference is
   our Q8_0; check whether that file was re-released too.
4. **Template crash** on tool calls with `null` or `"{}"` arguments
   (`prose`, `uc-coding`, `coding-192k`; huggingface Qwen/Qwen3.8-27B discussion
   267). Add the shapes to `template_probe.py`, llama and forge.
5. **Pi-Agent v4 LoRA for Muse** (jamesarslan/local-ai-coding-setup,
   `recipe/muse-glimmer-1.5/sources.json`, 210 MB). Licence first. Then
   `agent_bench` against plain Muse, drafter acceptance, and loading it together
   with the uncensoring LoRA (`--lora` takes a comma-separated list;
   `LORA_FILE` holds one name today).
6. **Prose.** Qwen: draft length 4 and 5 against 7 with `depth_decode.py` on
   `prose` (acceptance is ~0.21 at 7). Muse: Amuse-Glummer-30B-v1, a fiction
   finetune; opinions only so far. Check for an INT4-sized GGUF, then compare
   samples side by side for the operator to judge.

### Shipping DFlash, if the soak is clean

In each Qwen mode: `SPEC_TYPE=draft-dflash`, `SPEC_DRAFT_N_MAX=7`,
`SPEC_DRAFT_SAMPLING=probabilistic`,
`DRAFT_MODEL_REPO=incoai/Qwen3.8-27B-DFlash2-GGUF`,
`DRAFT_GGUF_FILE=Qwen3.8-27B-DFlash2-Q4_K_M.gguf`. `coding-128k` also needs
`-ub 256`, which has no mode key yet: add one, or leave that mode on MTP.
Then rewrite the DFLASH2 block in `.env` (its reason for refusing is out of
date: the server saves and restores the drafter's state with the prompt
cache), `versions.lock`, `docs/modes.md`, `docs/quants.md`, changelog,
decisions.md. MTP is the rollback.

### Reporting the effort test

`agent_bench/`: seven small packages with 9-12 planted bugs each; the control
runs first and refuses to start if a check cannot catch its bug. Compare checks
passed per task, runs with everything passed, wall time and tokens. Three runs
a cell is small: say so, and add runs (`REPS=6`) if the levels are close.

## Traps

- `agent_bench` lets the model run a shell. Keep it in its container: no mounts.
- The repo is public. Refusal replies and pi event streams are gitignored; run
  `~/.config/public-repo-guard/scan` on the diff before each commit.
- `up_llama.sh` starts through `withmode.sh`: overrides go in
  `WITH_OVERRIDES`, spaces inside a value are written `|`.
- Upstream links and grades for all of this:
  `context/research/community-2026-12-22.md`.
