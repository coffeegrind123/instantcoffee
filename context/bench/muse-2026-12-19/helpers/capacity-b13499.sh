#!/usr/bin/env bash
# Qwen window sweep on b13499 (session 6 step 2): 128K / 160K / 200K at depth, each a
# separate capacity-probe run because --bench-args applies to every config in a run.
# The mode's keys are exported (env beats .env in both lib.sh and compose), except the
# window keys, which capacity-probe writes to .env itself. ARMS="128 160 200 gsq200".
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd)
cd "$ROOT" || exit 1
H=context/bench/muse-2026-12-19/helpers
OUT=context/bench/capacity-b13499; mkdir -p $OUT

arm() { # arm <label> <mode> <ctx> <prompt-len> <models dir>
  (
    while IFS= read -r l; do
      [[ "$l" =~ ^[[:space:]]*([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]] || continue
      case "${BASH_REMATCH[1]}" in CTX_SIZE|DRY_PENALTY_LAST_N) continue ;; esac
      export "${BASH_REMATCH[1]}=${BASH_REMATCH[2]}"
    done < modes/$2.env
    export STACK_BACKEND=local LLAMA_TAG=${TAG:-server-cuda-b13499} LLAMA_PORT=18080 FORGE_PORT=18081
    export BENCH_TIMEOUT=2400 MODELS_DIR=$5
    [ "$5" = llm-models-ext4 ] && export COMPOSE_FILE="$PWD/docker-compose.yml:$PWD/$H/models-ext4.override.yml"
    docker run --rm --privileged alpine sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches' >/dev/null 2>&1
    echo "=== $1 $(date -u +%T) load $(cut -d' ' -f1 /proc/loadavg) avail $(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo) MiB"
    ./scripts/capacity-probe.sh --results-dir $OUT --wait-timeout 1500 \
      --config "$1|CTX_SIZE=$3" --bench prefill --bench-args "--prompt-len $4"
    echo "=== $1 exit $? $(date -u +%T)"
  )
}

for a in ${ARMS:-128 160 200 gsq200}; do
  case $a in
    128)    arm ud-128k${SUFFIX:-} coding      131072 125000 llm-models-ext4 ;;
    160)    arm ud-160k  coding      163840 155000 llm-models-ext4 ;;
    200)    arm ud-200k  coding      204800 195000 llm-models-ext4 ;;
    gsq200) arm gsq-200k coding-192k 204800 195000 //d/llm-models ;;
  esac
done
docker stop instantcoffee-llama >/dev/null 2>&1
echo CAPACITY DONE $(date -u +%T)
