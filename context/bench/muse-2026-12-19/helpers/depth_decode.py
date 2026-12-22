#!/usr/bin/env python3
"""Decode and prefill at a chosen depth, on novel text, plus shallow prose.   depth_decode.py <tokens> <label>
Prose uses the server's own sampling, so a mode's DRY and temperature are part of the measurement."""
import json, os, sys, urllib.request
U = os.environ["LLAMA_URL"]
def post(path, body):
    return json.load(urllib.request.urlopen(urllib.request.Request(U + path, json.dumps(body).encode(), {"Content-Type": "application/json"}), timeout=1200))
def ask(kind, prompt, n):
    r = post("/v1/chat/completions", {"messages": [{"role": "user", "content": prompt}], "max_tokens": n})
    t = r["timings"]; m = r["choices"][0]["message"]
    print(f"{label} {kind}: prompt {t['prompt_n'] + t.get('cache_n', 0)} prefill {t['prompt_per_second']:.0f} decode {t['predicted_per_second']:.1f} tok/s over {t['predicted_n']} "
          f"draft {t.get('draft_n_accepted', 0)}/{t.get('draft_n', 0)} reasoning {len(m.get('reasoning_content') or '')} content {len(m.get('content') or '')}", flush=True)
depth, label = int(sys.argv[1]), sys.argv[2]
ask("prose", "Write the opening of a novel about a lighthouse keeper who finds a door in the rock. About 900 words, close third person.", 2500)
ask("prose", "Write a tense dinner scene between two brothers who both know who sold the farm. About 900 words.", 2500)
line = "def handler_{i}(req):\n    total = req.get('n', {i}) * {a} + {b}\n    log.info('step {i} took %s', total)\n    return total % {c}\n"
text = lambda k: "\n".join(line.format(i=i, a=i * 7 % 97, b=i * 31 % 1009, c=i * 13 % 251 + 2) for i in range(k))
per = len(post("/tokenize", {"content": text(200)})["tokens"]) / 200
ask("deep", f"Run {os.getpid()}.\n" + text(int(depth / per)) + "\nWrite a new Python module that schedules these handlers with priorities and retries, then explain the design in three paragraphs.", 1500)
