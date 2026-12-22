#!/usr/bin/env bash
# unsloth UD-Q4_K_XL V3.1 against the V3 in use: coding task, speed and VRAM, room in coding-128k, then KLD against Q8_0.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd); cd "$ROOT" || exit 1
B=b13597; H=context/bench/muse-2026-12-19/helpers; R=context/bench/ud-v31-$B; mkdir -p $R
export LLAMA_URL=http://host.docker.internal:18080 MODEL_ALIAS=qwen3.8-27b
NEW=unsloth-v3.1/Qwen3.8-27B-UD-Q4_K_XL-V3.1.gguf; OLD=Qwen3.8-27B-UD-Q4_K_XL.gguf
vram() { docker exec instantcoffee-llama nvidia-smi --query-gpu=memory.used --format=csv,noheader; }
for a in v31:$NEW v3:$OLD; do
  echo "=== coding ${a%%:*} $(date -u +%T)"
  UP_LOG=$R/compose.log WITH_OVERRIDES="GGUF_FILE=${a#*:}" $H/up_llama.sh coding || { echo UPFAIL; continue; }
  echo "vram idle $(vram)"
  python3 scripts/bench_quality.py --level medium --repeat 2 > $R/quality-${a%%:*}.txt 2>&1; grep -E '^medium ' $R/quality-${a%%:*}.txt
  python3 scripts/spec_reuse_probe.py --label ${a%%:*} --sessions 1 --turns 8 --temperature 1.0 --out $R/spec-${a%%:*}.jsonl 2>&1 | tail -1
done
echo "=== coding-128k v31 $(date -u +%T)"
UP_LOG=$R/compose.log WITH_OVERRIDES="GGUF_FILE=$NEW" $H/up_llama.sh coding-128k && {
  echo "vram idle $(vram)"
  python3 $H/soak.py 128k-v31 $R/soak-128k-v31.jsonl --minutes 20 --max-ctx 115000; echo "vram after $(vram)"; }
docker rm -f instantcoffee-llama >/dev/null
echo "=== KLD $(date -u +%T)"
B=$B TESTS=$NEW,/models2/$OLD $H/kld-b13499.sh
echo "V31 DONE $(date -u +%T)"
