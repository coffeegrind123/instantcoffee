#!/usr/bin/env bash
# Qwen `coding` on build B (default b13499): checklist steps 1, 3, 4, 6 of upgrade-llama-b13499 (verbosity 5).
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd)
cd "$ROOT"
B=${B:-b13499}
S=context/bench/muse-2026-12-19/helpers; R=context/bench/verify-$B; mkdir -p $R/tape
L=http://host.docker.internal:18080
export LLAMA_URL=$L OBSERVE_URL= MODEL_ALIAS=$(grep '^MODEL_ALIAS=' modes/coding.env | cut -d= -f2)
export CTX_SIZE=$(grep '^CTX_SIZE=' modes/coding.env | cut -d= -f2)
echo "=== coding v5 up $(date -u +%T) load $(cut -d' ' -f1 /proc/loadavg)"
UP_LOG=$R/compose.log WITH_OVERRIDES="LLAMA_TAG=server-cuda-$B LLAMA_LOG_VERBOSITY=5" $S/up_llama.sh coding || { echo UPFAIL; exit 1; }
docker logs instantcoffee-llama > $R/startup.log 2>&1
echo "--- startup grep"
grep -E "rs_replay|memory breakdown|recurrent|RS buffer|n_rs_seq|CUDA0 \(|checkpoint" $R/startup.log | head -30

echo "--- bad reasoning_effort"
curl -s -m60 -o $R/bad-effort.json -w '%{http_code}\n' $L/v1/chat/completions -H 'Content-Type: application/json' \
  -d "{\"model\":\"$MODEL_ALIAS\",\"messages\":[{\"role\":\"user\",\"content\":\"hi\"}],\"max_tokens\":8,\"reasoning_effort\":\"bogus\"}"
head -c 300 $R/bad-effort.json; echo

echo "--- /metrics"
curl -s -m20 $L/metrics > $R/metrics.txt; grep -c '^llamacpp' $R/metrics.txt; grep '^# HELP' $R/metrics.txt | cut -d' ' -f3 | tr '\n' ' '; echo

echo "--- named tool_choice + empty-string param"
curl -s -m300 $L/v1/chat/completions -H 'Content-Type: application/json' -d "{\"model\":\"$MODEL_ALIAS\",\"temperature\":0,\"max_tokens\":2048,
 \"messages\":[{\"role\":\"user\",\"content\":\"Search the notes with an empty query string and no tag.\"}],
 \"tools\":[{\"type\":\"function\",\"function\":{\"name\":\"search_notes\",\"parameters\":{\"type\":\"object\",\"properties\":{\"query\":{\"type\":\"string\"},\"tag\":{\"type\":\"string\"}},\"required\":[\"query\"]}}},
            {\"type\":\"function\",\"function\":{\"name\":\"other\",\"parameters\":{\"type\":\"object\",\"properties\":{}}}}],
 \"tool_choice\":{\"type\":\"function\",\"function\":{\"name\":\"search_notes\"}}}" > $R/named-tool.json
python3 -c "import json;b=json.load(open('$R/named-tool.json'));m=b['choices'][0]['message'];print('finish',b['choices'][0]['finish_reason'],'calls',json.dumps(m.get('tool_calls')),'content',repr((m.get('content') or '')[:120]))" 2>&1

echo "--- forge + local capture (client-forge), smoke + bench_tools through it $(date -u +%T)"
$S/withmode.sh coding docker compose up -d --no-deps forge > $R/forge-up.log 2>&1
python3 scripts/capture_proxy.py --upstream http://host.docker.internal:18081 --listen-port 18082 \
  --position client-forge --out-dir $R/tape > $R/capture.log 2>&1 & CAP=$!
sleep 3
FORGE_URL=http://127.0.0.1:18082 python3 scripts/smoke_test.py > $R/smoke.txt 2>&1; tail -6 $R/smoke.txt
LLAMA_URL=http://127.0.0.1:18082 python3 scripts/bench_tools.py > $R/tools.txt 2>&1; tail -4 $R/tools.txt
kill $CAP; sleep 1
echo "--- stranded"
python3 scripts/stranded_tool_calls.py $(find $R/tape -name '*.jsonl') 2>&1 | tail -15

echo "--- checkpoints: spec_reuse_probe s2 t8 $(date -u +%T)"
python3 scripts/spec_reuse_probe.py --label coding-$B --sessions 2 --turns 8 --out $R/reuse.jsonl > $R/reuse.txt 2>&1; tail -8 $R/reuse.txt
docker logs instantcoffee-llama > $R/llama.log 2>&1
echo "checkpoint lines: created $(grep -c 'created context checkpoint' $R/llama.log) restored $(grep -ciE 'restored context checkpoint|restoring checkpoint' $R/llama.log) erased $(grep -ci 'erased.*checkpoint\|erasing.*checkpoint' $R/llama.log) full-reprocess $(grep -c 'forcing full prompt re-processing' $R/llama.log) cache_reuse-unsupported $(grep -c 'cache_reuse is not supported' $R/llama.log)"
echo VERIFY DONE $(date -u +%T)
