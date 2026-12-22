#!/usr/bin/env bash
# DFlash arms for muse @ 256K, b13499, ext4 models. One server config per arm.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd)
S=$ROOT/context/bench/muse-2026-12-19/helpers
R=${R:-$ROOT/context/bench/muse-2026-12-19/dflash-t1}
mkdir -p $R; cd "$ROOT"
export LLAMA_URL=http://host.docker.internal:18080 MODEL_ALIAS=muse-glimmer-1.5-30b
BASE="LLAMA_TAG=server-cuda-b13499 LLAMA_LOG_VERBOSITY=5"
DR="DRAFT_GGUF_FILE=dflash-Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf"
arm() { # label overrides
  local label=$1; shift
  echo "=== $label $(date -u +%T)"
  if ! UP_LOG=$R/$label.compose.log WITH_OVERRIDES="$BASE $*" $S/up_llama.sh muse; then echo "UPFAIL $label"; docker logs --tail 40 instantcoffee-llama > $R/$label.uplog 2>&1; return; fi
  ~/claude-host-bridge/hostexec 'Get-Counter "\GPU Adapter Memory(*)\Dedicated Usage" | Select -Expand CounterSamples | ? {$_.Path -like "*e9e1*"} | % { "dedicated {0:N0} MiB" -f ($_.CookedValue/1MB) }' | tee $R/$label.vram
  for s in ${SESSIONS:-1 2}; do
    python3 scripts/spec_reuse_probe.py --label $label --sessions $s --turns 8 --out $R/$label-s$s-r${ROUND}.jsonl ${PROBE_ARGS:-} 2>&1 | tail -4
  done
  docker logs instantcoffee-llama > $R/$label.llama.log 2>&1
  echo "holes-warnings: $(grep -c 'did not run on every prefill' $R/$label.llama.log)"
}
export SESSIONS=2 PROBE_ARGS="--temperature 1.0"
PROB="LLAMA_EXTRA_FLAGS=-n|8192|--load-mode|none|--spec-draft-sampling|probabilistic"
for ROUND in 1 2; do
  if [ $ROUND = 1 ]; then order="a b c d e"; else order="e d c b a"; fi
  for x in $order; do case $x in
    a) arm nospec-r$ROUND SPEC_TYPE= ;;
    b) arm dflash-n9-r$ROUND SPEC_TYPE=draft-dflash SPEC_DRAFT_N_MAX=9 $DR ;;
    c) arm dflash2-n9-r$ROUND SPEC_TYPE=draft-dflash2 SPEC_DRAFT_N_MAX=9 $DR ;;
    d) arm dflash-n11-r$ROUND SPEC_TYPE=draft-dflash SPEC_DRAFT_N_MAX=11 $DR ;;
    e) arm dflash-n9prob-r$ROUND SPEC_TYPE=draft-dflash SPEC_DRAFT_N_MAX=9 $DR "$PROB" ;;
  esac; done
done
echo BATCH2 DONE $(date -u +%T)
