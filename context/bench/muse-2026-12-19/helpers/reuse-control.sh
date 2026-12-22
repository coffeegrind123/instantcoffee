#!/usr/bin/env bash
# spec_reuse_probe s2 t8 on coding b12019: control for the b13499 per-switch full re-prefill.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd)
cd "$ROOT"
S=context/bench/muse-2026-12-19/helpers; R=context/bench/verify-b13499
export LLAMA_URL=http://host.docker.internal:18080 MODEL_ALIAS=qwen3.8-27b
echo "=== coding b12019 up $(date -u +%T) load $(cut -d' ' -f1 /proc/loadavg)"
UP_LOG=$R/b12019.compose.log WITH_OVERRIDES="LLAMA_TAG=server-cuda-b12019" $S/up_llama.sh coding || { echo UPFAIL; exit 1; }
python3 scripts/spec_reuse_probe.py --label coding-b12019 --sessions 2 --turns 8 --out $R/reuse-b12019.jsonl > $R/reuse-b12019.txt 2>&1; tail -18 $R/reuse-b12019.txt
docker logs instantcoffee-llama > $R/llama-b12019.log 2>&1
echo "b12019: full-reprocess $(grep -c 'forcing full prompt re-processing' $R/llama-b12019.log) restored-ckpt $(grep -c 'restored context checkpoint' $R/llama-b12019.log) cache-restore $(grep -c 'prompt cache restore took' $R/llama-b12019.log)"
grep -E "cache state:" $R/llama-b12019.log | tail -4
echo CONTROL DONE $(date -u +%T)
