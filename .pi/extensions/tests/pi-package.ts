/** The installed pi, for tests that load an extension with pi's own modules. */

import { existsSync, readFileSync, realpathSync } from "node:fs";
import { registerHooks } from "node:module";
import { delimiter, dirname, join } from "node:path";
import { pathToFileURL } from "node:url";

const PI = "@earendil-works/pi-coding-agent";

/** Walks up from the `pi` on PATH: the binary has been in dist/ and in dist/bundle/. */
export function piPackageDir(): string | null {
	for (const path of (process.env.PATH ?? "").split(delimiter)) {
		const bin = join(path, "pi");
		if (!path || !existsSync(bin)) continue;
		for (let dir = dirname(realpathSync(bin)); dir !== dirname(dir); dir = dirname(dir)) {
			const manifest = join(dir, "package.json");
			if (existsSync(manifest) && JSON.parse(readFileSync(manifest, "utf8")).name === PI) return dir;
		}
	}
	return null;
}

/** Resolve the bare imports pi gives an extension from pi's own install. */
export function resolveFromPi(piDir: string): void {
	const parentURL = pathToFileURL(join(piDir, "dist", "index.js")).href;
	registerHooks({
		resolve: (specifier, context, next) =>
			/^(?:@earendil-works\/|typebox)/.test(specifier) ? next(specifier, { ...context, parentURL }) : next(specifier, context),
	});
}
