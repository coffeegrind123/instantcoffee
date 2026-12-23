/** The loop's own compactions: they are not operator aborts, and they do not hide a context that cannot fit. */

import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { edit, makeHost } from "./host.ts";

describe("a compaction the loop asked for", () => {
  it("does not pause the loop as an operator abort", async () => {
    const host = await makeHost({ percent: 90 });
    await host.run("start improve it");
    for (const word of ["alpha", "beta", "gamma"]) {
      await host.turn(`Thinking about ${word}`);
    }
    assert.equal(host.compactions.length, 1, "a saturated stuck turn compacts");
    assert.match(await host.status(), /Active: true/);
    host.setPercent(10);
    host.sent.length = 0;
    host.compactions[0].onComplete?.({});
    assert.equal(host.sent.at(-1)?.details.kind, "stuck", "and the run goes on afterwards");
    await host.run("end");
  });

  it("control: an operator abort of the next run still pauses", async () => {
    const host = await makeHost({ percent: 90 });
    await host.run("start improve it");
    for (const word of ["alpha", "beta", "gamma"]) {
      await host.turn(`Thinking about ${word}`);
    }
    host.setPercent(10);
    await host.turn("half a sen", { stopReason: "aborted" });
    assert.match(await host.status(), /Active: false\nStatus: paused/);
    await host.run("end");
  });

  it("escalates when every compaction succeeds and the context still overflows", async () => {
    const host = await makeHost();
    await host.run("start improve it");
    for (let cycle = 0; cycle < 3; cycle++) {
      await host.turn("", { stopReason: "error", errorMessage: "prompt is too long: 40000 tokens" });
      host.compactions.at(-1)?.onComplete?.({});
    }
    assert.match(await host.status(), /cooldown 1\/3/);
    await host.run("end");
  });

  it("control: a turn that completes retires the ladder", async () => {
    const host = await makeHost();
    await host.run("start improve it");
    await host.turn("", { stopReason: "error", errorMessage: "prompt is too long: 40000 tokens" });
    host.compactions.at(-1)?.onComplete?.({});
    await host.turn("Edited the parser", { tools: [edit("a.ts")] });
    assert.match(await host.status(), /, 0 consecutive/);
    await host.run("end");
  });
});

describe("a degenerate turn aborted with a message waiting", () => {
  it("schedules its own turn, because nothing drains the queue of an aborted run", async (t) => {
    t.mock.timers.enable({ apis: ["setTimeout"] });
    const host = await makeHost();
    await host.run("start improve it");
    const text = "The parser handles this case correctly now. ".repeat(80);
    await host.fire("message_update", { message: { role: "assistant", content: [{ type: "text", text }] } });
    host.setPending(true);
    host.sent.length = 0;
    await host.turn(text, { stopReason: "aborted" });
    assert.equal(host.sent.length, 0, "nothing is queued onto the dead run");
    t.mock.timers.tick(60_000);
    assert.equal(host.sent.at(-1)?.details.kind, "stuck");
    await host.run("end");
  });
});
