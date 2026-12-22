#!/usr/bin/env bash
# withmode.sh <mode> <command...>   (WITH_OVERRIDES="K=V K2=V2" for extras)
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../" && pwd)
cd "$ROOT"
while IFS= read -r l; do [[ "$l" =~ ^[[:space:]]*([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]] \
  && export "${BASH_REMATCH[1]}=${BASH_REMATCH[2]}"; done < modes/$1.env
export LLAMA_PORT=18080 FORGE_PORT=18081; export STACK_BACKEND=local; for kv in ${WITH_OVERRIDES:-}; do export "$kv"; done
# WITH_OVERRIDES splits on spaces, so a multi-word value is written with | and unfolded here.
[ -n "${LLAMA_EXTRA_FLAGS:-}" ] && export LLAMA_EXTRA_FLAGS="${LLAMA_EXTRA_FLAGS//|/ }"
export COMPOSE_FILE="$ROOT/docker-compose.yml"
# EXT4=1 serves the GGUFs from the llm-models-ext4 volume (deleted 2026-12-22; recreate it first).
[ -n "${EXT4:-}" ] && COMPOSE_FILE="$COMPOSE_FILE:$ROOT/context/bench/muse-2026-12-19/helpers/models-ext4.override.yml"
shift; exec "$@"
