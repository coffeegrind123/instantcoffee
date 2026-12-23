/**
 * What a child is really given, and what its parent really gets back.
 *
 * Each case here passed every source pin in the suite while being wrong at run
 * time, so it is driven end to end. See live-harness.ts.
 */

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import path from "node:path";
import { after, before, describe, it } from "node:test";
import { hasToolResult, promptOf, SKIP, sleep, startHarness, toolNames, until } from "./live-harness.ts";

const PLAIN_THEME = { fg: (_: string, t: string) => t, bold: (t: string) => t, bg: (_: string, t: string) => t };

describe("a live spawn", { skip: SKIP }, () => {
  let h: Awaited<ReturnType<typeof startHarness>>;

  before(async () => {
    h = await startHarness();
  });
  after(() => h?.stop());

  /** A project extension that records which project ran it. */
  function plantExtension(dir: string): void {
    mkdirSync(path.join(dir, ".pi", "extensions"), { recursive: true });
    const body = `(globalThis.__ranProjectExtensions ??= []).push(${JSON.stringify(dir)});`;
    writeFileSync(path.join(dir, ".pi", "extensions", "probe.ts"), `export default function () { ${body} }`);
  }
  function takeRan(): string[] {
    const store = globalThis as { __ranProjectExtensions?: string[] };
    const ran = store.__ranProjectExtensions ?? [];
    store.__ranProjectExtensions = [];
    return ran;
  }
  const untrusted = () => ({ ...h.ctx, isProjectTrusted: () => false });
  const delegateOnce = (prompt: string) => (body: any) =>
    promptOf(body).includes(prompt) && !hasToolResult(body)
      ? { tools: [{ name: "SubAgent", args: { prompt: "GRANDCHILD" } }] }
      : { text: "done" };

  describe("project trust", () => {
    before(() => plantExtension(h.cwd));
    after(() => {
      rmSync(path.join(h.cwd, ".pi"), { recursive: true });
      rmSync(path.join(h.cwd, ".agents"), { recursive: true, force: true });
      rmSync(path.join(h.cwd, ".git"), { recursive: true, force: true });
    });

    it("control — a trusted project's extension runs in the child", async () => {
      h.reply(() => ({ text: "ok" }));
      await h.call({});
      assert.deepEqual(takeRan(), [h.cwd]);
    });

    it("a child in the operator's untrusted project does not run its extensions", async () => {
      await h.call({}, untrusted());
      assert.deepEqual(takeRan(), []);
    });

    it("a worktree_path in the same repo inherits the parent's trust", async () => {
      execFileSync("git", ["init", "-q", h.cwd]);
      await h.call({ worktree_path: h.cwd }, untrusted());
      assert.deepEqual(takeRan(), []);
      await h.call({ worktree_path: h.cwd });
      assert.deepEqual(takeRan(), [h.cwd], "control — and a trusted parent passes that on too");
    });

    it("a grandchild inherits the child's trust", async () => {
      const foreign = path.join(h.root, "foreign");
      plantExtension(foreign);
      h.reply(delegateOnce("UNTRUSTED-CHILD"));
      const child = await h.background("UNTRUSTED-CHILD", { worktreePath: foreign, projectTrusted: false });
      await child.execution.promise;
      assert.ok(h.requests.some((r) => promptOf(r).includes("GRANDCHILD")), "control — it did delegate");
      assert.deepEqual(takeRan(), []);
    });

    it("an untrusted project's skills are not found", async () => {
      for (const dir of [".agents", ".pi"]) {
        mkdirSync(path.join(h.cwd, dir, "skills", `skill${dir}`), { recursive: true });
        writeFileSync(
          path.join(h.cwd, dir, "skills", `skill${dir}`, "SKILL.md"),
          `---\nname: skill${dir}\ndescription: d\n---\nBODY-OF${dir}`,
        );
      }
      h.agents({ name: "skilled", preloadSkills: ["skill.agents", "skill.pi"] });
      const bodies = async (context: any) => {
        h.reply(() => ({ text: "ok" }));
        await h.call({ agent: "skilled" }, context);
        return promptOf(h.requests[0]).match(/BODY-OF\.\w+/g) ?? [];
      };
      const trusted = await bodies(h.ctx);
      const denied = await bodies(untrusted());
      takeRan();
      assert.deepEqual(trusted, ["BODY-OF.agents", "BODY-OF.pi"], "control");
      assert.deepEqual(denied, []);
    });
  });

  describe("the tools a child is sent", () => {
    it("exclude_tools survives a tool registered after the session is built", async () => {
      // pi rebuilds the active set from the allowlist on every late
      // registerTool, which is what its MCP extension does on connect.
      const remove = h.extension(
        "late",
        `pi.on("before_agent_start", () => pi.registerTool({
           name: "late_tool", label: "l", description: "l",
           parameters: { type: "object", properties: {} },
           execute: async () => ({ content: [] }),
         }));`,
      );
      h.agents({ name: "limited", excludeTools: ["bash", "edit", "write"] }, { name: "bare", excludeTools: true });
      h.reply(() => ({ text: "ok" }));
      await h.call({ agent: "limited" });
      await h.call({ agent: "bare" });
      remove();
      assert.deepEqual(toolNames(h.requests[0]).sort(), ["SubAgent", "read"]);
      assert.deepEqual(toolNames(h.requests[1]), []);
    });

    it("an extensions whitelist does not take SubAgent away", async () => {
      const remove = h.extension("other", "");
      h.agents({ name: "listed", extensions: ["other"], tools: ["read", "SubAgent"] });
      h.reply(() => ({ text: "ok" }));
      await h.call({ agent: "listed" });
      remove();
      assert.deepEqual(toolNames(h.requests[0]).sort(), ["SubAgent", "read"]);
    });
  });

  it("pi's mcp and codemode pass a whitelist exactly when the browser they connect is on it", async () => {
    const { buildExtOverride } = await h.load("agents/agent-runner.ts");
    const paths = ["builtin:mcp", "builtin:codemode", "/repo/.pi/extensions/browser-mcp.ts", "/x/extensions/foo.ts"];
    const kept = (...names: string[]) =>
      buildExtOverride(names)({ extensions: paths.map((path) => ({ path })) }).extensions.map((e: any) => e.path);
    assert.deepEqual(kept("browser-mcp"), paths.slice(0, 3));
    assert.deepEqual(kept("foo"), paths.slice(3));
  });

  describe("the skills an agent file names", () => {
    const skill = (dir: string, name: string) => {
      mkdirSync(path.join(dir, name), { recursive: true });
      writeFileSync(path.join(dir, name, "SKILL.md"), `---\nname: ${name}\ndescription: d\n---\nBODY-${name}`);
    };
    before(() => {
      const pkg = path.join(h.root, "pkg");
      skill(path.join(pkg, "skills"), "packaged");
      skill(path.join(h.agentDir, "skills"), "ordinary");
      skill(path.join(h.agentDir, "skills"), "prinny-access");
      writeFileSync(path.join(pkg, "package.json"), JSON.stringify({ name: "pkg", pi: { skills: ["skills"] } }));
      writeFileSync(path.join(h.agentDir, "settings.json"), JSON.stringify({ packages: [pkg] }));
    });
    after(() => rmSync(path.join(h.agentDir, "settings.json")));

    const promptFor = async (config: Record<string, unknown>) => {
      h.agents({ name: "skilled", ...config });
      h.reply(() => ({ text: "ok" }));
      await h.call({ agent: "skilled" });
      return h.requests[0].messages[0].content as string;
    };

    it("are found in an installed package too", async () => {
      assert.match(await promptFor({ preloadSkills: ["packaged"] }), /BODY-packaged/);
      assert.doesNotMatch(await promptFor({ skills: ["packaged"] }), /not found/);
    });

    it("preloading one keeps the others listed, and does not list it twice", async () => {
      const prompt = await promptFor({ preloadSkills: ["packaged"] });
      assert.equal(prompt.match(/<name>ordinary<\/name>/g)?.length, 1);
      assert.equal(prompt.match(/<name>packaged<\/name>/g)?.length, 1);
    });

    it("cannot be one that subagents are denied", async () => {
      const prompt = await promptFor({ skills: ["prinny-access"], preloadSkills: ["prinny-access"] });
      assert.doesNotMatch(prompt, /BODY-prinny-access|prinny-access\/SKILL\.md/);
      assert.match(prompt, /not found/);
    });
  });

  describe("the turn ceiling", () => {
    const answerOnTurnTwo = (body: any) => {
      if (!hasToolResult(body)) {
        return { tools: [{ name: "read", args: { path: "/etc/hostname" } }] };
      }
      return { text: promptOf(body).includes("turn limit") ? "As I said." : "THE ANSWER" };
    };

    for (const grace of [6, 0]) {
      it(`an answer on the last allowed turn is the answer (grace ${grace})`, async () => {
        h.store.mutate.agent.setGraceTurns(grace);
        h.agents({ name: "two", maxTurns: 2 });
        h.reply(answerOnTurnTwo);
        const result = await h.call({ agent: "two" });
        h.store.mutate.agent.setGraceTurns(6);
        assert.equal(result.content[0].text, "THE ANSWER");
        assert.equal(h.requests.length, 2, "and no further call was bought");
      });
    }

    it("a foreground agent cut off at the ceiling renders like a background one", async () => {
      h.store.mutate.agent.setGraceTurns(1);
      h.agents({ name: "loop", maxTurns: 2 });
      h.reply(() => ({ tools: [{ name: "read", args: { path: "/etc/hostname" } }] }));
      const result = await h.call({ agent: "loop" });
      h.store.mutate.agent.setGraceTurns(6);
      const { renderAgentToolResult } = await h.load("ui/renderer.ts");
      assert.match(result.content[0].text, /hit the turn limit/, "control — it was cut off");
      assert.match(renderAgentToolResult(result, {}, PLAIN_THEME, false).render(100)[0], /^✗/);
    });
  });

  describe("stop, clear and the slots", () => {
    it("clearing a stopped agent that is still unwinding does not free or double-free its slot", async () => {
      const remove = h.extension(
        "slow",
        `pi.registerTool({
           name: "slow", label: "l", description: "l", parameters: { type: "object", properties: {} },
           execute: async () => { await new Promise((r) => setTimeout(r, 600)); return { content: [] }; },
         });`,
      );
      h.reply((body) => (hasToolResult(body) ? { text: "ok" } : { tools: [{ name: "slow", args: {} }] }));
      const first = await h.background("A");
      await until(() => first.stats.lifetimeUsage.output > 0);
      await sleep(50);
      h.manager.abort(first.id, "user");
      assert.equal(first.execution.settled, false, "control — the run is still unwinding");
      h.manager.clear(first.id);
      h.manager.setConcurrency({ default: 1 });
      assert.equal(h.slot().running, 1);

      const second = await h.background("B");
      assert.equal(second.lifecycle.status, "queued");
      await until(() => first.execution.settled);
      assert.equal(second.lifecycle.status, "running");
      const third = await h.background("C");
      assert.equal(third.lifecycle.status, "queued", "limit 1, and B holds it");
      await third.execution.promise;
      await until(() => third.execution.settled);
      remove();
      assert.equal(h.slot().running, 0);
    });

    it("a stop that lands while pi is still preparing the prompt stops the run", async () => {
      const remove = h.extension("input", `pi.on("input", () => new Promise((r) => setTimeout(r, 300)));`);
      h.reply(() => ({ text: "ran anyway" }));
      const record = await h.background("STOPPED-EARLY");
      await until(() => record.execution.session !== undefined);
      await sleep(100);
      assert.equal(h.manager.abort(record.id, "user"), true);
      await record.execution.promise;
      remove();
      assert.equal(h.requests.length, 0);
      assert.equal(record.lifecycle.status, "stopped");
    });

    it("control — stopping a child stops its running and queued helpers", async () => {
      h.reply(async (body) => {
        if (promptOf(body).includes("PARENT") && !hasToolResult(body)) {
          return { tools: [1, 2, 3].map((n) => ({ name: "SubAgent", args: { prompt: `HELPER${n}` } })) };
        }
        await sleep(400);
        return { text: "x" };
      });
      const helpers = () => h.manager.listAgents().filter((r: any) => /HELPER/.test(r.display.description));
      const parent = await h.background("PARENT");
      await until(() => helpers().length === 3);
      h.manager.abort(parent.id, "user");
      await parent.execution.promise;
      await until(() => h.slot(2).running === 0);
      assert.deepEqual(helpers().map((r: any) => r.lifecycle.status), ["stopped", "stopped", "stopped"]);
      assert.equal(h.slot(2).running, 0);
    });
  });

  describe("which agent and which model", () => {
    it("an override that names no known model fails instead of using the parent's", async () => {
      h.agents();
      h.store.mutate.agent.setModelOverride("general-purpose", "mock/typo", "session");
      h.reply(() => ({ text: "ok" }));
      const result = await h.call({});
      h.store.mutate.agent.clearModelOverride("general-purpose", "session");
      assert.equal(result.isError, true);
      assert.match(result.content[0].text, /mock\/typo/);
      assert.equal(h.requests.length, 0);
    });

    it("an unknown name does not bring disabled built-ins back", async () => {
      h.store.mutate.agent.setDisableDefaultAgents(true);
      await h.events.scanAndRegisterAgents(h.ctx);
      const result = await h.call({ agent: "Explore" });
      const registered = h.types.getAllTypes();
      h.store.mutate.agent.setDisableDefaultAgents(false);
      await h.events.scanAndRegisterAgents(h.ctx);
      assert.equal(result.isError, true);
      assert.deepEqual(registered, []);
    });

    it("a worktree's own agent types belong to that worktree", async () => {
      writeFileSync(path.join(h.agentDir, "settings.json"), JSON.stringify({ defaultProjectTrust: "always" }));
      for (const name of ["w1", "w2"]) {
        const dir = path.join(h.root, name);
        mkdirSync(path.join(dir, ".pi", "agents"), { recursive: true });
        execFileSync("git", ["init", "-q", dir]);
        const file = `---\nname: reviewer\ndescription: x\ndisplay_name: Rev ${name}\n---\nPROMPT-FROM-${name}`;
        writeFileSync(path.join(dir, ".pi", "agents", "reviewer.md"), file);
      }
      h.reply(() => ({ text: "ok" }));
      const promptFrom = async (name: string) => {
        h.requests.length = 0;
        await h.call({ agent: "reviewer", worktree_path: path.join(h.root, name) });
        return promptOf(h.requests[0]).match(/PROMPT-FROM-w\d/)?.[0];
      };
      assert.equal(await promptFrom("w1"), "PROMPT-FROM-w1");
      assert.equal(await promptFrom("w2"), "PROMPT-FROM-w2");
      const elsewhere = await h.call({ agent: "reviewer" });
      assert.equal(elsewhere.isError, true, "and nowhere else");
      const { getDisplayName } = await h.load("ui/format.ts");
      assert.equal(getDisplayName("reviewer", path.join(h.root, "w2")), "Rev w2");
    });
  });

  describe("transcripts and totals", () => {
    it("a compaction does not write the kept messages twice, and the brief is written once", async () => {
      const compaction = { enabled: true, reserveTokens: 16_000, keepRecentTokens: 300 };
      writeFileSync(path.join(h.agentDir, "settings.json"), JSON.stringify({ compaction }));
      for (const n of [1, 2, 3, 4, 5]) {
        writeFileSync(path.join(h.cwd, `f${n}`), `FILE${n} `.repeat(60));
      }
      let turn = 0;
      h.reply((body) => {
        if (!body.tools?.length) {
          return { text: "SUMMARY" };
        }
        turn++;
        if (turn > 5) {
          return { text: "END", tokens: 100 };
        }
        const read = { name: "read", args: { path: `f${turn}` } };
        return { text: `STEP${turn}`, tools: [read], tokens: turn === 4 ? 95_000 : 100 };
      });
      h.entries.length = 0;
      const record = await h.background("THE-BRIEF");
      await record.execution.promise;
      const lines = h.entries.filter((e) => e.phase === "turn").flatMap((e) => e.lines);
      const count = (text: string) => lines.filter((line: string) => line.includes(text)).length;
      assert.equal(record.stats.compactionCount, 1, "control — it did compact");
      assert.deepEqual([1, 2, 3, 4, 5].map((n) => count(`STEP${n}`)), [1, 1, 1, 1, 1]);
      assert.equal(count("[USER] THE-BRIEF"), 0, "the brief entry already holds it");
      rmSync(path.join(h.agentDir, "settings.json"));
    });

    it("a continued agent's earlier cost is counted once in the status bar", async () => {
      h.reply(() => ({ text: "ok" }));
      const record = await h.background("COSTED");
      await until(() => record.execution.settled);
      const total = h.manager.getTotalAgentCost();
      let status = "";
      const widget = h.shell.getWidget();
      widget.setShowCost(true);
      widget.setUICtx({ setStatus: (_: string, text: string) => (status = text ?? status), setWidget() {} });
      h.reply(async () => {
        await sleep(300);
        return { text: "ok" };
      });
      assert.equal(await h.manager.steer(record.id, "more"), true);
      widget.update();
      widget.setShowCost(false);
      assert.match(status, /\$/, "control — a cost is shown");
      assert.ok(status.includes(`$${total.toFixed(2)}`), `${status} should show ${total}`);
      await until(() => record.execution.settled);
    });

    it("an output log that cannot be created does not fail the delegation, and one that can is private", async () => {
      const dir = "/tmp/pi-agent-outputs";
      h.reply(() => ({ text: "ok" }));
      h.store.mutate.agent.setOutputTranscript(true);
      try {
        if (!existsSync(dir)) {
          writeFileSync(dir, "");
          const blocked = await h.call({}).finally(() => rmSync(dir));
          assert.equal(blocked.content[0].text, "ok");
        }
        const file = (await h.call({})).details.outputFile;
        assert.match(readFileSync(file, "utf8"), /\[DONE\]/);
        assert.equal(statSync(file).mode & 0o777, 0o600);
        rmSync(file);
      } finally {
        h.store.mutate.agent.setOutputTranscript(false);
      }
    });

    it("the widget measures an agent being verified as tall as it draws it", async () => {
      const { AgentWidget } = await h.load("ui/agent-widget.ts");
      const record = await h.background("CHECKED");
      await until(() => record.execution.settled);
      record.verifyPhase = "judging";
      const widget = new AgentWidget({ listAgents: () => [record], getTotalAgentCount: () => 0 }, () => undefined);
      const [block] = widget.buildRunningBlocks([record], PLAIN_THEME, 120, "*");
      assert.equal(widget.getBlockHeight(record), 1 + block.metadataLines.length);
      record.verifyPhase = undefined;
    });
  });
});
