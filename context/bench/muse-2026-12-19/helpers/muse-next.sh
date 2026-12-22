#!/usr/bin/env bash
# Muse on build B against the b13499 records: templates, tools (required at effort high),
# smoke and tool capture, reuse and drafter speed, coding task, and whether the reasoning
# budget is live. Its budget arm uses 64 tokens so a working budget cannot be missed.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd)
cd "$ROOT" || exit 1
B=${B:?build, e.g. b13588}; H=context/bench/muse-2026-12-19/helpers; R=context/bench/muse-$B; mkdir -p $R/tape
L=http://host.docker.internal:18080
export LLAMA_URL=$L FORGE_URL=http://host.docker.internal:18081 OBSERVE_URL= MODEL_ALIAS=muse-glimmer-1.5-30b
export CTX_SIZE=$(grep "^CTX_SIZE=" modes/muse.env | cut -d= -f2)
O="LLAMA_TAG=server-cuda-$B REASONING_BUDGET=${BUDGET:-6144}"
echo "=== muse $B up $(date -u +%T)"
UP_LOG=$R/compose.log WITH_OVERRIDES="$O" $H/up_llama.sh muse || { echo UPFAIL; exit 1; }
docker logs instantcoffee-llama > $R/startup.log 2>&1
$H/withmode.sh muse docker compose up -d --no-deps forge > $R/forge-up.log 2>&1
for i in $(seq 1 40); do [ "$(curl -s -o /dev/null -w '%{http_code}' -m4 $FORGE_URL/health)" = 200 ] && break; sleep 2; done
python3 scripts/template_probe.py > $R/template_probe.txt 2>&1; tail -4 $R/template_probe.txt
python3 $H/muse_short_tools.py dotted --runs 12 2>&1 | tee $R/dotted.txt
python3 $H/muse_short_tools.py cache 2>&1 | tee $R/cache.txt
python3 scripts/capture_proxy.py --upstream $FORGE_URL --listen-port 18082 --position client-forge --out-dir $R/tape > $R/capture.log 2>&1 & CAP=$!
sleep 3
FORGE_URL=http://127.0.0.1:18082 python3 scripts/smoke_test.py > $R/smoke.txt 2>&1; tail -4 $R/smoke.txt
LLAMA_URL=http://127.0.0.1:18082 python3 scripts/bench_tools.py > $R/tools.txt 2>&1; tail -4 $R/tools.txt
kill $CAP; sleep 1
python3 scripts/stranded_tool_calls.py $(find $R/tape -name '*.jsonl') 2>&1 | tail -7
python3 scripts/spec_reuse_probe.py --label muse-$B --sessions 2 --turns 6 --out $R/spec.jsonl > $R/spec.txt 2>&1; tail -6 $R/spec.txt
python3 scripts/bench_quality.py --level medium --repeat 2 > $R/quality.txt 2>&1; tail -4 $R/quality.txt
docker logs instantcoffee-llama > $R/llama.log 2>&1
echo "=== budget 64 $(date -u +%T)"
UP_LOG=$R/compose.log WITH_OVERRIDES="LLAMA_TAG=server-cuda-$B REASONING_BUDGET=64" $H/up_llama.sh muse || { echo UPFAIL; exit 1; }
python3 - <<'P' 2>&1 | tee $R/budget64.txt
import json,os,urllib.request
def ask(tools):
    b={"messages":[{"role":"user","content":"How many primes are there below 300? Work it out carefully, then "+("record the number with the tool." if tools else "answer.")}],"max_tokens":4000}
    if tools: b["tools"]=[{"type":"function","function":{"name":"record","parameters":{"type":"object","properties":{"n":{"type":"integer"}},"required":["n"]}}}]
    r=json.load(urllib.request.urlopen(urllib.request.Request(os.environ["LLAMA_URL"]+"/v1/chat/completions",json.dumps(b).encode(),{"Content-Type":"application/json"}),timeout=300))
    c=r["choices"][0]; m=c["message"]
    rc=m.get("reasoning_content") or ""
    print("tools" if tools else "plain","finish",c["finish_reason"],"completion",r["usage"]["completion_tokens"],"reasoning chars",len(rc),"tail",repr(rc[-110:]),"content",repr((m.get("content") or "")[:80]),"calls",json.dumps(m.get("tool_calls"))[:140])
for t in (False,True):
    for _ in range(3): ask(t)
P
docker rm -f instantcoffee-llama >/dev/null; echo "MUSE DONE $(date -u +%T)"
