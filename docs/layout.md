# Repository layout

Every file and directory, and what it is for.

```
.gitignore              .env.local, models, caches
.env                    committed config + version pins
.env.local.example      machine-local override template (copy to .env.local)
versions.lock           what update.sh last verified (generated)
docker-compose.yml      llama + forge, plus tools-profile one-shots
Dockerfile.forge        forge proxy image, pinned to FORGE_VERSION
Dockerfile.pi           optional: pi + the browser stack in a container of its own
.github/workflows/ci.yml  CI pipeline (lint, build, verify)
badges/ci.json          shield.io endpoint JSON for the CI badge
README.md               what this is, how to run it, and where to read more
docs/                   public documentation, split out of the README 2026-08-25
  modes.md              the regimes and window tiers, their models, every sampler value
  pi.md                 /stack, /loop, subagents, /prinny, provider config
  anthropic.md          hosted Anthropic mode, cache policy, team solve, return path
  team-solve.md         durable team workflow (command- or judge-checked) and Claude role allocation
  context-budget.md     MCP as a CLI, filtered bash output, the browser
  reasoning.md          REASONING_EFFORT and thinking language
  quants.md             what fits in 24 GiB and what each step down costs
  benchmarking.md       verifying it works; every measurement command; capture
  troubleshooting.md    symptoms, in the order you are likely to hit them
  container.md          running pi in a container; mount rules; moving a home
  orchestrator.md       ORCHESTRATOR=1 (off by default): local orchestrator, remote subagents
  layout.md             this file
  changelog.md          what changed, and when
prompts/
  think-zh.md           reason in Mandarin, answer in the user's language
  orchestrator/         orchestrator-mode prompt (main.md) and its worker/explorer types
  web-untrusted.md      browser text is data: added when the browser is on
  delegate.md           when and how to hand work to a subagent
  README.md             why this is applied client-side and not in the engine
scripts/
  team-solve/           pi-native team-solve orchestrator
    team_solve.py       durable state machine, command checks, and run ledger
    prompts.py          fresh-context role instructions
    harness.py          git snapshots and restores, scope report, test-failure parsing
  lib.sh                shared helpers, sourced by every script here
  setup.sh              prerequisites -> model -> build -> up -> verify
  update.sh             update everything, verify, roll back on failure
  up.sh / down.sh       start / stop the stack
  logs.sh               tail llama or forge
  smoke-test.sh         run smoke_test.py against the running stack
  download-model.sh     runner for download_model.py
  smoke_test.py         end-to-end checks (runs inside the compose network)
  ab_think_lang.py      A/B a thinking-language prompt: quality, cost, leakage
  ab-think-lang.sh      runner for the above (resolves the fragment from .env)
  test_repeat_detector.py  standalone unit tests for the loop detector
  test_cjk_detector.py     standalone unit tests for the CJK leak detector
  bench.sh              runner for bench.py
  bench.py              prefill / decode / MTP acceptance, from llama's timings
  bench_repeat.py       the repetition workload bench.py cannot measure — its
                        nonce defeats any ngram arm as well as the prefix cache.
                        Reports "echo" so a flat result can be told apart from
                        a workload that failed to repeat
  bench_quality.py      reasoning effort vs ANSWER QUALITY: 8 tasks x 5 hidden
                        edge-case assertions, model code executed, LOC as the
                        over-engineering proxy. Length is not quality.
                        --control scores a known-correct reference for every
                        task and the grid refuses to start unless all pass;
                        --only/--level/--repeat re-run one cell, because the
                        set is not deterministic and one cell is one sample;
                        --show-code prints what a failing cell wrote
  capacity-probe.sh     does a launch flag FIT and what does it cost — context
                        window, ngram size_m, draft KV type. Records VRAM
                        against a stack-down idle floor and llama's own -lv 5
                        allocation table, and restores .env on every exit path
  ctx_needle.py         proves a context window is real rather than advertised:
                        a distinct nonce at EACH END of the document must come
                        back, plus a negative control past the limit. Sizes the
                        prompt from the server's /tokenize, not an estimate
  template_probe.py     which request shapes does the ACTIVE chat template
                        refuse? The template ships inside the GGUF, so the modes
                        do not run the same one and they disagree about what is
                        legal. Ten shapes, four of them controls; the llama
                        column renders through /apply-template and generates
                        nothing, the forge column sends one token because a
                        refusal the operator never sees is the actual defect
  gguf_probe.py         reads a GGUF's HEADER off the Hub with a ranged fetch —
                        chat template length and capabilities, MTP head, arch,
                        size — so a model can be vetted BEFORE spending 16 GB
                        and a cold load on it. `--dump-template <repo> <file>
                        <out>` writes that template to a file for
                        CHAT_TEMPLATE_FILE, which is the only sane way to get
                        9 KB of Jinja out of a 16 GB artifact
  bench_literal.py      do exact literals survive from deep context into a
                        TOOL-CALL ARGUMENT? The failure the Level1Techs
                        divergence experiments actually found is not worse
                        prose, it is a corrupted port, hostname, interface or
                        kwarg inside a structured call. Eight literal shapes,
                        one per observed failure surface, at both ends of the
                        document. The shallow control is on by default and is
                        what makes a deep failure interpretable
  bench-literal.sh      runner for the above
  bench_tools.py        what a large `tools` array costs at decode time
  bench_cross_engine.py  two different engines in the same units, over HTTP
  ninfer-compare.sh     ninfer against llama.cpp on this card, via the above
  cache_stall_probe.py  how long a prompt-cache update stops the engine
  spec_reuse_probe.py   does a drafter keep its speed when the prompt cache is
                        reused; --system-file adds e.g. think-zh.md
  empty-turn-ab.sh      runner for empty_turn_ab.py
  empty_turn_ab.py      does a sampler change stop the model's empty answers
  capture.sh            turn the recorder below on and off, and show its state
  capture_proxy.py      the workstream tape: a transparent recording reverse
                        proxy that sits between forge and llama (or in front of
                        forge) and writes one JSONL line per completion —
                        full request, assembled response, timings, and a
                        per-message hash list. Streams are forwarded chunk by
                        chunk, never buffered, and a recording failure can never
                        fail a request. --self-test runs the checks
  capture_sessions.py   reads the tape back: rebuilds workstreams by chaining on
                        those hashes, classifies each join (continuation / retry
                        / rewrite), exports a KLD corpus pinned to the server's
                        own token count, and imports pi's transcripts with their
                        gaps named
  stranded_tool_calls.py  counts tool calls left inside the reasoning on a tape
  test_capture_proxy.py the recorder's unit + live-socket suite, including the
                        no-buffering control and the exploding-recorder control
  test_forge_patches.py behaviour gate for the thirteen build-time forge patches.
                        Runs INSIDE the built image, because it imports the
                        patched package. CI runs it after the image build
  test_llama_watchdog.sh
                        behaviour gate for the healthcheck that can END the
                        llama container. Reads the shipped probe out of the
                        created container with `docker inspect` so a copy
                        cannot drift from it, then drives it against a
                        throwaway whose "llama-server" is a renamed sleep.
                        Costs no GPU
  probe_lib.py          shared by ctx_needle.py and bench_literal.py: the nonce,
                        the varied filler, and the document builder that
                        CALIBRATES its length against the server's tokenizer.
                        Not an entrypoint — it is imported, which is why it is
                        easy to forget in Dockerfile.forge's COPY list
  vram-floor.sh         what the WINDOWS DESKTOP holds on the shared GPU,
                        sampled over a period and WITHOUT stopping llama.
                        Decomposes the device with Windows' own GPU perf
                        counters, since nvidia-smi returns [N/A] per process
                        under WDDM. Needs the host bridge
  host-ram-floor.sh     llama-server's HOST RAM over a period, without stopping it
  wait-quiet.sh         exit 0 once the box is quiet and stays quiet
  kv_ceiling_check.py   a published context-ceiling claim against KV arithmetic
  spec-sweep.sh         sweep SPEC_TYPE x n-max x p-min, report draft/cycle.
                        Every result records the pin set that produced it,
                        so --resume cannot skip a row measured on another
                        build and --report cannot pass a mixed table off as
                        a comparison
  spec_sweep_compare.py  compares sweep arms across rounds, load-aware, with a
                        significance test
  kld-run.sh            quality loss of a KV type or a quant, as KL divergence
                        from a reference
  kld_budget.py         where a GGUF's bytes land for a given -ngl; decides
                        whether kld-run.sh may start
  kld_corpus.py         builds its code and prose corpora
  kv_alt_analyse.py     two arms over several cold loads, the load as replicate
  ppl-depth-run.sh      perplexity against context depth; ppl_depth_build.py
                        makes the corpora, ppl_depth_analyse.py reads the logs
  ppl-cliff-run.sh      which tokens make a chunk's perplexity jump;
                        ppl_cliff_stage.py, ppl_cliff_wait.py and
                        ppl_cliff_analyse.py are its steps
  ppl-stride-run.sh     DISARMED: it took the Windows host down twice. Read its
                        header; ppl_stride_analyse.py reads its old logs
  ppl_history_build.py / ppl_history_analyse.py  same tokens, different history
  ppl_tokens.py         perplexity's own token array and per-token loss
  cliff_overlap_analyse.py  token-matched depth analysis over cliff runs
  rotation_asymmetry_analyse.py  the n_ctx 8192 asymmetry, no GPU needed
  slot-cache.sh         save/restore KV cache — UNUSED, and read its header first
  mode.sh               switch between the regimes in modes/
  download_model.py     resumable GGUF fetch
  pi-local.sh           launch pi against the stack (the only client)
  pi-container.sh       the same, in the Dockerfile.pi container; creates it
                        on first use, reuses it after, and delegates to
                        pi-local.sh inside. A no-op wrapper when already in
                        one, so an alias to it is safe everywhere
  ovis.sh               Ovis, a web and phone client for pi, in the pi container
  ovis_forward.py       the TCP relay in front of it
  ovis_patch.py         teaches the bundled Ovis about this stack's pi sessions
  ovis-shims/           `pi` and `pane-shell` as Ovis calls them
  mcp.sh                call an MCP server as a CLI (wraps mcp2cli)
  browser.sh            drive Chrome as a CLI (resolves .env, runs browser_cli.py)
  browser_cli.py        the client: server lifecycle, tool discovery, tool calls
  untrusted_content.py  wraps browser and MCP output so page text is marked as data
  test_browser_cli.py   standalone unit tests for the browser CLI's arg parsing
  test_*.py             the other unit tests, one per script; CI runs them
  rtk.sh                install/pin rtk, and --check its filters against the
                        allow-list they are trusted to match
modes/
  coding.env            mainline unsloth quant, Qwen's published preset
  coding-128k.env       coding's weights at a 128K window, drafting with MTP
  coding-192k.env       a smaller quant (GSQ IQ3_S) at a 192K window
  uc-coding.env         decensored model, coding's sampler profile (tool-use)
  prose.env             decensored model, card sampling, no thinking-language
  muse.env              Meta's Muse Glimmer 1.5 30B INT4, Meta's preset
  uc-muse.env           muse plus an uncensoring LoRA over the same weights
  anthropic.env         hosted Anthropic models instead of the local stack
patches/
  forge_cached_tokens.py      build-time fix for forge dropping llama's
                        prompt-cache counter; fails the build if forge changes
  forge_reasoning_passthrough.py  build-time fix for forge destroying a
                        reasoning-only turn and hardcoding finish_reason;
                        fails the build if forge changes
  forge_toolcall_content.py  build-time fix for the same class of loss on the
                        TOOL-CALL path: a forge ToolCall has a `reasoning` field
                        and no content field, so the model's own sentence has
                        nowhere to live and the response builder fills `content`
                        with the reasoning instead. Restores both, each in its
                        own field
  forge_merge_across_tools.py  build-time fix for _merge_consecutive folding
                        every user turn into the FIRST user message — upstream's
                        workaround for a MISTRAL template's parity checker,
                        which rewrites the prompt PREFIX every agentic turn and
                        pins the KV cache on a template that never needed it.
                        FORGE_MERGE_ACROSS_TOOLS=1 restores the old behaviour
  forge_anthropic_reasoning.py  the same two losses on the ANTHROPIC wire:
                        reasoning onto a top-level key rather than a `thinking`
                        block, and the backend's stop_reason rather than
                        "end_turn"
  forge_toolcall_passthrough.py  build-time fix for the branch an AGENT turn
                        takes — the ToolCallError passthrough, which emitted the
                        text alone, so the reasoning was discarded and every
                        turn was reported as a natural "stop"
  forge_empty_turn.py   build-time fix for forge's one silent exit: the
                        tool-error budget could outlive the ATTEMPT budget, so a
                        truncated tool call ended the loop with no verdict and
                        the client got an empty 200 with no usage, no
                        finish_reason and no log line
  forge_text_sse_passthrough.py  build-time fix for the last emitter that
                        carried neither the reasoning nor the backend's
                        finish_reason — the OpenAI SSE text path, which is the
                        one pi takes on every turn
  forge_stream_timeout.py  a backend read timeout while streaming becomes a clean
                        408
  forge_llamafile_timeout.py  the same hole on the client and method the live
                        traceback actually named — LlamafileClient.send, which
                        is what forge's proxy calls
  forge_sse_error_shape.py  a failure AFTER the 200 and the SSE headers went
                        out was unreadable three ways: an empty message (falsy,
                        so the OpenAI SDK's `if (data && data.error)` guard
                        never fired), a bare string rather than an error object,
                        and no finish_reason at all. Now never empty, an object,
                        and a terminal chunk with finish_reason "error" —
                        deliberately not "stop"
  forge_backend_error_detail.py  a backend fault reached the client as
                        "Backend returned 500" with the backend's own
                        explanation discarded. Lifts the `error.message` string
                        out of a well-formed JSON error envelope ONLY — upstream
                        keeps a raw body off the message on purpose, because an
                        intermediary can echo a credential into one, so HTML,
                        plain text and non-object bodies are left exactly where
                        upstream put them. Status codes untouched.
                        FORGE_BACKEND_ERROR_DETAIL=0 restores upstream
  forge_atem_rescue.py  rescue for Muse Glimmer 1.5's ATEM tool calls
                        (<atem:function_calls><atem:invoke name=...>) written as
                        plain text, typed by the tool's own schema; and the
                        malformed-tool-call 500 gate learns the same markup
  forge_image_ingress.py  image blocks, OpenAI's and Anthropic's, reach llama
                        in place instead of being refused with a 400; unknown
                        block kinds are still refused
.pi/extensions/
  stack.ts              /stack command + stack_status tool inside pi
  browser-mcp.ts        registers the browser server with pi's built-in MCP
                        (5 direct tools, the rest via codemode)
  browser-guard.ts      turns a browser-tool timeout into an instruction, and marks
                        web text as data, from the browser or from bash
  lib/web-fetch.ts      which bash commands bring in web text, and into which files
  compaction-guard/     bounds pi's carried-over summary, caps oversized tool
                        results, and shows the model its context budget — in
                        every session, not just /loop
    src/                pure modules — the cap, the notice (no pi import)
    tests/              node --test suite, 37 tests
  observe/              streams sessions to instantcoffee-observe (OBSERVE_*);
                        no tools, zero tokens
    src/                mapper (pi event → observe event), linker (subagent →
                        spawning call), sender (ordered, bounded, never blocks)
    tests/              node --test suite incl. a replay of a real session
vendor/pi-toolresult-guard/  keeps a malformed tool result from EXITING pi.
                        Loaded FIRST, so every other tool_result handler reads a
                        content array that is already safe. No tool, no command,
                        zero tokens
  src/normalize.ts      what pi can render, and what to send instead (no pi import)
  extensions/index.ts   the tool_result handler, and the account of why that hook
                        is the one place a result can still be corrected
  tests/pi-contract.test.ts  pins the five pi shapes it depends on against the
                        INSTALLED pi — says "delete this package" if pi ever
                        guards the read
  tests/                24 tests; every repair case carries its crashing control
vendor/pi-loop-mode/    /loop — fork of pi-loop-mode@2.5.4, loaded from here
  FORK.md               what was changed and why (context-recovery race)
  tests/                node --test suite for the fork's recovery ladder
vendor/pi-subagents-lite/  Agent — fork of pi-subagents-lite@1.11.0, in-process
  FORK.md               why this package of 341, the wire cost, what was changed
  src/spawn/result-cap.ts  bounds a BACKGROUND result — the one path the guard
                        cannot see, because pi injects it without a tool_result
  tests/                node --test suite for the cap, plus a lint that works
vendor/instantcoffee-observe/  the dashboard, run as the `observe` service.
                        A GIT SUBMODULE: github.com/coffeegrind123/openclaude-observe
                        (to be renamed instantcoffee-observe). Its commit is the
                        pin, so the observe extension and the server it posts to
                        move together; `update.sh --observe` moves it
vendor/prinny-channel/  /prinny — Matrix channel, converted from a Claude plugin.
                        A GIT SUBMODULE: github.com/coffeegrind123/pi-prinny-channel
  FORK.md               what the conversion changed, and why forwarding exists
  extensions/index.ts   the pi extension: tools, /prinny, forwarding, lifecycle
  src/                  pure modules — client, gate, block renderer, access
  server/               the Matrix sidecar, run as a child process
  tests/                296 tests, no node_modules
vendor/rtk-pi/          bash output filtering — fork of rtk's own pi extension
  FORK.md               the measurements, and why it filters an allow-list
  src/gate.ts           what is filtered and what is accepted back (no pi import)
  extensions/index.ts   the pi coupling, and nothing else
  tests/                node --test suite for the gate
vendor/pi-persona/      /persona — a character voice over invariant engineering.
                        A GIT SUBMODULE: github.com/coffeegrind123/pi-persona,
                        pinned here by commit. `git submodule update --init`
                        after a plain clone, or the directory is empty
  FORK.md               provenance, the six departures, the wire measurements
  src/prompt.ts         the <active_persona> block; names only tools pi says are
                        selected this turn (no pi import)
  src/processor.ts      the extraction turn — inline vs jq walk, sized to the window
  src/immersion.ts      the DeepSeek first-message marker, off by default here
  extensions/index.ts   the pi coupling: /persona, before_agent_start, status line
  src/switch.ts         retiring the outgoing persona — the half of a switch a
                        file delete cannot do, and how it survives a resume
  tests/                123 tests, incl. the factory against a real pi import
vendor/ovis-patches/    the files ovis_patch.py puts into Ovis, and their tests
mcp/servers.json        registry of MCP servers reachable via scripts/mcp.sh
skills/mcp-tools/       pi skill teaching the model to use scripts/mcp.sh
skills/browser/         pi skill for CLI mode (scripts/browser.sh)
skills/browser-tools/   pi skill for native mode (mcp__browser__* tools + codemode)
skills/ghidra-re/       pi skill for reverse engineering with the Ghidra server
context/                why things are the way they are
  README.md              index of everything here, by section, and its conventions
  HANDOFF-*.md           one per workstream; the README says which is current
  OPEN-WORK.md           only what is not done, ranked
  archive/               the old session log, closed work, sweeps nothing cites
  design/decisions.md    all design decisions, flags, quant choice
  testing/               hand-testing scripts, probes, the pi audit harness
  research/              research rounds: the protocol and one file per run
  bench/                 raw benchmark results the decisions cite
```

---

[← back to the README](../README.md)
