#!/usr/bin/env bash
# The Pi-Agent v4 LoRA on Muse: VRAM, drafter speed and acceptance, tool calls, agent_bench. ARMS="plain pi pi+sca".
# plain has its agent_bench record already (agent-muse-b13597-newmsg, medium), so it runs the short checks only.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd); cd "$ROOT" || exit 1
H=context/bench/muse-2026-12-19/helpers; R=context/bench/pi-lora-${B:-b13597}; mkdir -p $R
export LLAMA_URL=http://host.docker.internal:18080 FORGE_URL=http://host.docker.internal:18081 OBSERVE_URL=
export MODEL_ALIAS=muse-glimmer-1.5-30b CTX_SIZE=$(grep '^CTX_SIZE=' modes/muse.env | cut -d= -f2)
PI=pi-agent-lora/Muse-Glimmer-1.5-30B-Pi-Agent-v4-LoRA-F16.gguf; SCA=GGUF/Muse-Glimmer-1.5-30B-SCA-F32-LoRA.gguf
vram() { docker exec instantcoffee-llama nvidia-smi --query-gpu=memory.used --format=csv,noheader; }
for a in ${ARMS:-plain pi pi+sca}; do
  case $a in plain) L=;; pi) L=$PI;; pi+sca) L=$PI,/models/$SCA;; esac
  echo "=== $a $(date -u +%T)"
  UP_LOG=$R/compose.log WITH_OVERRIDES="LORA_FILE=$L ${EXTRA:-}" $H/up_llama.sh muse || { echo UPFAIL; docker logs instantcoffee-llama 2>&1 | tail -5; continue; }
  docker logs instantcoffee-llama 2>&1 | grep -iE 'lora' | tail -4 | cut -c1-160
  $H/withmode.sh muse docker compose up -d --no-deps forge >> $R/compose.log 2>&1
  for i in $(seq 1 40); do [ "$(curl -s -o /dev/null -w '%{http_code}' -m4 $FORGE_URL/health)" = 200 ] && break; sleep 2; done
  echo "vram idle $(vram)"
  python3 scripts/spec_reuse_probe.py --label $a --sessions 2 --turns 6 --temperature 1.0 --out $R/spec-$a.jsonl > $R/spec-$a.txt 2>&1
  python3 - $R/spec-$a.jsonl <<'P'
import json, sys
r = [x for x in map(json.loads, open(sys.argv[1])) if x.get("predicted_tps")]
print(f"  drafter: {sum(x['predicted_n'] for x in r) / sum(x['predicted_n'] / x['predicted_tps'] for x in r):.0f} tok/s, accepted {sum(x['draft_accepted'] for x in r) / sum(x['draft_n'] for x in r):.2f}, {len(r)} turns")
P
  python3 $H/muse_short_tools.py dotted --runs 12 > $R/dotted-$a.txt 2>&1; tail -2 $R/dotted-$a.txt
  LLAMA_URL=$FORGE_URL python3 scripts/bench_tools.py > $R/tools-$a.txt 2>&1; tail -3 $R/tools-$a.txt
  [ $a = plain ] || python3 $H/agent_bench/run.py $a $R --reps ${REPS:-3}
  echo "vram after $(vram)"
done
docker rm -f instantcoffee-llama; docker stop instantcoffee-forge
