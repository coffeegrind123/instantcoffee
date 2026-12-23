#!/usr/bin/env bash
# Shared helpers. Sourced by every script in this directory.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
readonly REPO_ROOT

# --- the pi launcher's own exports --------------------------------------------
# pi-local.sh hands .env values to pi's extensions through the environment, so
# every script run from inside a session would see them as an operator's
# override: `/anthropic on` was refused over a PI_OFFLINE=1 nobody had set. The
# launcher names what it exported (stack_export); drop those here, so scripts
# read the files again. A value the caller exported is never in the list.
drop_launcher_exports() {
  local key keys
  IFS=',' read -r -a keys <<< "${PI_STACK_LAUNCH_EXPORTS:-}"
  for key in "${keys[@]}"; do
    [[ "$key" =~ ^[A-Z][A-Z0-9_]*$ ]] && unset "$key"
  done
  unset PI_STACK_LAUNCH_EXPORTS
}
drop_launcher_exports

# stack_export KEY VALUE: export for pi, and record it unless the caller had set it.
stack_export() {
  if [[ -z "${!1+x}" ]]; then
    export PI_STACK_LAUNCH_EXPORTS="${PI_STACK_LAUNCH_EXPORTS:+${PI_STACK_LAUNCH_EXPORTS},}$1"
  fi
  export "$1=$2"
}

# forward_env KEY...: export each key that has a value in .env or .env.local. An
# empty one stays unset, so the reader's own default applies.
forward_env() {
  local key value
  for key in "$@"; do
    value="$(env_get "$key")"
    if [[ -n "$value" ]]; then
      stack_export "$key" "$value"
    fi
  done
}

# The same, as KEY_DEFAULT and only when the caller did not export KEY: for a
# setting the session can save for itself, which .env must not undo.
forward_env_default() {
  local key value
  for key in "$@"; do
    if [[ -n "${!key+x}" ]]; then
      continue
    fi
    value="$(env_get "$key")"
    if [[ -n "$value" ]]; then
      stack_export "${key}_DEFAULT" "$value"
    fi
  done
}

# --- output ------------------------------------------------------------------
if [[ -t 1 ]]; then
  C_RED=$'\033[31m'; C_GRN=$'\033[32m'; C_YEL=$'\033[33m'
  C_BLU=$'\033[34m'; C_DIM=$'\033[2m';  C_OFF=$'\033[0m'
else
  C_RED=""; C_GRN=""; C_YEL=""; C_BLU=""; C_DIM=""; C_OFF=""
fi

info()  { printf '%s==>%s %s\n' "$C_BLU" "$C_OFF" "$*"; }
ok()    { printf '%s  ok%s %s\n' "$C_GRN" "$C_OFF" "$*"; }
warn()  { printf '%swarn%s %s\n' "$C_YEL" "$C_OFF" "$*" >&2; }
die()   { printf '%serr %s %s\n' "$C_RED" "$C_OFF" "$*" >&2; exit 1; }
dim()   { printf '%s%s%s\n' "$C_DIM" "$*" "$C_OFF"; }

require_cmd() {
  for c in "$@"; do
    command -v "$c" >/dev/null 2>&1 || die "'$c' is required but not on PATH"
  done
}

# --- compose -----------------------------------------------------------------
# Always run compose from the repo root with .env, plus .env.local when present
# so machine-specific overrides never have to be committed.
compose() {
  local env_files=".env"
  [[ -f "$REPO_ROOT/.env.local" ]] && env_files=".env,.env.local"
  ( cd "$REPO_ROOT" && COMPOSE_ENV_FILES="$env_files" OBSERVE_GIT_HASH="$(observe_git_hash)" \
      COMPOSE_PROFILES="$(compose_profiles)" docker compose "$@" )
}

# The recorder sits behind the `capture` profile, so a plain `compose up`
# recreates forge pointed at http://capture:8082 without starting it: forge's
# /health is then a 502 forever while llama is loaded and idle (2026-11-03).
# Whenever forge's backend is the recorder, the profile is on for every caller.
compose_profiles() {
  local profiles="${COMPOSE_PROFILES:-}"
  if [[ "$(env_get FORGE_BACKEND_URL)" == http://capture:* && ",${profiles}," != *,capture,* ]]; then
    profiles="${profiles:+${profiles},}capture"
  fi
  printf '%s' "$profiles"
}

# Why forge's /health (the backend's readiness, forwarded) is failing, decided by
# asking llama directly. forge reports a 502 both while llama loads and when its
# backend is unreachable, so the forwarded code alone cannot tell them apart.
forge_not_ready_msg() {
  local llama="$1" backend code
  backend="$(env_get FORGE_BACKEND_URL)"; : "${backend:=http://llama:8080}"
  code="$(curl -s -o /dev/null -m 5 -w '%{http_code}' "${llama}/health" 2>/dev/null || true)"

  if [[ "$code" == 200 ]]; then
    printf 'forge is up and llama has the model loaded (%s/health is 200), but forge\n' "$llama"
    printf 'cannot reach its backend, FORGE_BACKEND_URL=%s.\n' "$backend"
    if [[ "$backend" == http://capture:* ]]; then
      printf 'That is the capture recorder, and it is not running. Record:  ./scripts/capture.sh on\n'
      printf 'Stop recording and point forge back at llama:            ./scripts/capture.sh off'
    else
      printf 'Check that backend, or remove FORGE_BACKEND_URL from .env.local and ./scripts/up.sh'
    fi
    return 0
  fi

  if [[ "$code" == 503 ]]; then
    local ct="${LLAMA_CONTAINER:-instantcoffee-llama}"
    printf 'forge is up but the model is not loaded yet — llama-server is\n'
    printf 'still reading the GGUF. Watch it with ./scripts/logs.sh llama, or measure real\n'
    printf 'progress with:\n'
    # Not /proc/<pid>/io: this WSL kernel has no task I/O accounting, the file
    # does not exist. The open GGUF's file offset is the read progress instead.
    printf '  docker exec %s sh -c '\''for f in /proc/[0-9]*/fd/*; do t=$(readlink $f); case $t in *.gguf) echo "$t: $(grep ^pos ${f%%/fd/*}/fdinfo/${f##*/}) of $(stat -c %%s $t)";; esac; done'\''\n' "$ct"
    printf 'A cold load of a 17.9 GB quant takes ~25 minutes on this box.'
    return 0
  fi

  printf 'forge is up but llama-server is not answering at %s (HTTP %s).\n' "$llama" "${code:-000}"
  printf 'It may be restarting after a failed load. Look at ./scripts/logs.sh llama;\n'
  printf '"read error: Cannot allocate memory" there is host memory pressure, not the model.'
}

# --- observe -------------------------------------------------------------------
# The dashboard is built from the vendor/instantcoffee-observe submodule. Its
# short hash tags the image (instantcoffee/observe:<hash>) and is baked in as
# the build's GIT_HASH, so moving the submodule is what triggers a rebuild.
OBSERVE_DIR="$REPO_ROOT/vendor/instantcoffee-observe"

observe_git_hash() {
  git -C "$OBSERVE_DIR" rev-parse --short HEAD 2>/dev/null || echo local
}

# Where the dashboard answers from this machine. 0.0.0.0 is a bind address,
# not one to browse to.
observe_url() {
  local host port
  host="$(env_get BIND_ADDR)"; [[ -z "$host" || "$host" == 0.0.0.0 ]] && host=127.0.0.1
  port="$(env_get OBSERVE_PORT)"
  printf 'http://%s:%s' "$host" "${port:-4981}"
}

# A clone made without --recurse-submodules has an empty directory here, and
# compose would fail on a build context with no Dockerfile.
ensure_observe_checkout() {
  [[ -f "$OBSERVE_DIR/Dockerfile" ]] && return 0
  info "Fetching the observe dashboard (vendor/instantcoffee-observe)"
  git -C "$REPO_ROOT" submodule update --init vendor/instantcoffee-observe \
    || die "could not check out vendor/instantcoffee-observe"
}

# Read one key out of the merged env, honouring .env.local overrides.
#
# An exported variable wins over both files, so a per-invocation override works
# the way anyone would expect it to:
#     PI_CONTEXT_FILES=1 ./scripts/pi-local.sh
# It previously did not — the value was read from .env only and the override was
# ignored in silence, which is the worst way for a knob to not work. This also
# matches how docker compose already resolves the same names.
env_get() {
  local key="$1" val=""
  if [[ -n "${!key+x}" ]]; then printf '%s' "${!key}"; return 0; fi
  for f in "$REPO_ROOT/.env" "$REPO_ROOT/.env.local"; do
    [[ -f "$f" ]] || continue
    local line
    line="$(grep -E "^[[:space:]]*${key}=" "$f" | tail -n1 || true)"
    [[ -n "$line" ]] && val="${line#*=}"
  done
  # Strip surrounding quotes and trailing comment/whitespace.
  val="${val%\"}"; val="${val#\"}"
  val="${val%\'}"; val="${val#\'}"
  printf '%s' "$val"
}

# `docker exec -e NAME` arguments, one per line, for every stack key exported in
# the caller — so env_get's per-invocation override survives a hop into the pi
# container (scripts/test_container_env.py). Keys are whatever .env, .env.local
# and .env.local.example name, commented or not. `-e NAME` with no value makes
# docker copy it from its own environment: a secret is never on a command line.
env_forward_args() {
  local f key
  local -A seen=()
  for f in "$REPO_ROOT/.env" "$REPO_ROOT/.env.local" "$REPO_ROOT/.env.local.example"; do
    [[ -f "$f" ]] || continue
    while IFS= read -r key; do
      [[ -n "${seen[$key]:-}" ]] && continue
      seen[$key]=1
      printenv "$key" >/dev/null || continue
      printf -- '-e\n%s\n' "$key"
    done < <(sed -nE 's/^[[:space:]]*#?[[:space:]]*([A-Z][A-Z0-9_]*)=.*/\1/p' "$f")
  done
}

# Ovis in the pi container (scripts/ovis.sh). Read by both sides of it:
# pi-container.sh on the host decides the published port, ovis.sh inside decides
# whether to start. Default ON, so unset or empty is on; 0/false/no/off is off.
# The port inside the container is fixed; OVIS_PORT is the host side.
OVIS_CONTAINER_PORT=7317
ovis_enabled() {
  case "$(env_get OVIS_ENABLED | tr '[:upper:]' '[:lower:]')" in
    0|false|no|off) return 1 ;;
  esac
  return 0
}

# PATH ($1) without one directory ($2), every occurrence. Used to take
# scripts/ovis-shims back off PATH (ovis.sh, pi-local.sh).
strip_path() {
  local p=":$1:" drop="$2"
  # Looped: a match consumes the colon an adjacent duplicate needs.
  while [[ "$p" == *":$drop:"* ]]; do
    p="${p//:$drop:/:}"
  done
  p="${p#:}"; p="${p%:}"
  printf '%s' "$p"
}

# Rewrite a key in .env in place, preserving comments and ordering.
env_set() {
  local key="$1" value="$2" file="$REPO_ROOT/.env"
  grep -qE "^[[:space:]]*${key}=" "$file" \
    || die "key '$key' not found in .env — refusing to append blindly"
  # '|' as the sed delimiter: values here are versions and tags, never paths.
  sed -i -E "s|^([[:space:]]*${key}=).*$|\1${value}|" "$file"
}

# The llama server image. LLAMA_IMAGE wins when set; otherwise the upstream
# ggml-org repository plus LLAMA_TAG, which is what every caller hardcoded
# before this existed and is therefore the unchanged default.
#
# Centralised because it was written out three times, and the copy that mattered
# was the one in capacity-probe.sh's gpu_mem_idle(): it pulls the image to read
# the device with llama stopped, and a pull that FAILS there returns an empty
# string rather than an error, which lands in the results JSON as an empty
# vram_idle_mib and makes every delta in that run meaningless.
llama_image() {
  local img; img="$(env_get LLAMA_IMAGE)"
  if [[ -n "$img" ]]; then printf '%s' "$img"; return 0; fi
  local tag; tag="$(env_get LLAMA_TAG)"; : "${tag:=server-cuda-b10689}"
  printf 'ghcr.io/ggml-org/llama.cpp:%s' "$tag"
}

# --- system-prompt fragments -------------------------------------------------
# Path of the prompt fragment selected by THINK_LANG, or nothing when off.
#
# This is client-side on purpose, and not by preference: llama-server's -sys is
# registered only for the completion/cli/diffusion/mtmd examples (verified in
# common/arg.cpp at b10200 — LLAMA_EXAMPLE_SERVER is absent and server.cpp never
# reads params.system_prompt), and forge 0.8.2 has no system-prompt flag at all.
# The launchers are the only place left that can do it. See prompts/README.md.
think_prompt_path() {
  local lang; lang="$(env_get THINK_LANG)"
  [[ -z "$lang" || "$lang" == "off" ]] && return 0
  local p="$REPO_ROOT/prompts/think-${lang}.md"
  # Loud rather than silent: a system prompt that fails to load changes how the
  # agent behaves without changing anything you can see.
  [[ -r "$p" ]] || die "THINK_LANG=$lang but $p is missing or unreadable"
  printf '%s' "$p"
}

# --- pi's agent directory ----------------------------------------------------
# AO10, twenty-fifth pass. Where pi keeps models.json, settings.json, sessions/
# and channels/. `pi-local.sh` asked this question in FOUR places and answered it
# two ways: `PI_DIR` at the top ignored the override while the prinny state path
# and the MCP adapter path honoured it. On a relocated install the launcher then
# wrote `models.json` and `settings.json` into a directory pi does not read, so
# pi started with **no `forge` provider at all** — the local model unreachable,
# which is the one thing this script exists to arrange.
#
# The rule is pi's own `getAgentDir()` (`dist/config.js`), and it is the same
# rule `vendor/pi-subagents-lite/src/agent-dir.ts` writes for the TypeScript
# side, kept in step deliberately — see AN7 and AO7. Note the guard is a bare
# truthiness test, not `-n` after trimming: a value of "  " is a relative
# directory to pi, and where the two disagree pi is right by definition, because
# pi is the one that writes the files.
agent_dir() {
  local override="${PI_CODING_AGENT_DIR:-}"
  if [[ -n "$override" ]]; then
    # pi runs the value through `expandTildePath`, so a value that works for pi
    # has to work here. `~` and `~/…` only; anything else is left alone.
    if [[ "$override" == "~" ]]; then
      printf '%s' "$HOME"
    elif [[ "$override" == "~/"* ]]; then
      printf '%s/%s' "$HOME" "${override#\~/}"
    else
      printf '%s' "$override"
    fi
    return 0
  fi
  printf '%s/.pi/agent' "$HOME"
}

# --- json --------------------------------------------------------------------
# Prefer host python3; fall back to a throwaway container so the scripts work on
# a machine that has Docker but no Python.
# The installed pi's version, or empty. Read from the package.json beside the
# resolved `pi` binary (milliseconds) rather than `pi --version` (~0.8 s); falls
# back to `pi --version` for an install laid out some other way.
installed_pi_version() {
  local bin dir
  bin="$(command -v pi 2>/dev/null)" || return 0
  bin="$(readlink -f "$bin" 2>/dev/null)" || bin=""
  dir="$(dirname "${bin:-/}")"
  while [[ -n "$bin" && "$dir" != "/" ]]; do
    if [[ -f "$dir/package.json" ]] \
       && grep -q '"name": *"@earendil-works/pi-coding-agent"' "$dir/package.json"; then
      sed -n 's/^[[:space:]]*"version":[[:space:]]*"\([^"]*\)".*/\1/p' "$dir/package.json" | head -1
      return 0
    fi
    dir="$(dirname "$dir")"
  done
  pi --version 2>/dev/null | tr -d ' '
}

# mirror_extensions REPO BASE: copy pi's extensions to BASE/ext.XXXXXX and print
# that directory. Measured 2026-11-01 in the pi container: 111-113 s to load the
# extension set from the Windows bind mount, 3-5 s from local disk, 4.4 s to copy.
# The layout is the repo's (vendor packages import ../../../../.pi/extensions).
# One directory per launch: a running session may still spawn subagents from its
# own copy, so only copies older than a day are pruned. prinny-channel is not
# copied (it carries a server runtime and is off by default).
MIRROR_PACKAGES=(pi-toolresult-guard pi-loop-mode pi-subagents-lite pi-persona)
mirror_extensions() {
  local repo=$1 base=$2 dir p
  mkdir -p "$base" || return 1
  find "$base" -mindepth 1 -maxdepth 1 -type d -name 'ext.*' -mmin +1440 -exec rm -rf {} + 2>/dev/null
  dir="$(mktemp -d "$base/ext.XXXXXX")" || return 1
  if ! { mkdir -p "$dir/.pi" "$dir/vendor" && cp -a "$repo/.pi/extensions" "$dir/.pi/"; }; then
    rm -rf "$dir"; return 1
  fi
  for p in "${MIRROR_PACKAGES[@]}"; do
    if ! cp -a "$repo/vendor/$p" "$dir/vendor/" 2>/dev/null; then
      rm -rf "$dir"; return 1
    fi
  done
  printf '%s\n' "$dir"
}

# version_ge A B: true when version A >= B. An empty A is never >= anything.
version_ge() {
  [[ -n "$1" ]] || return 1
  [[ "$(printf '%s\n%s\n' "$2" "$1" | sort -V | head -1)" == "$2" ]]
}

json_eval() {
  local code="$1"
  if command -v python3 >/dev/null 2>&1; then
    python3 -c "$code"
  else
    docker run --rm -i python:3.13-slim python -c "$code"
  fi
}

# --- registry ----------------------------------------------------------------
# Anonymous pull token for a public ghcr repository.
ghcr_token() {
  curl -fsSL "https://ghcr.io/token?scope=repository:$1:pull&service=ghcr.io" \
    | json_eval 'import sys,json; print(json.load(sys.stdin)["token"])'
}

GHCR_ACCEPT='application/vnd.oci.image.index.v1+json,application/vnd.oci.image.manifest.v1+json,application/vnd.docker.distribution.manifest.list.v2+json,application/vnd.docker.distribution.manifest.v2+json'

# Latest llama.cpp build number behind the floating :server-cuda tag.
# ggml-org stamps the build (e.g. b10200) into the index annotations, which is
# both cheaper and more reliable than paging the tag list.
llama_latest_build() {
  local repo="ggml-org/llama.cpp" tok
  tok="$(ghcr_token "$repo")"
  curl -fsSL -H "Authorization: Bearer $tok" -H "Accept: $GHCR_ACCEPT" \
    "https://ghcr.io/v2/$repo/manifests/server-cuda" \
    | json_eval 'import sys,json; print(json.load(sys.stdin).get("annotations",{}).get("org.opencontainers.image.version",""))'
}

# Digest of a given tag, for the lock file.
llama_tag_digest() {
  local repo="ggml-org/llama.cpp" tok
  tok="$(ghcr_token "$repo")"
  curl -fsSI -H "Authorization: Bearer $tok" -H "Accept: $GHCR_ACCEPT" \
    "https://ghcr.io/v2/$repo/manifests/$1" \
    | tr -d '\r' | awk 'tolower($1)=="docker-content-digest:"{print $2}'
}

# Does this tag exist?
llama_tag_exists() {
  local repo="ggml-org/llama.cpp" tok code
  tok="$(ghcr_token "$repo")"
  code="$(curl -fsS -o /dev/null -w '%{http_code}' \
    -H "Authorization: Bearer $tok" -H "Accept: $GHCR_ACCEPT" \
    "https://ghcr.io/v2/$repo/manifests/$1" 2>/dev/null || true)"
  [[ "$code" == "200" ]]
}

forge_latest_version() {
  curl -fsSL "https://pypi.org/pypi/forge-guardrails/json" \
    | json_eval 'import sys,json; print(json.load(sys.stdin)["info"]["version"])'
}

# --- huggingface -------------------------------------------------------------
# Content hash of one file in a model repo, so a re-uploaded quant is visible.
# unsloth revises quants in the weeks after a release (2026-08-11 HN thread,
# Aurornis), and nothing in this repo would otherwise notice: GGUF_FILE pins a
# *name*, and the name does not change when the bytes behind it do.
#
# REPORT ONLY. This never downloads anything and is never wired into the
# downloader — scripts/download_model.py returns early whenever the target file
# already exists, and an 18 GB refetch is a decision for a human to make.
#
# Echoes "<lfs-sha256> <repo-lastModified>", or nothing when the API is
# unreachable or the file is not in the repo.
hf_file_revision() {
  local repo="$1" file="$2"
  curl -fsSL --max-time 20 "https://huggingface.co/api/models/${repo}?blobs=true" 2>/dev/null \
    | HF_FILE="$file" json_eval '
import json, os, sys
try:
    d = json.load(sys.stdin)
except Exception:
    raise SystemExit(0)
want = os.environ["HF_FILE"]
for s in d.get("siblings") or []:
    if s.get("rfilename") == want:
        sha = (s.get("lfs") or {}).get("sha256", "")
        if sha:
            print(sha, d.get("lastModified", ""))
        raise SystemExit(0)
' 2>/dev/null || true
}

# Value of a key in versions.lock ("key = value" lines), or nothing.
lock_get() {
  local key="$1" file="$REPO_ROOT/versions.lock"
  [[ -f "$file" ]] || return 0
  awk -v k="$key" -F= '
    $1 ~ "^[[:space:]]*"k"[[:space:]]*$" {
      sub(/^[[:space:]]+/, "", $2); sub(/[[:space:]]+$/, "", $2); print $2; exit
    }' "$file"
}

# Set ONE field in versions.lock, in place, preserving everything else.
#
# WHY THIS EXISTS. update.sh used to rewrite versions.lock from a here-doc
# template, and that template was the WHOLE file — so every hand-recorded block
# in it (spec_verdict, depth_ppl, tool_grammar, kv_alt, the model rollback
# hashes, ~900 lines of measurement that cost days of GPU time) was destroyed on
# any update. The file's own header admitted this had already happened twice,
# which made the documented "just run update.sh" path the most destructive
# command in the repo. Nobody should have to know that. So the writer changed
# rather than the warning getting louder.
#
# Continuation lines — the indented prose under a key — are PRESERVED, not
# rewritten, because they are hand-written. That means they can now describe a
# value that has just changed, so update.sh reports which keys carry prose for a
# human to re-read. Preserving something stale and saying so beats deleting
# something irreplaceable and not.
lock_set() {
  local key="$1" file="$REPO_ROOT/versions.lock"
  local tmp; tmp="$(mktemp)"
  LOCK_VAL="$2" awk -v k="$key" '
    # The key line is `key<pad>= value`. Replace only what follows the "= ",
    # keeping the original alignment so the file stays column-aligned.
    !done && $0 ~ "^[[:space:]]*"k"[[:space:]]*=" {
      match($0, /^[^=]*=[ ]?/)
      printf "%s%s\n", substr($0, 1, RLENGTH), ENVIRON["LOCK_VAL"]
      done = 1
      next
    }
    { print }
    END { if (!done) printf "%-20s= %s\n", k, ENVIRON["LOCK_VAL"] }
  ' "$file" > "$tmp" || { rm -f "$tmp"; return 1; }
  mv "$tmp" "$file"
}

# Does this key carry hand-written continuation prose beneath it?
# Used to tell the operator which preserved blocks may now be stale.
lock_has_prose() {
  local key="$1" file="$REPO_ROOT/versions.lock"
  [[ -f "$file" ]] || return 1
  awk -v k="$key" '
    $0 ~ "^[[:space:]]*"k"[[:space:]]*=" { inkey = 1; next }
    inkey && /^[[:space:]]+[^[:space:]]/ { found = 1; exit }
    inkey { exit }
    END { exit !found }
  ' "$file"
}


# --------------------------------------------------------------------------
# Stack provenance: WHICH engine and WHICH weights produced a measurement.
#
# spec-sweep.sh has stamped this since 2026-08-22, because two six-day-old
# result files from a different build sat in its results directory printing as
# though they were current. capacity-probe.sh stamped nothing at all — its
# result JSONs carry a label, a settings delta and a timestamp, so a row taken
# on the pre-V3 weights at b10200 prints identically to one taken today. That
# is the same shape of gap, one script over, and it is unfixable in hindsight:
# provenance can only be captured at measurement time.
#
# This is the part of the pin set that is INVARIANT across one invocation —
# the engine image and the weights on disk. Per-config values (ctx size, KV
# type) deliberately live with the caller, because capacity-probe.sh rewrites
# .env between configs and a memoized ctx_size would report the first config's
# window for every row after it.
capture_stack_pins() {
  if [[ -n "${STACK_PINS_JSON:-}" ]]; then printf '%s' "$STACK_PINS_JSON"; return 0; fi

  local tag models gguf image digest st size mtime
  tag="$(env_get LLAMA_TAG)"
  models="$(env_get MODELS_DIR)"
  gguf="$(env_get GGUF_FILE)"
  image="$(llama_image)"

  # llama_tag CARRIES THE WHOLE IMAGE REFERENCE WHEN A FORK IS IN USE, and the
  # bare tag otherwise. This function used to build the image name from a
  # hardcoded ggml-org repository, which meant a probe running a FORK looked up
  # the UPSTREAM image's digest and stamped it into the results — a provenance
  # field that positively asserts the wrong engine is worse than no field, and
  # it is the same mixed-provenance trap the pin set exists to stop.
  #
  # The KEY SET is deliberately unchanged so every result file written before
  # this still compares as the same stack; only the VALUE widens, and it widens
  # only when LLAMA_IMAGE is set, which no upstream run does.
  [[ -n "$(env_get LLAMA_IMAGE)" ]] && tag="$image"

  # The digest of the image ON THIS BOX, not the one versions.lock remembers.
  # A re-pulled tag is precisely the drift this exists to catch, and the lock
  # file is written by hand.
  digest="$(docker image inspect "$image" \
              --format '{{if .RepoDigests}}{{index .RepoDigests 0}}{{else}}{{.Id}}{{end}}' \
              2>/dev/null || true)"
  digest="${digest##*@}"

  # MODELS_DIR is a Docker-Desktop host path (`//d/...`); it is not readable
  # from this container, so the stat runs inside a throwaway container against
  # the same mount the llama service uses. The llama image is used rather than
  # a small one because it is already local — pulling alpine here would make a
  # pin capture depend on the network. ~1.1 s, once per invocation.
  #
  # size+mtime rather than a hash: hashing 17.5 GB over a 9p mount takes
  # minutes, and the failure this catches is "the weights were swapped", which
  # moves both.
  st="$(docker run --rm --entrypoint sh -v "$models:/models:ro" "$image" \
          -c "stat -c '%s %Y' '/models/$gguf'" 2>/dev/null || true)"
  size="${st%% *}"; mtime="${st##* }"
  [[ "$size" == "$st" ]] && { size=""; mtime=""; }

  STACK_PINS_JSON="$(jq -nc \
    --arg tag "$tag" --arg digest "$digest" \
    --arg repo "$(env_get MODEL_REPO)" --arg gguf "$gguf" \
    --arg size "$size" --arg mtime "$mtime" \
    '{llama_tag:$tag, llama_digest:$digest,
      model_repo:$repo, gguf_file:$gguf,
      gguf_size:$size, gguf_mtime:$mtime}')"
  printf '%s' "$STACK_PINS_JSON"
}

# Print only the keys that differ, so a mismatch names the cause instead of
# dumping two JSON blobs and leaving the reader to spot the one changed field.
pin_diff() {
  jq -rn --argjson a "$1" --argjson b "$2" '
    ($a + $b | keys_unsorted[]) as $k
    | select(($a[$k] // "") != ($b[$k] // ""))
    | "      \($k): \($a[$k] // "-")  ->  \($b[$k] // "-")"' | sort -u
}


# --- gguf --------------------------------------------------------------------
# n_vocab, from the GGUF's own metadata.  Shared by kld-run.sh and
# ppl-stride-run.sh:  gguf_n_vocab <models_dir> <gguf_file> <sidecar_image>
#
# Everything that bounds these experiments' host-memory cost is n_ctx * n_vocab,
# so n_vocab has to be a fact rather than a remembered constant. GGUF puts its
# metadata key-value block at the head of the file and `tokenizer.ggml.tokens`
# early within it, so this reads under 2 KB and stops at the array's count — it
# never touches the token strings, let alone the tensors.
#
# `llama_vocab_n_tokens()` is exactly the length of that array, which is the
# same number perplexity writes into the logits file's header — so verify_logits
# later re-states it from an independent source, and a disagreement would show.
gguf_n_vocab() {
  local models="$1" gguf="$2" sidecar="$3"
  docker run --rm -i --user 0:0 -v "${models}:/models:ro" \
      --entrypoint python "$sidecar" - "/models/${gguf}" <<'GGUFPY' 2>&1
import struct, sys
FIXED = {0:1, 1:1, 2:2, 3:2, 4:4, 5:4, 6:4, 7:1, 10:8, 11:8, 12:8}
T_STR, T_ARR = 8, 9
try:
    f = open(sys.argv[1], "rb")
    if f.read(4) != b"GGUF":
        print("not a GGUF file"); sys.exit(1)
    _ver, _ntensors, nkv = struct.unpack("<IQQ", f.read(20))
    u32 = lambda: struct.unpack("<I", f.read(4))[0]
    u64 = lambda: struct.unpack("<Q", f.read(8))[0]
    st  = lambda: f.read(u64())
    def skip(t):
        if t in FIXED: f.read(FIXED[t])
        elif t == T_STR: st()
        elif t == T_ARR:
            et, n = u32(), u64()
            if et in FIXED: f.read(FIXED[et] * n)
            elif et == T_STR:
                for _ in range(n): st()
            else: raise ValueError("array of metadata type %d" % et)
        else: raise ValueError("metadata type %d" % t)
    for _ in range(nkv):
        key = st().decode("utf-8", "replace")
        t = u32()
        if key == "tokenizer.ggml.tokens" and t == T_ARR:
            u32(); print(u64()); sys.exit(0)
        skip(t)
    print("tokenizer.ggml.tokens not present in the metadata"); sys.exit(1)
except Exception as e:
    print("%s: %s" % (type(e).__name__, e)); sys.exit(1)
GGUFPY
}

# --- per-arm quiet gate ------------------------------------------------------
# Wait for the box to be quiet RIGHT BEFORE an arm is measured, not merely
# before the run starts.
#
# WHY THIS EXISTS. wait-quiet.sh gates the START of a comparison, and that is
# all it can do. The second arm begins ten to twenty minutes later, after
# ninfer's cold load, on whatever the box has become in the meantime. Run
# 20260904-120707 took its llama arm at mean load 2.12 and, 12 minutes and a
# 696 s cold load later, its ninfer arm at mean 18.02 with a peak of 19.65 --
# two arms on what was effectively two different machines, and the cross-arm
# comparison was void. run.meta caught it, but only AFTERWARDS, once the run had
# been spent. This catches it before.
#
# DELIBERATELY NOT the same check as wait-quiet.sh. That one requires
# instantcoffee-llama to report healthy, and llama is STOPPED for the whole
# ninfer arm -- reusing it here would block until timeout on every ninfer arm
# and turn a guard into a hang.
#
# On timeout this returns 1 and the CALLER STILL MEASURES: an arm that never ran
# is worse than one with a caveat attached. The caveat is what matters, so the
# verdict is written to run.meta either way and a timeout says so in capitals.
#
# Overridable for tests and for deliberate under-load measurement:
#   ARM_QUIET_MAX      1-minute loadavg that counts as quiet   (default 2.5)
#   ARM_QUIET_HOLD     consecutive clean samples required      (default 3)
#   ARM_QUIET_EVERY    seconds between samples                 (default 20)
#   ARM_QUIET_TIMEOUT  give up after this many seconds; 0 disables the gate
#                                                              (default 900)
#   ARM_LOADAVG_FILE   where to read the load from       (default /proc/loadavg)
#   ARM_BUSY_CMD       prints a count of disqualifying processes
#                      (default: anything out of the rust toolchain, which is
#                      what a `cargo clippy` looks like -- matching `rustc` or
#                      `cargo` by name misses `clippy-driver`)
arm_quiet_sample() {
  local load busy
  load="$(cut -d' ' -f1 "${ARM_LOADAVG_FILE:-/proc/loadavg}" 2>/dev/null || echo 999)"
  busy="$(eval "${ARM_BUSY_CMD:-pgrep -f '\.rustup/toolchains' 2>/dev/null | wc -l}" 2>/dev/null || echo 0)"
  [[ "$busy" =~ ^[0-9]+$ ]] || busy=0
  printf '%s %s\n' "$load" "$busy"
}

wait_arm_quiet() {
  local label="$1" meta="${2:-}"
  local max="${ARM_QUIET_MAX:-2.5}"
  local hold="${ARM_QUIET_HOLD:-3}"
  local every="${ARM_QUIET_EVERY:-20}"
  local budget="${ARM_QUIET_TIMEOUT:-900}"

  # Every conditional below is a full `if`, never `[[ ... ]] && cmd`. lib.sh
  # runs under errexit and an && list whose test fails returns 1, which aborts
  # the function -- so the one-liner form would make this gate exit early and
  # silently on the ordinary "no meta file" and "streak is already 0" paths.
  if [[ "$budget" -le 0 ]]; then
    if [[ -n "$meta" ]]; then echo "quiet_gate_$label=result=disabled" >> "$meta"; fi
    return 0
  fi

  local t0 streak=0 waited=0 load busy sample
  t0="$(date +%s)"
  while :; do
    sample="$(arm_quiet_sample)"
    load="${sample% *}"; busy="${sample#* }"
    if [[ "$busy" -eq 0 ]] && awk "BEGIN{exit !($load < $max)}"; then
      streak=$(( streak + 1 ))
      if [[ "$streak" -ge "$hold" ]]; then
        waited=$(( $(date +%s) - t0 ))
        ok "quiet gate [$label]: ready after ${waited}s (load=$load, ${streak} clean samples)"
        if [[ -n "$meta" ]]; then
          echo "quiet_gate_$label=result=ready waited=${waited}s load=$load hold=$hold max=$max" >> "$meta"
        fi
        return 0
      fi
    else
      if [[ "$streak" -gt 0 ]]; then
        dim "  quiet gate [$label]: reset (load=$load busy=$busy)"
      fi
      streak=0
    fi
    waited=$(( $(date +%s) - t0 ))
    if [[ "$waited" -ge "$budget" ]]; then
      warn "quiet gate [$label]: TIMEOUT after ${waited}s (load=$load busy=$busy) -- measuring anyway, and run.meta will say so"
      if [[ -n "$meta" ]]; then
        echo "quiet_gate_$label=result=TIMEOUT waited=${waited}s load=$load busy=$busy max=$max" >> "$meta"
      fi
      return 1
    fi
    sleep "$every"
  done
}

# --- container age -----------------------------------------------------------
# Seconds since a container last started, or empty if it is not running.
#
# WHY IT IS RECORDED ON EVERY ARM. On 2026-09-04 three llama arms on IDENTICAL
# weights at effectively identical load gave wall-clock prefill 1567.8, 1686.8
# and 1923.8 t/s. The variable was how long the container had been up: ~6 min,
# 8.75 min, ~40 min. The engine's own counter moved ~10% and the server path
# another ~90 t/s on top, and inside a fresh run the per-round trend RISES --
# which is precisely what the bench's single discarded warm-up round cannot fix.
# A throughput number whose container age is unknown is not comparable to one
# with a different age, so the age stops being an assumption and becomes a field.
container_age_s() {
  local name="$1" started
  started="$(docker inspect -f '{{.State.StartedAt}}' "$name" 2>/dev/null)" || return 0
  [[ -n "$started" ]] || return 0
  local epoch
  epoch="$(date -d "$started" +%s 2>/dev/null)" || return 0
  echo $(( $(date +%s) - epoch ))
}

# Hold until a container has been up at least N seconds. Returns 0 immediately
# when N is 0 or the container is not running -- an arm that cannot find its
# container is a different failure, and this is not the place to raise it.
wait_container_age() {
  local name="$1" want="${2:-0}" label="${3:-arm}" meta="${4:-}"
  if [[ "$want" -le 0 ]]; then return 0; fi
  local age
  age="$(container_age_s "$name")"
  if [[ -z "$age" ]]; then return 0; fi
  if [[ "$age" -ge "$want" ]]; then
    return 0
  fi
  info "warm-up hold [$label]: $name is ${age}s old, waiting for ${want}s"
  while [[ -n "$age" && "$age" -lt "$want" ]]; do
    sleep $(( want - age < 15 ? want - age : 15 ))
    age="$(container_age_s "$name")"
  done
  ok "warm-up hold [$label]: $name now ${age}s old"
  if [[ -n "$meta" ]]; then
    echo "warmup_hold_$label=waited_to=${age}s want=${want}s" >> "$meta"
  fi
  return 0
}
