#!/usr/bin/env bash
# coding-128k: the full MTP head against trimmed ones (trim_mtp.py), and longer ngram-map-k drafts.
# ARMS runs in the order given; a mirrored order lets a slow spell hit every arm.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd); cd "$ROOT" || exit 1
B=${B:-b13597}; M=coding-128k; H=context/bench/muse-2026-12-19/helpers
R=${OUT:-context/bench/mtp-trim-$B}; mkdir -p $R
export LLAMA_URL=http://host.docker.internal:18080 MODEL_ALIAS=qwen3.8-27b
# With a draft file the target still loads its own copy of the MTP block, which nothing then uses: keep it off the card.
# Its cache defaults to f16, 512 MiB at 128K: with that the card overflowed and decode fell to a third.
TRIM="SPEC_DRAFT_CACHE_TYPE_K=q8_0 SPEC_DRAFT_CACHE_TYPE_V=q8_0 LLAMA_EXTRA_FLAGS=-n|8192|--load-mode|none|-ot|blk.64.=CPU"
declare -A SET=(
  [full]=""
  [trim96]="DRAFT_GGUF_FILE=mtp-trim/ud-mtp-96k.gguf $TRIM"
  [trim66]="DRAFT_GGUF_FILE=mtp-trim/ud-mtp-66k.gguf $TRIM"
  # The same setup with and without a q8_0 draft cache; -lv 4 prints the buffer sizes.
  [f16]="LLAMA_EXTRA_FLAGS=-n|8192|--load-mode|none|-lv|4"
  [q8]="SPEC_DRAFT_CACHE_TYPE_K=q8_0 SPEC_DRAFT_CACHE_TYPE_V=q8_0 LLAMA_EXTRA_FLAGS=-n|8192|--load-mode|none|-lv|4"
  [sm128]="SPEC_NGRAM_MAPK_SIZE_M=128"
  [sm192]="SPEC_NGRAM_MAPK_SIZE_M=192"
)
n=${START:-0}
for a in ${ARMS:-full trim96 trim66 sm128 sm192 sm192 sm128 trim66 trim96 full}; do
  n=$((n + 1)); o=$R/$n-$a
  echo "=== $n $a $(date -u +%T) load $(cut -d' ' -f1-2 /proc/loadavg)"
  UP_LOG=$R/compose.log WITH_OVERRIDES="LLAMA_TAG=server-cuda-$B ${SET[$a]}" $H/up_llama.sh $M || {
    echo "UPFAIL $a"; docker logs instantcoffee-llama > $o.uplog 2>&1; continue; }
  docker exec instantcoffee-llama nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -l 10 > $o.vram 2>/dev/null & V=$!
  python3 scripts/spec_reuse_probe.py --label $a-code --sessions 2 --turns 4 --temperature 1.0 --out $o.code.jsonl > $o.code.txt 2>&1
  if grep -qE 'decode first half ([0-9]|[1-5][0-9])\.' $o.code.txt; then
    echo "  OVERFLOW: $(tail -1 $o.code.txt); VRAM $(sort -n $o.vram | tail -1)"; kill $V; docker logs instantcoffee-llama > $o.llama.log 2>&1; continue
  fi
  python3 scripts/spec_reuse_probe.py --label $a-zh --sessions 2 --turns 4 --temperature 1.0 --system-file prompts/think-zh.md --out $o.zh.jsonl > $o.zh.txt 2>&1
  python3 scripts/bench_repeat.py --repeat 3 > $o.repeat.txt 2>&1
  python3 $H/depth_decode.py 110000 $a > $o.depth.txt 2>&1
  python3 - $o <<'P'
import json, sys
for kind in ("code", "zh"):
    r = [json.loads(l) for l in open(f"{sys.argv[1]}.{kind}.jsonl")]
    n = sum(x["predicted_n"] for x in r); s = sum(x["predicted_n"] / x["predicted_tps"] for x in r)
    d = sum(x["draft_n"] or 0 for x in r); k = sum(x["draft_accepted"] or 0 for x in r)
    print(f"  {kind}: {n / s:.1f} tok/s over {n}, accepted {k}/{d} = {k / max(d, 1):.3f}")
P
  grep -E 'decode= ' $o.repeat.txt; grep deep $o.depth.txt | sed 's/^/  /'
  kill $V
  docker logs instantcoffee-llama > $o.llama.log 2>&1
  echo "  VRAM MiB: idle $(head -1 $o.vram), highest $(sort -n $o.vram | tail -1); faults $(grep -ciE 'out of memory|CUDA error|GGML_ASSERT' $o.llama.log); load $(cut -d' ' -f1-2 /proc/loadavg)"
  grep -E 'd2t draft|KV buffer size' $o.llama.log | sed 's/^/  /' | tail -3
done
docker rm -f instantcoffee-llama >/dev/null
