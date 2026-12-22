#!/usr/bin/env bash
# Muse b13499 follow-ups: deferred tools, short-prompt cache (#35292), dotted tool names, deep prefix reuse.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd)
cd "$ROOT" || exit 1
H=context/bench/muse-2026-12-19/helpers; R=context/bench/muse-2026-12-19/followups; mkdir -p $R
export LLAMA_URL=http://host.docker.internal:18080 FORGE_URL=http://host.docker.internal:18081 OBSERVE_URL= MODEL_ALIAS=muse-glimmer-1.5-30b
UP_LOG=$R/compose.log WITH_OVERRIDES="LLAMA_TAG=server-cuda-b13499" $H/up_llama.sh muse || { echo UPFAIL; exit 1; }
$H/withmode.sh muse docker compose up -d --no-deps forge > $R/forge-up.log 2>&1
for i in $(seq 1 40); do [ "$(curl -s -o /dev/null -w '%{http_code}' -m4 $FORGE_URL/health)" = 200 ] && break; sleep 2; done
python3 scripts/template_probe.py > $R/template_probe.txt 2>&1
for t in defer cache dotted; do python3 $H/muse_short_tools.py $t > $R/$t.txt 2>&1; echo "$t exit $? $(date -u +%T)"; done
# 2 sessions x 12 turns of ~5K tokens: past 50K, where only ~25K was tested before.
python3 scripts/spec_reuse_probe.py --label muse-deep --sessions 2 --turns 12 --funcs 48 --temperature 1.0 --out $R/deep.jsonl > $R/deep.txt 2>&1
docker logs instantcoffee-llama > $R/llama.log 2>&1
echo "hole warnings $(grep -c 'did not run on every prefill ubatch' $R/llama.log)"
docker stop instantcoffee-llama instantcoffee-forge >/dev/null 2>&1
echo FOLLOWUPS DONE $(date -u +%T)
