#!/usr/bin/env bash
#
# Typecheck every pi extension in this repo against the installed pi.
#
#   ./scripts/typecheck-extensions.sh
#
# pi runs extensions with their types stripped, so an API pi changed only shows
# up in a session. TypeScript comes from npm at the pin below, into a temporary
# directory; nothing is installed here and nothing is emitted.

source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

TYPESCRIPT_VERSION=5.9.3
NODE_TYPES_VERSION=22

require_cmd node npm pi

# Up from the binary to its package: npm has linked `pi` to dist/ and dist/bundle/.
PI_PKG="$(dirname "$(readlink -f "$(command -v pi)")")"
until grep -qs '"name": *"@earendil-works/pi-coding-agent"' "$PI_PKG/package.json"; do
  [[ "$PI_PKG" != "/" ]] || die "cannot find pi's package from $(command -v pi)"
  PI_PKG="$(dirname "$PI_PKG")"
done

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
npm install --prefix "$WORK" --ignore-scripts --no-audit --no-fund --silent \
  "typescript@${TYPESCRIPT_VERSION}" "@types/node@${NODE_TYPES_VERSION}"

# pi-native-catalog.ts is excluded: it is patched into Ovis and imports a file
# that exists only there.
REPO="$REPO_ROOT" PI_PKG="$PI_PKG" WORK="$WORK" node - <<'JS'
const { REPO: repo, PI_PKG: pi, WORK: work } = process.env;
const vendor = `${repo}/vendor`;
require("node:fs").writeFileSync(`${work}/tsconfig.json`, JSON.stringify({
  compilerOptions: {
    noEmit: true, strict: true, skipLibCheck: true, allowImportingTsExtensions: true,
    target: "es2023", lib: ["es2024"], module: "esnext", moduleResolution: "bundler",
    types: ["node"], typeRoots: [`${work}/node_modules/@types`],
    paths: {
      "@earendil-works/pi-coding-agent": [`${pi}/dist/index.d.ts`],
      "@earendil-works/*": [`${pi}/node_modules/@earendil-works/*`],
      typebox: [`${pi}/node_modules/typebox`],
      "typebox/*": [`${pi}/node_modules/typebox/*`],
    },
  },
  include: [
    `${repo}/.pi/extensions/**/*.ts`, `${vendor}/pi-*/**/*.ts`, `${vendor}/ovis-patches/*.ts`,
    `${vendor}/prinny-channel/extensions/*.ts`, `${vendor}/prinny-channel/src/*.ts`,
  ],
  exclude: [`${repo}/**/tests/**`, `${repo}/**/node_modules/**`, `${vendor}/ovis-patches/pi-native-catalog*.ts`],
}));
JS

info "typechecking the extensions against pi $(installed_pi_version)"
"$WORK/node_modules/.bin/tsc" -p "$WORK/tsconfig.json"
ok "no type errors"
