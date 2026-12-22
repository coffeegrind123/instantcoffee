#!/usr/bin/env bash
# Qwen re-verify on ext4 models: 8 greedy prompts per arm (32K), then the 96K spec-on anomaly.
# Wipe instantcoffee-slot-cache before the first b13499 Qwen start (#31669).
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd)
S=$ROOT/context/bench/muse-2026-12-19/helpers
R=$ROOT/context/bench/greedy-b13499
cd "$ROOT"
U=http://host.docker.internal:18080
arm() { # label ctx overrides...
  local label=$1 ctx=$2; shift 2
  echo "== $label $(date -u +%T)"
  if ! UP_LOG=$R/$label.compose.log WITH_OVERRIDES="CTX_SIZE=$ctx DRY_PENALTY_LAST_N=$ctx $*" $S/up_llama.sh coding; then
    echo "UPFAIL $label"; docker logs --tail 60 instantcoffee-llama > $R/$label.uplog 2>&1; return; fi
  ~/claude-host-bridge/hostexec 'nvidia-smi --query-gpu=memory.used --format=csv,noheader' | sed 's/^/nvsmi /'
  timeout 3600 python3 $S/greedy_diff.py run $U $R/$label.json 1024
  docker logs instantcoffee-llama > $R/$label.llama.log 2>&1
  grep -E 'memory breakdown|rs_replay|restore|CUDA0 .*(model|context|compute)' $R/$label.llama.log | head -8
}
wipe() { docker run --rm -v instantcoffee-slot-cache:/s alpine sh -c 'ls -la /s; rm -rf /s/* /s/.[!.]*' ; echo "slot-cache emptied"; }
arm b12019-specon-32k 32768 LLAMA_TAG=server-cuda-b12019
wipe
arm b13499-specoff-32k 32768 LLAMA_TAG=server-cuda-b13499 SPEC_TYPE=
arm b13499-specon-32k 32768 LLAMA_TAG=server-cuda-b13499
arm b12019-specon-96k 98304 LLAMA_TAG=server-cuda-b12019
arm b13499-specon-96k 98304 LLAMA_TAG=server-cuda-b13499
echo QWEN DONE $(date -u +%T)
