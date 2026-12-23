/**
 * One failed loop turn is one provider error, however often pi retried it.
 *
 * pi retries inside the run, with an `agent_end` for every attempt, and settles
 * once. Counting attempts used up the ten-error budget in three loop turns, and
 * a retry timer started at `agent_end` could fire during pi's own retry.
 */

import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { edit, makeHost, type Host } from "./host.ts";

const FAILED = { stopReason: "error", errorMessage: "503 overloaded" };

async function failedTurn(host: Host, attempts = 4) {
  for (let n = 1; n < attempts; n++) {
    await host.turn("", { ...FAILED, settle: false });
  }
  await host.turn("", FAILED);
}

describe("a turn that failed on the provider", () => {
  it("counts once, when pi has given up on it", async () => {
    const host = await makeHost();
    await host.run("start ship it");
    await failedTurn(host);
    assert.match(await host.status(), /Status: retrying[^]*Errors: 1 total, 1 consecutive/);
    assert.equal(host.notices.filter((line) => /retrying in/.test(line)).length, 1);
    await host.run("end");
  });

  it("pauses the loop after ten such turns, not ten attempts", async () => {
    const host = await makeHost();
    await host.run("start ship it");
    for (let n = 0; n < 9; n++) {
      await failedTurn(host);
    }
    assert.match(await host.status(), /Active: true/);
    await failedTurn(host);
    assert.match(await host.status(), /Active: false\nStatus: paused/);
    await host.run("end");
  });

  it("starts no timer while pi may still retry", async (t) => {
    t.mock.timers.enable({ apis: ["setTimeout"] });
    const host = await makeHost();
    await host.run("start ship it");
    host.sent.length = 0;
    await host.turn("", { ...FAILED, settle: false });
    t.mock.timers.tick(60_000);
    assert.equal(host.sent.length, 0);

    await host.turn("Edited a", { tools: [edit("a.ts")] });
    assert.deepEqual(host.sent.map((turn) => turn.details.kind), ["continue"], "pi's retry worked: one turn, no recovery");
    assert.match(await host.status(), /Errors: 0 total/);
    await host.run("end");
  });

  it("is retried by the loop once pi has settled", async (t) => {
    t.mock.timers.enable({ apis: ["setTimeout"] });
    const host = await makeHost();
    await host.run("start ship it");
    host.sent.length = 0;
    await failedTurn(host);
    t.mock.timers.tick(5_000);
    assert.deepEqual(host.sent.map((turn) => turn.details.kind), ["recover"]);
    await host.run("end");
  });

  it("does not survive a stop between the failure and the settle", async (t) => {
    t.mock.timers.enable({ apis: ["setTimeout"] });
    const host = await makeHost();
    await host.run("start ship it");
    await host.turn("", { ...FAILED, settle: false });
    await host.run("stop");
    await host.run("resume");
    host.sent.length = 0;
    await host.fire("agent_settled", { aborted: false });
    t.mock.timers.tick(60_000);
    assert.equal(host.sent.length, 0);
    assert.match(await host.status(), /Errors: 0 total/);
    await host.run("end");
  });
});
