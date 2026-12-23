#!/usr/bin/env python3
"""Can the model still pick one record out of thousands that look the same?   lookalike.py <label> <out.jsonl> [--depths 100000,200000]

llama.cpp #35562: attention spread over many similar cells may lose strength at a large -ub. Each depth gets two
documents with 32 facts to find: "alike", where every line is a record of the same shape, and "text", where the same 32
records sit in this repo's own notes (the control: if this fails too, the window is the problem, not the look-alikes).
One request a fact, on the cached prompt. Codes are random, and a wrong record's code is counted apart from a miss.
"""
import argparse, glob, json, os, random, re, time, urllib.request
URL = os.environ["LLAMA_URL"]
CH = "ABCDEFGHJKLMNPRTUVWXY346789"


def post(path, body):
    return json.load(urllib.request.urlopen(urllib.request.Request(URL + path, json.dumps(body).encode(), {"Content-Type": "application/json"}), timeout=1800))


def record(rng, i):
    code = "".join(rng.choice(CH) for _ in range(6))
    return code, f"Record {i:05d}: station {rng.randint(10, 99)}, valve {rng.choice('ABCDEF')}, pressure {rng.randint(300, 799)} kPa, status {rng.choice(('ok', 'late', 'held'))}, code {code}."


def document(kind, tokens, rng):
    size = lambda text: len(post("/tokenize", {"content": text})["tokens"])
    ids = rng.sample(range(10000, 99999), 20000); records = {}
    if kind == "alike":
        per = size("\n".join(record(rng, i)[1] for i in ids[:200])) / 200
        lines = []
        for i in ids[: int(tokens / per)]:
            records[i], line = record(rng, i); lines.append(line)
        n = len(lines); asked = [ids[int((k + rng.random()) * n / 32)] for k in range(32)]
    else:
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../..")
        files = sorted(glob.glob(root + "/docs/*.md") + glob.glob(root + "/context/*.md") + glob.glob(root + "/context/design/*.md"))
        pool = [x for f in files for x in open(f).read().splitlines() if x.strip()]
        per = size("\n".join(pool[:2000])) / 2000
        n = int(tokens / per); n = int(n * tokens / size("\n".join(pool[:n])))  # line length varies by file: correct once
        lines = pool[:n]; asked = ids[:32]
        for k, i in enumerate(asked):
            records[i], line = record(rng, i); lines.insert(int((k + rng.random()) * len(lines) / 32), line)
    return "\n".join(lines), records, asked


ap = argparse.ArgumentParser(); ap.add_argument("label"); ap.add_argument("out"); ap.add_argument("--depths", default="100000,200000"); a = ap.parse_args()
for depth in map(int, a.depths.split(",")):
    for kind in ("alike", "text"):
        doc, records, asked = document(kind, depth, random.Random(f"{kind}{depth}"))  # same documents for every arm
        right = other = 0; where = []; speed = None; began = time.time()
        for k, i in enumerate(asked):
            r = post("/v1/chat/completions", {"messages": [{"role": "user", "content": f"{doc}\n\nWhat is the code of record {i:05d}? Answer with the code only."}],
                                              "max_tokens": 3000, "temperature": 0, "cache_prompt": True})
            t = r["timings"]; speed = speed or (t["prompt_n"], t["prompt_per_second"])
            got = re.findall(rf"\b[{CH}]{{6}}\b", r["choices"][0]["message"].get("content") or ""); ok = bool(got) and got[-1] == records[i]
            right += ok; other += (not ok) and bool(got) and got[-1] in records.values()
            if not ok: where.append(round(k / 32, 2))
        row = {"label": a.label, "depth": depth, "kind": kind, "right": right, "of": 32, "other_record": other, "missed_at": where,
               "prompt": speed[0], "prefill": round(speed[1]), "wall": round(time.time() - began)}
        with open(a.out, "a") as f: f.write(json.dumps(row) + "\n")
        print(f"{a.label:8} {depth:>7} {kind:5} found {right}/32, another record's code {other}, prompt {speed[0]} at {speed[1]:.0f} tok/s, {row['wall']} s", flush=True)
