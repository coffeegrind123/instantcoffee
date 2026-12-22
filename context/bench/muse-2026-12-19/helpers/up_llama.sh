#!/usr/bin/env bash
# up_llama.sh <mode>   (WITH_OVERRIDES honoured) — recreate llama, wait healthy, retry once on ENOMEM
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd)
W=$ROOT/context/bench/muse-2026-12-19/helpers/withmode.sh
for attempt in 1 2 3; do
  docker run --rm --privileged alpine sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches' >/dev/null 2>&1
  timeout 300 $W "$1" docker compose up -d --no-deps --force-recreate llama >>"${UP_LOG:-/dev/null}" 2>&1
  # Under VM memory pressure compose has exited after "Recreated" without starting the
  # container (seen twice 2026-12-19); start a container it left in Created.
  [ "$(docker inspect -f {{.State.Status}} instantcoffee-llama 2>/dev/null)" = created ] && docker start instantcoffee-llama >/dev/null
  for i in $(seq 1 120); do
    s=$(curl -s -o /dev/null -w '%{http_code}' -m4 http://host.docker.internal:18080/health)
    [ "$s" = 200 ] && { echo "healthy after $((i*5))s (attempt $attempt)"; exit 0; }
    docker logs --since 30s instantcoffee-llama 2>&1 | grep -qiE 'Cannot allocate|failed to load|out of memory' && { echo "load failure attempt $attempt:"; docker logs --tail 400 instantcoffee-llama 2>&1 | grep -iE ' E |out of memory' | head -5; break; }
    sleep 5
  done
done
exit 1
