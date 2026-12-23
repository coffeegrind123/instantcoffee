/**
 * A background result reaches the parent model, capped, and never through pi's
 * own message queues.
 *
 * pi reads `deliverAs` only to pick a queue for a busy session, and Esc empties
 * both: it returns the user's own text to the editor and drops the rest. So the
 * coordinator waits for a turn boundary instead (tests/live-parent.test.ts
 * drives that against a real session) and names no queue at all.
 */

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import { PI_ROOT } from "./pi-install.ts";

const PI_AGENT_SESSION = `${PI_ROOT}/dist/core/agent-session.js`;

/** Strip comments: this file's own comments quote the defective form on purpose. */
function codeOf(path: string): string {
  return readFileSync(path, "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/\/\/[^\n]*/g, "");
}

describe("the queues a result must stay out of", () => {
  const pi = codeOf(PI_AGENT_SESSION);

  it("no result names a delivery queue", () => {
    const code = codeOf(fileURLToPath(new URL("../src/spawn/spawn-coordinator.ts", import.meta.url)));
    assert.doesNotMatch(code, /deliverAs/);
    assert.match(code, /sendMessage\(message, \{ triggerTurn \}\)/);
  });

  it("control — pi still empties both queues at once, and returns only the user's text", () => {
    const body = pi.slice(pi.indexOf("clearQueue() {"));
    const fn = body.slice(0, body.indexOf("\n    }"));
    assert.match(fn, /this\.agent\.clearAllQueues\(\)/);
    assert.match(fn, /return \{ steering, followUp \}/);
  });

  it("control — a message sent at a turn boundary counts as context to continue on", () => {
    // `turn_end` asks for one more turn before the message is appended.
    assert.match(pi, /const pendingCustomContext = this\._pendingCustomMessages\.length > 0;/);
    assert.match(pi, /canContinue: contextCanContinue \|\|\s*pendingCustomContext/);
  });
});

/**
 * AC1 (twelfth pass) — and the reason this file needed a second kind of test.
 *
 * Everything above reads `spawn-coordinator.ts` as TEXT. That is what the header
 * says and it was the honest thing available: the module imports `../shell.js`,
 * which imports pi, so the suite cannot `import` it. But a source pin proves the
 * text changed, not that the function runs — and AA4's edit deleted one more
 * line than it meant to. Removing the `parentIdle` ternary removed the
 * `const ctx = getSessionCtx()` that fed it, and left three readers of `ctx`
 * below: the result cap and both notify calls.
 *
 * Nothing caught it. `npm run lint` is `node --check` (syntax only), pi loads
 * `.ts` through jiti, which strips types without checking them, and the pin
 * above was satisfied — the ternary really was gone and `const deliverAs =
 * "followUp"` really was there. So `the nudge` threw
 * `ReferenceError: ctx is not defined` on its FIRST use of `ctx`, three lines
 * before `pi.sendMessage`, and the catch below it — written for a stale runtime
 * — reported "Result available" to a UI that is `() => {}` headless. Every
 * background subagent's answer, and every continuation's, stopped reaching the
 * parent model from the tenth pass onward.
 *
 * The probes already load pi-importing modules through pi's own bundled jiti
 * (`h6`, `l6`, `m1`, `m2`). So does this, and the rule it leaves behind is: a
 * fix whose test cannot EXECUTE the function it is about is pinned against
 * editing, not against breaking.
 *
 * See AC1 in `context/design/subagents-loop-verifier-deliveries.md`.
 */
describe("AC1 — the background result reaches the parent", () => {
  const PI_ENTRY = `${PI_ROOT}/dist/index.js`;
  const JITI = `${PI_ROOT}/node_modules/jiti/lib/jiti.mjs`;
  const SRC = fileURLToPath(new URL("../src", import.meta.url));

  /** A settled background record, and the shell state the nudge reads at call time. */
  async function harness(answer: string, percentUsed = 24) {
    const { createJiti } = await import(JITI);
    const jiti = createJiti(`file://${PI_ENTRY}`, {
      interopDefault: true,
      alias: { "@earendil-works/pi-coding-agent": PI_ENTRY },
    });
    const shell = await jiti.import(`${SRC}/shell.ts`);
    const { SpawnCoordinator } = await jiti.import(`${SRC}/spawn/spawn-coordinator.ts`);

    const sent: { content: string; options: unknown }[] = [];
    const notices: string[] = [];
    const ctx = {
      ui: { notify: (m: unknown) => notices.push(String(m)) },
      model: { contextWindow: 32_768 },
      getContextUsage: () => ({
        tokens: Math.round((32_768 * percentUsed) / 100),
        contextWindow: 32_768,
        percent: percentUsed,
      }),
      isIdle: () => true,
    };
    shell.setPiInstance({
      sendMessage: (m: { content: string }, options: unknown) => sent.push({ content: m.content, options }),
    });
    shell.setSessionCtx(ctx);

    const record = {
      id: "agent-0123456789ab",
      result: answer,
      verification: "passed",
      lifecycle: { status: "completed", startedAt: Date.now() - 5_000, completedAt: Date.now(), started: true },
      display: { type: "general-purpose", description: "read the parser" },
      execution: { modelKey: "forge/local", settled: true, settlementCount: 1, brief: "b", spawnCtx: ctx },
      stats: {
        lifetimeUsage: { input: 10, output: 20, cacheWrite: 0, cacheRead: 0, cost: 0 },
        toolUses: 1,
        turnCount: 2,
        compactionCount: 0,
      },
    };
    const coordinator = new SpawnCoordinator({ getRecord: (id: string) => (id === record.id ? record : undefined) });
    // A continuation's settlement is owed a delivery whatever the spawn was.
    record.execution.settlementCount = 2;
    coordinator.onAgentComplete(record);
    return { coordinator, record, sent, notices, shell };
  }

  it("injects the answer into the parent's session", async () => {
    const { coordinator, record, sent } = await harness("src/parser.ts exports parse() and tokenize().");
    coordinator.deliver([record.id], true);

    assert.equal(sent.length, 1, "the parent model must be given the result it did not block on");
    assert.match(sent[0].content, /exports parse\(\) and tokenize\(\)/);
    assert.deepEqual(sent[0].options, { triggerTurn: true });
  });

  it("caps it against the parent's remaining window on the way in", async () => {
    // 90% used: the allowance is small, the answer is not, so the cap applies —
    // which is the OTHER thing the missing binding switched off.
    const { coordinator, record, sent, notices } = await harness("w".repeat(60_000), 90);
    coordinator.deliver([record.id], true);

    assert.equal(sent.length, 1);
    assert.ok(sent[0].content.length < 60_000, "an uncapped 60k result is the incident the cap exists for");
    assert.ok(
      notices.some((n) => /capped/i.test(n)),
      "the cap reports through the SESSION ctx — the binding this test exists for",
    );
  });

  it("control — no result, no message", async () => {
    const { coordinator, sent } = await harness("x");
    coordinator.deliver(["agent-does-not-exist"], true);
    assert.equal(sent.length, 0);
  });

  it("control — a session ctx that is not there yet still delivers", async () => {
    // `capBackgroundResult` takes `ExtensionContext | undefined` and never
    // throws, so the binding must be optional-safe as well as present.
    const { coordinator, record, sent, shell } = await harness("y");
    shell.setSessionCtx(undefined);
    coordinator.deliver([record.id], true);
    assert.equal(sent.length, 1, "a missing ctx bounds nothing; it must not lose the answer");
  });
});
