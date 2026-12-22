#!/usr/bin/env bash
# Same probe as qwen-verify.sh's checkpoint step, coding b13499, CACHE_RAM=4096.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd)
cd "$ROOT"
S=context/bench/muse-2026-12-19/helpers; R=context/bench/verify-b13499
export LLAMA_URL=http://host.docker.internal:18080 MODEL_ALIAS=qwen3.8-27b
echo "=== coding b13499 cache4096 up $(date -u +%T)"
UP_LOG=$R/c4096.compose.log WITH_OVERRIDES="LLAMA_TAG=server-cuda-b13499 CACHE_RAM=4096" $S/up_llama.sh coding || { echo UPFAIL; exit 1; }
docker inspect instantcoffee-llama --format '{{join .Args " "}}' | grep -o -- '--cache-ram [0-9]*'
python3 scripts/spec_reuse_probe.py --label coding-b13499-c4096 --sessions 2 --turns 8 --out $R/reuse-c4096.jsonl > $R/reuse-c4096.txt 2>&1; tail -18 $R/reuse-c4096.txt
docker logs instantcoffee-llama > $R/llama-c4096.log 2>&1
echo "full-reprocess $(grep -c 'forcing full prompt re-processing' $R/llama-c4096.log) cache-restore $(grep -c 'prompt cache restore took' $R/llama-c4096.log)"
grep "cache state:" $R/llama-c4096.log | tail -3
docker stats --no-stream --format '{{.Name}} {{.MemUsage}}' instantcoffee-llama
echo C4096 DONE $(date -u +%T)
