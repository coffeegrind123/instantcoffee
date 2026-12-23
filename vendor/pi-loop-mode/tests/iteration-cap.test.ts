/** `--max` bounds every turn, whatever the turn said, and the model cannot lift it. */

import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { edit, makeHost, type Host } from "./host.ts";
import { completedCheck } from "./exec-shapes.ts";

async function turns(host: Host, count: number, text: (n: number) => string) {
  for (let n = 1; n <= count; n++) {
    await host.turn(text(n), { tools: [edit(`src/file${n}.ts`)] });
  }
}

const WORDS = ["alpha parser", "beta lexer", "gamma printer", "delta linker"];

describe("the iteration cap", () => {
  for (const marker of ["LOOP_DONE: shipped", "LOOP_BLOCKED: no credentials", "Moved"]) {
    it(`stops a run whose turns say "${marker}"`, async () => {
      const host = await makeHost();
      await host.run("start improve it --max 3");
      await turns(host, 3, (n) => `${marker} ${WORDS[n]}`);
      assert.match(await host.status(), /Active: false\nStatus: paused/);
      await host.run("end");
    });
  }

  it("stops a run whose check rejects every LOOP_DONE", async () => {
    const host = await makeHost({ check: () => completedCheck(1, "1 failing") });
    await host.run('start improve it --max 2 --until-done --check "npm test"');
    await turns(host, 2, (n) => `LOOP_DONE: ${WORDS[n]}`);
    assert.match(await host.status(), /Active: false\nStatus: paused/);
    await host.run("end");
  });

  it("lets a completion on the last iteration complete", async () => {
    const host = await makeHost();
    await host.run("start improve it --max 1 --until-done");
    await turns(host, 1, () => "LOOP_DONE: shipped");
    assert.match(await host.status(), /Status: completed/);
    await host.run("end");
  });

  it("stops at the end of a rescue turn", async () => {
    const host = await makeHost();
    await host.run("start improve it --max 5 --rescue-model local/rescue");
    const same = "The core goal looks complete: the parser handles every fixture and the tests are green.";
    for (let n = 0; n < 4; n++) {
      await host.turn(same);
    }
    assert.equal(host.model(), "rescue", "the fifth turn is the rescue turn");
    await host.turn("Fixed the tokenizer.", { tools: [edit("a.ts")] });
    assert.match(await host.status(), /Active: false\nStatus: paused/);
    assert.equal(host.model(), "base");
    await host.run("end");
  });

  it("is not lifted by the model's own resume", async () => {
    const host = await makeHost();
    await host.run("start improve it --max 1");
    await turns(host, 1, () => "Moved the parser");
    const result = await host.tool({ action: "resume" });
    assert.equal(result.isError, true);
    assert.match(await host.status(), /Active: false[^]*Iterations: 1\/1/);

    await host.run("resume");
    assert.match(await host.status(), /Active: true[^]*Iterations: 1\/∞/, "the operator still can");
    await host.run("end");
  });
});

describe("the completion marker", () => {
  for (const marker of ["LOOP_DONE:", "**LOOP_DONE:**", "**LOOP_DONE**:", "`LOOP_DONE`:", "__LOOP_DONE__ :"]) {
    it(`is read from "${marker}"`, async () => {
      const host = await makeHost();
      await host.run("start improve it --until-done");
      await host.turn(`${marker} shipped`, { tools: [edit("a.ts")] });
      assert.match(await host.status(), /Status: completed/);
      await host.run("end");
    });
  }

  it("needs its colon", async () => {
    const host = await makeHost();
    await host.run("start improve it --until-done");
    await host.turn("I will say LOOP_DONE when the suite is green", { tools: [edit("a.ts")] });
    assert.match(await host.status(), /Active: true/);
    await host.run("end");
  });
});
