#!/usr/bin/env python3
"""Prose decode deep in a long text, at the server's own sampling.   prose_deep.py <novel.txt> <tokens> <label>
Four different requests over one shared prefix, so only the first pays the prefill."""
import json, os, sys, urllib.request
U = os.environ["LLAMA_URL"]
def post(path, body):
    return json.load(urllib.request.urlopen(urllib.request.Request(U + path, json.dumps(body).encode(), {"Content-Type": "application/json"}), timeout=1200))
path, depth, label = sys.argv[1], int(sys.argv[2]), sys.argv[3]
text = open(path, encoding="utf-8").read()[20000:]  # past the licence header and the contents list
per = len(post("/tokenize", {"content": text[:200000]})["tokens"]) / 200000
text = text[:int(depth / per)]
for want in ("Write the next scene in the same voice, about 700 words.", "Write a letter one of these characters sends home, about 700 words.",
             "Retell the last scene above in modern English, close third person, about 700 words.", "Write a new scene in which two of these characters quarrel, about 700 words."):
    r = post("/v1/chat/completions", {"messages": [{"role": "user", "content": f"{text}\n\n---\n\n{want}"}], "max_tokens": 2000, "cache_prompt": True})
    t = r["timings"]
    print(f"{label} prose-deep: prompt {t['prompt_n'] + t.get('cache_n', 0)} cached {t.get('cache_n', 0)} decode {t['predicted_per_second']:.1f} tok/s over {t['predicted_n']} draft {t.get('draft_n_accepted', 0)}/{t.get('draft_n', 0)}", flush=True)
