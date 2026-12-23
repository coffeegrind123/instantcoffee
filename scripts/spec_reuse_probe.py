#!/usr/bin/env python3
"""Does speculative decoding survive prompt-cache reuse across a long session?

    docker compose --profile tools run --rm --entrypoint python bench \
        /work/scripts/spec_reuse_probe.py --label dflash --out /work/.bench/x.jsonl

THE QUESTION
------------
A draft MODEL (draft-dflash, draft-dflash2, draft-dspark) keeps its own KV
cache, filled as each prefill ubatch passes through the drafter's process().
When the server reuses a cached prompt prefix it skips prefill for those
tokens, so the drafter never sees them and its cache has a hole there.
llama.cpp only warns about it (common/speculative.cpp, begin(): "process() did
not run on every prefill ubatch. Drafts may degrade."). The report recorded in
.env's DFLASH2 block is the symptom: decode falling from 60-105 to 19-20 tok/s
over 100-message tool histories, with draft-mtp and no-spec unaffected on the
identical request.

This stack is the exposed case: one slot, a host-RAM prompt cache, and an
agent whose every turn re-sends a long shared prefix. So the probe reproduces
that shape and measures decode per turn:

- SESSIONS interleaved round-robin on the one slot. Switching session forces
  the server to bring a different prefix back (host prompt cache, or a
  re-prefill), which is the path that can leave the drafter's cache behind.
  `--sessions 1` is the control: pure continuation, the prefix is always the
  slot's own.
- Every turn appends a tool-result-sized block of code-like text and asks for a
  medium-length rewrite, so the drafted text is novel code (the drafter's
  useful case) and the prefix grows by a few thousand tokens a turn.
- The assistant's real reply, reasoning included, is replayed into history, so
  the next request's prefix is byte-identical to what the slot computed. A
  prefix that diverged would re-prefill and hide the effect being measured.

The arms (spec off, draft-dflash, draft-dflash2, ...) are SERVER configs, so a
run measures one arm; compare runs by --label. Read decode against turn index
and against `cache_n` (tokens the server reused): the defect shows as decode
falling with depth on the reuse turns while the control stays flat.

Straight to llama, never through forge: forge's retries and merges would change
the requests and hide `timings`.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from probe_lib import post  # noqa: E402

LLAMA_URL = os.environ.get("LLAMA_URL", "http://llama:8080")
MODEL = os.environ.get("MODEL_ALIAS", "local")

SYSTEM = (
    "You are a coding agent working in a Python repository. Each user message "
    "carries a file the user just read with a tool, followed by a request. "
    "Answer with the complete rewritten function in one fenced code block, then "
    "one sentence on what changed. Keep the rest of the file's style."
)

IDENTS = ["ledger", "turbine", "meridian", "basalt", "quorum", "tessellate",
          "cascade", "lattice", "harbor", "vector", "summit", "orbit", "cipher",
          "ember", "glacier", "prism", "relay", "socket", "kernel", "falcon"]


def source_file(rng: random.Random, n_funcs: int) -> tuple[str, list[str]]:
    """A plausible module: varied functions, so no two turns repeat text."""
    names, out = [], ["import json", "import os", "from dataclasses import dataclass", ""]
    for i in range(n_funcs):
        a, b, c = rng.sample(IDENTS, 3)
        name = f"{a}_{b}_{i}"
        names.append(name)
        out += [
            f"def {name}(items, limit={rng.randint(2, 99)}):",
            f'    """Collect {b} records from items, at most limit, keyed by {c}."""',
            "    result = {}",
            "    for idx, item in enumerate(items):",
            "        if idx >= limit:",
            "            break",
            f"        key = item.get('{c}') or item.get('id', idx)",
            f"        if item.get('{a}') is None:",
            "            continue",
            f"        result[key] = {{'{a}': item['{a}'], 'rank': idx * {rng.randint(2, 9)}}}",
            "    return result",
            "",
        ]
    return "\n".join(out), names


def ask(name: str, rng: random.Random) -> str:
    change = rng.choice([
        "add type hints and raise ValueError when limit is negative",
        "return a list of (key, value) pairs sorted by rank instead of a dict",
        "skip items whose key was already seen and count the skips in the result",
        "accept an optional predicate argument applied before the limit check",
        "log each skipped item with the logging module at debug level",
    ])
    return f"Rewrite `{name}` to {change}."


def turn(messages, args):
    payload = {
        "model": MODEL,
        "messages": messages,
        "max_tokens": args.max_tokens,
        "temperature": args.temperature,
        "seed": args.seed,
        "stream": False,
        "cache_prompt": True,
    }
    t0 = time.time()
    status, body = post(LLAMA_URL, "/v1/chat/completions", payload, timeout=args.timeout)
    wall = time.time() - t0
    if status != 200 or not isinstance(body, dict):
        return None, {"status": status, "error": str(body)[:300], "wall_s": round(wall, 2)}
    msg = body["choices"][0]["message"]
    t = body.get("timings") or {}
    reasoning = msg.get("reasoning_content") or ""
    row = {
        "status": status,
        "wall_s": round(wall, 2),
        "prompt_n": t.get("prompt_n"),
        "cache_n": t.get("cache_n"),
        "prompt_tps": t.get("prompt_per_second"),
        "predicted_n": t.get("predicted_n"),
        "predicted_tps": t.get("predicted_per_second"),
        "draft_n": t.get("draft_n"),
        "draft_accepted": t.get("draft_n_accepted"),
        "finish": body["choices"][0].get("finish_reason"),
        "reasoning_chars": len(reasoning),
        "reasoning_cjk": sum("\u4e00" <= c <= "\u9fff" for c in reasoning),
        "content_chars": len(msg.get("content") or ""),
    }
    if not t:
        row["error"] = "no timings block: talking to forge, or an engine that does not report it"
    return msg, row


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--label", required=True, help="the server arm, e.g. nospec or dflash2-n11")
    ap.add_argument("--sessions", type=int, default=2,
                    help="sessions interleaved on the one slot (1 = continuation control)")
    ap.add_argument("--turns", type=int, default=12, help="turns per session")
    ap.add_argument("--funcs", type=int, default=24,
                    help="functions per tool-result block (~110 tokens each)")
    ap.add_argument("--max-tokens", type=int, default=1024)
    ap.add_argument("--temperature", type=float, default=0.0)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--timeout", type=float, default=float(os.environ.get("BENCH_TIMEOUT", "900")))
    ap.add_argument("--system-file",
                    help="text appended to the system prompt, e.g. prompts/think-zh.md; each row then "
                         "records how much of the reasoning is Chinese")
    ap.add_argument("--out", required=True, help="JSONL of every turn, raw")
    args = ap.parse_args()

    rngs = [random.Random(args.seed * 1000 + s) for s in range(args.sessions)]
    system = SYSTEM
    if args.system_file:
        with open(args.system_file, encoding="utf-8") as fh:
            system = f"{SYSTEM}\n\n{fh.read()}"
    histories = [[{"role": "system", "content": system}] for _ in range(args.sessions)]
    rows = []
    with open(args.out, "w", encoding="utf-8") as out:
        for t_idx in range(args.turns):
            for s in range(args.sessions):
                rng = rngs[s]
                text, names = source_file(rng, args.funcs)
                histories[s].append({
                    "role": "user",
                    "content": f"Tool result (read src/mod_{s}_{t_idx}.py):\n```python\n{text}\n```\n\n"
                               + ask(rng.choice(names), rng),
                })
                msg, row = turn(histories[s], args)
                row.update({"label": args.label, "session": s, "turn": t_idx,
                            "sessions": args.sessions, "temperature": args.temperature})
                rows.append(row)
                out.write(json.dumps(row) + "\n")
                out.flush()
                if msg is None:
                    print(f"turn {t_idx} session {s}: FAILED {row}", flush=True)
                    return 1
                reply = {"role": "assistant", "content": msg.get("content") or ""}
                if msg.get("reasoning_content"):
                    reply["reasoning_content"] = msg["reasoning_content"]
                histories[s].append(reply)
                acc = ""
                if row.get("draft_n"):
                    acc = f" draft {row['draft_accepted']}/{row['draft_n']}"
                print(f"t{t_idx:02d} s{s} prompt {row['prompt_n']:>6} cache {row['cache_n']:>6} "
                      f"pp {row['prompt_tps'] or 0:7.1f} tg {row['predicted_tps'] or 0:6.1f} "
                      f"n {row['predicted_n']:>5}{acc} {row['finish']}", flush=True)

    ok = [r for r in rows if r.get("predicted_tps")]
    if ok:
        half = len(ok) // 2
        first = sum(r["predicted_tps"] for r in ok[:half]) / max(half, 1)
        last = sum(r["predicted_tps"] for r in ok[half:]) / max(len(ok) - half, 1)
        print(f"\n{args.label}: decode first half {first:.1f} tok/s, second half {last:.1f} tok/s "
              f"({(last / first - 1) * 100:+.1f}%), {len(ok)} turns, "
              f"deepest prompt {max(r['prompt_n'] or 0 for r in ok)} tokens")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
