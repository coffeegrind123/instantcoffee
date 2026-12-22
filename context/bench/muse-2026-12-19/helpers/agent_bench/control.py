#!/usr/bin/env python3
"""The benchmark's own control: the correct package passes every check, each bug alone fails at least one."""
import concurrent.futures, json, os, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import tasks_a, tasks_b
TASKS = tasks_a.TASKS + tasks_b.TASKS


def broken(task, bugs):
    """Plant bugs. Some touch the same line, so when several are planted a clashing one is left out."""
    files, planted = dict(task["files"]), 0
    for bug in bugs:
        trial = dict(files)
        for path, old, new in bug:
            if trial[path].count(old) != 1:
                assert len(bugs) > 1, (task["name"], path, trial[path].count(old), old)
                break
            trial[path] = trial[path].replace(old, new)
        else:
            files, planted = trial, planted + 1
    return files, planted


def write(files, root):
    for name, text in files.items():
        p = os.path.join(root, name); os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write(text)


def score(files, checks):
    with tempfile.TemporaryDirectory() as d:
        write(files, d)
        p = subprocess.run([sys.executable, os.path.join(HERE, "check.py"), d], input=checks, capture_output=True, text=True, timeout=300)
        return json.loads(p.stdout) if p.stdout else {"crash": p.stderr[-300:]}


def main():
    jobs = [(t, i) for t in TASKS for i in [None, "all"] + list(range(len(t["bugs"])))]
    pick = lambda t, i: [] if i is None else t["bugs"] if i == "all" else [t["bugs"][i]]
    with concurrent.futures.ThreadPoolExecutor(8) as ex:
        out = list(ex.map(lambda j: score(broken(j[0], pick(*j))[0], j[0]["checks"]), jobs))
    bad = 0
    for (t, i), r in zip(jobs, out):
        fails = [k for k, v in r.items() if v is not True]
        ok = (not fails) if i is None else bool(fails)
        bad += not ok
        if i is None or i == "all" or not ok:
            print(f"{'ok ' if ok else 'BAD'} {t['name']:8} {'reference' if i is None else 'all bugs' if i == 'all' else f'bug {i}'}: {len(r) - len(fails)}/{len(r)} checks" + (f", {broken(t, t['bugs'])[1]} of {len(t['bugs'])} bugs planted" if i == "all" else "") + ("" if ok or i is not None else f" {[(k, r[k]) for k in fails]}"))
    print("control", "PASSED" if not bad else f"FAILED ({bad})"); return bad
if __name__ == "__main__":
    raise SystemExit(bool(main()))
