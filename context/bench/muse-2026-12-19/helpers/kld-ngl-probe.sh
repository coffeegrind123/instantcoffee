#!/usr/bin/env bash
# One KLD base chunk at a given -ngl, logging host/GPU memory every 5 s: does the split leave room?
# Kills only its own container, below WD_MIN_AVAIL MiB or WD_MIN_ORDER4 free order>=4 blocks.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd)
cd "$ROOT" || exit 1
N=${1:?ngl}; C=kld-ngl-probe; A=${WD_MIN_AVAIL:-3000}; O=${WD_MIN_ORDER4:-256}
[ -z "$(docker ps -q --filter name=^lineage-build$)" ] || { echo "lineage-build running"; exit 1; }
docker run --rm --privileged alpine sh -c 'sync; echo 3 > /proc/sys/vm/drop_caches' >/dev/null
docker run -d --name $C --gpus all -v //d/llm-models:/models2:ro -v //d/llm-captures:/captures:ro \
  -v kld-ngl-probe-logits:/logits --entrypoint /app/llama ghcr.io/ggml-org/llama.cpp:server-cuda-b13499 perplexity \
  -m /models2/Qwen3.8-27B-Q8_0.gguf -f /captures/corpus/kld-weights/prose.txt -c 4096 -ngl $N -fa on -ctk f16 -ctv f16 \
  -kvu -np 1 -ub 512 --load-mode none --kl-divergence-base /logits/probe.bin --chunks 1 || { docker rm -f $C; exit 1; }
min=999999
while [ "$(docker inspect -f '{{.State.Running}}' $C)" = true ]; do
  a=$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo)
  o=$(awk '/DMA32|Normal/{for(i=9;i<=NF;i++)s+=$i}END{print s+0}' /proc/buddyinfo)
  (( a < min )) && min=$a
  echo "$(date -u +%T) avail $a order4+ $o ct $(docker stats --no-stream --format '{{.MemUsage}}' $C)"
  if (( a < A || o < O )); then echo "WATCHDOG kill"; docker kill $C; break; fi
  sleep 5
done
echo "exit $(docker inspect -f '{{.State.ExitCode}}' $C) min avail $min"
docker logs $C 2>&1 | grep -vE 'unused tensor' | tail -25
docker rm $C >/dev/null; docker volume rm kld-ngl-probe-logits >/dev/null
