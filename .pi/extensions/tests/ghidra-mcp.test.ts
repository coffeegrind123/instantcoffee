/**
 * The Ghidra server registration: the command and the Ghidra/JDK paths come
 * from the environment pi-local.sh exports, every tool is direct, and a pi
 * without built-in MCP (or a launch that resolved no server) registers nothing.
 */

import assert from "node:assert/strict";
import { describe, test } from "node:test";

import ghidraMcp, { GHIDRA_SERVER, ghidraServerConfig } from "../ghidra-mcp.ts";

function quietly(run: () => void): string[] {
	const warnings: string[] = [];
	const original = console.warn;
	console.warn = (m: unknown) => warnings.push(String(m));
	try {
		run();
	} finally {
		console.warn = original;
	}
	return warnings;
}

describe("ghidra MCP registration", () => {
	test("command and paths come from the launcher's environment", () => {
		const config = ghidraServerConfig({
			GHIDRA_MCP_BIN: "/opt/ghidra-mcp-next/bin/ghidra-mcp-next",
			GHIDRA_INSTALL_DIR: "/opt/ghidra",
			GHIDRA_JAVA_HOME: "/opt/jdk-ghidra",
		});
		assert.ok(config);
		assert.equal(config.command, "/opt/ghidra-mcp-next/bin/ghidra-mcp-next");
		assert.deepEqual(config.env, { GHIDRA_INSTALL_DIR: "/opt/ghidra", JAVA_HOME: "/opt/jdk-ghidra" });
	});

	test("every tool is direct: the server's own catalog is already small", () => {
		const config = ghidraServerConfig({ GHIDRA_MCP_BIN: "/x" });
		assert.equal(config?.exposure, "direct");
		assert.ok((config?.timeout ?? 0) >= 600, "analysis of a large binary runs for minutes");
	});

	test("no server resolved means no registration", () => {
		assert.equal(ghidraServerConfig({}), null);
		const calls: string[] = [];
		const saved = process.env.GHIDRA_MCP_BIN;
		delete process.env.GHIDRA_MCP_BIN;
		try {
			const warnings = quietly(() => ghidraMcp({ registerMcpServer: (name) => calls.push(name) }));
			assert.match(warnings.join("\n"), /GHIDRA_MCP_BIN is not set/);
		} finally {
			if (saved !== undefined) process.env.GHIDRA_MCP_BIN = saved;
		}
		assert.deepEqual(calls, []);
	});

	test("registers as ghidra, so its tools are mcp__ghidra__*", () => {
		const calls: string[] = [];
		const saved = process.env.GHIDRA_MCP_BIN;
		process.env.GHIDRA_MCP_BIN = "/x";
		try {
			ghidraMcp({ registerMcpServer: (name) => calls.push(name) });
		} finally {
			if (saved === undefined) delete process.env.GHIDRA_MCP_BIN;
			else process.env.GHIDRA_MCP_BIN = saved;
		}
		assert.deepEqual(calls, [GHIDRA_SERVER]);
		assert.equal(GHIDRA_SERVER, "ghidra");
	});

	test("a pi without built-in MCP warns and registers nothing", () => {
		const warnings = quietly(() => assert.doesNotThrow(() => ghidraMcp({})));
		assert.match(warnings.join("\n"), /needs >= 0\.99/);
	});
});
