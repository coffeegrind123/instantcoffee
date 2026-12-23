# Handoff — RedHatAI's DFlash2 drafter for Qwen (2026-12-23)

> Finished 2026-12-23. The answer is under Results: incoai's drafter stays in every mode
> (operator), and the RedHat files are deleted.

Question: does RedHatAI's drafter beat incoai's, which the Qwen modes use now, by
enough to pay for its VRAM? Nothing has been downloaded or run. The operator asked
for this to be explored; changing a mode at the end is their decision.

To start: "read context/HANDOFF-redhat-drafter-2026-12-23.md and continue".

## Results

Step 2 (`bench/redhat-dflash2-b13597/vocab.txt`): the Q4_0 file's map holds 2,241 of
55,328 Chinese tokens. On Chinese technical text it covers 39-43% of the Chinese tokens
used, against 99.9% of all tokens in English and code. **Q4_0 is out for every mode with
`THINK_LANG=zh`**, which is all the coding ones. It stays a candidate for `prose` only.
The Q4_K_M has the full vocabulary and goes on to step 3, so that runs A B B A.

Step 3 (`coding-screen-*`), run A B B A. **The Q4_K_M fails the gate: it is out for the
coding modes too.**

| `coding` | incoai, runs 1 and 4 | RedHat Q4_K_M, runs 2 and 3 |
| --- | --- | --- |
| code, tok/s | 169.9, 150.5 | 146.9, 137.5 |
| code, accepted | 0.70 | 0.65 |
| Chinese prompt, tok/s | 144.5, 140.0 | 138.6, 132.5 |
| Chinese prompt, accepted | 0.61 | 0.57 |
| code after 89K tokens, tok/s | 91.4, 84.6 | 77.3, 84.5 |
| prose, two answers, tok/s | 78.6 83.1, 79.9 79.0 | 83.1 84.5, 84.0 81.2 |
| VRAM idle, highest MiB | 22,657-22,748, 22,990 | 22,810-22,894, 23,040 |

Speed moved about 11% between the two incoai runs, partly because a repo audit was running on the box
for some of them. Acceptance does not depend on load, repeats exactly, and is lower for
RedHat on both. Only 12-13% of the reasoning characters were Chinese under
`think-zh.md`, so the Chinese arm is mostly English and code: a weak test of Chinese.

Prose looked ~4% faster, so step 4 runs anyway, on `prose` with all three files. It picks
its own drafter, and the Q4_0 is still open there.

Step 4 (`prose-prose-*`), run A B C C B A, ten answers a run. **The Q4_K_M passes on
`prose`**: 11% faster in the first pair, 6% in the second.

| `prose` | tok/s, both runs | accepted | VRAM highest, MiB |
| --- | --- | --- | --- |
| incoai | 70.1, 74.7 | 0.22, 0.22 | 23,547, 23,626 |
| RedHat Q4_K_M | 78.0, 79.3 | 0.26, 0.24 | 23,773, 23,479 |
| RedHat Q4_0 | 34.8, 61.6 | 0.25, 0.25 | 24,028, 23,871 |

The Q4_0 drafts as well as the Q4_K_M but swings between 16 and 77 tok/s, most likely
because the card is nearly full. It is out everywhere.

Both prompts are short, so step 5 adds prose at 60K tokens deep, with incoai as control.

Steps 5 and 6 (`prose-soak-*`), one run each, both without a fault:

| `prose` | RedHat Q4_K_M | incoai |
| --- | --- | --- |
| prose on top of 60K tokens, tok/s | 50.6 | 49.1 |
| the same, accepted | 0.22 | 0.20 |
| soak (code and tools) under 35K / 35-75K / past 75K, tok/s | 96 / 76 / 65 | 112 / 83 / 74 |
| soak, accepted | 0.38 | 0.50 |
| VRAM highest, MiB | 23,794 | 24,108 |
| coding task | 32/80 | 21/80 |

The coding task fails on `prose` with either drafter, so it is the mode, not the file. The
80/80 baseline is `coding`'s. DRY at 0.8 is the likely cause; not tested.

**Outcome: every step is done.** RedHat's gain is 6-11% on prose with a short prompt and
3% at 60K tokens; it loses about 8-14% on code and tools. Recommendation: keep
incoai everywhere. The operator agreed, and `//c/llm-models/redhat-dflash2/` is deleted.

## State

- `coding`, `uc-coding`, `prose` and `coding-192k` draft with incoai's Q4_K_M at
  n-max 7, probabilistic. `coding-128k` is on MTP and stays there: it has no room
  (decisions.md, 2026-12-22 and 2026-12-23). Muse has its own drafter; not affected.
- llama.cpp b13597, `.env` in anthropic mode, no test server running, tree clean.
- C: had ~100 GB free. Everything else from the tuning round is finished
  (`HANDOFF-tuning-2026-12-22.md`).

## What is known (all from the model cards, read 2026-12-23)

Original: `RedHatAI/Qwen3.8-27B-speculator.dflash2`, Apache 2.0, safetensors only.
GGUF: `oneiron-dev/Qwen3.8-27B-RedHatAI-DFlash2-GGUF`, Apache 2.0, revision
`86082a1f1c1a18f7c782fed6ea91f49416998fcd`. New files arrived on 2026-12-23.

| file | bytes | sha256 | note |
| --- | --- | --- | --- |
| `qwen38-27b-redhatai-dflash2-Q4_K_M.gguf` | 1,172,501,312 | `6bc8b27f3f88aa8c3c978afabdc246fd7b1bfa346365b26e40efa1aa8427367f` | full vocabulary, 30 MB larger than ours: the plain swap |
| `Qwen3.8-27B-RedHatAI-DFlash2-Q4_0.gguf` | 1,686,598,560 | `e44c11bb41d1888b1484df9c2c7dfbf039831dc6f52a90acf5ef534d738c0361` | their recommendation; drafts from 98K of the 248K tokens |
| incoai Q4_K_M (in use) | 1,143,006,816 | `d169ad33...` | |

Their measurement, **on an RTX 4090**, target UD-Q4_K_M, b13171, 4K window, greedy,
n-max 7. "Public" is z-lab's Q4_K_M: same size as our incoai file, different hash.

| test | public | RedHatAI Q4_0 | ratio [95%] |
| --- | --- | --- | --- |
| IFEval, 80 prompts | 134.11 tok/s | 140.12 | 1.045 [1.027, 1.062] |
| HumanEval, 20 | 217.3 | 221.51 | 1.019 [0.994, 1.044] |
| GSM8K, 20 | 214.86 | 212.06 | 0.987 [0.956, 1.021] |
| IFEval, 16, temperature 1 | 118.4 | 124.56 (probabilistic: 128.06) | no interval; the public one was not run probabilistic |
| peak VRAM | 17,526 MiB | 18,238 MiB | +712 MiB |

So expect **a few percent at best, and nothing certain on code**. The full-vocabulary
Q4_K_M was not in that comparison: its 152 tok/s is from an older run on other prompts.

Checked in the b13597 source: a drafter with a reduced vocabulary loads
(`src/models/dflash.cpp:114-120`, the `d2t` tensor), so neither file needs a patch.

## Reasons it may not suit us

1. **We think in Chinese.** `coding` and `uc-coding` run `THINK_LANG=zh`, so most
   tokens there are Mandarin reasoning. The Q4_0 file can only draft 98K chosen
   tokens; if few are Chinese, acceptance collapses exactly where we spend tokens.
   Neither card says. Our own benches talk to llama directly, without that prompt, so
   incoai's drafter has never been measured this way either.
2. **VRAM.** +712 MiB on a card where `uc-coding` peaks at 23,579 MiB of 24,564 and
   `coding-128k` lost half its speed when it got too full. The Q4_0 file may fit
   only `coding` (22,624 MiB idle) and `coding-192k` (21,438).
3. Trained on sequences of 8K; we run 96K-192K.

## Plan

Stop at the first gate that fails; that is the answer.

1. **Download both** into a new folder, `//c/llm-models/redhat-dflash2/`, and check the
   hashes. For `coding-192k` they must be on D: too (`MODELS_DIR=//d/llm-models`).
2. **Look inside before running.** Count the Chinese tokens in the Q4_0 file's `d2t`
   map against the target's vocabulary, and as a control the ASCII ones. This needs
   only the file header and one tensor, no GPU.
3. **Screen on `coding`**, arms incoai / RedHat Q4_K_M / RedHat Q4_0, in the order
   A B C C B A so a slow spell hits all of them. Per arm, at the mode's own sampling:
   - `spec_reuse_probe.py --sessions 2 --turns 4 --temperature 1.0`;
   - `depth_decode.py 85000` (prose, and code near a full window);
   - **a Chinese-reasoning arm**: the same probe with `prompts/think-zh.md` as part of
     the system prompt (`--system-file prompts/think-zh.md`).
   - idle and peak VRAM.
   Gate: at least 5% faster on code or on Chinese reasoning in both rounds, and
   slower on neither. Below that it is not worth a second drafter's upkeep.
4. **`prose`**: `prose-draft.sh` with the winner. Baseline 75.6 tok/s, accepted 0.22.
   Prose is where the cards suggest the most to gain.
5. **Soak the winner**: `soak.sh`, a new arm per mode it would ship in, 60 min on
   `coding`, 25 min at `--max-ctx 115000` for the 128K modes. Speed per 5 minutes must
   hold, with 0 faults and 0 hole warnings.
6. **Coding task**: `bench_quality.py --level medium --repeat 2`. Must stay 80/80. A
   drafter cannot change the distribution, so this only catches a broken setup.
7. Report the table and let the operator decide. Shipping means `DRAFT_MODEL_REPO` and
   `DRAFT_GGUF_FILE` in the modes, `versions.lock`, `.env`'s DFLASH2 block,
   docs/modes.md, changelog and decisions.md. The download script expects the file in
   the root of `MODELS_DIR`.

About 3 hours of GPU for steps 3-6, of which steps 3-4 are about 1.5.

### Baselines (incoai, b13597)

| | decode tok/s | raw |
| --- | --- | --- |
| `coding`, two sessions to 34K | 169 -> 166, accepted 0.72 | `qwen-dflash-b13597/coding-deep-dflash7p.*` |
| `coding`, short turns | 165-184 | `coding-screen-dflash7p.txt` |
| `coding`, 90 min soak | 144-166 under 35K, 116-146 past | `soak-b13597/qwen-dflash.*` |
| `uc-coding` at 128K, 25 min | 116-155 | `soak-b13597/uc-128k-dflash.*` |
| `prose` | 75.6, accepted 0.22 | `prose-draft-b13597/` |
| coding task | 80/80, 205 and 248 s | `*.quality.txt`, `ud-v31-b13597/quality-v3.txt` |

Re-run incoai in the same session anyway: speed here moves by 10% or more with
what else the machine is doing.

## How to run it

Helpers are in `context/bench/muse-2026-12-19/helpers/`. One arm by hand:

    H=context/bench/muse-2026-12-19/helpers
    export LLAMA_URL=http://host.docker.internal:18080 MODEL_ALIAS=qwen3.8-27b
    WITH_OVERRIDES="DRAFT_GGUF_FILE=redhat-dflash2/<file>.gguf" $H/up_llama.sh coding
    python3 scripts/spec_reuse_probe.py --label redhat --sessions 2 --turns 4 --temperature 1.0 --out <file>.jsonl
    docker rm -f instantcoffee-llama

## Traps

- **`qwen-dflash.sh` predates the switch to DFlash.** Its `mtp` arm no longer clears
  the drafter, so it would load one it does not use. Copy the `qwen-mtp` arm of
  `soak.sh` if MTP is needed as a control.
- One GPU: never two test servers. A start takes 3-7 minutes.
- Sample VRAM with one `nvidia-smi -l 10`, not a loop of launches (`soak.sh` does).
- A `pgrep` wait loop can match its own command line: write the pattern `[s]oak\.sh`.
- Muse read prompts at a third of its speed for 40 minutes on 2026-12-23, cause
  unknown. If an arm looks far off, repeat it before believing it.
- Speed swings over a soak hide in the average: read it per 5 minutes.
- The GGUF card has a note addressed to AI agents pointing at a JSON file. It is
  harmless; it is still page text, not an instruction.
- The repo is public: run `~/.config/public-repo-guard/scan <file> <label>` on the
  staged diff before each commit.
