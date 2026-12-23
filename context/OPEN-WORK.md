# Open work

Only what is not done, checked 2026-12-23 against llama.cpp b13597. Section numbers
are the old ones, because scripts and docs cite them. The evidence, the commands and
every closed section are in `archive/OPEN-WORK-2026-11.md`.

Before any long job, read "Running this stack without lagging the machine" below.

## Ranked

| § | Item | What is left |
| --- | --- | --- |
| - | RedHatAI's drafter for Qwen | Measured: out for the coding modes, small gain on `prose`. The operator decides on `prose`: `HANDOFF-redhat-drafter-2026-12-23.md`. |
| - | MTP draft-vocabulary trim | llama.cpp#29143 merged 2026-12-05, before b13597. Only `coding-128k` still drafts with MTP. Needs a trimmed head, and one that keeps the Chinese tokens (`THINK_LANG=zh`). |
| 000 | GSQ weights to C: | `coding-192k` still loads from the slow D: disk. It waited for room: the file is 12.1 GB and C: now has over 90 GB free. Its drafter is already on C:. Copy the file, then set `MODELS_DIR` in the mode. |
| 5 | Browser text through `bash` | `browser-guard.ts` fences the output of commands it recognises as a fetch (`curl`, `wget`, Python and Node fetch APIs). It is a pattern, so a fetch it does not recognise passes unfenced. |
| 0h | `SPEC_NGRAM_MAPK_SIZE_M` above 96 | No verdict: every 128K round on 2026-11-01 ran under load. Matters to `coding-128k` only, the one mode still on ngram-map-k. |
| 0i, 6a | 128K sweep and acceptance null | The same quiet run settles both. Use `--repeat`, not a longer prompt, to tighten the null (archive §6). `coding-128k` only. |
| 0j | Orchestrator mode | Never run end to end on a real task. Needs DeepSeek. |
| 3 | Rotation asymmetry at `n_ctx` 8192 | Research only, drives no setting. Score one rotation's full window and compare the same tokens in the adjacent rotation; run controls first, greedy output has changed since. |

Needs the operator: `FORGE_MERGE_ACROSS_TOOLS=1` at real depth (capture on for a
working session), and the four `s735f17` records on the capture tape, which are real
session data and must not be used or deleted without asking.

## Dormant: act only if it returns

- **0f, the CUDA abort of 2026-09-01.** Set `CUDA_LAUNCH_BLOCKING=1` for one run to get
  the real failure site.
- **0, the unattended `/loop`.** 50 iterations ran clean on 2026-11-01. Nothing wedged,
  so the recovery ladder is still unproven end to end.

## Upstream watch (checked 2026-12-23)

| Issue | State | Meaning here |
| --- | --- | --- |
| llama.cpp#25618 | open | Greedy output differs with and without speculation on quantized targets. The rule in `docs/benchmarking.md` stands until it closes. |
| llama.cpp#29172 | closed as not planned, 2026-11-14 | Collapse past ~150K tokens. Not seen here to 155K. Re-check at 190K if `coding-192k` feels slow on a quiet desktop. |

## Running this stack without lagging the machine

Learned expensively on 2026-08-24. `//d/llm-models` and `//d/llm-captures` are
9p binds of Windows drives, served by a process on the HOST against the same
physical disk Windows runs on. Heavy traffic there lags the host in a way
container CPU does not, and **none of it appears in `/proc/diskstats`** because
the mount is not a block device in here.

- **Use `--no-logits` unless per-token data will actually be read.**
  `--kl-divergence-base` writes `2*((n_vocab+1)/2)+4` uint16 per scored token —
  on this model's 248,320 vocabulary that is 496,648 bytes A TOKEN, or 2.0 GiB
  per 8192 chunk. §3d's D1 established that omitting it is byte-identical in the
  printed perplexity and ~10x faster.
- **Batch chunks into one pass.** Each pass re-reads the whole 17.5 GB GGUF
  (`--load-mode none` disables mmap, and it is not optional — without it
  demand-paging runs at 6.4 MB/s and is indistinguishable from a hang).
  `--skip-tokens` saves another load.
- **Do not drop the page cache.** I did it four times to make room for buffers
  that were never the binding constraint, and every subsequent model read came
  off the physical disk again. (That is about model-read-heavy passes. Out of
  memory with ENOMEM is different: there, dropping the Docker VM's cache first
  is the fix; see the global notes.)
- **Do not touch llama while a pass holds the card.** Restarting it mid-pass put
  two 17.5 GB reads in contention.
- **Do not launch long runs with `nohup … &` from a tool call.** They get reaped
  mid-run and leave an attached `docker run` orphaned — its stdout buffer fills
  with no reader and the container wedges holding VRAM. Use `setsid nohup … &`:
  a process in its own session (PPID 1) survives (HANDOFF part 18).
- **Container load average is a bad proxy.** The box has 16 cores. During the
  one complaint, the CPU was a `cc1plus` build, an `eslint` run and a node test
  suite in OTHER sessions.

The three f16 runs cost ~11 model loads (~280 GB read) and ~25 GB written. The
q8_0 run, after these lessons, cost 2 loads, ~35 GB, and zero bytes written.
