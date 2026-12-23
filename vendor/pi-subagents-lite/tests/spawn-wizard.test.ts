/**
 * The /agents spawn wizard and the texts beside it, driven through the real
 * menus with key presses. An edited field was redrawn from a variable the edit
 * never reached, so the screen and the spawn disagreed with the operator.
 */

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import path from "node:path";
import { after, before, describe, it } from "node:test";
import { SKIP, startHarness, until } from "./live-harness.ts";

const DOWN = "\x1b[B";
const ENTER = "\r";
const CTRL_E = "\x05";
const BACKSPACE = "\x7f";
const THEME = { fg: (_: string, t: string) => t, bold: (t: string) => t, bg: (_: string, t: string) => t };
const TUI = { requestRender() {}, terminal: { rows: 60, columns: 120 } };

describe("the spawn wizard", { skip: SKIP }, () => {
  let h: Awaited<ReturnType<typeof startHarness>>;

  before(async () => {
    h = await startHarness();
    const git = (...args: string[]) =>
      execFileSync("git", ["-C", h.cwd, "-c", "user.name=t", "-c", "user.email=t@example.com", ...args]);
    git("init", "-q");
    git("commit", "-q", "--allow-empty", "-m", "x");
    git("worktree", "add", "-q", "-b", "feat", path.join(h.root, "wt"));
  });
  after(() => h?.stop());

  /** Walk the wizard: pick the first type, type a prompt, then `edit` the options and spawn. */
  async function wizard(context: any, edit: (screen: any) => void): Promise<any> {
    const { showSpawnAgentMenu } = await h.load("ui/menu/menu-spawn-wizard.ts");
    let step = 0;
    const custom = (factory: any) =>
      new Promise((resolve) => {
        const component = factory(TUI, THEME, {}, resolve);
        const press = (...keys: string[]) => keys.forEach((key) => component.handleInput(key));
        const row = (label: RegExp) => component.render(120).find((line: string) => label.test(line)) ?? "";
        const go = (label: RegExp) => {
          for (let i = 0; i < 30 && !/→/.test(row(label)); i++) {
            press(DOWN);
          }
          assert.match(row(label), /→/, `no row ${label}`);
        };
        step++;
        if (step === 1) {
          press(ENTER);
          return;
        }
        if (step === 2) {
          press("P", ENTER);
          return;
        }
        edit({ press, row, go });
        go(/^\W*Spawn\s*$/);
        press(ENTER);
      });
    const before = h.manager.listAgents().length;
    const ctx = { ...context, ui: { ...h.ctx.ui, custom } };
    h.shell.setSessionCtx(ctx);
    await showSpawnAgentMenu(ctx, ["mock/m"]);
    await until(() => h.manager.listAgents().length > before);
    const [record] = h.manager.listAgents();
    await until(() => record.execution.settled);
    return record;
  }

  it("spawns with the description and worktree the operator picked, and shows them", async () => {
    const shown: string[] = [];
    const record = await wizard(h.ctx, ({ press, row, go }) => {
      go(/Description/);
      press(ENTER, "Z", ENTER);
      shown.push(row(/Description/));
      go(/Worktree/);
      press(ENTER, DOWN, DOWN, ENTER);
      shown.push(row(/Worktree/));
    });
    assert.match(shown[0], /PZ/);
    assert.match(shown[1], /feat/);
    assert.equal(record.display.description, "PZ");
    assert.equal(record.display.worktreePath, path.join(h.root, "wt"));
    assert.equal(record.display.worktreeLabel, "feat");
  });

  it("passes the session's trust on", async () => {
    let seen: unknown;
    const coordinator = h.shell.getCoordinator();
    const spawn = coordinator.spawn;
    coordinator.spawn = function (pi: unknown, ctx: unknown, intent: any) {
      seen = intent.projectTrusted;
      return spawn.call(this, pi, ctx, intent);
    };
    try {
      await wizard({ ...h.ctx, isProjectTrusted: () => false }, () => {});
      assert.equal(seen, false);
      await wizard(h.ctx, () => {});
      assert.equal(seen, true);
    } finally {
      coordinator.spawn = spawn;
    }
  });

  it("a cleared limit is cleared, not replaced by the agent file's", async () => {
    h.types.registerAgents(
      new Map([["capped", { name: "capped", description: "", systemPrompt: "", maxTokens: 77 }]]),
      { disableDefaultAgents: true },
    );
    h.reply(() => ({ text: "ok" }));
    await wizard(h.ctx, () => {});
    const limit = (body: any) => body.max_completion_tokens ?? body.max_tokens;
    assert.equal(limit(h.requests[0]), 77, "control — the agent file's limit is the default");
    h.reply(() => ({ text: "ok" }));
    await wizard(h.ctx, ({ press, go }) => {
      go(/Max tokens/);
      press(ENTER, CTRL_E, BACKSPACE, BACKSPACE, ENTER);
    });
    assert.notEqual(limit(h.requests[0]), 77);
    h.requests.length = 0;
    await h.call({ agent: "capped" });
    assert.equal(limit(h.requests[0]), 77, "control — the Agent tool still applies it");
  });

  it("the briefing documents exactly the parameters the Agent tool accepts", async () => {
    let briefing = "";
    const tools: any[] = [];
    const { registerAgentTool } = await h.load("registration.ts");
    registerAgentTool({ registerTool: (tool: any) => tools.push(tool) });
    const { showDebugMenu } = await h.load("ui/menu/menu-debug.ts");
    h.shell.getPiInstance().sendUserMessage = (text: string) => (briefing = text);
    const custom = async (factory: any) => {
      const component = factory(TUI, THEME, {}, () => {});
      component.handleInput(DOWN);
      component.handleInput(ENTER);
    };
    await showDebugMenu({ ...h.ctx, ui: { ...h.ctx.ui, custom } });
    const documented = [...briefing.matchAll(/^\| `(\w+)` \|/gm)].map((match) => match[1]);
    assert.deepEqual(documented.sort(), Object.keys(tools[0].parameters.properties).sort());
  });

  it("the max-turns setting says what blank means, and 0 lifts the ceiling", async () => {
    const { showSpawnOptionsMenu } = await h.load("ui/menu/menu-spawn-options.ts");
    let help = "";
    const custom = async (factory: any) => {
      const component = factory(TUI, THEME, {}, () => {});
      const press = (...keys: string[]) => keys.forEach((key) => component.handleInput(key));
      press(DOWN, DOWN, DOWN, DOWN);
      help = component.render(200).join(" ");
      press(ENTER, ENTER, "0", ENTER);
    };
    await showSpawnOptionsMenu({ ...h.ctx, ui: { ...h.ctx.ui, custom } });
    assert.match(help, /Blank = 40, 0 = unlimited/);
    assert.equal(h.store.agent.defaultMaxTurns, 0);
    h.store.mutate.agent.setDefaultMaxTurns(undefined);
  });
});
