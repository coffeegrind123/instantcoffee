/**
 * The patched Ovis against sessions pi itself wrote. Runs under `bun test`
 * inside an Ovis checkout with the patches applied (ovis-bundle.yml copies it to
 * apps/host/); PI_PACKAGE is an installed pi package.
 */
import { afterAll, beforeEach, describe, expect, it, spyOn } from "bun:test";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, join } from "node:path";
import type { HerdrPane } from "../../packages/protocol/protocol.ts";
import { mergeCatalogSources } from "./agents/common/catalog-sources.ts";
import { fetchPiBridge } from "./agents/pi/pi.ts";
import { AgentController, SessionManager } from "./core/index.ts";
import * as herdr from "./herdr/client.ts";
import { createPiAskBridge } from "./integrations/pi-ask.ts";
import { commandInvocations, commandOutcome, commandTranscriptRecords, type CommandSend } from "./panes/outcome.ts";
import { transcriptPage } from "./panes/transcript-pages.ts";
import { resolveTranscript } from "./panes/transcript-paths.ts";
import { handleWorkspaceRequest } from "./routes/workspace-routes.ts";

const root = mkdtempSync(join(tmpdir(), "ovis-stack-"));
const catalogDir = join(root, "catalog");
const previewDir = join(root, "preview");
mkdirSync(catalogDir);
mkdirSync(previewDir);
process.env["OVIS_PI_CATALOG_DIR"] = catalogDir;
process.env["OVIS_PI_PREVIEW_DIR"] = previewDir;
await import("./agents/pi/pi-native-catalog.ts");
afterAll(() => rmSync(root, { recursive: true, force: true }));

interface PiSession {
  appendMessage(message: object): string;
  appendCustomEntry(type: string, data: unknown): string;
  appendThinkingLevelChange(level: string): string;
  appendModelChange(provider: string, model: string): string;
  getSessionFile(): string;
  getHeader(): object;
  getEntries(): object[];
  getBranch(): object[];
}
const piPackage = process.env["PI_PACKAGE"];
if (!piPackage) throw new Error("PI_PACKAGE must name an installed pi package");
const { SessionManager: PiSessions } = await import(join(piPackage, "dist/core/session-manager.js")) as {
  SessionManager: { create(cwd: string, dir: string): PiSession };
};

let session: PiSession;
beforeEach(() => {
  session = PiSessions.create(root, mkdtempSync(join(root, "sessions-")));
  session.appendModelChange("forge", "qwen");
  session.appendCustomEntry("ovis-meta", { reasoningEffort: "medium" });
  session.appendThinkingLevelChange("off");
});

const say = () => {
  session.appendMessage({ role: "user", content: "hello", timestamp: Date.now() });
  session.appendMessage({ role: "assistant", content: [{ type: "text", text: "hi" }], api: "x", provider: "forge", model: "qwen", stopReason: "stop", timestamp: Date.now(),
    usage: { input: 1, output: 1, cacheRead: 0, cacheWrite: 0, totalTokens: 2, cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 } } });
};
const pane = (value: string): HerdrPane => ({
  pane_id: "w1:p1", agent: "pi", cwd: root, terminal_id: "t1", agent_session: { agent: "pi", source: "herdr:pi", kind: "path", value },
}) as unknown as HerdrPane;
const parts = (path: string) => transcriptPage("pi-transcript", path).turns.flatMap((turn) => turn.parts);

describe("a session pi wrote", () => {
  it("shows the stack's entries as notices among the messages", () => {
    say();
    session.appendCustomEntry("stack-report", { title: "stack", lines: ["llama up"] });
    session.appendCustomEntry("loop-state", { active: true });
    const shown = parts(session.getSessionFile());
    expect(shown).toContainEqual(expect.objectContaining({ kind: "text", text: "hello" }));
    expect(shown).toContainEqual(expect.objectContaining({ kind: "text", text: "hi" }));
    expect(shown.filter((part) => part.kind === "notice")).toEqual([{ kind: "notice", text: "stack · llama up\nllama up", source: "stack-report" }]);
  });

  it("shows the stack's effort, not the level pi recorded after it", () => {
    say();
    session.appendThinkingLevelChange("off");
    expect(transcriptPage("pi-transcript", session.getSessionFile()).metadata).toMatchObject({ model: "qwen", reasoning_effort: "medium" });
  });
});

describe("a session pi has not written yet", () => {
  const preview = () => {
    session.appendCustomEntry("ovis-notice", { message: "Persona: none", level: "info" });
    const path = join(previewDir, basename(session.getSessionFile()));
    writeFileSync(path, `${[session.getHeader(), ...session.getEntries()].map((entry) => JSON.stringify(entry)).join("\n")}\n`);
    return path;
  };

  it("is read from the bridge's preview until pi writes it", async () => {
    const path = preview();
    expect(existsSync(session.getSessionFile())).toBe(false);
    const found = await resolveTranscript(pane(session.getSessionFile()), root, undefined, undefined, undefined, undefined, undefined, undefined, null);
    expect(found).toMatchObject({ source: "pi-transcript", path });
    expect(parts(path)).toEqual([{ kind: "notice", text: "Persona: none", source: "ovis-notice" }]);

    say();
    expect(existsSync(session.getSessionFile())).toBe(true);
    const after = await resolveTranscript(pane(session.getSessionFile()), root, undefined, undefined, undefined, undefined, undefined, undefined, null).catch((error: unknown) => error);
    expect(after).not.toMatchObject({ path });
  });

  it("still counts as fresh for Chat with only custom entries on its branch", async () => {
    const socketPath = join(root, "pi.sock");
    const bridge = createPiAskBridge({ events: { on: () => () => {}, emit() {} }, socketPath, pid: 42 });
    await bridge.start({ hasUI: true, sessionManager: session });
    const state = async () => await (await fetchPiBridge(socketPath, "/v1/state", { headers: { "x-ovis-branch": "1" } })).json();
    try {
      expect(await state()).toMatchObject({ fresh: true, selection: null });
      say();
      const written = await state() as { fresh?: true; selection: unknown };
      expect(written.fresh).toBeUndefined();
      expect(written.selection).not.toBeNull();
    } finally {
      await bridge.stop();
    }
  });
});

describe("the command menu", () => {
  const catalog = (session_file: string) => writeFileSync(join(catalogDir, "w1:p1.json"), JSON.stringify({
    version: 1, pane_id: "w1:p1", pid: process.pid, session_file,
    commands: [{ name: "stack", description: "Stack status", source: "extension" }, { name: "skill:x", source: "skill" }, { name: "agents", source: "extension" }],
  }));
  const menu = (value: string) => mergeCatalogSources("pi", pane(value) as never, root, [
    { name: "model", description: "", source: "builtin" }, { name: "skill:scanned", description: "", source: "skill" },
  ]);

  it("holds pi's own list beside the builtins", async () => {
    catalog("/s/a.jsonl");
    expect((await menu("/s/a.jsonl")).map((row) => row.name)).toEqual(["agents", "model", "skill:x", "stack"]);
  });

  it("control: another session's list changes nothing", async () => {
    catalog("/s/b.jsonl");
    expect((await menu("/s/a.jsonl")).map((row) => row.name)).toEqual(["model", "skill:scanned"]);
  });
});

describe("a command's outcome", () => {
  const at = Date.parse("2026-12-20T10:00:00Z");
  const send = (interaction: "unknown" | "dialog"): CommandSend => ({
    id: "s", text: "/stack", at, agent: "pi", identity: "i", screen: "", form: { match: "bare", interaction },
    invocations: commandInvocations("pi", "/stack", [{ name: "stack", description: "", source: "plugin" }]),
  });
  const entry = (customType: string, seconds: number) => JSON.stringify({ type: "custom", customType, id: "e", parentId: null, timestamp: new Date(at + seconds * 1000).toISOString(), data: {} });
  const outcome = (transcript: string) => commandOutcome("w1:p1", send("unknown"), { now: at + 5000, transcript }).state;

  it("is the report written after it", () => {
    expect(commandTranscriptRecords(entry("stack-report", 1))[0]?.entry["type"]).toBe("custom");
    expect(outcome(entry("stack-report", 1))).toBe("result-observed");
  });

  it("control: neither an earlier report nor another entry is one", () => {
    expect(outcome(entry("stack-report", -1))).toBe("accepted");
    expect(outcome(entry("loop-state", 1))).toBe("accepted");
  });

  it("sends a menu Ovis cannot show to the terminal", () => {
    expect(commandOutcome("w1:p1", send("dialog"), { now: at + 5000, settledSince: at + 1000 }).state).toBe("terminal-required");
  });
});

describe("new panes", () => {
  const opened = async (path: string, body: object) => {
    const sessions = new SessionManager(() => "live");
    const agents = new AgentController({}, sessions);
    using _launch = spyOn(agents, "launch").mockResolvedValue({ agent_started: true });
    const made = { tab: { workspace_id: "w" }, root_pane: { pane_id: "p", terminal_id: "t" } };
    using workspace = spyOn(herdr, "workspaceCreate").mockResolvedValue(made as never);
    using tab = spyOn(herdr, "tabCreate").mockResolvedValue(made as never);
    const url = new URL(path, "http://test.invalid");
    const response = await handleWorkspaceRequest(new Request(url, { method: "POST", body: JSON.stringify(body) }), url, path, { timeout() {} }, {
      sessions, agents, broadcastAll() {}, askFirstMessage: () => ({ at() {}, end() {} }), queueFirstMessage: async () => { throw new Error("unused"); },
    }, (): never => { throw new Error("unused"); });
    expect(response?.status).toBe(200);
    return [...workspace.mock.calls, ...tab.mock.calls][0]?.[0].env;
  };

  it("are plain where the picker decides", async () => {
    expect(await opened("/api/workspace/create", {})).toEqual({ OVIS_PANE_PLAIN: "1" });
    expect(await opened("/api/workspace/create", { agent: { kind: "pi" }, env: { A: "1" } })).toEqual({ OVIS_PANE_PLAIN: "1", A: "1" });
    expect(await opened("/api/tab/create", { workspace_id: "w", agent: { kind: "pi" } })).toEqual({ OVIS_PANE_PLAIN: "1" });
  });

  it("control: a bare new tab is left to the pane shell", async () => {
    expect(await opened("/api/tab/create", { workspace_id: "w" })).toBeUndefined();
  });
});

// Read from the source: starting the server here would write to this account's home.
it("the start leaves the agents' homes and pi's commands alone unless asked", () => {
  const index = readFileSync(join(import.meta.dir, "index.ts"), "utf8");
  expect(index).toMatch(/process\.env\["OVIS_AGENT_SKILLS"\] !== "0"\) \{\s*try \{ installAgentSkills\(/);
  expect(index).toMatch(/kind !== "pi" \|\| preferences\.get\(\)\.settings\.piApprovals === true/);
  expect(index.match(/installAgentSkills\(/g)).toHaveLength(1);
});
