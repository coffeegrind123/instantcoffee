/** `/stack` against a throwaway checkout: what it reports after the files change mid-session. */

import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, test } from "node:test";

import { piPackageDir, resolveFromPi } from "./pi-package.ts";

const piDir = piPackageDir();

type Command = { handler: (args: string, ctx: unknown) => Promise<void> };

async function session() {
	const root = mkdtempSync(join(tmpdir(), "stack-"));
	mkdirSync(join(root, "scripts"));
	writeFileSync(join(root, "scripts", "lib.sh"), "");
	writeFileSync(join(root, "scripts", "pi-local.sh"), 'X="$(env_get CTX_SIZE)"\nforward_env_default PERSONA_PROMPT_MODE\n');
	writeFileSync(join(root, "docker-compose.yml"), "services:\n  llama:\n    command: ${CTX_SIZE}\n");
	const env = (at: string, backend = "anthropic") =>
		writeFileSync(join(root, ".env"), `STACK_BACKEND=${backend}\nPI_COMPACTION_AT_PCT=${at}\nPERSONA_PROMPT_MODE=full\nCTX_SIZE=1\nTHINK_LANG=off\n`);
	env("0.28");
	process.env.PI_STACK_REPO_ROOT = root;
	process.env.PERSONA_PROMPT_MODE = "full";
	process.env.THINK_LANG = "zh";
	process.env.PI_STACK_LAUNCH_EXPORTS = "PERSONA_PROMPT_MODE";
	const commands = new Map<string, Command>();
	const reports: { lines: string[] }[] = [];
	const questions: string[] = [];
	const { default: stack } = await import("../stack.ts");
	stack({
		registerEntryRenderer() {},
		registerTool() {},
		registerCommand: (name: string, command: Command) => commands.set(name, command),
		appendEntry: (_type: string, data: { lines: string[] }) => reports.push(data),
		exec: async () => ({ code: 0, stdout: "", stderr: "", killed: false }),
	} as never);
	const ctx = { ui: { notify() {}, confirm: async (_title: string, text: string) => (questions.push(text), false) } };
	const run = async (args: string) => {
		await commands.get("stack")!.handler(args, ctx);
		return (reports.at(-1)?.lines ?? []).join("\n");
	};
	return { env, run, questions };
}

describe("/stack in a running session", { skip: piDir ? false : "pi is not installed on PATH" }, () => {
	if (piDir) resolveFromPi(piDir);

	test("status follows an edit to .env", async () => {
		const s = await session();
		assert.match(await s.run("status"), /PI_COMPACTION_AT_PCT\s+0\.28/, "control");
		s.env("0.55");
		assert.match(await s.run("status"), /PI_COMPACTION_AT_PCT\s+0\.55/);
	});

	test("a key the launcher exported is not an override; one the operator exported is", async () => {
		const s = await session();
		await s.run("set PERSONA_PROMPT_MODE=lean");
		assert.match(s.questions.at(-1) ?? "", /restart pi to pick it up/);
		assert.match(await s.run("set THINK_LANG=en"), /overridden by the environment/);
	});

	test("a key both llama and pi read asks for both", async () => {
		const s = await session();
		s.env("0.28", "local");
		await s.run("set CTX_SIZE=2");
		assert.match(s.questions.at(-1) ?? "", /restart llama[\s\S]*relaunch pi/);
	});
});
