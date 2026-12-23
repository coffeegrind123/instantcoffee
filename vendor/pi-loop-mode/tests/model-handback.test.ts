/** Starting or resuming over a rescue turn hands the session back; a bad `--model` changes nothing. */

import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { edit, makeHost, type Host } from "./host.ts";

async function intoRescue(host: Host) {
  for (let n = 0; n < 4; n++) {
    await host.turn("The core goal looks complete: the parser handles every fixture and the tests are green.");
  }
  assert.equal(host.model(), "rescue");
}

describe("a rescue turn that a command cuts short", () => {
  it("/loop start hands the model back first", async () => {
    const host = await makeHost();
    await host.run("start old goal --rescue-model local/rescue");
    await intoRescue(host);
    await host.run("start new goal");
    assert.equal(host.model(), "base");
    await host.run("end");
  });

  it("/loop resume hands it back to --model", async () => {
    const host = await makeHost();
    await host.run("start old goal --model local/worker --rescue-model local/rescue");
    await intoRescue(host);
    await host.run("resume");
    assert.equal(host.model(), "worker");
    await host.run("end");
  });

  it("/loop resume --model does not leave the old return address behind", async () => {
    const host = await makeHost();
    await host.run("start old goal --rescue-model local/rescue");
    await intoRescue(host);
    await host.run("resume --model local/worker");
    await host.run("stop");
    await host.run("resume");
    assert.equal(host.model(), "worker");
    await host.run("end");
  });
});

describe("a start that cannot start", () => {
  it("leaves the running loop alone when the model does not exist", async () => {
    const host = await makeHost();
    await host.run("start old goal");
    await host.turn("Edited a", { tools: [edit("a.ts")] });
    await host.run("start new goal --model no-such-model");
    assert.match(await host.status(), /Active: true\nStatus: running\nGoal: old goal/);
    await host.run("end");
  });

  it("leaves a stopped loop's model alone when /loop resume names a bad one", async () => {
    const host = await makeHost();
    await host.run("start old goal --model local/worker");
    await host.run("stop");
    await host.run("resume --max 4 --model no-such-model");
    assert.match(await host.status(), /Active: false[^]*Iterations: 0\/∞[^]*Loop model: local\/worker/);
    await host.run("end");
  });

  for (const args of ["start --max 5", "start Done when: green", "goal --max 5", "--max 5"]) {
    it(`refuses "/loop ${args}", which names no goal`, async () => {
      const host = await makeHost();
      await host.run(args);
      assert.match(await host.status(), /Active: false/);
      assert.equal(host.sent.length, 0);
      assert.match(host.notices.join("\n"), /no goal/i);
    });
  }
});
