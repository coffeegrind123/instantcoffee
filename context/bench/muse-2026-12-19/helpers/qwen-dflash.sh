#!/usr/bin/env bash
# DFlash2 against the shipped ngram-map-k + MTP chain on a Qwen mode, at the mode's own window and sampling.
# PHASE=screen: short two-session probe and bench.py per arm. PHASE=deep: long sessions that re-send a
# growing prefix, which is where the August reports had DFlash fall to 12-20 tok/s.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd); cd "$ROOT" || exit 1
B=${B:-b13597}; M=${MODE:-coding}; PHASE=${PHASE:-screen}; H=context/bench/muse-2026-12-19/helpers; R=context/bench/qwen-dflash-$B; mkdir -p $R
export LLAMA_URL=http://host.docker.internal:18080 MODEL_ALIAS=qwen3.8-27b
D=DRAFT_GGUF_FILE=Qwen3.8-27B-DFlash2-Q4_K_M.gguf
vram() { docker exec instantcoffee-llama nvidia-smi --query-gpu=memory.used --format=csv,noheader; }
arm() { # label overrides...
  local l=$1; shift
  case " ${ARMS:-mtp dflash7 dflash7p dflash5p ngdflash7p} " in *" $l "*) ;; *) return ;; esac
  local o=$R/$M-$PHASE-$l${ROUND:+-r$ROUND}
  echo "=== $l $(date -u +%T) desktop+idle"
  UP_LOG=$R/compose.log WITH_OVERRIDES="LLAMA_TAG=server-cuda-$B $*" $H/up_llama.sh $M || { echo "UPFAIL $l"; docker logs instantcoffee-llama > $o.uplog 2>&1; return; }
  echo "vram idle $(vram)"
  if [ $PHASE = screen ]; then
    python3 scripts/spec_reuse_probe.py --label $l --sessions 2 --turns 4 --temperature 1.0 --out $o.jsonl > $o.txt 2>&1
    ctx=$(grep '^CTX_SIZE=' modes/$M.env | cut -d= -f2)
    python3 $H/depth_decode.py $((ctx * 87 / 100)) $M-$l 2>&1 | tee $o.depth.txt
  else
    # One session keeps its prefix in the slot at any depth; two evict each other past ~30K tokens each.
    python3 scripts/spec_reuse_probe.py --label $l-s1 --sessions 1 --turns ${DEEP1:-24} --temperature 1.0 --out $o-s1.jsonl > $o-s1.txt 2>&1; tail -1 $o-s1.txt
    python3 scripts/spec_reuse_probe.py --label $l-s2 --sessions 2 --turns 10 --temperature 1.0 --out $o.jsonl > $o.txt 2>&1
    python3 scripts/bench_quality.py --level medium --repeat 2 > $o.quality.txt 2>&1; grep -E '^medium ' $o.quality.txt
  fi
  tail -1 $o.txt; echo "vram after $(vram)"
  docker logs instantcoffee-llama > $o.llama.log 2>&1
  echo "hole warnings $(grep -c 'did not run on every prefill' $o.llama.log); errors $(grep -ciE 'out of memory|failed to alloc|GGML_ASSERT' $o.llama.log)"
}
arm mtp SPEC_TYPE=ngram-map-k,draft-mtp
arm dflash7 $D SPEC_TYPE=draft-dflash SPEC_DRAFT_N_MAX=7
arm dflash7p $D SPEC_TYPE=draft-dflash SPEC_DRAFT_N_MAX=7 SPEC_DRAFT_SAMPLING=probabilistic
arm dflash7pq8 $D SPEC_TYPE=draft-dflash SPEC_DRAFT_N_MAX=7 SPEC_DRAFT_SAMPLING=probabilistic SPEC_DRAFT_CACHE_TYPE_K=q8_0 SPEC_DRAFT_CACHE_TYPE_V=q8_0
arm dflash7pub $D SPEC_TYPE=draft-dflash SPEC_DRAFT_N_MAX=7 SPEC_DRAFT_SAMPLING=probabilistic "LLAMA_EXTRA_FLAGS=-n|8192|--load-mode|none|-ub|256"
arm dflash5p $D SPEC_TYPE=draft-dflash SPEC_DRAFT_N_MAX=5 SPEC_DRAFT_SAMPLING=probabilistic
arm ngdflash7p $D SPEC_TYPE=ngram-map-k,draft-dflash SPEC_DRAFT_N_MAX=7 SPEC_DRAFT_SAMPLING=probabilistic
docker rm -f instantcoffee-llama >/dev/null
