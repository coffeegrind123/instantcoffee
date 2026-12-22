#!/usr/bin/env python3
"""Agent-shaped load until the clock runs out or the server breaks.   soak.py <label> <out.jsonl> --minutes N --max-ctx T

Looks for the open CUDA fault in small verify batches (llama.cpp #35476, #33871, #33673): two sessions share the slot and
its prompt cache, each re-sends a growing prefix far past 35K tokens, and turns alternate between short tool calls and
code. A session restarts at --max-ctx. One row a turn, so decode falling over time shows. Straight to llama (LLAMA_URL).
"""
import argparse, json, os, random, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, "../../../../scripts"))
from probe_lib import post
from spec_reuse_probe import SYSTEM, ask, source_file
TOOLS = [{"type": "function", "function": {"name": n, "description": d, "parameters": {"type": "object", "properties": {p: {"type": "string"} for p in ps}, "required": ps}}}
         for n, d, ps in (("read", "Read a file", ["path"]), ("bash", "Run a shell command", ["command"]), ("edit", "Replace text in a file", ["path", "old", "new"]))]
ap = argparse.ArgumentParser(); ap.add_argument("label"); ap.add_argument("out"); ap.add_argument("--minutes", type=float, default=60)
ap.add_argument("--max-ctx", type=int, default=75000); ap.add_argument("--timeout", type=float, default=300); ap.add_argument("--seed", type=int, default=1); a = ap.parse_args()
rng = random.Random(a.seed); URL = os.environ["LLAMA_URL"]
fresh = lambda: [{"role": "system", "content": SYSTEM + f" Session {rng.getrandbits(32):08x}."}]
sessions = [fresh(), fresh()]; start = time.time(); rows = []; stop = "time"


def summary():
    ok = [r for r in rows if r.get("tps")]
    deep = [r for r in ok if r["ctx"] > 35000]
    print(f"{a.label}: {stop}; {len(rows)} requests, {sum(r['n'] for r in ok)} tokens, {len(deep)} requests past 35K ({sum(r['cache'] > 30000 for r in deep)} with >30K reused), "
          f"tool calls {sum(r['tool'] for r in ok)}, drafts accepted {sum(r['acc'] for r in ok)}/{sum(r['draft'] for r in ok)}")
    for lo, hi in ((0, 35000), (35000, 10**9)):  # by depth, or a deeper mix would look like decay
        cells = []
        for b in range(int(a.minutes // 10) + 1):
            c = [r for r in ok if b * 600 <= r["t"] < b * 600 + 600 and lo <= r["ctx"] < hi and r["n"] >= 100]
            cells.append(f"{sum(r['n'] for r in c) / sum(r['n'] / r['tps'] for r in c):.0f}" if c else "-")
        print(f"  decode tok/s per 10 min, {'past' if lo else 'under'} 35K: {' '.join(cells)}")


turn = 0
while time.time() - start < a.minutes * 60:
    turn += 1; k = rng.random() < 0.7 and turn % 2 or rng.randrange(2); s = sessions[k]
    text, names = source_file(rng, rng.choice((8, 24, 48)))
    want_tool = rng.random() < 0.6
    prompt = (f"Now open tests/test_{rng.choice(names)}.py with the read tool, or grep for its callers with bash." if want_tool else ask(rng.choice(names), rng))
    s.append({"role": "user", "content": f"```python\n{text}\n```\n\n{prompt}"})
    row = {"t": round(time.time() - start, 1), "s": k}
    try:
        status, body = post(URL, "/v1/chat/completions", {"messages": s, "tools": TOOLS, "max_tokens": 1500, "cache_prompt": True}, timeout=a.timeout)
    except Exception as e:  # noqa: BLE001 - a dead or hung server is the finding
        status, body = None, f"{type(e).__name__}: {e}"
    if status != 200:
        row |= {"status": status, "error": str(body)[:400]}; stop = f"BROKE at {row['t']:.0f}s: {status} {str(body)[:160]}"
    else:
        m = body["choices"][0]["message"]; t = body["timings"]
        row |= {"ctx": t["prompt_n"] + t.get("cache_n", 0), "cache": t.get("cache_n", 0), "prefill": t["prompt_per_second"], "n": t["predicted_n"], "tps": t["predicted_per_second"],
                "draft": t.get("draft_n", 0), "acc": t.get("draft_n_accepted", 0), "tool": bool(m.get("tool_calls"))}
        s.append({k2: m[k2] for k2 in ("role", "content", "reasoning_content", "tool_calls") if m.get(k2)} | {"content": m.get("content") or ""})
        for c in m.get("tool_calls") or []:
            s.append({"role": "tool", "tool_call_id": c["id"], "content": source_file(rng, rng.choice((4, 16)))[0]})
        if row["ctx"] + row["n"] > a.max_ctx:
            sessions[k] = fresh()
    rows.append(row)
    with open(a.out, "a") as f: f.write(json.dumps(row) + "\n")
    if status != 200:
        break
summary(); sys.exit(stop != "time")
