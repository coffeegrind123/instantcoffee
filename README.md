# instantcoffee

[![CI](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/coffeegrind123/instantcoffee/main/badges/ci.json)](https://github.com/coffeegrind123/instantcoffee/actions)

**A 27B local coding model or hosted Anthropic seats, behind one pi workflow.**

The default local backend runs Qwen3.8-27B under llama.cpp, behind the forge
guardrail proxy, driven by the [pi](https://pi.dev) coding agent. The optional
`anthropic` mode points pi directly at `api.anthropic.com`, with Opus as the
session model, Haiku for subagents, and Fable as the planning advisor. Local
pins remain in `versions.lock`; both backends share the core extensions,
orchestrator, browser, loop, persona, and observability. Anthropic mode adds
`/team-solve`, a durable multi-model workflow that drives a task to done: a
verification command decides when there is one, a fresh judge when there is not.

The interesting part is not that a 27B model fits in 24 GiB — it is what it takes
to make it *pleasant*. Speculative decoding so it types fast enough to wait for.
A window that is actually as big as it says, proven by planting a nonce at each
end of a nearly full document and getting both back: 96K, 128K or 192K
depending on the mode (`docs/modes.md`). Tool calls that survive the round
trip. And a standing fight against everything that would spend your context
window before the model has read a single line of your code.

```
              pi  (scripts/pi-local.sh)
                  │
                  │  OpenAI chat-completions (POST /v1/chat/completions)
                  ▼
       ┌─────────────────────┐   forge proxy      :8081
       │  forge-guardrails   │   response validation, rescue parsing,
       │  (container)        │   retry-with-nudge, reasoning-replay policy
       └──────────┬──────────┘
                  │  OpenAI wire, tools forwarded verbatim
                  ▼
       ┌─────────────────────┐   llama-server     :8080
       │  llama.cpp (CUDA)    │   Qwen3.8-27B, --jinja native function
       │                      │   calling, 96K-192K context by mode
       └─────────────────────┘
                  │
              RTX 4090 / 24 GiB

       ┌─────────────────────┐   observe dashboard :4981
       │  instantcoffee-     │   every pi session event (from the observe
       │  observe            │   extension), plus llama /metrics and forge
       └─────────────────────┘   /forge/usage polled over the compose network
```

pi talks to **8081** (forge). Nothing should talk to 8080 directly except forge —
that port is exposed only for debugging and metrics.

In Anthropic mode the inference path is instead:

```
pi --provider anthropic  ──HTTPS──►  api.anthropic.com
  main       claude-opus-5-5
  subagents  claude-haiku-5-5
  advisor    claude-fable-5-2
```

There is no llama, forge, Docker inference container, GPU requirement, model
load, or slot cache in that mode. The observe dashboard and the rest of the
pi-side tooling remain available.

**This stack targets pi and nothing else.** Claude Code support was removed
(2026-08-12): it cost a launcher, an Anthropic-wire smoke test, a Harbor agent
subclass, an SDK dependency, and a set of `.env` keys, all to serve a client
whose fixed prompt-and-tool-schema overhead is the worst possible fit for a
single-user local window. forge still *serves* `/v1/messages`, so an Anthropic-shaped client
would work — it is simply not what anything here is tuned, measured, or
documented for.

## Requirements

- Local backend: Docker Desktop with **GPU support enabled** (Settings →
  Resources → GPU)
- Local backend: NVIDIA driver with CUDA support — verified here on driver `596.36`
- Local backend: ~18 GB of disk for the `coding` model, another ~16 GB if you also want
  `prose` (which `uc-coding` shares, so no extra), ~5 GB for images
- `bash`, `curl`, and `docker` for the scripts (`python3` optional — the scripts fall
  back to a throwaway container when it is missing)
- `uv` only for one optional extra: MCP-as-a-CLI (`scripts/mcp.sh`). Nothing in
  the core stack needs it.

Anthropic mode needs an Anthropic API key and network access, but none of the
GPU, model-download, or forge requirements above.

`/team-solve` additionally needs `python3` and the `git` binary; the workspace
itself need not be a git repository (a shadow repository tracks the run).

## Two backends

`STACK_BACKEND` selects the execution path. Local is the compatibility default,
so existing checkouts and mode files continue to use llama/forge.

Full setup, commands, cache/team behavior, and local-return steps:
**[docs/anthropic.md](docs/anthropic.md)**.

```bash
./scripts/mode.sh                    # active mode, including STACK_BACKEND
./scripts/mode.sh anthropic          # configure hosted mode; no Docker restart
./scripts/mode.sh coding             # return to a named local mode
```

Inside pi, `/stack mode anthropic`, `/anthropic on`, and `/anthropic off` drive
the same `scripts/mode.sh` path. `/stack mode local` restores the last named
local profile. Provider selection happens when pi starts, so relaunch pi after a
backend switch.

The hosted key belongs in gitignored `.env.local`, never tracked `.env`:

```bash
printf 'ANTHROPIC_API_KEY=sk-ant-...\n' >> .env.local
```

`/anthropic status` reports whether the key and seats are configured.
`/stack status` reports the active backend; `/stack env` redacts credentials.

Anthropic mode also loads `/team-solve`, a durable team of fresh Claude roles.
It starts with three plain single-call attempts and spends the team only when
the best of them does not pass. The default coding allocation uses Fable for
planning, management, audit, and the independent judge; Opus for the attempts,
implementation, and repair; Sonnet for independent ideation and review; and
Haiku for routing and triage:

```text
/team-solve run "Fix the failing suite" --check "pytest -q"
/team-solve run "Write docs/branching.md" --until "it names the feature/ prefix"
/team-solve status
```

A verification command decides completion when there is one, beside a
reproduction when the task describes a defect. Give none and the planner
settles one from the project; with nothing to run, the review and a fresh judge
must both pass the work. `--until "sentence"` makes your own end condition
binding. The run never ends on a tree worse than one already proven, and the
default 72-hour budget supports multi-day work. See
[docs/team-solve.md](docs/team-solve.md).

## Quick start

```bash
git clone --recurse-submodules <this repo> && cd instantcoffee

# Edit MODELS_DIR in .env first if D: is not where you want ~18 GB to land.
./scripts/setup.sh
```

`setup.sh` checks prerequisites, builds the forge and dashboard images, downloads the
GGUF, starts all three services, and then runs the end-to-end smoke test. It is idempotent — re-run it
any time.

Then start a session. pi works on your **current directory**, so `cd` to the
project you want it to work on and call the launcher by absolute path:

```bash
cd ~/my-project
~/instantcoffee/scripts/pi-local.sh
```

Add the alias once and you never type the path again:

```bash
echo "alias qpi='~/instantcoffee/scripts/pi-local.sh'" >> ~/.bashrc && . ~/.bashrc
cd ~/my-project && qpi
```

## Everyday commands

| Command | What it does |
| --- | --- |
| `./scripts/up.sh` | Start the stack: llama, forge and the observe dashboard (http://127.0.0.1:4981) |
| `./scripts/down.sh` | Stop the stack |
| `./scripts/logs.sh llama` | Tail llama-server (watch the model load here) |
| `./scripts/smoke-test.sh` | Verify inference and tool calling end to end |
| `./scripts/mode.sh` | Show the active regime; `mode.sh prose --restart` switches |
| `./scripts/mode.sh anthropic` | Select hosted Anthropic mode; never starts or recreates llama/forge |
| `./scripts/download-model.sh` | Fetch the GGUF (resumable; a no-op if it is already on disk) |
| `./scripts/update.sh` | Update llama.cpp and forge, restart, verify, roll back on failure |
| `./scripts/update.sh --check` | Report what is available without changing anything |
| `./scripts/update.sh --observe` | Update only the dashboard to its latest `main`, rolled back if it fails its healthcheck |
| `cd <project> && ~/instantcoffee/scripts/pi-local.sh` | Launch pi against the backend selected by `STACK_BACKEND`, scoped to that folder |
| `./scripts/pi-container.sh` | The same, in a container with its own home and the browser stack ([docs/container.md](docs/container.md)) |

That is the whole day-to-day surface. The three dozen measurement and tuning
commands — sweeps, capacity probes, perplexity-at-depth, VRAM floors, capture —
live in **[docs/benchmarking.md](docs/benchmarking.md)**, because burying
`up.sh` among them was making the common case hard to find.

## Modes

Seven local regime files plus `anthropic`. `coding` is the reference profile
and runs the stock unsloth weights. The checked-in `.env` currently matches
`uc-coding` (the decensored model at 128K), so `./scripts/mode.sh` reports that
as active until another profile is applied.
`uc-coding` keeps coding's exact sampler profile but swaps in a decensored
build, for coding work the stock model would deflect on. `prose` runs that same
decensored model tuned for fiction — DRY on, reasoning-language off.
`uc-coding` and `prose` share one GGUF, so `uc-coding` costs no extra disk once
you have `prose`.

Coding also comes in larger windows: `coding` is 96K, `coding-128k` the same
weights at 128K, `coding-192k` a smaller quant at 192K; `uc-coding` and `prose`
run at 128K. After a switch that changes the window, restart pi — it reads its
window at launch.

`muse` is a second model family: Meta's Muse Glimmer 1.5 30B (dense, Apache
2.0) in Meta's own INT4 GGUF, on Meta's sampling preset. Its KV cache grows only
in 13 of 52 layers, so its window is far larger than Qwen's on the same card.
It always reasons (`low` is the floor), and `REASONING_BUDGET` does not apply to
it. The measured window, speed and quality against `coding` are in
`context/design/muse-glimmer-1.5.md`. `uc-muse` is the same weights with an 8 MB
uncensoring LoRA applied at load.

```bash
./scripts/mode.sh                 # what is active, and what each mode sets
./scripts/mode.sh --list          # anthropic, coding, coding-128k, coding-192k, muse, uc-coding, uc-muse, prose
./scripts/mode.sh uc-coding       # rewrite .env (nothing is live yet)
./scripts/download-model.sh       # the model has to be on disk first
docker compose up -d --force-recreate llama
./scripts/mode.sh anthropic       # hosted backend; configures pi, touches no container
```

Switching costs a 9–20 minute cold load, so it is a deliberate act rather than a
toggle — except between `uc-coding` and `prose`, which share a GGUF, so the
model stays put and only the samplers change. **`mode.sh` does not download the
model for you and does not check that it is present** — get the file first, or
you will tear down a working container for one that cannot start.

Which model each mode uses, why it was chosen, and every sampler value it sets:
**[docs/modes.md](docs/modes.md)**. The reasoning for the current decensored-model
pick over its runner-up — and why the model's own author-published GGUF is *not*
used — is in `modes/prose.env`, at length.

## Configuration

Everything is in `.env`, committed on purpose — there are no secrets in it and
the pins are the whole point. It is heavily commented; that file, not this one,
is the reference. For machine-local changes that should not be committed, put the
same keys in `.env.local` and the scripts will merge it on top.

pi itself is kept off the network: `PI_TELEMETRY=0` and `PI_OFFLINE=1` stop its
install ping to pi.dev, its provider attribution and its startup checks (pi
updates are the launcher's job, `PI_AUTO_UPDATE`). Orchestrator mode, which
sends subagent work to DeepSeek, is off unless you turn it on
([docs/orchestrator.md](docs/orchestrator.md)).

The handful you are most likely to touch:

| Key | Default | Notes |
| --- | --- | --- |
| `MODELS_DIR` | `//d/llm-models` | **Must be a Windows-style path** on Docker Desktop |
| `CTX_SIZE` | `131072` | Context per slot, and forge's token budget; each mode sets its own (96K / 128K / 192K, `docs/modes.md`). `DRY_PENALTY_LAST_N` must move with it |
| `REASONING_EFFORT` | `medium` | **New in 3.8, and it will bite you.** Upstream defaults to `xhigh`, which eats any budget you give it |
| `REASONING_BUDGET` | `4096` | Guard against a turn that thinks itself out of an answer. At a cap, `xhigh` has returned 12,582 reasoning chars and *zero* content |
| `PI_MAX_TOKENS` | `8192` | Keep `-n` in `LLAMA_EXTRA_FLAGS` equal to it |
| `BIND_ADDR` | `127.0.0.1` | `0.0.0.0` to expose on the LAN |

The full table — every speculative-decoding, KV-cache, forge and pi key — is in
`.env` itself with the measurements that justify each value.

## Updating

```bash
./scripts/update.sh
```

One command updates every pinned component:

1. Resolves the newest llama.cpp CUDA build from the `org.opencontainers.image.version`
   annotation on ghcr's floating `server-cuda` tag, then pins the **immutable
   per-build tag** (`server-cuda-b10200`), never the floating one.
2. Resolves the newest `forge-guardrails` from PyPI.
3. Shows a current-vs-latest table and asks before touching anything.
4. Pulls, rebuilds, restarts, and runs the smoke test.
5. **If the smoke test fails, the previous pins are restored and the stack is brought
   back up on them.** An update that breaks inference does not get to stay.
6. Rewrites `versions.lock` with the resolved image digest — commit it, that file is
   the record of what was actually verified working.

`update.sh` does not bump rtk — `RTK_VERSION` in `.env` is moved by hand, because
raising it means re-measuring the allow-list. What it *does* do, in the same pass
that smoke-tests the stack, is run `./scripts/rtk.sh --check` and record the
answer in `versions.lock` as `rtk_filters`. A failure there warns rather than
rolls back: rtk breaking means bash output stops being compressed, not that
inference regressed, and tearing down a verified llama/forge update over it would
be the wrong trade.

## Where to read more

| Document | What is in it |
| --- | --- |
| [docs/modes.md](docs/modes.md) | The regimes and window tiers, their models, every sampler value |
| [docs/pi.md](docs/pi.md) | `/stack`, `/loop`, subagents, `/prinny`, `/persona`, how the provider config is generated, why pi |
| [docs/team-solve.md](docs/team-solve.md) | Durable Anthropic team runs: role/model allocation, verification contract, budgets, and artifacts |
| [docs/orchestrator.md](docs/orchestrator.md) | Orchestrator mode (off by default): the local model plans, DeepSeek subagents execute |
| [docs/context-budget.md](docs/context-budget.md) | MCP servers as a CLI, filtered bash output, the browser on pi's built-in MCP — the three big context consumers |
| [docs/reasoning.md](docs/reasoning.md) | `REASONING_EFFORT` in detail, and reasoning in another language |
| [docs/quants.md](docs/quants.md) | What fits in 24 GiB and what each step down costs |
| [docs/benchmarking.md](docs/benchmarking.md) | Verifying it works, every measurement command, capture |
| [docs/troubleshooting.md](docs/troubleshooting.md) | Symptoms, in the order you are likely to hit them |
| [docs/container.md](docs/container.md) | Running pi in a container: `Dockerfile.pi`, the mount rules, moving an agent home |
| [docs/layout.md](docs/layout.md) | Every file and directory, and what it is for |
| [docs/changelog.md](docs/changelog.md) | What changed, and when |
| `versions.lock` | **The authority on what is pinned right now.** Not prose — the record of what was verified working |
| `context/design/decisions.md` | Why things are the way they are, dated, with the measurements |

## If it is not working

Start here, in this order:

1. `./scripts/logs.sh llama` — a 27B GGUF takes 9–20 minutes to read off disk on a
   cold start, and every request until it finishes fails with a 503 `Loading model`.
   Nothing is broken; it is loading.
2. `./scripts/smoke-test.sh` — end to end, including a real tool call.
3. **[docs/troubleshooting.md](docs/troubleshooting.md)** for everything else.
