#!/usr/bin/env python3
"""Does the budget message let the model call a tool, and does it end the cut sentence?   budget_message.py [--reps N]

Both messages go to one server through llama.cpp's per-request keys, interleaved, at a budget no answer fits in.
OLD is the message shipped until 2026-12-22; NEW is what the running server was started with.   (LLAMA_URL)
"""
import argparse, json, os, urllib.request
URL = os.environ["LLAMA_URL"] + "/v1/chat/completions"
OLD = "Reasoning budget reached. Stop thinking and provide the final answer now."
MARK = "Reasoning budget reached."
fn = lambda name, **p: {"type": "function", "function": {"name": name, "description": name.replace("_", " "), "parameters": {"type": "object", "properties": p, "required": list(p)}}}
S, I = {"type": "string"}, {"type": "integer"}
TASKS = [  # every one needs the tool; the last two cannot be answered without it
    ("How many primes are there below 300? Work it out carefully, then record the number with the tool.", [fn("record", n=I)]),
    ("Work out 17 * 23 + 19 * 31 step by step, then record the number with the tool.", [fn("record", n=I)]),
    ("Find out why the build in /srv/app fails. Think through the likely causes first.", [fn("bash", command=S)]),
    ("Which Python files under /srv/app import requests? Consider how you will search first.", [fn("bash", command=S), fn("read", path=S)]),
]


def ask(q, tools, message):
    b = {"messages": [{"role": "user", "content": q}], "max_tokens": 4000, "tools": tools, "reasoning_budget_tokens": 64}
    if message is not None:
        b["reasoning_budget_message"] = message
    r = json.load(urllib.request.urlopen(urllib.request.Request(URL, json.dumps(b).encode(), {"Content-Type": "application/json"}), timeout=300))
    m = r["choices"][0]["message"]; think = m.get("reasoning_content") or ""
    i = think.find(MARK)
    return bool(m.get("tool_calls")), i, think[max(0, i - 25):i + 8]


ap = argparse.ArgumentParser(); ap.add_argument("--reps", type=int, default=8); a = ap.parse_args()
total = {}
for q, tools in TASKS:
    for label, message in (("old", OLD), ("new", None)):
        called = cut = glued = 0; tail = ""
        for _ in range(a.reps):
            c, i, near = ask(q, tools, message); called += c
            if i >= 0:
                cut += 1; glued += near[: near.find(MARK[:8])][-1:] != "\n"; tail = near
        t = total.setdefault(label, [0, 0, 0, 0]); t[0] += called; t[1] += a.reps; t[2] += glued; t[3] += cut
        print(f"{label}  tool called {called}/{a.reps}  budget hit {cut}  glued to the text {glued}  {q[:44]!r} {tail!r}", flush=True)
for label, (c, n, g, k) in total.items():
    print(f"TOTAL {label}  tool called {c}/{n}  glued {g}/{k}")
