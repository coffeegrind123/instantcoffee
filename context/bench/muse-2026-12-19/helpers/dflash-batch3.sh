#!/usr/bin/env bash
# Batch 3: shorter drafts (community optimum 4-7), p-min 0.75, ngram-mod, drafter KV q4_0.
# All probabilistic, temp 1.0, spec_reuse_probe --sessions 2 --turns 8. Two interleaved rounds.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd)
S=$ROOT/context/bench/muse-2026-12-19/helpers
R=${R:-$ROOT/context/bench/muse-2026-12-19/dflash-t1-b3}
mkdir -p $R; cd "$ROOT"
export LLAMA_URL=http://host.docker.internal:18080 MODEL_ALIAS=muse-glimmer-1.5-30b
BASE="LLAMA_TAG=server-cuda-b13499 LLAMA_LOG_VERBOSITY=5 SPEC_TYPE=draft-dflash DRAFT_GGUF_FILE=dflash-Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf"
P="-n|8192|--load-mode|none|--spec-draft-sampling|probabilistic"
NG="SPEC_NGRAM_MOD_N_MATCH=12 SPEC_NGRAM_MOD_N_MIN=4 SPEC_NGRAM_MOD_N_MAX=32"
KQ="SPEC_DRAFT_CACHE_TYPE_K=q4_0 SPEC_DRAFT_CACHE_TYPE_V=q4_0"
arm() { # label overrides
  local label=$1; shift
  echo "=== $label $(date -u +%T) load $(cut -d' ' -f1 /proc/loadavg)"
  if ! UP_LOG=$R/$label.compose.log WITH_OVERRIDES="$BASE $*" $S/up_llama.sh muse; then echo "UPFAIL $label"; docker logs --tail 40 instantcoffee-llama > $R/$label.uplog 2>&1; return; fi
  ~/claude-host-bridge/hostexec 'Get-Counter "\GPU Adapter Memory(*)\Dedicated Usage" | Select -Expand CounterSamples | ? {$_.Path -like "*e9e1*"} | % { "dedicated {0:N0} MiB" -f ($_.CookedValue/1MB) }' | tee $R/$label.vram
  python3 scripts/spec_reuse_probe.py --label $label --sessions 2 --turns 8 --temperature 1.0 --out $R/$label-s2-r${ROUND}.jsonl 2>&1 | tail -3
  docker logs instantcoffee-llama > $R/$label.llama.log 2>&1
  grep -E 'memory breakdown|common_speculative_impl|draft.*(K|V) \(' $R/$label.llama.log | head -4 | cut -c1-200
  echo "holes-warnings: $(grep -c 'did not run on every prefill' $R/$label.llama.log)"
}
for ROUND in 1 2; do
  if [ $ROUND = 1 ]; then order="a b c d e f g"; else order="g f e d c b a"; fi
  for x in $order; do case $x in
    a) arm n9-r$ROUND SPEC_DRAFT_N_MAX=9 "LLAMA_EXTRA_FLAGS=$P" ;;
    b) arm n5-r$ROUND SPEC_DRAFT_N_MAX=5 "LLAMA_EXTRA_FLAGS=$P" ;;
    c) arm n6-r$ROUND SPEC_DRAFT_N_MAX=6 "LLAMA_EXTRA_FLAGS=$P" ;;
    d) arm n7-r$ROUND SPEC_DRAFT_N_MAX=7 "LLAMA_EXTRA_FLAGS=$P" ;;
    e) arm n6p75-r$ROUND SPEC_DRAFT_N_MAX=6 SPEC_DRAFT_P_MIN=0.75 "LLAMA_EXTRA_FLAGS=$P" ;;
    f) arm n6ngram-r$ROUND SPEC_DRAFT_N_MAX=6 SPEC_TYPE=draft-dflash,ngram-mod $NG "LLAMA_EXTRA_FLAGS=$P" ;;
    g) arm n6kq4-r$ROUND SPEC_DRAFT_N_MAX=6 $KQ "LLAMA_EXTRA_FLAGS=$P" ;;
  esac; done
done
echo BATCH3 DONE $(date -u +%T)
