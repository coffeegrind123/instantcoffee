#!/usr/bin/env bash
# agent_bench at each reasoning effort, through forge and pi. EFFORTS, REPS, MODE, TAG.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd); cd "$ROOT" || exit 1
M=${MODE:-muse}; H=context/bench/muse-2026-12-19/helpers; R=context/bench/agent-$M-${B:-b13597}; mkdir -p $R
export LLAMA_URL=http://host.docker.internal:18080 FORGE_URL=http://host.docker.internal:18081
export MODEL_ALIAS=$(grep '^MODEL_ALIAS=' modes/$M.env | cut -d= -f2) CTX_SIZE=$(grep '^CTX_SIZE=' modes/$M.env | cut -d= -f2)
for e in ${EFFORTS:-medium high}; do
  echo "=== $M $e $(date -u +%T)"
  UP_LOG=$R/compose.log WITH_OVERRIDES="REASONING_EFFORT=$e" $H/up_llama.sh $M || { echo UPFAIL; exit 1; }
  $H/withmode.sh $M docker compose up -d --no-deps forge >> $R/compose.log 2>&1
  for i in $(seq 1 40); do [ "$(curl -s -o /dev/null -w '%{http_code}' -m4 $FORGE_URL/health)" = 200 ] && break; sleep 2; done
  docker inspect instantcoffee-llama --format '{{join .Args " "}}' | grep -oE '"reasoning_effort": "[a-z]+"'
  python3 $H/agent_bench/run.py $e $R --reps ${REPS:-3} || exit 1
  docker logs instantcoffee-llama 2>&1 | grep -iE 'illegal memory|CUDA error|GGML_ASSERT' | head -3
done
docker rm -f instantcoffee-llama; docker stop instantcoffee-forge
