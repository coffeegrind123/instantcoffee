import json,sys,glob,os
# token-weighted decode (sum tokens / sum decode seconds), acceptance, per file
for f in sorted(sys.argv[1:]):
    rows=[json.loads(l) for l in open(f) if l.strip()]
    rows=[r for r in rows if r.get("status")==200]
    if not rows: continue
    n=sum(r["predicted_n"] for r in rows); t=sum(r["predicted_n"]/r["predicted_tps"] for r in rows)
    dn=sum(r.get("draft_n") or 0 for r in rows); da=sum(r.get("draft_accepted") or 0 for r in rows)
    acc=f"{da/dn:.3f}" if dn else "-"
    wall=sum(r["wall_s"] for r in rows)
    print(f"{os.path.basename(f):28s} turns {len(rows):2d} tok {n:6d} decode {n/t:6.1f} tok/s  accept {acc}  wall {wall:6.1f}s")
