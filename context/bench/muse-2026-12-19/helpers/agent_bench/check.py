#!/usr/bin/env python3
"""check.py <dir>: score a task directory against hidden checks read from stdin. Prints {"check": true|"error"}."""
import json, os, sys, threading
sys.dont_write_bytecode = True
root = os.path.abspath(sys.argv[1]); sys.path.insert(0, root); os.chdir(root)
source = sys.stdin.read(); results = {}; names = [l.split("(")[0][4:] for l in source.splitlines() if l.startswith("def check_")]
space = {}
def one(name, call):
    def run():
        try:
            call(); results[name] = True
        except BaseException as e: results[name] = f"{type(e).__name__}: {e}"[:160]
    t = threading.Thread(target=run, daemon=True); t.start(); t.join(12)
    results.setdefault(name, "timeout")
one("import", lambda: exec(compile(source, "checks", "exec"), space))
ok = results.pop("import")
for n in names:
    one(n, space[n]) if ok is True else results.__setitem__(n, f"import failed: {ok}")
print(json.dumps(results)); sys.stdout.flush(); os._exit(0)
