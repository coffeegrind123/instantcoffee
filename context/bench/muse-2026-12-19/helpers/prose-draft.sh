#!/usr/bin/env bash
# DFlash draft length on prose, at the mode's own sampling (DRY included). NS="7 4 5", REPS answers pairs per length.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd); cd "$ROOT" || exit 1
M=${MODE:-prose}; H=context/bench/muse-2026-12-19/helpers; R=context/bench/prose-draft-${B:-b13597}; mkdir -p $R
export LLAMA_URL=http://host.docker.internal:18080
for n in ${NS:-7 4 5}; do
  echo "=== $M n-max $n $(date -u +%T)"
  UP_LOG=$R/compose.log WITH_OVERRIDES="SPEC_DRAFT_N_MAX=$n" $H/up_llama.sh $M || { echo UPFAIL; continue; }
  for _ in $(seq ${REPS:-5}); do python3 $H/depth_decode.py 2000 n$n; done > $R/$M-n$n.txt 2>&1
  python3 - $R/$M-n$n.txt <<'P'
import re, sys
r = [(float(a), int(b), int(c), int(d)) for a, b, c, d in re.findall(r"prose:.*?decode ([\d.]+) tok/s over (\d+) draft (\d+)/(\d+)", open(sys.argv[1]).read())]
t = sorted(x[0] for x in r)
print(f"  {len(r)} answers: {sum(x[1] for x in r) / sum(x[1] / x[0] for x in r):.1f} tok/s overall, range {t[0]:.0f}-{t[-1]:.0f}, accepted {sum(x[2] for x in r) / sum(x[3] for x in r):.2f}")
P
done
docker rm -f instantcoffee-llama >/dev/null
