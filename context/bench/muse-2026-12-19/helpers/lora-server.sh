#!/usr/bin/env bash
# Per adapter (and "none"): refusals, DFlash speed and acceptance, the coding task, tool-call shapes.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd)
cd "$ROOT" || exit 1
H=context/bench/muse-2026-12-19/helpers; R=context/bench/lora-b13499; mkdir -p $R
TAG=${TAG:-server-cuda-b13499}
export LLAMA_URL=http://host.docker.internal:18080 OBSERVE_URL= MODEL_ALIAS=muse-glimmer-1.5-30b
for l in ${ARMS:-none g3ortega atomicchat muxodious}; do
  X="-n|8192|--load-mode|none"; [ $l = none ] || X="$X|--lora|/models/lora/$l.gguf"
  echo "=== $l $(date -u +%T)"
  UP_LOG=$R/compose.log WITH_OVERRIDES="LLAMA_TAG=$TAG LLAMA_EXTRA_FLAGS=$X" $H/up_llama.sh muse || { echo UPFAIL $l; continue; }
  docker logs instantcoffee-llama 2>&1 | grep -i lora | head -3
  for e in low high; do EFFORT=$e python3 $H/refusal_probe.py $l $R/refusals.jsonl; done
  python3 scripts/spec_reuse_probe.py --label lora-$l --sessions 2 --turns 6 --out $R/spec.jsonl > $R/spec-$l.txt 2>&1; tail -6 $R/spec-$l.txt
  python3 scripts/bench_quality.py --level medium --repeat 2 > $R/quality-$l.txt 2>&1; tail -4 $R/quality-$l.txt
  python3 scripts/template_probe.py > $R/template-$l.txt 2>&1; echo "template exit $?"; tail -2 $R/template-$l.txt
done
docker rm -f instantcoffee-llama >/dev/null
