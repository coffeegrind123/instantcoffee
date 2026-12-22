#!/usr/bin/env bash
# Muse vision on build B: INT4 projector on the GPU and on the CPU, at the mode's 256K with the drafter.
# Per arm: VRAM idle and after images, vision_probe, then drafter speed on text (a full card evicts).
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd); cd "$ROOT" || exit 1
B=${B:?}; H=context/bench/muse-2026-12-19/helpers; R=context/bench/vision-$B; mkdir -p $R
export LLAMA_URL=http://host.docker.internal:18080 FORGE_URL=http://host.docker.internal:18081 MODEL_ALIAS=muse-glimmer-1.5-30b
vram() { docker exec instantcoffee-llama nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader; }
for a in ${ARMS:-gpu cpu}; do
  X="-n|8192|--load-mode|none"; [ $a = cpu ] && X="$X|--no-mmproj-offload"
  echo "=== $a $(date -u +%T)"
  UP_LOG=$R/compose.log WITH_OVERRIDES="LLAMA_TAG=server-cuda-$B MMPROJ_FILE=mmproj-Muse-Glimmer-1.5-30B-INT4.gguf LLAMA_EXTRA_FLAGS=$X" $H/up_llama.sh muse || { echo UPFAIL; continue; }
  $H/withmode.sh muse docker compose up -d --no-deps forge > $R/forge-up.log 2>&1
  for i in $(seq 1 40); do [ "$(curl -s -o /dev/null -w '%{http_code}' -m4 $FORGE_URL/health)" = 200 ] && break; sleep 2; done
  echo "vram idle $(vram)"
  python3 $H/vision_probe.py 2>&1 | tee $R/probe-$a.txt
  echo "vram after images $(vram)"
  python3 scripts/spec_reuse_probe.py --label vision-$a --sessions 2 --turns 6 --out $R/spec-$a.jsonl > $R/spec-$a.txt 2>&1; tail -1 $R/spec-$a.txt
  echo "vram after text $(vram)"
  docker logs instantcoffee-llama > $R/$a.llama.log 2>&1; grep -iE 'out of memory|failed to alloc| E ' $R/$a.llama.log | grep -v ctx_other | head -5
done
docker rm -f instantcoffee-llama >/dev/null; docker stop instantcoffee-forge >/dev/null
