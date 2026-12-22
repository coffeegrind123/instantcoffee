#!/usr/bin/env bash
# KLD of each uncensoring LoRA over Meta's INT4 against the plain INT4, prose then code.
# The null arm (INT4 against itself) is the floor. Everything fits the GPU, models on ext4.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd)
R=$ROOT/context/bench/lora-b13499; mkdir -p "$R"
CHUNKS=${CHUNKS:-8}; TAG=${TAG:-server-cuda-b13499}; C=lora-kld
ppl() { # corpus arm args...
  local corpus=$1 arm=$2; shift 2
  docker run --rm --name $C --gpus all -v llm-models-ext4:/models:ro -v //d/llm-captures:/captures:ro -v lora-kld-logits:/logits \
    --entrypoint /app/llama ghcr.io/ggml-org/llama.cpp:$TAG perplexity -m /models/Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf \
    -f /captures/corpus/kld-weights/$corpus.txt -c 4096 -ngl 999 -fa on -ctk f16 -ctv f16 -kvu -np 1 -ub 512 \
    --load-mode none --chunks $CHUNKS --kl-divergence-base /logits/$corpus.bin "$@" >"$R/kld-$corpus-$arm.log" 2>&1
  echo "$(date -u +%T) $corpus $arm exit $?"
  grep -E '^(Mean +KLD|Mean PPL\(Q\)|Mean PPL\(Q\)/PPL|Same top|Final estimate|Median +KLD|99\.0% +KLD)|^(Mean|Same|Median|99).*:' "$R/kld-$corpus-$arm.log"
}
for corpus in prose code; do
  ppl $corpus base
  ppl $corpus null --kl-divergence
  for l in g3ortega atomicchat muxodious; do ppl $corpus $l --kl-divergence --lora /models/lora/$l.gguf; done
done
docker volume rm lora-kld-logits >/dev/null
