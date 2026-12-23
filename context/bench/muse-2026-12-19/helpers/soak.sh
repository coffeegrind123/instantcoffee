#!/usr/bin/env bash
# Crash soak at each arm's own mode settings. ARMS="qwen-dflash qwen-mtp muse", MIN=minutes per arm, B=build.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd); cd "$ROOT" || exit 1
B=${B:-b13597}; H=context/bench/muse-2026-12-19/helpers; R=context/bench/soak-$B; mkdir -p $R
export LLAMA_URL=http://host.docker.internal:18080
D="DRAFT_GGUF_FILE=Qwen3.8-27B-DFlash2-Q4_K_M.gguf SPEC_TYPE=draft-dflash SPEC_DRAFT_N_MAX=7 SPEC_DRAFT_SAMPLING=probabilistic"
arm() { # label mode overrides [max context]
  case " ${ARMS:-qwen-dflash qwen-mtp muse} " in *" $1 "*) ;; *) return ;; esac
  echo "=== $1 $(date -u +%T)"
  UP_LOG=$R/compose.log WITH_OVERRIDES="LLAMA_TAG=server-cuda-$B $3" $H/up_llama.sh $2 || { echo "UPFAIL $1"; return; }
  # A card that fills up pages to host memory: no error, but every number halves.
  # One nvidia-smi for the whole arm: under WSL2 each launch is reported to leak driver memory on Windows.
  docker exec instantcoffee-llama nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -l 10 > $R/$1.vram 2>/dev/null & V=$!
  python3 $H/soak.py $1 $R/$1.jsonl --minutes ${MIN:-60} --max-ctx ${4:-75000} 2>&1 | tee $R/$1.txt
  kill $V; echo "VRAM MiB: first $(head -1 $R/$1.vram), highest $(sort -n $R/$1.vram | tail -1)"
  docker logs instantcoffee-llama > $R/$1.llama.log 2>&1
  echo "restarts $(docker inspect -f '{{.RestartCount}}' instantcoffee-llama); faults $(grep -ciE 'illegal memory|CUDA error|GGML_ASSERT|watchdog:' $R/$1.llama.log); hole warnings $(grep -c 'did not run on every prefill' $R/$1.llama.log)"
}
arm qwen-dflash coding "$D"
arm qwen-mtp coding "SPEC_TYPE=ngram-map-k,draft-mtp SPEC_DRAFT_N_MAX=4 SPEC_DRAFT_SAMPLING= DRAFT_MODEL_REPO= DRAFT_GGUF_FILE="
arm qwen-128k-ub256 coding-128k "$D UBATCH_SIZE=256" 115000
arm qwen-128k-b512 coding-128k "$D UBATCH_SIZE=256 LLAMA_EXTRA_FLAGS=-n|8192|--load-mode|none|-b|512" 115000
arm qwen-128k-b512-ub512 coding-128k "$D LLAMA_EXTRA_FLAGS=-n|8192|--load-mode|none|-b|512" 115000
arm qwen-128k-mtp coding-128k "" 115000
arm qwen-128k-mtp-q8 coding-128k "" 115000
arm qwen-128k-mtp-f16 coding-128k "SPEC_DRAFT_CACHE_TYPE_K= SPEC_DRAFT_CACHE_TYPE_V=" 115000
arm uc-128k-dflash uc-coding "" 115000
arm uc-128k-mtp uc-coding "SPEC_TYPE=ngram-map-k,draft-mtp SPEC_DRAFT_N_MAX=4 SPEC_DRAFT_SAMPLING= DRAFT_MODEL_REPO= DRAFT_GGUF_FILE=" 115000
arm muse muse ""
docker rm -f instantcoffee-llama >/dev/null
