/**
 * A background result reaching a real parent session, with this extension
 * loaded into it the way pi loads it.
 *
 * The result used to go into pi's follow-up queue when the parent was busy, and
 * Esc empties that queue: pi puts the user's own queued text back in the editor
 * and drops everything else.
 */

import assert from "node:assert/strict";
import { after, before, beforeEach, describe, it } from "node:test";
import { hasToolResult, promptOf, SKIP, sleep, startHarness, until } from "./live-harness.ts";

describe("a background result and its parent", { skip: SKIP }, () => {
  let h: Awaited<ReturnType<typeof startHarness>>;
  let parent: any;
  let runs = 0;

  before(async () => {
    h = await startHarness();
    const { default: extension } = await h.load("index.ts");
    parent = await h.session([extension]);
    parent.subscribe((event: { type: string }) => {
      if (event.type === "agent_end") {
        runs++;
      }
    });
  });
  beforeEach(() => {
    runs = 0;
  });
  after(async () => {
    parent?.dispose();
    await h?.stop();
  });

  const CHILD = "CHILD-TASK";
  const isChild = (body: any) => promptOf(body).includes(CHILD) && !body.tools?.some((t: any) => t.function.name === "Agent");
  const delegate = { tools: [{ name: "Agent", args: { prompt: CHILD, run_in_background: true } }] };
  const resultsIn = () => parent.messages.filter((m: any) => m.customType === "subagent-result");
  const childSettled = () => h.manager.listAgents().every((r: any) => r.execution.settled);
  /** Longer than the window that batches results. */
  const PAST_THE_BATCH = 350;

  it("is not lost when Esc interrupts the turn it was waiting for", async () => {
    let interrupted = false;
    h.reply(async (body) => {
      if (isChild(body)) {
        return { text: "ANSWER-1" };
      }
      if (!hasToolResult(body)) {
        return delegate;
      }
      await until(() => interrupted);
      return { text: "never read" };
    });
    const before = resultsIn().length;
    const turn = parent.prompt("go");
    await until(() => h.manager.listAgents().length > 0 && childSettled());
    await sleep(PAST_THE_BATCH);
    // What pi's Esc handler does, in its order.
    parent.clearQueue();
    await parent.abort();
    interrupted = true;
    await turn;
    await sleep(PAST_THE_BATCH);
    assert.equal(resultsIn().length, before + 1);
    assert.match(resultsIn().at(-1).content, /ANSWER-1/);
    assert.equal(parent.isIdle, true, "and the interrupted turn was not restarted");
  });

  it("control — is read in the same run once the parent has nothing left to do", async () => {
    const parentCalls: any[] = [];
    h.reply(async (body) => {
      if (isChild(body)) {
        return { text: "ANSWER-2" };
      }
      parentCalls.push(body);
      if (parentCalls.length === 1) {
        return delegate;
      }
      if (parentCalls.length === 2) {
        await until(childSettled);
        await sleep(PAST_THE_BATCH);
        return { text: "waiting" };
      }
      return { text: "read it" };
    });
    await parent.prompt("again");
    await sleep(PAST_THE_BATCH);
    assert.equal(parentCalls.length, 3);
    assert.match(promptOf(parentCalls[2]), /ANSWER-2/);
    assert.doesNotMatch(promptOf(parentCalls[1]), /ANSWER-2/, "not in the middle of its own work");
    assert.equal(runs, 1, "agent_end fires once, for the whole turn");
  });

  it("wakes an idle parent, once for a batch", async () => {
    let parentCalls = 0;
    h.reply((body) => {
      if (isChild(body)) {
        return { text: "ANSWER-3" };
      }
      parentCalls++;
      return { text: "read both" };
    });
    const before = resultsIn().length;
    h.store.mutate.concurrency.setDefault(2, "session");
    await Promise.all([h.background(CHILD), h.background(CHILD)]);
    await until(() => resultsIn().length === before + 2 && parent.isIdle);
    await sleep(PAST_THE_BATCH);
    assert.equal(resultsIn().length, before + 2);
    assert.equal(parentCalls, 1);
  });

  it("survives its record being cleared before it was delivered", async () => {
    h.reply((body) => ({ text: isChild(body) ? "ANSWER-4" : "ok" }));
    const before = resultsIn().length;
    const record = await h.background(CHILD);
    await until(() => record.execution.settled);
    assert.equal(h.manager.clear(record.id), true);
    await until(() => resultsIn().length > before);
    assert.match(resultsIn().at(-1)?.content ?? "", /ANSWER-4/);
    await until(() => parent.isIdle);
  });
});
