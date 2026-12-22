#!/usr/bin/env bash
# The three 2026-12-22 fixes on the real models: image cap before/after, budget message old/new, hang detection.
# Three server starts. The hang threshold is 6 probes (90 s) here, under the ~110 s a 240K prompt takes, so a long
# prefill surviving is a real result.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd); cd "$ROOT" || exit 1
H=context/bench/muse-2026-12-19/helpers; R=context/bench/fixes-b13597; mkdir -p $R
export LLAMA_URL=http://host.docker.internal:18080 FORGE_URL=http://host.docker.internal:18081 MODEL_ALIAS=muse-glimmer-1.5-30b
vram() { docker exec instantcoffee-llama nvidia-smi --query-gpu=memory.used --format=csv,noheader; }
up() { echo "=== $1 $2 $(date -u +%T)"; UP_LOG=$R/compose.log WITH_OVERRIDES="LLAMA_HANG_KILL_AFTER=6 $2" $H/up_llama.sh $1 || exit 1; echo "vram idle $(vram)"; }
stalls() { docker exec instantcoffee-llama cat /run/llama-watchdog/stalls 2>/dev/null; }

if [ -z "${HANG_ONLY:-}" ]; then
up muse IMAGE_MAX_TOKENS=
python3 $H/small_text_probe.py 2>&1 | tee $R/small-text-1024.txt; echo "vram after images $(vram)"
python3 $H/budget_message.py 2>&1 | tee $R/budget-muse.txt

fi
up muse
if [ -z "${HANG_ONLY:-}" ]; then
$H/withmode.sh muse docker compose up -d --no-deps forge > $R/forge-up.log 2>&1
for i in $(seq 1 40); do [ "$(curl -s -o /dev/null -w '%{http_code}' -m4 $FORGE_URL/health)" = 200 ] && break; sleep 2; done
python3 $H/vision_probe.py 2>&1 | tee $R/vision-4096.txt
python3 $H/small_text_probe.py 2>&1 | tee $R/small-text-4096.txt; echo "vram after images $(vram)"
echo "--- long prefill"; (while sleep 5; do echo "$(date -u +%T) stalls $(stalls)"; done) > $R/stalls-prefill.txt & W=$!
python3 $H/depth_decode.py 235000 long 2>&1 | grep deep | tee $R/prefill.txt
kill $W; echo "highest stall count $(grep -oE '[0-9]+$' $R/stalls-prefill.txt | sort -n | tail -1); restarts $(docker inspect -f '{{.RestartCount}}' instantcoffee-llama)"
fi
echo "--- hang $(date -u +%T)"
curl -s -m 600 $LLAMA_URL/v1/chat/completions -d '{"messages":[{"role":"user","content":"Write a very long story."}],"max_tokens":8000}' -o /dev/null & sleep 8
docker run --rm -i --pid container:instantcoffee-llama --network container:instantcoffee-llama --cap-add SYS_PTRACE python:3-alpine python - < $H/hang_thread.py & sleep 5
echo "health while hung $(curl -s -o /dev/null -m4 -w '%{http_code}' $LLAMA_URL/health)"
for i in $(seq 1 60); do [ "$(docker inspect -f '{{.RestartCount}}' instantcoffee-llama)" -ge 1 ] && break; sleep 5; echo "stalls $(stalls)"; done | uniq
echo "restarted $(docker inspect -f '{{.RestartCount}}' instantcoffee-llama) $(date -u +%T)"; docker logs instantcoffee-llama 2>&1 | grep watchdog: | tee $R/hang.txt
[ -n "${HANG_ONLY:-}" ] && exit
docker stop instantcoffee-forge >/dev/null

up coding
python3 $H/budget_message.py 2>&1 | tee $R/budget-coding.txt
docker rm -f instantcoffee-llama >/dev/null; echo "FIXES DONE $(date -u +%T)"
