#!/usr/bin/env bash
# Is Muse slow because the card is full? Image cap 4096 (as shipped) against 1024, which frees ~1.2 GiB, alternating so
# that whatever the desktop and other sessions are doing hits both. ROUNDS, DEPTH.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd); cd "$ROOT" || exit 1
H=context/bench/muse-2026-12-19/helpers; R=context/bench/headroom-${B:-b13597}; mkdir -p $R
export LLAMA_URL=http://host.docker.internal:18080
smi() { docker exec instantcoffee-llama nvidia-smi --query-gpu=memory.used,utilization.gpu,power.draw --format=csv,noheader; }
for r in $(seq ${ROUNDS:-2}); do
  for cap in 4096 1024; do
    echo "=== round $r cap $cap $(date -u +%T) load $(cut -d' ' -f1 /proc/loadavg)"
    UP_LOG=$R/compose.log WITH_OVERRIDES="IMAGE_MAX_TOKENS=$cap" $H/up_llama.sh muse || { echo UPFAIL; continue; }
    (sleep 40; echo "  during: $(smi)") &
    python3 $H/depth_decode.py ${DEPTH:-150000} cap$cap; wait
    docker logs instantcoffee-llama 2>&1 | grep 'prompt processing, n_tokens' | awk 'match($0,/n_tokens = *[0-9]+/){n=substr($0,RSTART+11,RLENGTH-11)+0} match($0,/t = *[0-9.]+/){t=substr($0,RSTART+4,RLENGTH-4)+0; if(n>pn&&t>pt){v=(n-pn)/(t-pt); if(!lo||v<lo)lo=v; if(v>hi)hi=v} pn=n;pt=t} END{printf "  prompt speed between log lines: %d-%d tok/s\n",lo,hi}'
  done
done
docker rm -f instantcoffee-llama >/dev/null
