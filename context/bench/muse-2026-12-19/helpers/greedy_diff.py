#!/usr/bin/env python3
"""8 fixed prompts at temp 0 against llama-server; write outputs to JSON, or diff two runs."""
import json, sys, time, urllib.request, difflib

PROMPTS = [
    "Reply with exactly: UPGRADE OK",
    "Write a Python function that returns the n-th Fibonacci number iteratively. Code only.",
    "What is 17 * 23? Show the arithmetic briefly.",
    "Explain in three sentences what a mutex is.",
    "Write a bash one-liner that counts lines in all .py files under the current directory.",
    "A train leaves at 09:40 and arrives at 13:15. How long is the trip? Think it through.",
    "List the planets of the solar system in order from the sun, comma-separated.",
    "Write a Rust function that reverses a string by Unicode scalar values, with a unit test.",
]

def run(url, out, max_tokens):
    res = []
    for p in PROMPTS:
        body = {"messages": [{"role": "user", "content": p}], "temperature": 0, "top_k": 1,
                "seed": 1, "max_tokens": max_tokens, "cache_prompt": False}
        t = time.time()
        req = urllib.request.Request(url + "/v1/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        r = json.load(urllib.request.urlopen(req, timeout=900))
        m = r["choices"][0]["message"]
        res.append({"prompt": p, "content": m.get("content"), "reasoning": m.get("reasoning_content"),
                    "finish": r["choices"][0]["finish_reason"], "usage": r.get("usage"),
                    "timings": r.get("timings"), "wall": round(time.time() - t, 2)})
        tg = (r.get("timings") or {}).get("predicted_per_second")
        print(f"{len(res)}/8 finish={res[-1]['finish']} tok={r['usage']['completion_tokens']} tg={tg}", flush=True)
    json.dump(res, open(out, "w"), indent=1, ensure_ascii=False)

def diff(a, b):
    A, B = json.load(open(a)), json.load(open(b))
    same = 0
    for i, (x, y) in enumerate(zip(A, B)):
        tx = (x["reasoning"] or "") + "\n<<>>\n" + (x["content"] or "")
        ty = (y["reasoning"] or "") + "\n<<>>\n" + (y["content"] or "")
        if tx == ty:
            same += 1; print(f"{i+1}: identical"); continue
        n = next((k for k in range(min(len(tx), len(ty))) if tx[k] != ty[k]), min(len(tx), len(ty)))
        print(f"{i+1}: DIFF at char {n}/{len(tx)}|{len(ty)} finishes {x['finish']}|{y['finish']} "
              f"A:{tx[n:n+50]!r} B:{ty[n:n+50]!r}")
    print(f"identical {same}/{len(A)}")

if __name__ == "__main__":
    if sys.argv[1] == "run":
        run(sys.argv[2], sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 1024)
    else:
        diff(sys.argv[2], sys.argv[3])
