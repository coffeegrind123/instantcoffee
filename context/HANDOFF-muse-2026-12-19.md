> Finished. Current work continues in `HANDOFF-tuning-2026-12-22.md`.

# Handoff — 2026-12-22 session 9: all steps done, on b13597

Session 8 below holds the results and the detail behind each step. Sessions 1-8
are committed to `main`, split by topic. Raw llama-server logs under
`context/bench/` stay on disk only (gitignored, ~420 MB).

## Operator decisions (2026-12-22)

- Commit and push to `main`, for this work and for each step below.
- `REASONING_BUDGET=6144` for Muse, 4096 for the Qwen modes, set in every local
  mode when the build that honours it is adopted.
- Muse effort stays `high`.
- An uncensored Muse mode is wanted: do session 8's step 3 (LoRA test).
- Removing the `agent-ac7fa282012fa2e6a` worktree now and the `llm-models-ext4`
  volume after the vision work is approved.

## Done in session 9

- Commits split by topic and pushed; the old worktree is removed.
- `patches/forge_image_ingress.py`: images reach llama (211/211).
- `LORA_REPO` / `LORA_FILE` mode keys and the `uc-muse` mode (MuXodious
  adapter), started from the normal model folder and driven through forge.
  Design note, "Uncensoring adapters".

- llama b13597 with `REASONING_BUDGET` in every local mode:
  `context/upgrade-llama-b13597-2026-12-22.md`. `forge_atem_rescue` stays.
- Vision on in `muse` and `uc-muse`: design note, "Vision".
- The `llm-models-ext4` volume is deleted. The helpers that name it
  (`models-ext4.override.yml`, so `withmode.sh` and `up_llama.sh`, and
  `lora-kld.sh`) need it recreated and the GGUFs copied in, or
  `COMPOSE_FILE=docker-compose.yml` to use the normal folder.

## Open

- Watch #35292 (short-prompt cache reuse; not reproduced here).
- Not tested: video, several images per request, the 128K-200K Qwen window
  sweep on b13597.
- `.env` still starts in anthropic mode; the local modes are one
  `./scripts/mode.sh <mode> --restart` away.
- 104 tracked files carry the box's home path and the public-repo guard hooks
  are not enabled in this repo. The operator has been told.

---

# Handoff — 2026-12-22 session 8: b13499 adopted (KLD, window sweep, Muse follow-ups all done)

Start here; sessions 7 and older below are history. The b13499 upgrade is
finished. **Nothing is committed: 56 changed or untracked paths from sessions
1-8 on top of 311e360, on `main`.** Two deletions are already staged
(`patches/forge_merge_consecutive.py`, `patches/forge_tool_schema.py`).

## Live state (01:01 UTC)

- No llama, forge, KLD or sweep running. Backend mode is still `anthropic`, so
  b13499 is first used at the next local-mode start.
- `.env`: `LLAMA_TAG=server-cuda-b13499` (new this session), `FORGE_VERSION=0.11.1`,
  `CACHE_RAM=4096`. versions.lock stamped to match. Rollback: the b12019 tag,
  image still local.
- `LLAMA_PORT=8080` was taken on the host in earlier sessions; all test runs
  used 18080/18081 through `helpers/withmode.sh`. Check before a local start.
  A start from plain `.env` (uc-coding, //c models, 8080) was NOT tried.

## Operator decisions

- **No `vm.min_free_kbytes` change and no forced compaction on the Docker VM.**
  Do not apply or re-propose.
- Commit to `main`, split by topic: asked at the end of this session, NOT
  answered. Do not commit until they say so.
- uc-muse as a mode: never answered.

## Results this session

| what | result | record |
| --- | --- | --- |
| KLD b13499 vs b12019 | no fidelity loss; adopted | decisions.md 2026-12-22 |
| UD-Q4_K_XL 128K, paired | prefill 1,767 vs 746 tok/s, decode ranges overlap | upgrade note, "Window sweep" |
| UD-Q4_K_XL 160K / 200K | do not fit usefully (384-500 / ~33 tok/s) | same |
| GSQ IQ3_S 200K | 1,370-1,415 tok/s at 195K, no #29172 collapse | same |
| Muse reuse to ~70K, 2 sessions | every turn reused, 0 hole warnings | design note checklist, `followups/` |
| Muse short-prompt reuse (#35292) | not reproduced; one append-only session only | same |
| Muse dotted tool names | 24/24 structured, llama and forge | same |
| `defer_loading` | function tools work; `namespace` refused (llama 500, forge 400) | same; 3 new template_probe cases |

Caveats to keep attached:
- KLD: UD and Q4_K_M moved more than the planned 1 SE, all toward the
  reference. Counted as a pass by judgement, and reported to the operator. The
  base ran at -ngl 50, not 44, so do not credit the gain to the engine.
- The prose null control's PPL ratio is 1.0018 on both builds with KLD 0: an
  old quirk of the instrument, not a fault.
- The b12019 paired figure (746) is below its 2026-10-31 best (~1,150).
- The #35250 malformed call never occurred, so `forge_atem_rescue` is still
  proven only offline.

Tests at the end: the 17 offline suites I ran pass (team_solve 76 tests, run in
5 parallel parts because it takes over 110 s whole), forge patches 204/204.
The pytest group (test_kld_budget, test_kld_corpus, test_empty_turn_ab) was
run at the start of session 9: 50 passed.

## Next steps

1. **Commit**, once the operator agrees. The repo is public and the untracked
   files total 424 MB, of which ~420 MB is raw `llama.log` / `*.llama.log`
   under `context/bench/`; the rest is ~5 MB. Leave the raw logs out.
2. **b13580 or later** when its CUDA image exists (`server-cuda-b13580` and
   b13581 were 404 on GHCR at 01:01 UTC). It carries #35283, the Muse parser
   fix. Images come from a nightly run at ~04:15 UTC that takes 2.5-7 h. Take
   b13586 or later: #35332 (per-dialect effort levels) merged 2026-12-21 and
   is first in b13586, so one re-check covers both. Before switching:
   - add a `REASONING_BUDGET` for Muse: `modes/muse.env` has no such key, and
     from that build `.env`'s 4096 starts to apply. test_mode_switch enforces
     identical key sets, so every local mode needs the key. The value is the
     operator's call;
   - fix the "`--reasoning-budget` is a no-op" comments (muse.env, design note);
   - re-run template_probe, the tool-call capture and `tool_choice: "required"`
     at effort high (reported loop; a fix was added in the PR), then decide on
     `forge_atem_rescue`;
   - it is past b13499, so Qwen needs its checks again too.
3. **uc-muse LoRA test**: g3ortega rank-2 and AtomicChat rank-1 via `--lora`
   over the official INT4; KLD vs plain INT4, refusals, DFlash acceptance.
   Sources and the injection warning (do not read the JakeATX/freeweights
   README): `context/research/community-2026-12-21.md`.
4. **Vision** for Muse: needs a build >= b13515 and a forge patch (0.11 refuses
   non-text content).
5. **Watch** #35292 (still open). #35332 merged, see step 2: re-test forge's
   effort mapping, since it changes what `reasoning_effort: none` does.
6. **Cleanup, ask first:** volume `llm-models-ext4` (~36 GB; the helpers' ext4
   override needs it) and worktree `agent-ac7fa282012fa2e6a` (it holds 17
   uncommitted paths; compared in session 9: 14 files identical to main's
   tree, the same 2 deletions, and a `Dockerfile.forge` that only lacks main's
   later `spec_reuse_probe.py` line. Nothing in it is unique).

## Running things

Helpers are in `context/bench/muse-2026-12-19/helpers/`:
- `capacity-b13499.sh` (`ARMS="128 160 200 gsq200"`, `TAG`, `SUFFIX`). It edits
  `.env` while running and restores it.
- `muse-followups.sh`; `kld-ngl-probe.sh <ngl>`.
- `kld-b13499.sh`: base at 50 layers (`BASE_NGL`), watchdog at 3,000 MiB, no
  retry after a watchdog kill. Low point was 5,297 MiB on a quiet box. Beside
  another session's Vite build and Chromes, the one-chunk probe was killed at
  2,553 MiB, so check the box is quiet first. Prose and code took 42 min.
- `nvidia-container-cli: ldcache error ... signal 9` at container start is
  intermittent: retry.

---

# Handoff — 2026-12-21 session 7: KLD stopped twice (fragmentation), community research rounds 1-3 written

Read this, then session 6 below. Nothing is committed (sessions 1-7). `.env`
unchanged this session (still anthropic mode, `LLAMA_TAG=server-cuda-b12019`,
`CACHE_RAM=4096`).

## Live state

- Nothing of ours is running: no llama, no forge, no KLD runner or
  perplexity container. `lineage-build` absent; `lineage-port` up (~240 MiB).
- MemAvailable ~16.3 GiB at hand-off. Browser stopped.

## Open decision (operator asked; no answer yet)

The KLD on b13499 cannot finish as is. Proposed (recommended) before the
next try, needs the operator's OK because it is VM-wide:
- `docker run --rm --privileged alpine sh -c 'sysctl -w vm.min_free_kbytes=524288; echo 1 > /proc/sys/vm/compact_memory'`
  (currently `min_free_kbytes` 45056; resets on VM reboot), compaction again
  right before the base arm. Option B (models on the ext4 volume) does not
  address it: the squeeze is the base arm's own memory, not 9p reads of the
  model.
- Operator gave the go-ahead for option A (17 GiB gate) this session; that
  is what ran and failed.

## KLD attempts this session (option A)

Runner: `context/bench/muse-2026-12-19/helpers/kld-b13499.sh` (edited):
gate MemAvailable >= 17000 MiB and no `lineage-build`; watchdog kills the
`perplexity` container when MemAvailable < `WD_MIN_AVAIL` (2500) or free
blocks of order >= 4 in `/proc/buddyinfo` (DMA32 + Normal) <
`WD_MIN_ORDER4` (256), and logs both every minute. Thresholds are guesses:
the buddyinfo numbers at the moment of failure were never captured (that
watchdog was added after the second stop). Launch it with Bash
`run_in_background` (tracked), not `setsid nohup`.

- 07:43 try 1: GPU container failed to start: `nvidia-container-cli:
  ldcache error: process /sbin/ldconfig terminated with signal 9` (exit
  125), with 17.5 GiB available. Intermittent: 1 of 3 later test
  containers hit it too, no OOM in dmesg or cgroup. Cause unknown; the
  runner's retry covers it.
- 07:51 try 2: base arm (Q8_0, -ngl 44, f16 KV, 4096) loaded and ran. The
  container held **15.8 GiB** (preflight estimates ~9.8 GiB host + ~13.7
  GiB total), MemAvailable ~1.9 GiB. From ~08:00:18 the VM logged order-4
  `GFP_NOFS` page allocation failures in 9p reads (`claude`, `ls`); this
  container got ENOMEM reading files. I killed the runner and the
  container at ~08:01 (3 failures logged); Docker stayed up, MemAvailable
  back to 18 GiB. Same signature as the 2026-12-20 crash, caught earlier.
- Logs: `context/bench/verify-b13499/kld-try3.log` (the real run),
  `kld-try4.log` (a duplicate runner I started by mistake and killed
  within 2 min; it never reached a container), `.kld-logs/20261221T074342Z/`.
  Lesson: `pstree` is not installed; use `pgrep -af` to check the runner.
- No KLD numbers on b13499 yet. Baseline to compare against:
  decisions.md 2026-10-31 (evening).

## Research done this session

Everything is in **`context/research/community-2026-12-21.md`** (rounds 1-3,
full detail, links, verdicts, an 8-item "What changes for us" list). The
design note's community table got summary rows, a pointer to that file,
all "not read yet" markers cleared, and refreshed access notes.

Key facts:
- **#35260 closed, not a bug**: the DFlash acceptance cliff only appears
  when the model echoes text > 2048 tokens back (drafter window). Design
  note corrected.
- **#35283 (open)** is the upstream fix for unparsed ` to=TOOL` tool calls
  (#35250); #35279 and #35302 were folded into it. Reported regression in
  it: `tool_choice: "required"` at effort high loops on `to=commentary`.
  Keep `forge_atem_rescue` until it lands and is re-tested.
- `--reasoning-budget` is a no-op for Glimmer on b13499; reasoning cannot
  be disabled (#35211, NOT_PLANNED).
- **#35292 (open)**: prompts < ~2048 tokens lose the live cache on SWA
  models (4090, Glimmer). Our agent prompts are larger; check short prose
  turns.
- **#35332 (open)**: per-dialect effort levels; `none` may become HTTP 400.
- `LLAMA_DFLASH_DEV`: checked in b13499 source, device path is already the
  default; our logs say "device buffer".
- `is sameas false` template error is LM Studio's engine; b13499 parses it,
  but the `defer_loading` branch is untested.
- Releases at b13563; b13500-b13562 touch no Glimmer parser code (vision
  fixes #35195/#35170, CUDA FA/MMQ changes).
- Quality: WonderRico SWE-verified (Basalt) Glimmer high 82 = xhigh 82 at
  0.7x time; ties Qwen3.8-27B xhigh in ~1/5 the time. Supports effort high.
- uc-muse: test `--lora` over the official INT4 rather than baked
  uncensored quants: g3ortega rank-2 LoRA and AtomicChat rank-1
  `Muse-Glimmer-1.5-30B-Uncensored-LoRA.gguf` (8 MiB); use AtomicChat's
  repo, not the aimlapi re-upload. **Do not let an agent read the
  JakeATX/freeweights README (reported prompt injection aimed at Claude).**
- vLLM #76050 / SGLang draft-KV padding (KurodaTech post): vLLM/SGLang
  only; our drafter costs <= ~0.5 GiB beyond its weights.

## Files changed this session (all uncommitted)

- `context/research/community-2026-12-21.md` (new)
- `context/design/muse-glimmer-1.5.md` (table rows, #35260 row, access
  notes, thread markers)
- `context/bench/muse-2026-12-19/helpers/kld-b13499.sh` (gate, watchdog)
- `context/bench/verify-b13499/kld-try3.log`, `kld-try4.log` (new)
- this file

## Next steps

1. Get the operator's answer on `min_free_kbytes` + compaction. If yes:
   apply, compact, start the runner (tracked background), watch the `wd:`
   lines; record buddyinfo at any WATCHDOG kill. If the base arm still
   squeezes, lower its host share (more `--base-ngl` if VRAM allows at
   4096 f16, measured first). Compare each arm with decisions.md
   2026-10-31 (evening); within 1 SE passes. Then `.env`
   `LLAMA_TAG=server-cuda-b13499`, stamp versions.lock, decisions.md entry.
2. Capacity sweep 128K/160K/200K on b13499 (session 6 step 2).
3. Research follow-ups from the research file: #35292 short-prompt check,
   `defer_loading` probe shape, uc-muse LoRA test (KLD vs plain INT4,
   refusals, DFlash acceptance), watch #35283 / #35332.
4. Session-4 leftovers (session 6 step 3).
5. Commit when the operator asks.

---

# Handoff — 2026-12-20 session 6: Muse finished, Qwen b13499 checked, CACHE_RAM 4096; KLD crashed Docker, re-run pending

Read this, then session 5 below. Nothing is committed. `.env` changed this
session: `CACHE_RAM=4096` (with a comment); still anthropic mode,
`LLAMA_TAG=server-cuda-b12019`.

## Live state

- Nothing of ours is running: no llama, no forge, no KLD runner. The Docker
  VM rebooted at 14:55 UTC (see "KLD attempt" below); every other project's
  containers restarted with it.
- `helpers/kld-b13499.sh` (in `context/bench/muse-2026-12-19/helpers/`) is the
  KLD runner: waits for RAM, then prose then code, 6 tries per pass. Its RAM
  gate is still `>= 14200` MiB, too low (see below). Not running.

## Open decision (operator was asked; no answer yet)

How to re-run the KLD on b13499 after the crash:
- **A (recommended): raise the runner's gate to ~17,000 MiB available and
  require no `lineage-build` container**, models stay on the 9p mount
  (`--models2 //d/llm-models`). This matches the 2026-10-31 run that passed
  (16.6 GiB free, same mount).
- **B: A plus copy the three missing GGUFs to the `llm-models-ext4` volume**
  (Q8_0 28.6 GB, Uncensored Q4_K_M ~16 GB, GSQ IQ3_S ~12 GB; UD-Q4_K_XL is
  already there; 595 GB free) to avoid 9p reads. The operator was hesitant
  about copying. kld-run passes `--models2` straight to `docker -v`, so a
  volume name should mount, but preflight reads n_vocab from the GGUF via
  `kld_budget.py`; check how it resolves the path before relying on it.
Do not start either without the operator's go-ahead: the last attempt took
down every container on the box.

## KLD attempt took Docker down (14:46 UTC)

- Try 1 (13:01, 14:19): prose preflight refused (12.5 GiB, build resumed);
  code base load failed `read error: Cannot allocate memory` (9p). Logs
  `context/bench/verify-b13499/kld-try1.log`.
- Try 2 (14:33, lineage-build gone): preflight ok, 14,887 MiB available vs
  ~13,659 wanted (~1.2 GiB margin on a 22 GiB VM). Q8_0 base loaded over 9p
  in 5.3 min, chunk 1 started 14:47.
- From 14:39 the VM logged order-4 `page allocation failure` in 9p reads
  (`p9_client_read`; `claude`/`gh` in this container). 14:46:11 dockerd
  stopped answering `/_ping`; 14:46:41 all event streams EOF; KLD container
  lost 14:47:30 (exit 125, no logits); Docker Desktop backend exited 14:54;
  VM rebooted 14:55. No OOM kill logged, so the killer is unproven, but the
  base arm is the most likely trigger.
- Logs: `.kld-logs/20261220T143327Z/`, `context/bench/verify-b13499/kld.log`,
  Docker `%LOCALAPPDATA%\Docker\log\vm\init.log.20261220-165627.025`,
  `host\com.docker.backend.exe.log.20261220-165716.911`.

## Done this session

- **Muse speed sweep re-run** with the fixed bench.py: 0 rows excluded;
  `template_prefix_tokens()` Muse 137, Qwen 3; Muse decode 98-217 tok/s on
  256-token answers vs coding 74-96; prefill 16K 3020-3070 vs 2280-2320.
  `quality/muse.bench2.txt`.
- **Muse vs coding written up** (design note "Quality and speed against
  `coding`", checklist, docs/modes.md). **REASONING_EFFORT stays `high`
  (operator decision).** On the grid xhigh was 70/80: one run spent the
  6000-token cap reasoning and returned nothing, one real failure; medium
  ties high at 40% of the time but the task saturates. Design note corrected
  (Meta recommends high or xhigh, not high alone).
- **Qwen b13499 server checks** (`context/bench/verify-b13499/`,
  `helpers/qwen-verify.sh`; upgrade note "Server checks"): `rs_replay =
  true`; recurrent memory 166.6 MiB vs 748.1 (#31669); `max`/`minimal`
  effort -> 400 (#32332), unknown string still 500 from the template;
  `/metrics` 29 series; named `tool_choice` + empty-string param OK; smoke
  11/11; template_probe 14/15 (known late-system refusal); capture tapes 35
  completions, 5 real calls, 0 stranded (small synthetic tapes).
- **CACHE_RAM 2048 -> 4096 (operator approved).** With two sessions on one
  slot, 2048 held one prompt past ~7K tokens, so every switch re-prefilled
  (b12019 and b13499 alike, not a regression). At 4096 the probe reused every
  turn to 24K, 0 re-prefills, 2.6 vs ~6 min; llama RSS 5.6 GiB. `.env`
  comment, docs/troubleshooting.md, upgrade note.
- Killed three leaked headless Chromes (25.8 h, no CDP clients) from a
  another project's scratch script and deleted their 23 `cdp-*` profiles (899 MB),
  at the operator's request.

## Next steps

1. Get the operator's answer on the KLD re-run (A or B above), set the
   runner's gate, run it. Compare each arm with decisions.md 2026-10-31
   (evening): within 1 SE passes. Record a decisions.md entry; if it passes,
   `.env` `LLAMA_TAG=server-cuda-b13499`, stamp versions.lock
   `llama_image`/forge, update docs numbers.
2. Capacity sweep 128K/160K/200K on b13499 (`capacity-probe.sh --bench
   prefill`, read each with `vram_idle_mib`); expect headroom from the
   ~580 MiB recurrent saving.
3. Session-4 leftovers: deep prefix-reuse > 50K on Muse, `name.name` /
   #35250 tool shapes, vision after a >= b13515 image, OPEN-WORK, uc-muse
   question, ext4 volume / worktree cleanup.
4. Commit when the operator asks (nothing committed across sessions 1-6).

---

# Handoff — 2026-12-20 session 5: midnight fixed, muse.env final, Qwen greedy done, quality batch running

Read this, then session 4 below. Nothing is committed. `.env` changed only by
one new empty key (`SPEC_DRAFT_SAMPLING=`); still anthropic mode,
`LLAMA_TAG=server-cuda-b12019`.

## Live state at hand-off (10:08 UTC)

- `helpers/muse-quality.sh` **finished** (`QUALITY DONE 10:14`; log
  `context/bench/muse-2026-12-19/quality.log`, raw in `.../quality/`).
- `instantcoffee-llama` is up in **coding** mode on b13499, port 18080 (the
  batch leaves it there). forge stopped. `lineage-build` still compiles on and
  off.

## Done this session

- **Midnight date: option 1, verified.** Compose `--chat-template-kwargs` now
  carries `"current_date": ""` (with a comment). `/apply-template` after the
  restart: no date line by default; request `current_date` puts one back;
  request `reasoning_effort` still overrides the server's. No Qwen template
  reads `current_date`. Record: design note's plan section.
- **New mode key `SPEC_DRAFT_SAMPLING`** (compose `--spec-draft-sampling`,
  gated on non-empty; `.env` + five Qwen modes declare it empty).
- **`modes/muse.env` final:** draft-dflash, n-max 6, p-min 0, probabilistic,
  drafter repo/file set, 256K with measured comments, PROVISIONAL gone. Live:
  6 drafted per step, acceptance 0.52, 108 tok/s.
- docs/modes.md Muse table/bullets updated (window, spec, `none` = xhigh, no
  date line).
- **Qwen greedy re-verify done** (`context/bench/greedy-b13499/`; recorded in
  `context/upgrade-llama-b13499-2026-12-19.md` "Measured on b13499"):
  b12019 vs b13499 5/8 identical with spec off and on (prompts 2, 5, 8, near-tie
  words); spec off vs on within one build also 5/8; 32K vs 96K 8/8. Spec-on
  decode b13499 +5-11% on 7/8 prompts; draft-mtp acceptance 0.692 vs 0.730.
  **96K spec-on anomaly did NOT reproduce** on either build from ext4
  (b12019 52-104 tok/s, 23.3 GB nvsmi). KLD decides drift vs damage.
- **Muse quality (b13499, drafter on, 256K)**, `quality/muse.*.txt`:
  bench_quality --repeat 2: low 79/80 (47 s), medium 80/80 (116 s), high
  80/80 (301 s), xhigh 70/80 + 1 empty (401 s). bench_tools: grammar ratio
  0.84-0.89 at 40-100 tools. Needle 250K PASS both ends, over-window 400
  clean, nvsmi 21.0 GiB, hole warnings 0.
- **coding quality (b13499, same --repeat 2)**, `quality/coding.quality.txt`:
  none 80/80 (80 s, LOC 645), low 80/80 (218 s), medium 80/80 (386 s),
  xhigh 75/80 (759 s). So Muse medium (80/80, 116 s) and low (79/80, 47 s)
  match coding's pass rate in roughly a third of coding's time at equal
  effort; both models lose points at xhigh. coding bench_tools grammar ratio
  0.68-0.87 (Muse 0.84-0.89). coding bench --full ran with the fixed bench.py:
  0 rows excluded (Qwen's template has no fixed preamble; cache_n 0).
- **bench.py bug fixed (test first):** every Muse row was "CACHED (excluded)"
  because the template's fixed system preamble is always reused. Now cached
  only when `cache_n` > the template's own prefix (`template_prefix_tokens()`,
  via /apply-template + /tokenize). `scripts/test_bench.py` failed before,
  passes after; added to CI run list and compile list. The coding arm uses the
  fixed script; **the Muse bench --full must be re-run.**
- Tests: test_mode_switch 18/18, other CI suites pass. `test_capture_proxy`
  failed 1/61 once ("failure is on the tape too"), 3/3 on rerun: pre-existing
  race (502 before tape write), unrelated, not fixed.

## Next steps, in order

1. When `QUALITY DONE`: compare coding vs muse quality/tools; re-run Muse
   speed: `WITH_OVERRIDES="LLAMA_TAG=server-cuda-b13499" helpers/up_llama.sh muse`
   then `LLAMA_URL=http://host.docker.internal:18080 MODEL_ALIAS=muse-glimmer-1.5-30b
   python3 scripts/bench.py --full --repeat 2`. Sanity-check that
   `template_prefix_tokens()` returns a plausible count on both models.
   Decide REASONING_EFFORT for muse (medium ties high at 40% of the time;
   the operator may prefer Meta's `high`: record numbers, state the choice).
   Write results into the design note + docs/modes.md.
2. Qwen re-verify rest: restart coding b13499 with `LLAMA_LOG_VERBOSITY=5` and
   read `rs_replay`, recurrent memory, memory breakdown (the greedy logs were
   verbosity 3); bad `reasoning_effort` -> 400; `/metrics`; checkpoints;
   tool-call capture + `stranded_tool_calls.py`; capacity 96/128/192K.
3. **KLD re-baseline** on b13499: the command is in `context/archive/HANDOFF.md` §2
   (prose + code passes, `--models2 //d/llm-models`, base Q8_0 -ngl 44), with
   `LLAMA_TAG=server-cuda-b13499` exported. Preflight needs ~13.7 GiB host RAM
   free (box had ~10 GiB available with lineage-build running): stop llama
   first, drop VM caches, launch with `setsid nohup`. Compare against
   decisions.md 2026-10-31 (evening). If within 1 SE: set `.env`
   `LLAMA_TAG=server-cuda-b13499`, stamp versions.lock llama/forge.
4. Session-4 steps 4-5 (deep prefix-reuse > 50K, `name.name` / #35250 tool
   shapes, vision after >= b13515 image, decisions.md entry, OPEN-WORK,
   uc-muse question, ext4 volume / worktree cleanup).

---

# Handoff — 2026-12-20 session 4: DFlash settled, community research recorded

Read this, then sessions 3, 2 and 1 below. Nothing is committed; `.env`
untouched (still anthropic mode, `LLAMA_TAG=server-cuda-b12019`). The record
for everything Muse is `context/design/muse-glimmer-1.5.md`: it now holds all
measurements, the community findings (with source links and how to reach
Reddit / xitter / HN / GitHub from this container), the midnight plan and the
checklist. Read it before doing anything.

## Live state at hand-off

- `instantcoffee-llama` UP in muse mode on host port 18080 (b13499, 256K,
  q8_0, DFlash n9 probabilistic: the last arm of batch 3). forge is stopped.
  Stop with `docker stop instantcoffee-llama` if the GPU is needed.
- **The card is an RTX 4090**, not a 3090 (llama's memory breakdown:
  `CUDA0 (RTX 4090) 24563 MiB`). Older notes in this file said 3090; compare
  against 4090 community data.
- `lineage-build` (another session's authorised build) compiles on and off:
  load swings 6-35. Compare arms only within interleaved rounds.

## Done this session

- **DFlash decided** (temp 1.0, `spec_reuse_probe.py --sessions 2 --turns 8`,
  `agg.py` token-weighted, interleaved rounds):
  - batch 2 re-run (`dflash-t1-quiet/`, round 1 quiet): no spec 46.5, n9
    greedy 102.6, n11 105.6, **n9 probabilistic 117.0** (acceptance 0.338).
  - batch 3 (`dflash-t1-b3/`): **n6 probabilistic 122.9 mean** (0.489) beat
    n5 106.4, n7 117.7, n9 107.1; p-min 0.75 72.2 (it does act under
    probabilistic sampling); ngram-mod 12/4/32 115.5; drafter KV q4_0 112.4
    (saves only ~150 MiB).
  - **Choice: `SPEC_TYPE=draft-dflash`, `SPEC_DRAFT_N_MAX=6`,
    `--spec-draft-sampling probabilistic`, p-min 0, drafter KV default,
    `DRAFT_GGUF_FILE=dflash-Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf`.**
  - `draft-dflash` and `draft-dflash2` are one implementation at b13499 (both
    log `adding speculative implementation 'draft-dflash2'`).
  - Prefix-reuse hole warning: 0 in every run of batches 1-3.
- **No-spec decode** 46.5-47.2 tok/s on a quiet box: the old "below 48" gap
  was box load.
- **Midnight date: a likely one-line fix found.** Our GGUF's template
  (dumped to `context/bench/muse-2026-12-19/muse-1.5-int4-template.jinja`,
  lines 5 and 196-197) reads `current_date` as a variable with
  `default(strftime_now(...))` and no `true` flag, so passing
  `"current_date": ""` drops the date line. NOT yet verified on the server.
- `scripts/bench_quality.py`: family-aware levels (Muse: low/medium/high/
  xhigh; refuses `none`, which renders xhigh on Muse; Qwen grid unchanged).
  `py_compile` OK, `--control` passes.
- Helpers added: `helpers/dflash-batch3.sh`, `helpers/qwen-greedy.sh` (NOT
  run yet; empties `instantcoffee-slot-cache` before the first b13499 Qwen
  arm), `dflash-batch2.sh` takes `R=` for its output dir. In batch scripts,
  pass ngram-mod and drafter-KV settings through compose's env vars
  (`SPEC_NGRAM_MOD_N_*`, `SPEC_DRAFT_CACHE_TYPE_K/V`), not
  `LLAMA_EXTRA_FLAGS`: `.env` sets ngram-mod 12/64/32, which would otherwise
  apply silently and duplicate the flags.
- Research (Reddit, HN, xitter, GitHub, doug.sh and its sources, Meta and
  Unsloth docs) recorded in the design note's table and Sources section.
  Upstream items to watch: #35283 (token-aware Muse parser, fixes #35250
  unparsed tool calls; `forge_atem_rescue` already covers that shape),
  #35191 (`none` -> low), #35154 (SWA cache types), #35260 (drafter 2K-window
  acceptance cliff, no fix), #31802.

## Next steps, in order

1. **Midnight check** on the running server: `POST /apply-template` with and
   without `chat_template_kwargs: {"current_date": ""}` and with a fixed date;
   confirm the `Current date:` line goes away / changes, and whether a
   request-level kwarg merges over a server-level one. Then pick option 1
   (server-wide `"current_date": ""` in compose line 108's
   `--chat-template-kwargs`; check Qwen templates ignore it) or option 2
   (forge pins a date) per the design note, implement, test.
2. **modes/muse.env**: set the DFlash choice above (SPEC_TYPE, N_MAX 6,
   DRAFT_GGUF_FILE, DRAFT_MODEL_REPO=meta-models/Muse-Glimmer-1.5-30B-GGUF,
   probabilistic sampling — check how LLAMA_EXTRA_FLAGS is composed so `-n
   8192 --load-mode none` is kept), rewrite the "No speculative decoding"
   comment with the measured numbers, choose CTX_SIZE (256K fits drafter with
   ~3 GiB spare; 512K + drafter reportedly fits only with mmproj off-GPU) and
   drop PROVISIONAL. Then `scripts/test_mode_switch.py` and the 16 offline
   suites.
3. **Qwen re-verify**: `nohup context/bench/muse-2026-12-19/helpers/qwen-greedy.sh
   > context/bench/greedy-b13499/run-qwen.log 2>&1 &` (b12019 spec-on 32K,
   b13499 spec-off/on 32K, the 96K spec-on anomaly on both builds), then the
   rest of session-1 step 2 (tool-call capture + `stranded_tool_calls.py`,
   checkpoints, capacity 96/128/192K, KLD).
4. **Muse quality**: bench --full, bench_tools, bench_quality vs `coding`
   (levels low/medium/high/xhigh), ctx_needle at the chosen window with the
   drafter on; deep prefix-reuse run (> 50K); check `name.name` tool calls and
   the #35250 shape in the capture tape.
5. Session-1 steps 5-7 (vision after a >= b13515 image, records:
   decisions.md, versions.lock llama/forge bump, docs numbers, OPEN-WORK;
   uc-muse question), then session-2 step 6 (ext4 volume, worktree cleanup).

---

# Handoff — 2026-12-20 session 3: temp-1.0 DFlash batch running

Read this, then session 2 and session 1 below. Nothing is committed; `.env`
untouched.

## State at hand-off

- **dflash-batch2.sh was RUNNING** (started 21:59 UTC; round 2 at arm
  dflash-n11-r2 at 22:32; ~15 min left: dflash2-n9-r2, dflash-n9-r2,
  nospec-r2). Log `context/bench/muse-2026-12-19/dflash-batch2.log`, raw in
  `dflash-t1/`. If it ended with `BATCH2 DONE`, aggregate with
  `python3 context/bench/muse-2026-12-19/helpers/agg.py context/bench/muse-2026-12-19/dflash-t1/*.jsonl`.
  If it died, re-run only the missing r2 arms.
- Round 1 (temp 1.0, s2, 16 turns; per-run summary, first/second half tok/s):
  nospec 40.4/44.8; dflash n9 114.0/134.7; dflash2 n9 118.3/134.6;
  dflash n11 126.1/149.1; dflash n9 probabilistic 124.7/140.1.
  r2 n9prob 129.2/143.7. Holes warnings 0 in every arm so far. Use agg.py
  (token-weighted + acceptance) for the decision, not these halves.
- `up_llama.sh` fixed: under VM memory pressure `docker compose up
  --force-recreate` twice exited after "Recreated" without starting the
  container (left it `Created`, temp-named). Now: 300 s timeout, compose output
  to `$UP_LOG` (batch writes `<arm>.compose.log`), and `docker start` on a
  `created` container. Helpers had lost +x; restored.
- Memory: VM ~125 MiB free, swap 33/39 GiB, load 35-52. `lineage-build`
  (another session's authorised build, 7.9/8 GiB cap) is the main user. `/free`
  found nothing abandoned (all sessions active <1 h). 9p reads intermittently
  return ENOMEM; retry.
- Dedicated-VRAM counter reads ~20.8 GiB even for nospec: it includes other
  Windows GPU users. Use llama's `memory breakdown` line (nospec self 16633 MiB
  = model 14225 + ctx 1823 + compute 583) instead.
- **versions.lock**: added `muse_*` keys (repo, three files' size + sha256,
  `muse_files_note`). `llama_image`/`forge_version` NOT bumped yet — that waits
  for the Qwen re-verify (session-2 step 3).

## Next

Session-2 "Next steps" 2-6 still stand, starting with step 2 (pick SPEC
settings from batch 2, set modes/muse.env, drop PROVISIONAL).

---

# Handoff — 2026-12-19 session 2: Muse measurements under way

Read this section first, then the session-1 handoff below (task, plan, settled
facts). Nothing is committed. The operator's `.env` was NOT touched (still
anthropic mode, `LLAMA_TAG=server-cuda-b12019`).

## Live state at hand-off

- `instantcoffee-llama` is UP in **muse** mode (b13499, 256K, q8_0, last arm of
  batch 1 = dflash2-n9) on host port **18080**; `instantcoffee-forge` (0.11.1)
  on **18081**. Stop with `docker stop instantcoffee-llama instantcoffee-forge`
  if the GPU is needed for anything else.
- **Host port 8080 is taken by another session's Windows service** (a game-hook
  HTTP server, not ours). All runs here use 18080/18081; don't fight it.
- Models are served from an **ext4 Docker volume `llm-models-ext4`** (Muse,
  dflash drafter, INT4 mmproj, Qwen UD-Q4_K_XL; all four sha256-verified equal
  to the recorded hashes). Load 35 s vs ~7 min over 9p, and 9p loads hit
  intermittent `read error: Cannot allocate memory`. Only used through a compose
  override; the repo's compose/.env still point at `//c/llm-models`.
- The other sessions' headless swiftshader Chrome keeps load at 25-29 on 16
  CPUs. Single readings are noisy (one identical temp-0 request, same
  drafted/accepted counts, ran at 45 and 85 tok/s). Decide comparisons on
  interleaved repeats, not one run.

## Helpers (durable copies, use these)

`context/bench/muse-2026-12-19/helpers/`:
- `withmode.sh <mode> <cmd>` — exports a mode file + `WITH_OVERRIDES="K=V ..."`,
  ports 18080/18081, ext4 override via COMPOSE_FILE. Multi-word values use `|`
  for spaces (only LLAMA_EXTRA_FLAGS is unfolded).
- `up_llama.sh <mode>` — drop VM caches, recreate llama only, wait for health,
  retry on load failure.
- `greedy_diff.py run <url> <out.json> [max_tokens]` / `diff a.json b.json` —
  the 8 fixed temp-0 prompts.
- `agg.py *.jsonl` — token-weighted decode + acceptance for spec_reuse_probe runs.
- `dflash-batch.sh` (batch 1, done), `dflash-batch2.sh` (batch 2, NOT run;
  its probabilistic-sampling override bug is fixed and verified to render).

Probes run straight from this container: `LLAMA_URL=http://host.docker.internal:18080
FORGE_URL=http://host.docker.internal:18081 MODEL_ALIAS=muse-glimmer-1.5-30b
CTX_SIZE=262144 OBSERVE_URL= python3 scripts/<probe>.py`.

## Measured this session (raw in `context/bench/muse-2026-12-19/`)

- **Smoke**: 10/11; the one fail was CTX_SIZE not exported (re-run with it).
- **Template probe**: all 15 shapes render on llama and forge; 0 refused.
- **Effort hazard**: top-level `reasoning_effort:"none"` renders
  `Reasoning strength: 512` = **xhigh** (template default), top-level `low`
  renders 8, kwargs work. So any "none" probe means MAX effort on Muse.
  `scripts/ctx_needle.py` now reads `NEEDLE_REASONING_EFFORT` (default none) and
  `NEEDLE_MAX_TOKENS` (default 128) — the only repo code change this session.
  `bench_quality.py`'s `none` level has the same issue on Muse: don't use it.
- **Window** (needle at both ends, effort low, 1024 cap):
  | CTX | KV (global+SWA) | VRAM dedicated (floor ~1846) | prefill | decode @ depth |
  | 256K | 1768 + 52 MiB | 19.1-19.2 GiB | 1918 tok/s (255K prompt, 133 s) | 22.3 |
  | 512K | 3536 + 52 MiB | 21.4-21.5 GiB | 1416 tok/s (515K prompt, 364 s) | 17.1 |
  Over-window control refused cleanly (HTTP 400 exceed_context_size_error).
  Drafter at 256K adds ~1.8-2.3 GiB (20.96-21.42 GiB). 512K + drafter + mmproj
  will not fit; 256K + drafter fits with ~3 GiB spare (mmproj 1.66 GB file —
  measure). Not yet tried: 384K, q4_0 KV.
- **Decode no-spec** 38-39 tok/s at 256K — below doug.sh's 48 on a 3090.
  Unexplained; check at CTX 32K (compute buffer) and when the box is quiet.
- **DFlash batch 1** (temp 0, spec_reuse_probe 8 turns, s1 and s2; `dflash/summary.txt`):
  | arm | s1 | s2 | accept |
  | nospec | 37.7 | 39.5 | - |
  | dflash n15 | 96.0 | 73.8 | 0.25 |
  | dflash2 n15 | 107.8 | 108.7 | 0.25 |
  | dflash n9 | 128.1 | 113.6 | 0.38-0.42 |
  | dflash2 n9 | 99.4 | 99.2 | 0.38-0.42 |
  dflash and dflash2 at the same n produce the same tokens and acceptance, so
  their speed gap is box noise. n9 > n15 on acceptance. **Prefix-reuse hole
  warning ("process() did not run on every prefill ubatch") = 0 in every arm**,
  and s2 is not systematically slower than s1: hole not reproduced on this
  workload (depth only ~25K; a deeper/longer run is still worth one try).
  Acceptance is low (~17%) on long reasoning turns, high on short answers.
  Spec is NOT exactly greedy-lossless: n9 and n15 outputs differ in length.
- **Qwen engine diff, partial** (`context/bench/greedy-b13499/`): b12019
  spec-off at 96K == 32K, 8/8 identical across two loads, so 32K is a valid
  basis. Remaining arms not run: b12019 spec-on, b13499 spec-off/on (all 32K).
- **Open anomaly**: Qwen `coding` at 96K with spec ON on b12019 ran at 0.24
  tok/s (prompt 1.7 tok/s, GPU 99%, dedicated 23.1 GiB). First read as WDDM
  spill, but "shared usage" also counts pinned host buffers (1.5 GiB on an
  uncrowded Muse load), so not proven. Oct 31 the same config measured 23.2 GiB
  and was fast. Re-run it from ext4; if it reproduces, it affects the
  operator's production mode.

## Next steps, in order

1. `nohup context/bench/muse-2026-12-19/helpers/dflash-batch2.sh > context/bench/muse-2026-12-19/dflash-batch2.log 2>&1 &`
   (temp 1.0, s2, two rounds in reversed order: nospec, dflash n9, dflash2 n9,
   dflash n11, dflash n9 probabilistic; ~60-70 min). Aggregate with `agg.py
   context/bench/muse-2026-12-19/dflash-t1/*.jsonl`; compare per round pair.
2. Pick SPEC_TYPE / n-max / sampling; VRAM with drafter (+ mmproj) at the chosen
   window; choose CTX_SIZE (256K is the likely default: fits drafter, prefill of
   a full window already 2+ min). Set `modes/muse.env` and drop PROVISIONAL.
3. Qwen re-verify (session-1 step 2): finish the greedy arms with
   `WITH_OVERRIDES="LLAMA_TAG=server-cuda-<tag> CTX_SIZE=32768 DRY_PENALTY_LAST_N=32768 [SPEC_TYPE=]" up_llama.sh coding`
   then `greedy_diff.py run ... <tag>-spec<on|off>-32k.json`; the 96K spec-on
   anomaly; tool-call/think capture; checkpoints; capacity 96/128/192K; KLD.
   Note capacity-probe.sh rewrites `.env` and checks it against HEAD — `.env`
   is modified, so it will refuse; measure manually with the helpers.
4. Muse quality: bench --full, bench_tools, bench_quality vs `coding` (efforts
   low/medium/high/xhigh, never `none`), ctx needle at the chosen window.
5. Then session-1 steps 4-7 (date roll-over, vision after a >= b13514 image —
   none on ghcr yet, releases are at b13525 — records, uc-muse question).
6. Afterwards: decide whether to keep `llm-models-ext4` (37 GB) or `docker
   volume rm` it; remove `.claude/worktrees/agent-ac7fa282012fa2e6a`.

---

# Handoff — 2026-12-19: Muse Glimmer 1.5 mode + llama b13499 + forge 0.11.1

Start here for this workstream. `context/archive/HANDOFF.md` (part 22) is the older
Qwen history and still holds for everything not mentioned below.

## The task (operator-approved plan, 2026-12-19)

1. Upgrade everything to newest: llama.cpp b12019 -> b13499, forge 0.10.0 ->
   0.11.1. Re-verify the Qwen modes on it. Qwen modes stay; nothing about them
   changes except the engine.
2. Add a new local mode `muse` (Meta Muse Glimmer 1.5 30B) alongside them.
3. Measure it properly (window, speed, quality vs `coding`, effort level,
   DFlash), record it, and document it.

The operator authorised the whole plan; execute it without check-ins. Commit
only when asked (nothing is committed yet). Research on GitHub is welcome
whenever it helps (e.g. scouting settings).

## State: everything below is UNCOMMITTED in the working tree

`git status` shows it all. Done and verified offline:

- **Mode plumbing.** `modes/muse.env` (new). 14 model-family keys appended to
  all five Qwen mode files with their pre-existing `.env` values (MODEL_ALIAS,
  PI_MODEL_NAME, PI_MODEL_INPUT, MMPROJ_FILE, CACHE_TYPE_K/V, SPEC_TYPE,
  SPEC_DRAFT_N_MAX/N_MIN/P_MIN, DRAFT_MODEL_REPO, DRAFT_GGUF_FILE,
  SPEC_DRAFT_NGL, CTX_CHECKPOINTS). All six local modes declare 35 identical
  keys. `.env` gained PI_MODEL_NAME / PI_MODEL_INPUT.
- `docker-compose.yml`: `${MMPROJ_FILE:+--mmproj ...}` + a note that the
  chat-template kwargs are shared (Muse reads `reasoning_effort`, ignores
  `preserve_thinking`; verified in the GGUF template).
- `scripts/pi-local.sh`: model name/input from PI_MODEL_NAME / PI_MODEL_INPUT,
  refuses `image` without MMPROJ_FILE. `scripts/mode.sh`: rewrites pi config on
  model-identity change, not only window/backend.
- `scripts/test_mode_switch.py`: 2 new tests; 18/18 pass.
- `scripts/stranded_tool_calls.py` + tests: ATEM markup; 17/17 pass.
- `scripts/gguf_probe.py`: context_length, sliding_window, head_count_kv,
  ATEM / preserve_thinking / current_date markers, dflash/projector metadata.
- `scripts/template_probe.py`: cases for effort xhigh/low/none, two tool calls
  in one turn, reasoning_content replay.
- `scripts/spec_reuse_probe.py` (new): multi-turn interleaved-session probe for
  the DFlash prefix-reuse hole. Added to Dockerfile.forge COPY and CI compile
  list. Not yet run.
- **forge 0.11.1 port** (done by a subagent, results re-verified by me):
  11 patches ported, `forge_merge_consecutive` and `forge_tool_schema` dropped
  (fixed upstream), new `patches/forge_atem_rescue.py`. Image
  `instantcoffee/proxy:0.11.1` built from the main tree: 204/204
  test_forge_patches pass; unpatched 0.11.1 66/130 (failures all in still-needed
  patches). Evidence per patch: `context/design/forge-0.11-port.md`.
  `.env` FORGE_VERSION=0.11.1. The agent's worktree
  `.claude/worktrees/agent-ac7fa282012fa2e6a` is merged in and can be removed
  (`git worktree remove`).
- All 16 offline test suites that CI runs pass locally (incl. team_solve 76).
- Docs: README, docs/modes.md (Muse section), docs/quants.md (Muse KV
  table), docs/reasoning.md (Muse section), docs/layout.md (patch list).
- Records: `context/upgrade-llama-b13499-2026-12-19.md` (the 1,498-commit
  survey with a 10-step re-verify checklist — follow it),
  `context/design/muse-glimmer-1.5.md` (research + measurement checklist).

Not yet done in files: `versions.lock` (llama_image, forge_version, muse_*
keys), `decisions.md` entry, `HANDOFF.md`/`OPEN-WORK.md` pointers, the
measured numbers in the design note and docs/modes.md (window is marked
PROVISIONAL at 256K).

## On disk / in Docker, ready

- Image `ghcr.io/ggml-org/llama.cpp:server-cuda-b13499`,
  `sha256:be3d4d956db624268f4d5cbe265b699a2b24c0c23e3fb24e578dcae5b06c89d5`.
  No b13500+ image exists yet (nightly cron); vision needs >= b13514.
- `C:\llm-models` (all hash-verified against the Hub LFS oid):
  - `Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf` 15686273440 B, sha256 ded20b3bb3e98b9872a53e6e4c59b4b2e4c77d793c9559ac5c534d415addeb91
  - `dflash-Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf` 1883980192 B, sha256 f60ab6dee1087d830cea161e8b9aa0190fe4e1dd857a78caa892aa2664f461d2
  - `mmproj-Muse-Glimmer-1.5-30B-INT4.gguf` 1664293760 B, sha256 7b7ccaf0d05732d42c6c41add16616086cffdf426c7c55b9460db82429da2827
  - unsloth `mmproj-Muse-Glimmer-1.5-30B-BF16.gguf` 3852786720 B, sha256 96ae317bb6741636efe642451abe709c223b6d435977b0ba3134e0483ad2f057
- forge images: `instantcoffee/proxy:0.11.1` (current), `:0.10.0` (rollback),
  `:0.11.1-unpatched` (test control; deletable).

## Next steps, in order

1. **Wipe the `slot-cache` volume** before the first b13499 start (#31669
   changed recurrent-state layout without a version bump; old slot files load
   wrong). `docker volume rm instantcoffee_slot-cache` (check exact name with
   `docker volume ls`).
2. **Qwen re-verify on b13499 + forge 0.11.1** per the brief's checklist 1-6:
   smoke, greedy diff vs b12019 (8 fixed prompts, spec on/off), tool-call +
   `<think>` extraction (token-aware parsing #29307; capture tape +
   stranded_tool_calls), checkpoints/slot restore, capacity at 96K/128K/192K
   with `vram_idle_mib`, KLD re-baseline (`kld-run.sh`, precedent in
   decisions.md 2026-10-31 evening). Then set `LLAMA_TAG=server-cuda-b13499` in
   `.env` and stamp versions.lock.
3. **Muse measurements** (checklist in the design note): smoke, template probe,
   capacity probe at q8_0 (and q4_0) to set CTX_SIZE, ctx_needle at the chosen
   window, bench --full / bench_tools / bench_quality vs `coding`, effort
   medium/high/xhigh, then DFlash arms (draft-dflash vs draft-dflash2; n-max
   9/11/15; greedy vs probabilistic draft sampling — udero found greedy
   faster) with `spec_reuse_probe.py` (`--sessions 1` control vs 2) BEFORE
   enabling it by default. Watch llama logs for "process() did not run on
   every prefill ubatch".
4. Midnight date roll-over cost (template writes `Current date`).
5. Vision tier after a >= b13514 nightly: needs a forge patch first — 0.11
   rejects non-text content at intake (`forge/core/codecs.py` `text_parts()`).
6. Records: decisions.md entry (supersedes the Aug Glimmer 1.0 rejection),
   versions.lock `muse_*` keys (hashes above), docs numbers, OPEN-WORK.
7. Operator never answered whether to add a `uc-muse` mode; ask again only
   when the rest is done (no validated decensored Muse GGUF exists yet).

## How to run things without touching the operator's `.env`

`.env` is in **anthropic** mode (`STACK_LAST_LOCAL_MODE=uc-coding`) and pi
reads it — do not switch it just to measure. Export a mode's keys instead;
compose and `env_get` both prefer the environment. Helper (was in the session
scratchpad, recreate it):

```bash
# withmode.sh <mode> <command...>   (WITH_OVERRIDES="K=V K2=V2" for extras)
while IFS= read -r l; do [[ "$l" =~ ^[[:space:]]*([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]] \
  && export "${BASH_REMATCH[1]}=${BASH_REMATCH[2]}"; done < modes/$1.env
export STACK_BACKEND=local; for kv in ${WITH_OVERRIDES:-}; do export "$kv"; done
shift; exec "$@"
```

e.g. `WITH_OVERRIDES="LLAMA_TAG=server-cuda-b13499" withmode.sh muse docker compose up -d llama forge`.
Start **llama and forge only**: the observe image compiles a native addon
(node-gyp/g++), which the no-compile rule forbids; run the smoke test with
`OBSERVE_URL=` empty so it skips the dashboard checks.

## Hazards seen this session

- `lineage-build` container was compiling (312% CPU, 7.5/8 GiB); Docker VM had
  ~1-2 GiB free at times. Check `free -h` before loading a model; if tight see
  CLAUDE.md "cannot allocate memory".
- Network is slow (0.4-0.7 MB/s measured on host and VM). Restarting a
  huggingface_hub download does NOT resume here (new `.incomplete` suffix).
- Reddit blocks curl/API; the browser MCP works after its JS challenge, and
  rate-limits (429) after ~10 threads.

## Key facts already established (don't re-derive)

- llama.cpp picks the **Muse Spark** parser for the 1.5 template (it contains
  `to=commentary`); reasoning is extracted with `--reasoning-format deepseek`;
  the tool grammar is lazy, so plain-text ATEM in a `to=user` message is
  forge's rescue job.
- `--reasoning-budget` is a no-op for Muse; only `-n` bounds output.
- Stock CUDA FA quants: q4_0/q8_0/f16/bf16/f8_e4m3 pairs (no q4_1). #35154
  (separate SWA cache types) and #35191 (thinking-off / tool_choice none) are
  open.
- DFlash prefix-reuse hole still warn-only at b13517 (`begin()` in
  common/speculative.cpp); new `swa_bound` path may limit it.
- unsloth UD-Q4_K_XL == Meta's INT4 tensor-for-tensor (types/shapes); no quant
  A/B needed.
- Community numbers (theirs): 3090 decode ~48 tok/s no drafter; single 3090
  524K fits at f16 KV without drafter, 1M OOM; drafter roughly doubles
  single-client decode on short prompts, loses on long prompts / >4 clients.
