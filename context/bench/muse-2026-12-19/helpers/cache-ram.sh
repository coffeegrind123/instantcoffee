#!/usr/bin/env bash
# Two sessions on one slot at each CACHE_RAM, in a mode as shipped: prompts re-read, and free memory in the VM.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd); cd "$ROOT" || exit 1
M=${MODE:-coding}; H=context/bench/muse-2026-12-19/helpers; R=context/bench/cache-ram-${B:-b13597}; mkdir -p $R
export LLAMA_URL=http://host.docker.internal:18080 MODEL_ALIAS=qwen3.8-27b
for ram in ${RAMS:-4096 6144 8192}; do
  o=$R/$M-$ram; echo "=== $M CACHE_RAM=$ram $(date -u +%T)"
  UP_LOG=$R/compose.log WITH_OVERRIDES="CACHE_RAM=$ram" $H/up_llama.sh $M || { echo UPFAIL; continue; }
  (while sleep 2; do awk '/MemAvailable/{a=$2}/SwapTotal/{t=$2}/SwapFree/{f=$2}END{print int(a/1024), int((t-f)/1024)}' /proc/meminfo; done) > $o.mem & W=$!
  python3 scripts/spec_reuse_probe.py --label ram$ram --sessions 2 --turns 10 --temperature 1.0 --out $o.jsonl > $o.txt 2>&1
  kill $W
  python3 - $o.jsonl <<'P'
import json, sys
r = [x for x in map(json.loads, open(sys.argv[1])) if x.get("prompt_n")]
big = [x for x in r[2:] if x["prompt_n"] > 8000]  # a turn adds ~3K; more than that is a re-read
print(f"  re-read in {len(big)} of {len(r)} turns, {sum(x['prompt_n'] for x in big)} tokens; wall {sum(x['wall_s'] for x in r):.0f} s; largest prompt {max(x['prompt_n'] + (x['cache_n'] or 0) for x in r)}")
P
  echo "  least available $(sort -n $o.mem | head -1 | cut -d' ' -f1) MiB, most swap $(cut -d' ' -f2 $o.mem | sort -n | tail -1) MiB"
  docker logs instantcoffee-llama 2>&1 | grep -E 'cache state:' | tail -1
done
docker rm -f instantcoffee-llama >/dev/null
