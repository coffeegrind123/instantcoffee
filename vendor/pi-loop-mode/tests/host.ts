/**
 * A scripted pi for the loop: one run per `turn()`, in pi's event order.
 *
 * `compact()` behaves like pi's `AgentSession.compact()` in the one respect the
 * loop has to handle: called during a run it aborts that run, so `agent_settled`
 * reports `aborted: true` although no operator pressed anything.
 */

import loopModeExtension from "../extensions/index.ts";
import { resetCompactionLock } from "../src/compaction-lock.ts";
import { completedCheck, type ExecResult } from "./exec-shapes.ts";

type Handler = (event: unknown, ctx: unknown) => unknown;
type Json = Record<string, unknown>;

export interface SentTurn {
  content: string;
  details: { kind: string; iteration?: number };
  options: Json;
}

export interface ToolCall {
  tool: string;
  text: string;
  input?: unknown;
}

export interface TurnOptions {
  tools?: ToolCall[];
  stopReason?: string;
  errorMessage?: string;
  /** Leave the run open, as pi does while it waits to retry a provider error. */
  settle?: boolean;
}

export interface HostOptions {
  check?: () => ExecResult;
  confirm?: (title: string, body: string) => Promise<boolean>;
  percent?: number;
  contextWindow?: number;
}

const MODELS = ["base", "worker", "rescue"].map((id) => ({
  provider: "local",
  id,
  api: "openai-completions",
  contextWindow: 200_000,
}));

/** A host with the extension loaded and no loop in it (module state is shared between hosts). */
export async function makeHost(options: HostOptions = {}) {
  const handlers = new Map<string, Handler[]>();
  const notices: string[] = [];
  const sent: SentTurn[] = [];
  const entries: { type: string; customType: string; data: Json }[] = [];
  const compactions: { onComplete?: (result: unknown) => void; onError?: (error: Error) => void }[] = [];
  let command: ((args: string, ctx: unknown) => Promise<void>) | undefined;
  let tool: { execute: (...args: unknown[]) => Promise<Json> } | undefined;
  let model = MODELS[0];
  let running = false;
  let aborted = false;
  let pending = false;
  let percent = options.percent ?? 10;

  const pi = {
    on(name: string, handler: Handler) {
      handlers.set(name, [...(handlers.get(name) ?? []), handler]);
    },
    registerCommand(_name: string, config: { handler: typeof command }) {
      command = config.handler;
    },
    registerTool(definition: typeof tool) {
      tool = definition;
    },
    appendEntry(customType: string, data: Json) {
      entries.push({ type: "custom", customType, data: structuredClone(data) });
    },
    sendMessage(message: Omit<SentTurn, "options">, sendOptions: Json) {
      sent.push({ ...message, options: sendOptions });
    },
    async exec(_command: string, args: string[]) {
      if (args[0] === "-lc") {
        return (options.check ?? (() => completedCheck(0)))();
      }
      return { code: 3, stdout: "", stderr: "", killed: false, truncated: false };
    },
    async setModel(next: (typeof MODELS)[number]) {
      model = next;
      return true;
    },
  };

  const ctx = {
    cwd: process.cwd(),
    mode: "tui",
    hasUI: true,
    ui: {
      notify: (message: string) => notices.push(message),
      setStatus() {},
      confirm: options.confirm,
    },
    sessionManager: { getBranch: () => entries, getEntries: () => entries },
    modelRegistry: {
      find: (provider: string, id: string) => MODELS.find((m) => m.provider === provider && m.id === id),
      getAll: () => MODELS,
    },
    get model() {
      return model;
    },
    isIdle: () => !running,
    hasPendingMessages: () => pending,
    getContextUsage: () => {
      const contextWindow = options.contextWindow ?? 200_000;
      return { percent, contextWindow, tokens: Math.round((contextWindow * percent) / 100) };
    },
    compact(request: (typeof compactions)[number]) {
      aborted ||= running;
      compactions.push(request);
    },
    abort() {
      aborted ||= running;
    },
  };

  const fire = async (name: string, event: unknown = {}) => {
    for (const handler of handlers.get(name) ?? []) {
      await handler(event, ctx);
    }
  };
  const settle = async () => {
    running = false;
    const wasAborted = aborted;
    aborted = false;
    await fire("agent_settled", { aborted: wasAborted });
  };

  resetCompactionLock();
  loopModeExtension(pi as never);
  await command!("end", ctx);
  notices.length = 0;
  entries.length = 0;

  return {
    ctx,
    notices,
    sent,
    entries,
    compactions,
    fire,
    settle,
    model: () => model.id,
    setPercent: (value: number) => (percent = value),
    setPending: (value: boolean) => (pending = value),
    run: (args: string) => command!(args, ctx),
    tool: (params: Json) => tool!.execute("call", params, undefined, undefined, ctx),
    async status() {
      const before = notices.length;
      await command!("status", ctx);
      return notices.splice(before).join("\n");
    },
    /** One agent run: its tool results, its answer, `agent_end`, and the settle. */
    async turn(text: string, turn: TurnOptions = {}) {
      running = true;
      for (const call of turn.tools ?? []) {
        await fire("tool_result", {
          toolName: call.tool,
          input: call.input,
          content: [{ type: "text", text: call.text }],
          isError: false,
        });
      }
      const message = {
        role: "assistant",
        content: text ? [{ type: "text", text }] : [],
        stopReason: turn.stopReason ?? "stop",
        errorMessage: turn.errorMessage,
        usage: { output: 50 },
      };
      await fire("message_end", { message });
      await fire("agent_end", { messages: [message] });
      if (turn.settle !== false) {
        await settle();
      }
    },
  };
}

export type Host = Awaited<ReturnType<typeof makeHost>>;

/** A tool call that proves work, so a turn is not judged narration-only. */
export function edit(path: string): ToolCall {
  return { tool: "edit", text: `Edited ${path}`, input: { path } };
}
