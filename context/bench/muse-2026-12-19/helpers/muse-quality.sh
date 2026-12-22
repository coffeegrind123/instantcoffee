#!/usr/bin/env bash
# Muse quality vs coding, both on b13499 with each mode's shipped settings
# (muse: draft-dflash n6 probabilistic, 256K; coding: its own spec + window).
# bench_quality --repeat 2 (one grid cell is one sample), bench_tools, bench --full;
# then the 256K needle with the drafter on and the over-window control.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd)
S=$ROOT/context/bench/muse-2026-12-19/helpers
R=${R:-$ROOT/context/bench/muse-2026-12-19/quality}
mkdir -p $R; cd "$ROOT"
export LLAMA_URL=http://host.docker.internal:18080 OBSERVE_URL=
run() { # mode label
  local mode=$1 label=$2
  echo "=== $label up $(date -u +%T) load $(cut -d' ' -f1 /proc/loadavg)"
  if ! UP_LOG=$R/$label.compose.log WITH_OVERRIDES="LLAMA_TAG=server-cuda-b13499" $S/up_llama.sh $mode; then
    echo "UPFAIL $label"; docker logs --tail 60 instantcoffee-llama > $R/$label.uplog 2>&1; return 1; fi
  export MODEL_ALIAS=$(grep '^MODEL_ALIAS=' modes/$mode.env | cut -d= -f2)
  export CTX_SIZE=$(grep '^CTX_SIZE=' modes/$mode.env | cut -d= -f2)
  echo "--- $label bench_quality $(date -u +%T)"
  python3 scripts/bench_quality.py --repeat 2 > $R/$label.quality.txt 2>&1; tail -12 $R/$label.quality.txt
  echo "--- $label bench_tools $(date -u +%T)"
  python3 scripts/bench_tools.py > $R/$label.tools.txt 2>&1; tail -8 $R/$label.tools.txt
  echo "--- $label bench --full $(date -u +%T)"
  python3 scripts/bench.py --full --repeat 2 > $R/$label.bench.txt 2>&1; tail -18 $R/$label.bench.txt
}
run muse muse
echo "--- muse needle 250K (drafter on) $(date -u +%T)"
NEEDLE_REASONING_EFFORT=low NEEDLE_MAX_TOKENS=1024 python3 scripts/ctx_needle.py --tokens 250000 > $R/muse.needle.txt 2>&1; tail -6 $R/muse.needle.txt
NEEDLE_REASONING_EFFORT=low NEEDLE_MAX_TOKENS=1024 python3 scripts/ctx_needle.py --tokens 1000 --control 270000 > $R/muse.needle-control.txt 2>&1; tail -4 $R/muse.needle-control.txt
~/claude-host-bridge/hostexec 'nvidia-smi --query-gpu=memory.used --format=csv,noheader' | sed 's/^/nvsmi after needle /'
docker logs instantcoffee-llama > $R/muse.llama.log 2>&1
echo "holes-warnings: $(grep -c 'did not run on every prefill' $R/muse.llama.log)"
run coding coding
docker logs instantcoffee-llama > $R/coding.llama.log 2>&1
echo QUALITY DONE $(date -u +%T)
