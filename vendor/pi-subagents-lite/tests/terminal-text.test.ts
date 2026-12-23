/**
 * What the operator's terminal is given: nothing that can drive it, all of an
 * answer, and the keys the operator chose.
 */

import assert from "node:assert/strict";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, describe, it } from "node:test";
import { PI_ROOT } from "./pi-install.ts";
import { SKIP } from "./live-harness.ts";

const PI_ENTRY = `${PI_ROOT}/dist/index.js`;
const DEPS = `${PI_ROOT}/node_modules`;
const TUI_ENTRY = `${DEPS}/@earendil-works/pi-tui/dist/index.js`;
const SRC = new URL("../src/", import.meta.url).pathname;

const THEME = {
  fg: (_: string, t: string) => t,
  bg: (_: string, t: string) => t,
  bold: (t: string) => t,
  italic: (t: string) => t,
};
const TUI = { requestRender() {}, terminal: { rows: 40, columns: 60 } };
/** Alternate screen, a query the terminal answers on stdin, a title change, 8-bit CSI, a bidi override. */
const HOSTILE = "a\u001b[?1049hb\u001b[6nc\u001b]0;title\u0007d\u009b2Je\u202ef";
const CONTROL = /[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u202e]/;

describe("what reaches the operator's terminal", { skip: SKIP }, async () => {
  const agentDir = mkdtempSync(path.join(tmpdir(), "subagents-tui-"));
  after(() => rmSync(agentDir, { recursive: true, force: true }));

  let jiti: any;
  let tui: any;
  if (!SKIP) {
    process.env.PI_CODING_AGENT_DIR = agentDir;
    const { createJiti } = await import(`${DEPS}/jiti/lib/jiti.mjs`);
    jiti = createJiti(`file://${PI_ENTRY}`, {
      interopDefault: true,
      alias: {
        "@earendil-works/pi-coding-agent": PI_ENTRY,
        "@earendil-works/pi-tui": TUI_ENTRY,
        "@earendil-works/pi-ai": `${DEPS}/@earendil-works/pi-ai/dist/index.js`,
        typebox: `${DEPS}/typebox/build/index.mjs`,
      },
    });
    tui = await import(TUI_ENTRY);
  }
  const load = (rel: string): Promise<any> => jiti.import(`${SRC}${rel}`);

  /** Open `/agents`' text viewer on a record's result and hand back the component. */
  async function resultViewer(result: string): Promise<any> {
    const { buildAgentActionsList } = await load("ui/menu/menu-running-agents.ts");
    const record = {
      id: "0123456789abcdef",
      result,
      lifecycle: { status: "completed", startedAt: 0 },
      display: { type: "x", description: "d" },
      execution: {},
      stats: {},
    };
    let viewer: any;
    const custom = async (factory: any) => {
      viewer = factory(TUI, THEME, {}, () => {});
    };
    const list = buildAgentActionsList({ ui: { custom } }, record, THEME, () => {}, () => {}, () => {});
    await list.onSelect({ value: "view-result" });
    return viewer;
  }

  it("plainText keeps the text and drops everything that drives a terminal", async () => {
    const { plainText } = await load("ui/sanitize.ts");
    assert.equal(plainText(HOSTILE), "abcdef");
    assert.equal(plainText("tab\there\nnew line é 日本 🙂"), "tab\there\nnew line é 日本 🙂", "control");
  });

  it("the result viewer wraps a long line instead of cutting it", async () => {
    const words = Array.from({ length: 60 }, (_, i) => `word${i}`);
    const viewer = await resultViewer(words.join(" "));
    const shown = viewer.render(60).join(" ");
    for (const word of words) {
      assert.match(shown, new RegExp(`\\b${word}\\b`));
    }
  });

  it("no surface paints a child's control sequences", async () => {
    const viewer = await resultViewer(HOSTILE);
    const { renderAgentToolResult, renderSubagentEntry, renderSubagentResult } = await load("ui/renderer.ts");
    const details = { type: "x", description: "d", turnCount: 1, durationMs: 1, contextPercent: null };
    const expanded = { expanded: true };
    const surfaces = {
      viewer: viewer.render(60),
      tool: renderAgentToolResult({ content: [{ type: "text", text: HOSTILE }], details }, expanded, THEME, false).render(60),
      card: renderSubagentResult({ content: HOSTILE, details }, expanded, THEME, false).render(60),
      entry: renderSubagentEntry(
        { agentId: "a", shortId: "a", agentType: "x", phase: "turn", lines: [HOSTILE] },
        expanded,
        THEME,
      ).render(60),
      conversation: (await conversation([
        { role: "assistant", content: [{ type: "toolCall", id: "1", name: "bash", arguments: { command: "x" } }] },
        { role: "toolResult", toolCallId: "1", toolName: "bash", content: [{ type: "text", text: HOSTILE }] },
      ])).render(60),
    };
    for (const [name, lines] of Object.entries(surfaces)) {
      // pi-tui resets the style where it pads a row; that much is not the child's.
      const text = lines.join("\n").replaceAll("\u001b[0m", "");
      assert.match(text, /abcdef/, `${name} shows the text`);
      assert.doesNotMatch(text, CONTROL, name);
    }
  });

  async function conversation(messages: unknown[], keybindings?: unknown): Promise<any> {
    const { ConversationViewer } = await load("ui/conversation-viewer.ts");
    const session = { messages, subscribe: () => () => {}, getContextUsage: () => undefined };
    const record = {
      lifecycle: { status: "completed", startedAt: 0, completedAt: 1 },
      display: { type: "x", description: "d" },
      execution: { session },
      stats: { toolUses: 0, lifetimeUsage: { input: 0, output: 0, cost: 0 }, compactionCount: 0 },
    };
    return new ConversationViewer(TUI, session, record, THEME, () => {}, undefined, keybindings);
  }

  it("the viewer's thinking toggle is pi's, in any key encoding", async () => {
    const thinking = [{ role: "assistant", content: [{ type: "thinking", thinking: "PONDER" }] }];
    const shows = (viewer: any) => /PONDER/.test(viewer.render(60).join("\n"));
    const KITTY_CTRL_T = "\u001b[116;5u";

    const byDefault = await conversation(thinking);
    const before = shows(byDefault);
    byDefault.handleInput(KITTY_CTRL_T);
    assert.equal(shows(byDefault), !before);

    const remapped = new tui.KeybindingsManager(
      { "app.thinking.toggle": { defaultKeys: "ctrl+t" } },
      { "app.thinking.toggle": "ctrl+y" },
    );
    const viewer = await conversation(thinking, remapped);
    viewer.handleInput("\x14");
    assert.equal(shows(viewer), before, "the key it was moved from does nothing");
    viewer.handleInput("\x19");
    assert.equal(shows(viewer), !before);
    assert.match(viewer.render(120).join("\n"), /ctrl\+y thinking/);
  });

  it("compact mode follows the tool-expansion key the operator bound", async () => {
    const { createNavInputHandler } = await load("events.ts");
    const { getStore } = await load("shell.ts");
    const previous = tui.getKeybindings();
    tui.setKeybindings(
      new tui.KeybindingsManager({ "app.tools.expand": { defaultKeys: "ctrl+o" } }, { "app.tools.expand": "ctrl+y" }),
    );
    let reads = 0;
    const store = getStore();
    const notify = store.notifyToolsExpanded;
    store.notifyToolsExpanded = () => {
      reads++;
    };
    try {
      const press = createNavInputHandler({ ui: { getToolsExpanded: () => true } });
      press("\x0f");
      await new Promise((resolve) => setTimeout(resolve, 5));
      assert.equal(reads, 0);
      press("\x19");
      await new Promise((resolve) => setTimeout(resolve, 5));
      assert.equal(reads, 1);
    } finally {
      store.notifyToolsExpanded = notify;
      tui.setKeybindings(previous);
    }
  });

  it("a menu that redraws keeps the cursor on the row it was on", async () => {
    const { SettingsListWrapper } = await load("ui/menu/wrappers/settings-list.ts");
    const list = { selectedIndex: 2, items: [{ id: "a" }, { id: "b" }, { id: "c" }], render: () => [] };
    let rebuild: any;
    new SettingsListWrapper(list as never, { title: "t", theme: THEME, onRebuild: (r: any) => (rebuild = r) });
    rebuild([{ id: "b" }, { id: "c" }]);
    assert.equal(list.selectedIndex, 1);
    rebuild([{ id: "x" }]);
    assert.equal(list.selectedIndex, 0, "and starts over when that row is gone");
  });

  it("a global config that cannot be read is reported once per start", async () => {
    writeFileSync(path.join(agentDir, "subagents-lite.json"), "{ not json");
    const warned: string[] = [];
    const warn = console.warn;
    console.warn = (line: string) => warned.push(line);
    try {
      const { ConfigStore } = await load("config/config-store.ts");
      const store = new ConfigStore();
      assert.ok(store.globalConfigUnreadable, "control — it is unreadable");
      store.setProjectDir(undefined);
      store.reload();
    } finally {
      console.warn = warn;
    }
    assert.equal(warned.filter((line) => /Could not read/.test(line)).length, 1);
  });
});
