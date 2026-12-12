/**
 * ghidra-mcp-next, through pi's built-in MCP, as a stdio server.
 *
 * Loaded by scripts/pi-local.sh only when GHIDRA_MCP_ENABLED=1, so a session
 * without it pays nothing. The launcher resolves and exports the three paths
 * below, so this file has no opinion about where Ghidra lives:
 *
 *   GHIDRA_MCP_BIN       the ghidra-mcp-next command (its own Python 3.12+ venv)
 *   GHIDRA_INSTALL_DIR   a Ghidra 12 install
 *   GHIDRA_JAVA_HOME     the JDK that Ghidra version needs (25 for 12.2)
 *
 * Every tool is `direct`, unlike the browser's codemode split: the server
 * already keeps its own list small (22 tools, ~6k tokens, the other ~120
 * reached through its search_tools / call / batch / execute), and its batch and
 * execute are the multi-step path that codemode would duplicate.
 */

export const GHIDRA_SERVER = "ghidra";

/**
 * Seconds one call may take. Import and auto-analysis of a large binary run
 * for minutes; wait_for_analysis and execute carry their own limits below this.
 */
export const REQUEST_TIMEOUT_S = 900;

export interface GhidraServerConfig {
	command: string;
	args: string[];
	env: Record<string, string>;
	timeout: number;
	exposure: "direct";
	description: string;
}

export function ghidraServerConfig(env: NodeJS.ProcessEnv = process.env): GhidraServerConfig | null {
	const command = env.GHIDRA_MCP_BIN;
	if (!command) return null;
	const serverEnv: Record<string, string> = {};
	if (env.GHIDRA_INSTALL_DIR) serverEnv.GHIDRA_INSTALL_DIR = env.GHIDRA_INSTALL_DIR;
	if (env.GHIDRA_JAVA_HOME) serverEnv.JAVA_HOME = env.GHIDRA_JAVA_HOME;
	return {
		command,
		args: [],
		env: serverEnv,
		timeout: REQUEST_TIMEOUT_S,
		exposure: "direct",
		description: "Headless Ghidra 12: import, analyze, decompile and annotate native binaries",
	};
}

export default function ghidraMcp(pi: { registerMcpServer?: (name: string, config: GhidraServerConfig) => void }) {
	if (typeof pi.registerMcpServer !== "function") {
		console.warn("[ghidra-mcp] this pi has no built-in MCP (needs >= 0.99); Ghidra tools are unavailable");
		return;
	}
	const config = ghidraServerConfig();
	if (!config) {
		console.warn("[ghidra-mcp] GHIDRA_MCP_BIN is not set; start pi through scripts/pi-local.sh");
		return;
	}
	pi.registerMcpServer(GHIDRA_SERVER, config);
}
