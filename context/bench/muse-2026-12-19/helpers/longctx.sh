#!/usr/bin/env bash
# Muse at long context against the micro-batch size (llama.cpp #35562). UBS="512 128 64", DEPTHS.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd); cd "$ROOT" || exit 1
H=context/bench/muse-2026-12-19/helpers; R=context/bench/longctx-${B:-b13597}; mkdir -p $R
export LLAMA_URL=http://host.docker.internal:18080
for ub in ${UBS:-512 128 64}; do
  echo "=== muse -ub $ub $(date -u +%T)"
  UP_LOG=$R/compose.log WITH_OVERRIDES="UBATCH_SIZE=$ub" $H/up_llama.sh muse || { echo UPFAIL; continue; }
  python3 $H/lookalike.py ub$ub $R/results.jsonl --depths ${DEPTHS:-100000,200000}
done
docker rm -f instantcoffee-llama >/dev/null
