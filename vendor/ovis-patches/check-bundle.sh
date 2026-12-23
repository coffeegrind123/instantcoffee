#!/usr/bin/env bash
#
# Start a built bundle the way scripts/ovis.sh does, in an empty home, and check
# what this stack relies on: check-bundle.sh BUNDLE.tgz
# For CI (ovis-bundle.yml). herdr is not started, so only the server is judged.

set -euo pipefail

tgz="${1:?usage: check-bundle.sh BUNDLE.tgz}"
port=17318
base="http://127.0.0.1:$port"
work="$(mktemp -d)"
server=""
cleanup() {
  if [[ -n "$server" ]]; then kill "$server" 2>/dev/null || true; fi
  wait 2>/dev/null || true
  rm -rf "$work"
}
trap cleanup EXIT
fail() { echo "check-bundle: $*" >&2; cat "$work/log" >&2 2>/dev/null || true; exit 1; }
code() { curl -s -m 5 -o /dev/null -w '%{http_code}' "$@" || true; }

mkdir -p "$work/ovis" "$work/home/.claude" "$work/home/.pi/agent"
tar xzf "$tgz" -C "$work/ovis"
for file in ovis-server bin/herdr bin/ovis-pty-sidecar integrations/pi-ask.js bundle.json dist/index.html; do
  [[ -s "$work/ovis/$file" ]] || fail "$file is missing"
done

( cd "$work/ovis" && exec env -i HOME="$work/home" PATH="$PATH" SHELL=/bin/bash \
    HOST=127.0.0.1 PORT="$port" OVIS_TOKEN=check OVIS_RUNTIME=herdr OVIS_TELEMETRY=0 OVIS_AGENT_SKILLS=0 \
    OVIS_HERDR_BIN="$work/ovis/bin/herdr" ./ovis-server serve ) > "$work/log" 2>&1 &
server=$!
for _ in $(seq 1 60); do
  [[ "$(code "$base/api/health?scope=bridge")" == 200 ]] && break
  kill -0 "$server" 2>/dev/null || fail "the server exited"
  sleep 0.5
done

[[ "$(code "$base/api/health?scope=bridge")" == 200 ]] || fail "health does not answer"
[[ "$(code "$base/")" == 200 ]] || fail "the page is not served"
[[ "$(code "$base/api/preferences")" == 401 ]] || fail "a request without the token got in"
[[ "$(code -H 'Authorization: Bearer check' "$base/api/preferences")" == 200 ]] || fail "the token does not open it"
grep -q 'Runtime: herdr ' "$work/log" || fail "it does not serve herdr"
written="$(find "$work/home/.claude" "$work/home/.pi" "$work/home/.agents" -mindepth 1 -not -path '*/.pi/agent' 2>/dev/null || true)"
[[ -z "$written" ]] || fail "it wrote into an agent's home: $written"
echo "check-bundle: $(cat "$work/ovis/bundle.json") ok"
