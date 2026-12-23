#!/usr/bin/env bash
#
# Put this stack's changes into an Ovis checkout: apply.sh OVIS_CHECKOUT
#
# The files first, because the patches import them. `git apply` takes no fuzz:
# a patch that does not fit exactly ends the script, and so the build.

set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ovis="${1:?usage: apply.sh OVIS_CHECKOUT}"
[[ -f "$ovis/apps/host/index.ts" ]] || { echo "apply.sh: $ovis is not an Ovis checkout" >&2; exit 1; }

cp "$here"/*.ts "$ovis/apps/host/agents/pi/"
cp "$here/tests/ovis/stack.test.ts" "$ovis/apps/host/instantcoffee.test.ts"
cp "$here/tests/ovis/picker.test.ts" "$ovis/apps/web/src/components/instantcoffee-picker.test.ts"

for patch in "$here"/patches/*.patch; do
  echo "applying $(basename "$patch")"
  git -C "$ovis" apply "$patch"
done
