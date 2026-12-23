/**
 * Lets plain node load the package's own modules: `.js` specifiers that name a
 * `.ts` file on disk, and the bare pi import, which only pi itself resolves.
 * Import it statically, then `await import()` the module under test.
 */

import { register } from "node:module";
import { pathToFileURL } from "node:url";
import { PI_ROOT } from "./pi-install.ts";

const piEntry = pathToFileURL(`${PI_ROOT}/dist/index.js`).href;

register(
  `data:text/javascript,
   import { existsSync } from "node:fs";
   import { fileURLToPath } from "node:url";
   export async function resolve(specifier, context, next) {
     if (specifier === "@earendil-works/pi-coding-agent") {
       return { url: ${JSON.stringify(piEntry)}, shortCircuit: true };
     }
     if (specifier.startsWith(".") && specifier.endsWith(".js")) {
       try {
         const r = await next(specifier.slice(0, -3) + ".ts", context);
         if (existsSync(fileURLToPath(r.url))) return r;
       } catch {}
     }
     return next(specifier, context);
   }`,
);
