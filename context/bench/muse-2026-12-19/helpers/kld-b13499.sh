#!/usr/bin/env bash
# KLD re-baseline on build B, default b13499 (same arms as decisions.md 2026-10-31 evening). Waits up to
# 12 h for MemAvailable >= 17000 MiB and no lineage-build container, then runs prose then
# code. 14200 left ~1.2 GiB margin and the 2026-12-20 14:33 try took the Docker VM down
# (order-4 page allocation failures in 9p reads); the 2026-10-31 pass had 16.6 GiB.
# A watchdog kills the perplexity container on low memory or fragmentation, so a
# squeeze costs one arm, not every container on the box.
# Never stops anything but instantcoffee-llama; preflight still refuses on its own.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd)
cd "$ROOT"
B=${B:-b13499}
export LLAMA_TAG=server-cuda-$B
ARGS=(--unpinned --models2 //d/llm-models --base-gguf /models2/Qwen3.8-27B-Q8_0.gguf --base-ngl ${BASE_NGL:-50}
  --test-gguf ${TESTS:-/models2/Qwen3.8-27B-UD-Q4_K_XL.gguf,/models2/Qwen3.8-27B-Uncensored-Q4_K_M.gguf,/models2/Qwen3.8-27B-GSQ-RCO-IQ3_S-mtp.gguf}
  --null-control --depths 4096 --chunks 12)
wait_ram() {
  for i in $(seq 1 1440); do
    docker run --rm --privileged alpine sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches' >/dev/null 2>&1
    a=$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo)
    lb=$(docker ps -q --filter name=^lineage-build$)
    [ "$a" -ge 17000 ] && [ -z "$lb" ] && { echo "RAM ok $a MiB $(date -u +%T)"; return 0; }
    (( i % 12 == 1 )) && echo "waiting: $a MiB available, lineage-build $([ -n "$lb" ] && echo running || echo absent) $(date -u +%T)"
    sleep 30
  done
  echo "RAM TIMEOUT $(date -u +%T)"; return 1
}
docker stop instantcoffee-llama >/dev/null 2>&1
# 2026-12-21 08:00 the base arm hit order-4 GFP_NOFS page allocation failures in 9p
# reads (claude, ls) with ~1.9 GiB still available: fragmentation, not total memory.
# So the watchdog also counts free blocks of order >= 4 (64 KiB) in /proc/buddyinfo
# (DMA32 + Normal) and logs both numbers every minute so the next run shows where
# the failures begin. Thresholds are a first guess, not measured.
WD_MIN_AVAIL=${WD_MIN_AVAIL:-3000}
WD_FLAG=$(mktemp -u)
WD_MIN_ORDER4=${WD_MIN_ORDER4:-256}
order4() { awk '/DMA32|Normal/{for(i=9;i<=NF;i++)s+=$i}END{print s+0}' /proc/buddyinfo; }
watchdog() {
  local n=0
  while sleep 5; do
    a=$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo); o=$(order4)
    (( n++ % 12 == 0 )) && echo "wd: $a MiB available, $o free blocks of order>=4 $(date -u +%T)"
    [ "$a" -ge "$WD_MIN_AVAIL" ] && [ "$o" -ge "$WD_MIN_ORDER4" ] && continue
    ids=$(docker ps --no-trunc --format '{{.ID}} {{.Command}}' | awk '/perplexity/{print $1}')
    [ -n "$ids" ] && { touch "$WD_FLAG"; echo "WATCHDOG $a MiB available, order>=4 $o: killing perplexity $ids $(date -u +%T)"; docker kill $ids >/dev/null; }
  done
}
watchdog & WD=$!
trap 'kill $WD 2>/dev/null' EXIT
# Retry: preflight can refuse when RAM is taken between the wait and the check, and the
# base load can fail with a 9p "read error: Cannot allocate memory" under pressure (2026-12-20).
for pass in ${PASSES:-prose code}; do
  for try in 1 2 3 4 5 6; do
    wait_ram || exit 1
    echo "=== KLD $pass start try $try $(date -u +%T)"
    ./scripts/kld-run.sh --corpus /captures/corpus/kld-weights/$pass.txt --out-subdir kld-$pass-$B "${ARGS[@]}"
    rc=$?; echo "=== KLD $pass exit $rc $(date -u +%T)"
    [ -e "$WD_FLAG" ] && { rm -f "$WD_FLAG"; echo "KLD STOPPED BY WATCHDOG, no retry $(date -u +%T)"; exit 2; }
    [ $rc -eq 0 ] && break
    sleep 60
  done
done
echo KLD DONE $(date -u +%T)
