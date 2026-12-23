#!/usr/bin/env bash
# RedHatAI's DFlash2 drafter against incoai's at a mode's own settings.
# ARMS runs in the order given, so "incoai rh-q4km rh-q4km incoai" lets a slow spell hit both.
# PHASE=screen: code, Chinese reasoning, decode near a full window. PHASE=prose: REPS pairs of prose answers.
# PHASE=soak: MIN minutes of agent load to MAX_CTX, prose deep in the text file NOVEL, then the coding task.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd); cd "$ROOT" || exit 1
B=${B:-b13597}; M=${MODE:-coding}; PHASE=${PHASE:-screen}; H=context/bench/muse-2026-12-19/helpers
R=context/bench/redhat-dflash2-$B; mkdir -p $R
export LLAMA_URL=http://host.docker.internal:18080 MODEL_ALIAS=qwen3.8-27b
declare -A FILE=(
  [incoai]=Qwen3.8-27B-DFlash2-Q4_K_M.gguf
  [rh-q4km]=redhat-dflash2/qwen38-27b-redhatai-dflash2-Q4_K_M.gguf
  [rh-q40]=redhat-dflash2/Qwen3.8-27B-RedHatAI-DFlash2-Q4_0.gguf
)
n=0
for a in ${ARMS:-incoai rh-q4km rh-q4km incoai}; do
  n=$((n + 1)); o=$R/$M-$PHASE-$n-$a
  echo "=== $n $a $(date -u +%T)"
  UP_LOG=$R/compose.log WITH_OVERRIDES="LLAMA_TAG=server-cuda-$B DRAFT_GGUF_FILE=${FILE[$a]}" $H/up_llama.sh $M || {
    echo "UPFAIL $a"; docker logs instantcoffee-llama > $o.uplog 2>&1; continue; }
  docker exec instantcoffee-llama nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -l 10 > $o.vram 2>/dev/null & V=$!
  if [ $PHASE = screen ]; then
    python3 scripts/spec_reuse_probe.py --label $a-code --sessions 2 --turns 4 --temperature 1.0 --out $o.code.jsonl > $o.code.txt 2>&1
    python3 scripts/spec_reuse_probe.py --label $a-zh --sessions 2 --turns 4 --temperature 1.0 --system-file prompts/think-zh.md --out $o.zh.jsonl > $o.zh.txt 2>&1
    python3 $H/depth_decode.py 85000 $a > $o.depth.txt 2>&1
    python3 - $o <<'P'
import json, sys
for kind in ("code", "zh"):
    r = [json.loads(l) for l in open(f"{sys.argv[1]}.{kind}.jsonl")]
    n = sum(x["predicted_n"] for x in r); s = sum(x["predicted_n"] / x["predicted_tps"] for x in r)
    d = sum(x["draft_n"] or 0 for x in r); k = sum(x["draft_accepted"] or 0 for x in r)
    cjk = sum(x["reasoning_cjk"] for x in r); ch = sum(x["reasoning_chars"] for x in r)
    print(f"  {kind}: {n / s:.1f} tok/s over {n}, accepted {k / max(d, 1):.2f}, reasoning {ch} chars, {100 * cjk / max(ch, 1):.0f}% Chinese")
P
    sed 's/^/  /' $o.depth.txt
  elif [ $PHASE = soak ]; then
    python3 $H/soak.py $a $o.jsonl --minutes ${MIN:-25} --max-ctx ${MAX_CTX:-115000} > $o.txt 2>&1; sed 's/^/  /' $o.txt
    python3 $H/prose_deep.py "$NOVEL" 60000 $a > $o.deep.txt 2>&1; sed 's/^/  /' $o.deep.txt
    python3 scripts/bench_quality.py --level medium --repeat 2 > $o.quality.txt 2>&1; grep -E '^medium ' $o.quality.txt
  else
    for _ in $(seq ${REPS:-5}); do python3 $H/depth_decode.py 2000 $a; done > $o.txt 2>&1
    python3 - $o.txt <<'P'
import re, sys
r = [(float(a), *map(int, x)) for a, *x in re.findall(r"prose:.*?decode ([\d.]+) tok/s over (\d+) draft (\d+)/(\d+)", open(sys.argv[1]).read())]
print(f"  {len(r)} answers: {sum(x[1] for x in r) / sum(x[1] / x[0] for x in r):.1f} tok/s, range {min(r)[0]:.0f}-{max(r)[0]:.0f}, accepted {sum(x[2] for x in r) / sum(x[3] for x in r):.2f}")
P
  fi
  kill $V
  docker logs instantcoffee-llama > $o.llama.log 2>&1
  echo "  VRAM MiB: idle $(head -1 $o.vram), highest $(sort -n $o.vram | tail -1); hole warnings $(grep -c 'did not run on every prefill' $o.llama.log); faults $(grep -ciE 'out of memory|illegal memory|CUDA error|GGML_ASSERT|watchdog:' $o.llama.log)"
done
docker rm -f instantcoffee-llama >/dev/null
