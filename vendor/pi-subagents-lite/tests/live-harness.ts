/**
 * Real spawns, no model: the package's own manager, coordinator and runner,
 * loaded through pi's jiti, against the installed pi's createAgentSession and
 * an OpenAI-compatible server on 127.0.0.1 whose replies the test scripts.
 *
 * Source pins cannot see what a child is actually sent. `requests` can.
 */

import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import http from "node:http";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { PI_ROOT } from "./pi-install.ts";

const PI_ENTRY = `${PI_ROOT}/dist/index.js`;
const DEPS = `${PI_ROOT}/node_modules`;
const JITI = `${DEPS}/jiti/lib/jiti.mjs`;
const SRC = fileURLToPath(new URL("../src", import.meta.url));

export const SKIP = !existsSync(JITI) && "pi is not installed globally";

export interface Reply {
  text?: string;
  tools?: { name: string; args: Record<string, unknown> }[];
  /** Reported prompt tokens, which is what makes pi compact. */
  tokens?: number;
}

type Handler = (body: any) => Reply | Promise<Reply>;

export const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** Poll until `check` holds; the test's own assertion reports a timeout. */
export async function until(check: () => boolean, timeoutMs = 5_000): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  while (!check() && Date.now() < deadline) {
    await sleep(10);
  }
}

export const toolNames = (body: any): string[] => (body.tools ?? []).map((t: any) => t.function.name);
export const promptOf = (body: any): string => JSON.stringify(body.messages);
/** True once the conversation holds a tool result, i.e. from the second turn on. */
export const hasToolResult = (body: any): boolean => body.messages.some((m: any) => m.role === "tool");

function chunk(delta: object, finish: string | null, usage?: object): string {
  const choice = { index: 0, delta, finish_reason: finish };
  const body = { id: "x", object: "chat.completion.chunk", created: 1, model: "m", choices: [choice], usage };
  return `data: ${JSON.stringify(body)}\n\n`;
}

export async function startHarness() {
  const root = mkdtempSync(path.join(tmpdir(), "subagents-live-"));
  const agentDir = path.join(root, "agent");
  const cwd = path.join(root, "project");
  mkdirSync(path.join(agentDir, "extensions"), { recursive: true });
  mkdirSync(cwd, { recursive: true });
  // Read when pi and the package load, so they are set before either is imported.
  process.env.HOME = root;
  process.env.PI_CODING_AGENT_DIR = agentDir;
  process.env.PI_OFFLINE = "1";
  process.env.SUBAGENT_VERIFY = "0";
  process.env.SUBAGENT_MAX_DEPTH = "2";
  delete process.env.SUBAGENT_EXTRA_EXTENSIONS;
  delete process.env.SUBAGENT_MODE_CONFIG;
  delete process.env.SUBAGENT_MODE_AGENTS_DIR;
  delete process.env.BROWSER_MCP_NATIVE;

  const requests: any[] = [];
  let handler: Handler = () => ({ text: "ok" });
  const server = http.createServer((req, res) => {
    let raw = "";
    req.on("data", (data) => (raw += data));
    req.on("end", async () => {
      const body = JSON.parse(raw);
      requests.push(body);
      const reply = await handler(body);
      const id = requests.length;
      const tools = reply.tools?.map((tool, index) => ({
        index,
        id: `call_${id}_${index}`,
        type: "function",
        function: { name: tool.name, arguments: JSON.stringify(tool.args) },
      }));
      res.writeHead(200, { "content-type": "text/event-stream" });
      res.write(chunk({ role: "assistant", content: reply.text ?? "" }, null));
      if (tools) {
        res.write(chunk({ tool_calls: tools }, null));
      }
      const prompt = reply.tokens ?? 10;
      const usage = { prompt_tokens: prompt, completion_tokens: 5, total_tokens: prompt + 5 };
      res.write(chunk({}, tools ? "tool_calls" : "stop", usage));
      res.end("data: [DONE]\n\n");
    });
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address() as { port: number };

  const modelsPath = path.join(agentDir, "models.json");
  const cost = { input: 1000, output: 1000, cacheRead: 0, cacheWrite: 0 };
  const model = { id: "m", name: "m", contextWindow: 100_000, maxTokens: 1_000, cost };
  const provider = { baseUrl: `http://127.0.0.1:${port}/v1`, api: "openai-completions", apiKey: "k", models: [model] };
  writeFileSync(modelsPath, JSON.stringify({ providers: { mock: provider } }));

  const { createJiti } = await import(JITI);
  const jiti = createJiti(`file://${PI_ENTRY}`, {
    interopDefault: true,
    alias: {
      "@earendil-works/pi-coding-agent": PI_ENTRY,
      "@earendil-works/pi-tui": `${DEPS}/@earendil-works/pi-tui/dist/index.js`,
      "@earendil-works/pi-ai": `${DEPS}/@earendil-works/pi-ai/dist/index.js`,
      typebox: `${DEPS}/typebox/build/index.mjs`,
    },
  });
  const pi: any = await import(PI_ENTRY);
  const load = (rel: string): Promise<any> => jiti.import(`${SRC}/${rel}`);
  const runtime = await pi.ModelRuntime.create({ authPath: path.join(agentDir, "auth.json"), modelsPath });

  const notices: string[] = [];
  const entries: any[] = [];
  const ctx: any = {
    cwd,
    model: runtime.getModel("mock", "m"),
    modelRegistry: new pi.ModelRegistry(runtime),
    ui: { notify: (message: string) => notices.push(message), setStatus() {}, setWidget() {} },
    hasUI: false,
    isProjectTrusted: () => true,
    getSystemPrompt: () => "",
    getContextUsage: () => undefined,
  };
  const piApi: any = {
    exec: async (command: string, args: string[], options: { cwd?: string }) => {
      const run = spawnSync(command, args, { cwd: options?.cwd ?? cwd, encoding: "utf8" });
      return { code: run.status ?? 1, stdout: run.stdout ?? "", stderr: run.stderr ?? "", killed: false };
    },
    sendMessage() {},
    appendEntry: (_type: string, data: unknown) => entries.push(data),
  };

  const shell = await load("shell.ts");
  const events = await load("events.ts");
  const types = await load("agents/agent-types.ts");
  const execution = await load("agents/tool-execution.ts");
  shell.setPiInstance(piApi);
  shell.setSessionCtx(ctx);
  await events.loadConfigAndRegisterAgents(ctx);

  const manager = shell.getManager();
  return {
    root,
    agentDir,
    cwd,
    ctx,
    entries,
    events,
    execution,
    load,
    manager,
    notices,
    requests,
    shell,
    store: shell.getStore(),
    types,
    reply: (next: Handler) => {
      handler = next;
      requests.length = 0;
    },
    /** Register exactly these agent types on top of the built-ins. */
    agents: (...configs: Record<string, unknown>[]) =>
      types.registerAgents(new Map(configs.map((c) => [c.name, { description: "", systemPrompt: "", ...c }]))),
    call: (params: Record<string, unknown>, context: any = ctx): Promise<any> =>
      execution.executeAgentTool("call", { prompt: "do it", ...params }, undefined, undefined, context),
    background: async (prompt: string, options: Record<string, unknown> = {}): Promise<any> => {
      const intent = {
        type: "general-purpose",
        prompt,
        description: prompt,
        model: ctx.model,
        modelKey: "mock/m",
        graceTurns: 1,
        projectTrusted: true,
        runInBackground: true,
        ...options,
      };
      return (await shell.getCoordinator().spawn(piApi, ctx, intent)).record;
    },
    /** A real session on the mock model, with these extension factories loaded and bound. */
    session: async (extensionFactories: unknown[]): Promise<any> => {
      const settingsManager = pi.SettingsManager.create(cwd, agentDir);
      const loader = new pi.DefaultResourceLoader({ cwd, agentDir, settingsManager, extensionFactories });
      await loader.reload();
      const { session } = await pi.createAgentSession({
        cwd,
        agentDir,
        settingsManager,
        resourceLoader: loader,
        model: ctx.model,
        sessionManager: pi.SessionManager.inMemory(cwd),
      });
      await session.bindExtensions({});
      return session;
    },
    slot: (depth = 1) => ({ ...manager.getSlot("mock/m", depth) }),
    /** An extension every child discovers, until the returned function removes it. */
    extension: (name: string, body: string) => {
      const file = path.join(agentDir, "extensions", `${name}.ts`);
      writeFileSync(file, `export default function (pi) {\n${body}\n}\n`);
      return () => rmSync(file);
    },
    stop: async () => {
      shell.getCoordinator()?.dispose();
      shell.getWidget()?.dispose();
      manager.dispose();
      server.closeAllConnections();
      await new Promise((resolve) => server.close(resolve));
      rmSync(root, { recursive: true, force: true });
    },
  };
}
