#!/usr/bin/env bash
#
# Ovis in the pi container: a web and phone client for pi sessions that run in
# herdr panes (github.com/devswha/ovis, bundled at /opt/ovis by Dockerfile.pi).
#
#   ./scripts/ovis.sh start      start herdr and the Ovis server (idempotent)
#   ./scripts/ovis.sh stop       stop the Ovis server; herdr and its panes stay
#   ./scripts/ovis.sh status     what is running, and where
#   ./scripts/ovis.sh token      print the access token (creating it if needed)
#   ./scripts/ovis.sh enabled    exit 0 when OVIS_ENABLED is on
#   ./scripts/ovis.sh run [-w DIR] [-- <pi-local.sh args>]
#                                pi in a new herdr pane, attached to this terminal
#
# Runs INSIDE the container. On the host, use `./scripts/pi-container.sh --ovis`,
# which execs `run` in there, and `--status`, which reports this script's status.
#
# OVIS_ENABLED (default 1) decides whether `start` does anything; the container
# start script calls `start` on every boot. Ovis only sees pi when pi runs in a
# herdr pane, which is what `run` arranges. Detach from a pane with Ctrl+B then
# Q: pi keeps running, and Ovis keeps showing it.
#
# Access: Ovis listens on 127.0.0.1:7318 inside the container, behind a relay
# on 0.0.0.0:7317 (scripts/ovis_forward.py), because Docker delivers a published
# port to the container's own address and Ovis shows a "reachable on your
# network" banner for any non-loopback bind. pi-container.sh publishes 7317 on
# the host's 127.0.0.1 only. Every request except
# /api/health and the page itself needs the token (measured 2026-11-01: 401
# without it or with a wrong one). Telemetry and self-update are always off.
#
# OVIS_TOKEN=off runs it with no token, so the page opens without a sign-in.
# Then anything that reaches the port gets in and can type into pi, until a
# device is paired: every program on the host, every container (through
# host.docker.internal), and a web page that rebinds its own name to
# 127.0.0.1. This container mounts the docker socket, so that is the Docker VM.

source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

OVIS_DIR="${OVIS_DIR:-/opt/ovis}"
HERDR="$OVIS_DIR/bin/herdr"
BUN="$OVIS_DIR/bin/bun"
RUN_DIR="${OVIS_RUN_DIR:-/tmp/ovis}"
LOG="$RUN_DIR/ovis.log"
LOCK="$RUN_DIR/supervisor.lock"
SUPERVISOR_PID="$RUN_DIR/supervisor.pid"
SERVER_PID="$RUN_DIR/server.pid"
FORWARD_PID="$RUN_DIR/forward.pid"
# Where Ovis itself listens; the relay owns OVIS_CONTAINER_PORT.
OVIS_INTERNAL_PORT=7318
TOKEN_FILE="${OVIS_TOKEN_FILE:-$HOME/.config/ovis/token}"
# `pi` on the herdr server's PATH, so a pi started in a pane, or by Ovis, goes
# through pi-local.sh. See scripts/ovis-shims/pi.
SHIM_DIR="$REPO_ROOT/scripts/ovis-shims"
# What a pane runs. Overridable so scripts/test_ovis.py can run a launch script.
PI_LOCAL="${OVIS_PI_LOCAL:-$REPO_ROOT/scripts/pi-local.sh}"
LOG_MAX_BYTES=$(( 10 * 1024 * 1024 ))
HEALTH_URL="http://127.0.0.1:${OVIS_CONTAINER_PORT}/api/health"
# herdr's server only starts behind a client with a sized terminal; headless,
# that client runs under `script`. Measured 2026-11-01.
HERDR_COLS=200
HERDR_ROWS=50

usage() { sed -n '3,26p' "${BASH_SOURCE[0]}" | sed 's/^# \?//'; }

in_container() {
  [[ "${PI_AGENT_CONTAINER:-}" == "1" ]] \
    || die "ovis.sh runs inside the pi container — on the host use ./scripts/pi-container.sh --ovis"
}

have_bundle() { [[ -x "$HERDR" && -x "$BUN" && -f "$OVIS_DIR/server/index.ts" ]]; }

# The lock answers "is Ovis being kept up", not a pid file: /tmp outlives a
# container restart, and the old pid then belongs to some other process.
supervisor_running() { [[ -e "$LOCK" ]] && ! flock -n "$LOCK" true; }

# Print the pid in file $1, if that process has $2 in its command line.
our_pid() {
  local pid
  pid="$(cat "$1" 2>/dev/null)" || return 1
  [[ "$pid" =~ ^[0-9]+$ && -r "/proc/$pid/cmdline" ]] || return 1
  [[ "$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null)" == *"$2"* ]] || return 1
  printf '%s' "$pid"
}

# End a server or relay whose supervisor was killed, and drop the pid files.
clear_leftovers() {
  local pid
  if pid="$(our_pid "$SERVER_PID" server/index.ts)"; then kill "$pid" 2>/dev/null || true; fi
  if pid="$(our_pid "$FORWARD_PID" ovis_forward.py)"; then kill "$pid" 2>/dev/null || true; fi
  rm -f "$SUPERVISOR_PID" "$SERVER_PID" "$FORWARD_PID"
}

# --- the token ---------------------------------------------------------------
# OVIS_TOKEN from the env files wins. Otherwise one is generated once and kept
# on the home mount, mode 0600, so it survives --recreate and never sits in a
# tracked file or on a command line.
# OVIS_TOKEN=off (any case): no token at all, and none is generated.
auth_off() { [[ "$(env_get OVIS_TOKEN | tr '[:upper:]' '[:lower:]')" == off ]]; }

token() {
  auth_off && return 0
  local t; t="$(env_get OVIS_TOKEN)"
  if [[ -n "$t" ]]; then printf '%s' "$t"; return 0; fi
  if [[ ! -s "$TOKEN_FILE" ]]; then
    ( umask 077
      mkdir -p "$(dirname "$TOKEN_FILE")"
      od -An -tx1 -N24 /dev/urandom | tr -d ' \n' > "$TOKEN_FILE" )
  fi
  tr -d '[:space:]' < "$TOKEN_FILE"
}

# --- herdr -------------------------------------------------------------------
herdr_up() {
  "$HERDR" status 2>/dev/null | awk '/^server:/{s=1; next} s && /status:/{print $2; exit}' | grep -qx running
}

# herdr restores its panes on restart and resumes each pi into its session by
# typing `pi --session <file>` into the pane. pane-shell has already started a
# pi there, so the line landed in that pi's editor (2026-11-01). Resume is off;
# the earlier conversation stays one /resume away. An explicit choice in the
# file is left alone, with a warning when it is `true`.
ensure_herdr_config() {
  python3 - "$HOME/.config/herdr/config.toml" <<'PY' || warn "could not set resume_agents_on_restore in herdr's config"
import os, re, sys
path = sys.argv[1]
text = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
key = re.search(r"^\s*resume_agents_on_restore\s*=\s*(\S+)", text, re.M)
if key:
    if key.group(1).lower() == "true":
        print(f"warn {path} has resume_agents_on_restore = true: restored panes will get two pis", file=sys.stderr)
    sys.exit(0)
line = "resume_agents_on_restore = false\n"
table = re.search(r"^[ \t]*\[session\][ \t]*(?:#[^\n]*)?(?:\n|\Z)", text, re.M)
if table:
    head = text[:table.end()]
    text = head + ("" if head.endswith("\n") else "\n") + line + text[table.end():]
else:
    text = text + ("" if text.endswith("\n") or not text else "\n") + "[session]\n" + line
os.makedirs(os.path.dirname(path), exist_ok=True)
with open(path + ".tmp", "w", encoding="utf-8") as fh:
    fh.write(text)
os.replace(path + ".tmp", path)
PY
}

start_herdr() {
  herdr_up && return 0
  ensure_herdr_config
  # PATH is the herdr SERVER's, and every pane inherits it. `9>&-`: herdr
  # outlives the supervisor by design, and with the supervisor's lock open it
  # held that lock forever, so every later supervisor's flock failed in silence
  # and Ovis never came back after a stop (2026-11-01).
  # SHELL is what herdr runs for every new pane: scripts/ovis-shims/pane-shell,
  # pi first and then bash, so a new workspace or tab in Ovis opens on a pi
  # chat (2026-11-01). Never the container's default: it has no SHELL, and
  # herdr's /bin/sh fallback has no bracketed paste, so text pasted from Ovis
  # arrived as `^[[200~...` and ran as a command. `script` itself runs its -c
  # line with bash; only herdr gets the pane shell.
  # Started from OVIS_PI_DIR (default the container home): herdr's first pane,
  # and so its first pi, works where herdr was started.
  local dir; dir="$(env_get OVIS_PI_DIR)"; [[ -d "${dir:-}" ]] || dir="$HOME"
  ( cd "$dir" && SHELL=/bin/bash PATH="$SHIM_DIR:$PATH" setsid script -qfc \
    "stty cols $HERDR_COLS rows $HERDR_ROWS; SHELL='$SHIM_DIR/pane-shell' exec '$HERDR'" /dev/null </dev/null >/dev/null 2>&1 9>&- & )
  local i
  for i in $(seq 1 30); do
    herdr_up && return 0
    sleep 0.5
  done
  return 1
}

# --- the supervisor ----------------------------------------------------------
# One per container (the lock). It keeps two processes up, the server and the
# relay, each in its own restart loop, so either can die without the other.
# OVIS_ENABLED is read again before every start, so `OVIS_ENABLED=0` plus `stop`
# is final. The loops hold the lock too: it is free only when both are gone.
log() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*" >> "$LOG"; }

rotate_log() {
  [[ -f "$LOG" ]] || return 0
  (( $(stat -c %s "$LOG") > LOG_MAX_BYTES )) && mv -f "$LOG" "$LOG.1"
  return 0
}

run_server() {
  local tok
  start_herdr || { echo "herdr did not start"; return 1; }
  tok="$(token)"
  echo "bundle $(cat "$OVIS_DIR/bundle.json" 2>/dev/null)"
  cd "$OVIS_DIR"
  # Ovis reads its token from OVIS_TOKEN alone, and empty or unset means
  # none (server/index.ts:209), so OVIS_TOKEN=off is an unset variable here.
  if [[ -n "$tok" ]]; then export OVIS_TOKEN="$tok"; else unset OVIS_TOKEN; fi
  HOST=127.0.0.1 PORT="$OVIS_INTERNAL_PORT" \
    OVIS_TELEMETRY=0 OVIS_AUTO_UPDATE=0 NO_OPEN_BROWSER=1 OVIS_NO_OPEN=1 \
    OVIS_HERDR_BIN="$HERDR" PATH="$SHIM_DIR:$PATH" \
    exec "$BUN" server/index.ts
}

run_relay() {
  exec python3 "$REPO_ROOT/scripts/ovis_forward.py" 0.0.0.0 "$OVIS_CONTAINER_PORT" \
    127.0.0.1 "$OVIS_INTERNAL_PORT"
}

# keep NAME PID_FILE COMMAND: run COMMAND again whenever it exits, with a backoff
# that resets after a run longer than a minute. Runs in a subshell of its own.
# Everything it waits for is a background child: bash runs a trap only once a
# foreground command ends, and a TERM must not wait out a 60 s backoff.
keep() {
  local name="$1" file="$2" child="" backoff=2 started ran rc; shift 2
  trap '[[ -n "$child" ]] && kill "$child" 2>/dev/null; rm -f "$file"; exit 0' TERM INT
  while ovis_enabled; do
    rotate_log
    log "starting $name"
    started=$(date +%s)
    "$@" >> "$LOG" 2>&1 9>&- &
    child=$!
    echo "$child" > "$file"
    rc=0; wait "$child" || rc=$?
    ran=$(( $(date +%s) - started ))
    if (( ran > 60 )); then backoff=2; fi
    log "$name exited rc=$rc after ${ran}s; restarting in ${backoff}s"
    sleep "$backoff" 9>&- &
    child=$!
    wait "$child" || true
    child=""
    backoff=$(( backoff * 2 > 60 ? 60 : backoff * 2 ))
  done
  rm -f "$file"
}

supervise() {
  exec 9>"$LOCK"
  # Not -n: supervisor_running holds the lock for an instant while it looks.
  flock -w 2 9 || exit 0
  clear_leftovers
  echo $$ > "$SUPERVISOR_PID"
  local server relay
  keep "the relay" "$FORWARD_PID" run_relay &
  relay=$!
  keep "Ovis" "$SERVER_PID" run_server &
  server=$!
  trap 'kill "$server" "$relay" 2>/dev/null; wait; rm -f "$SUPERVISOR_PID"; exit 0' TERM INT
  # Ends when OVIS_ENABLED went off; the relay has nothing to serve then.
  wait "$server" || true
  log "Ovis is no longer kept up; supervisor exiting"
  kill "$relay" 2>/dev/null || true
  wait
  rm -f "$SUPERVISOR_PID"
}

healthy() { curl -fsS -m 2 -o /dev/null "$HEALTH_URL" 2>/dev/null; }

# The HOST side of the published port, which is the address a browser uses.
url() {
  local port; port="$(env_get OVIS_PORT)"
  printf 'http://127.0.0.1:%s/' "${port:-$OVIS_CONTAINER_PORT}"
}

start() {
  local quiet=0; [[ "${1:-}" == "--quiet" ]] && quiet=1
  in_container
  if ! ovis_enabled; then
    (( quiet )) || dim "Ovis:    off (OVIS_ENABLED=0)"
    return 0
  fi
  if ! have_bundle; then
    # Soft: an image from before Ovis must still start and run pi.
    warn "Ovis is enabled but not in this image (${OVIS_DIR}) — rebuild pi-agent and --recreate"
    return 0
  fi
  mkdir -p "$RUN_DIR"
  # Previews of sessions whose pi died before writing them (ovis-bridge removes
  # its own on a clean shutdown; a killed pi cannot).
  find "$RUN_DIR/preview" -maxdepth 1 -name '*.jsonl' -mmin +1440 -delete 2>/dev/null || true
  token >/dev/null
  # The stack's edits to Ovis's server (scripts/ovis_patch.py): pi's live
  # commands, its notices and its effort. Refused on any bundle they were not
  # written for, and then Ovis runs as shipped.
  # A server older than the patched files is running the code from before
  # them, whoever applied them (a hand-run ovis_patch.py printed `changed` to
  # nobody, and this then saw `unchanged`: 2026-11-01).
  local pid
  if python3 "$REPO_ROOT/scripts/ovis_patch.py" "$OVIS_DIR" >/dev/null 2>>"$LOG"; then
    if pid="$(our_pid "$SERVER_PID" server/index.ts)" \
       && (( $(stat -c %Y "/proc/$pid") < $(stat -c %Y "$OVIS_DIR/.instantcoffee-patched") )); then
      log "Ovis server predates its patches; restarting it to load them"
      kill "$pid" 2>/dev/null || true
    fi
  else
    warn "Ovis server patches refused (see ${LOG}); Ovis runs without this stack's commands and notices"
  fi
  if ! supervisor_running; then
    setsid "$REPO_ROOT/scripts/ovis.sh" supervise </dev/null >/dev/null 2>&1 &
  fi
  local i
  for i in $(seq 1 60); do
    healthy && break
    sleep 0.5
  done
  if ! healthy; then
    warn "Ovis did not answer within 30 s — see ${LOG}"
    return 0
  fi
  if (( ! quiet )); then
    if auth_off; then
      echo "Ovis:    $(url)  (no token: OVIS_TOKEN=off; sessions: pi-container.sh --ovis)"
    else
      echo "Ovis:    $(url)  (token: ./scripts/ovis.sh token; sessions: pi-container.sh --ovis)"
    fi
  fi
}

# Returns once the lock is free, so a `start` right after it finds the way clear.
stop() {
  in_container
  local pid i
  if supervisor_running; then
    pid="$(cat "$SUPERVISOR_PID" 2>/dev/null || true)"
    # The whole group (`start` gives it one with setsid): the restart loops hold
    # the lock too, and may have outlived a killed supervisor. herdr has its own.
    if [[ -n "$pid" ]]; then
      kill -TERM -- "-$pid" 2>/dev/null || kill "$pid" 2>/dev/null || true
    fi
    for i in $(seq 1 40); do
      supervisor_running || break
      sleep 0.25
    done
    if supervisor_running; then
      warn "Ovis did not stop within 10 s — see ${LOG}"
      return 1
    fi
  fi
  clear_leftovers
  ok "Ovis stopped; herdr and its panes are still running (${HERDR} server stop ends them)"
}

status() {
  local brief=0; [[ "${1:-}" == "--brief" ]] && brief=1
  local state
  if ! ovis_enabled; then state="off (OVIS_ENABLED=0)"
  elif ! have_bundle; then state="enabled, but not in this image — rebuild pi-agent"
  elif healthy; then state="up at $(url)"; auth_off && state+=" (no token: OVIS_TOKEN=off)"
  elif supervisor_running; then state="starting or restarting — see ${LOG}"
  else state="enabled, not running — ./scripts/ovis.sh start"
  fi
  if (( brief )); then printf '%s\n' "$state"; return 0; fi
  printf 'ovis         %s\n' "$state"
  have_bundle || return 0
  printf 'bundle       %s\n' "$(cat "$OVIS_DIR/bundle.json" 2>/dev/null)"
  if herdr_up; then
    printf 'herdr        running, %s pi pane(s)\n' \
      "$("$HERDR" agent list 2>/dev/null | grep -o '"agent":"pi"' | wc -l)"
  else
    printf 'herdr        not running\n'
  fi
  if auth_off; then
    printf 'access       no token (OVIS_TOKEN=off): open to anything that reaches the port\n'
  else
    printf 'access       token required (%s)\n' "$TOKEN_FILE"
  fi
  printf 'log          %s\n' "$LOG"
}

# --- run: pi in a herdr pane -------------------------------------------------
# herdr starts the pane's process from the SERVER's environment, not from this
# shell's, so a per-launch override (ORCHESTRATOR=1 pi-container.sh --ovis) would
# be lost. The stack keys exported here are written into a launch script, mode
# 0600 on the container's own disk, which deletes itself before it execs
# pi-local.sh. Its PATH drops the shim, or pi-local.sh's own `exec pi` would
# run the launcher a second time.
write_launch() {
  local dir="$1"; shift
  local f key
  f="$(mktemp "$RUN_DIR/launch.XXXXXX")"
  chmod 600 "$f"
  {
    printf '#!/usr/bin/env bash\n'
    printf 'rm -f -- %q\n' "$f"
    printf 'cd -- %q || exit 1\n' "$dir"
    while IFS= read -r key; do
      [[ "$key" == "-e" || -z "$key" ]] && continue
      printf 'export %s=%q\n' "$key" "${!key}"
    done < <(env_forward_args)
    printf 'PATH=%q\n' "$(strip_path "$PATH" "$SHIM_DIR")"
    printf 'export PATH\n'
    printf 'exec %q' "$PI_LOCAL"
    (( $# )) && printf ' %q' "$@"
    printf '\n'
  } > "$f"
  printf '%s' "$f"
}


run() {
  in_container
  local dir="$PWD"
  while (( $# )); do
    case "$1" in
      -w) dir="${2:-}"; shift 2 ;;
      --) shift; break ;;
      *)  break ;;
    esac
  done
  [[ -d "$dir" ]] || die "'$dir' is not a directory in the container"
  ovis_enabled || die "Ovis is off (OVIS_ENABLED=0) — run pi without --ovis, or turn it on and --recreate"
  have_bundle || die "Ovis is not in this image — rebuild pi-agent (Dockerfile.pi) and --recreate"
  start --quiet
  herdr_up || die "herdr is not running — see ${LOG}"

  local created pane term launch
  # A plain pane: this launch carries the caller's keys, so the pane must not
  # start pi on its own (scripts/ovis-shims/pane-shell).
  created="$("$HERDR" workspace create --cwd "$dir" --label "pi $(basename "$dir")" --no-focus --env OVIS_PANE_PLAIN=1)" \
    || die "herdr could not create a workspace: $created"
  read -r pane term < <(python3 -c '
import json, sys
p = json.load(sys.stdin)["result"]["root_pane"]
print(p["pane_id"], p["terminal_id"])' <<< "$created") \
    || die "unrecognised reply from herdr workspace create: ${created:0:300}"

  launch="$(write_launch "$dir" "$@")"
  "$HERDR" pane run "$pane" "bash $(printf '%q' "$launch")" >/dev/null \
    || die "herdr could not start pi in pane $pane"

  if [[ ! -t 0 || ! -t 1 ]]; then
    ok "pi started in herdr pane ${pane}; follow it in Ovis at $(url)"
    return 0
  fi
  dim "pi in herdr pane ${pane} — Ctrl+B then Q detaches; pi keeps running in Ovis ($(url))"
  exec "$HERDR" terminal attach "$term"
}

# Sourced (scripts/test_ovis.py), it only defines the functions.
[[ "${BASH_SOURCE[0]}" == "$0" ]] || return 0

case "${1:-}" in
  start)     shift; start "$@" ;;
  stop)      stop ;;
  status)    shift; status "$@" ;;
  token)     if auth_off; then echo "no token: OVIS_TOKEN=off" >&2; else token; echo; fi ;;
  enabled)   ovis_enabled ;;
  run)       shift; run "$@" ;;
  supervise) in_container; mkdir -p "$RUN_DIR"; supervise ;;
  -h|--help|"") usage ;;
  *)         die "unknown command '$1' — ./scripts/ovis.sh --help" ;;
esac
