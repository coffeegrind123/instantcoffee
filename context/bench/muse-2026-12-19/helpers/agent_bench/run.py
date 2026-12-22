#!/usr/bin/env python3
"""Drive pi through forge on every task and score the result.   run.py <label> <out dir> [--reps N] [--only a,b]

The server's own effort is what is measured: one server start per label. The model gets a shell, so pi runs in a
throwaway container with no mounts, and its code is scored in another with no network.
"""
import argparse, io, json, os, subprocess, sys, tarfile, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import control
IMAGE = "pi-agent:latest"
FORGE = os.environ.get("FORGE_URL", "http://host.docker.internal:18081")
MODEL = os.environ["MODEL_ALIAS"]
LIMIT = int(os.environ.get("TASK_TIMEOUT", "1200"))
PROMPT = ("{issue}\n\nFind the cause and fix it. SPEC.md says how this package must behave: wherever the code does not do what the spec "
          "says, fix the code too, not only the reported problem. Keep the public names and signatures. There are no tests here; "
          "write and run your own if that helps. Stop when you are confident the package follows the spec.")


def pack(files):
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w") as t:
        for name, text in files.items():
            data = text.encode(); info = tarfile.TarInfo(name); info.size = len(data); info.mode = 0o644; t.addfile(info, io.BytesIO(data))
    return b.getvalue()


def docker(args, script, stdin, timeout):
    return subprocess.run(["docker", "run", "-i", "--rm", "--memory", "2g", "--cpus", "4", *args, "--entrypoint", "sh", IMAGE, "-c", script],
                          input=stdin, capture_output=True, timeout=timeout)


def solve(task):
    files = {f"w/{k}": v for k, v in control.broken(task, task["bugs"])[0].items()}
    files["agent/models.json"] = json.dumps({"providers": {"forge": {
        "baseUrl": FORGE + "/v1", "api": "openai-completions", "apiKey": "local",
        "compat": {"supportsDeveloperRole": False, "supportsReasoningEffort": False},
        "models": [{"id": MODEL, "name": MODEL, "contextWindow": int(os.environ.get("CTX_SIZE", "262144")), "maxTokens": 8192, "input": ["text"], "reasoning": False}]}}})
    files["prompt"] = PROMPT.format(issue=task["issue"])
    script = ('mkdir /t && cd /t && tar x && cd w && git init -q . && '
              f'timeout {LIMIT} pi -p --mode json --offline --agent-dir /t/agent --provider forge --model {MODEL} --no-session --no-extensions '
              '--no-skills --no-context-files --no-mcp --tools read,bash,edit,write "$(cat ../prompt)" >../events 2>../stderr </dev/null; '
              'echo $? >../rc; rm -rf .git; cd .. && tar c w events stderr rc')
    began = time.time()
    p = docker([], script, pack(files), LIMIT + 120)
    wall = time.time() - began
    out = {}
    with tarfile.open(fileobj=io.BytesIO(p.stdout)) as t:
        for m in t:
            if m.isfile() and m.size < 50_000_000:
                out[m.name] = t.extractfile(m).read().decode("utf-8", "replace")
    return out, wall


def grade(files, checks):
    files = {f"w/{k}": v for k, v in files.items()}
    files["check.py"] = open(os.path.join(HERE, "check.py")).read(); files["checks"] = checks
    p = docker(["--network", "none"], "mkdir /t && cd /t && tar x && timeout 280 python3 check.py w < checks", pack(files), 320)
    try:
        return json.loads(p.stdout.decode().strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"crash": p.stderr.decode()[-200:] or "no output"}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("label"); ap.add_argument("out"); ap.add_argument("--reps", type=int, default=3); ap.add_argument("--only")
    a = ap.parse_args(); os.makedirs(a.out, exist_ok=True)
    if control.main():
        return 1
    tasks = [t for t in control.TASKS if not a.only or t["name"] in a.only.split(",")]
    log = os.path.join(a.out, "results.jsonl")
    done = {(r["label"], r["task"], r["rep"]) for r in map(json.loads, open(log))} if os.path.exists(log) else set()
    for rep in range(1, a.reps + 1):
        for t in tasks:
            if (a.label, t["name"], rep) in done:
                continue  # an interrupted run picks up where it stopped
            out, wall = solve(t)
            files = {k[2:]: v for k, v in out.items() if k.startswith("w/")}
            result = grade(files, t["checks"])
            tokens = turns = calls = 0
            for line in out.get("events", "").splitlines():
                try: e = json.loads(line)
                except ValueError: continue
                if e.get("type") == "message_end" and e.get("message", {}).get("role") == "assistant":
                    turns += 1; tokens += (e["message"].get("usage") or {}).get("output", 0)
                    calls += sum(c.get("type") == "toolCall" for c in e["message"].get("content") or [])
            good = sum(v is True for v in result.values())
            row = {"label": a.label, "task": t["name"], "rep": rep, "passed": good, "checks": len(result), "wall": round(wall, 1), "turns": turns,
                   "calls": calls, "tokens": tokens, "rc": out.get("rc", "").strip(), "failed": {k: v for k, v in result.items() if v is not True}}
            with open(os.path.join(a.out, "results.jsonl"), "a") as f: f.write(json.dumps(row) + "\n")
            stem = os.path.join(a.out, f"{a.label}-{t['name']}-{rep}")
            json.dump({"files": {k: v for k, v in files.items() if k in t["files"]}, "stderr": out.get("stderr", "")[-2000:]}, open(stem + ".json", "w"), indent=1)
            open(stem + ".events", "w").write(out.get("events", ""))
            print(f"{a.label:7} {t['name']:8} #{rep} {good:>2}/{len(result)} wall {wall:6.1f}s turns {turns:>3} calls {calls:>3} tokens {tokens:>6} rc {row['rc']} {list(row['failed'])}", flush=True)
    return 0
if __name__ == "__main__":
    raise SystemExit(main())
