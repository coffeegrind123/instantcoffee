/** What counts as a repeated turn: the same calls with the same answers, or one line said over and over. */

import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { branchEndsInCompaction } from "../src/context-recovery.ts";
import { detectDegenerateRepetition } from "../src/repetition.ts";
import { makeHost, type Host } from "./host.ts";

const stuckNotices = (host: Host) => host.notices.filter((line) => /stuck/i.test(line));

describe("the repeated-tools rule", () => {
  it("does not fire on different commands that all print the same thing", async () => {
    const host = await makeHost();
    await host.run("start ship it");
    const commands = ["cat > a.ts <<E", "cat > b.ts <<E", "git commit -qam both"];
    for (const [n, text] of ["Wrote the lexer", "Added a parser", "Committed both"].entries()) {
      await host.turn(text, { tools: [{ tool: "bash", text: "(no output)", input: { command: commands[n] } }] });
    }
    assert.deepEqual(stuckNotices(host), []);
    await host.run("end");
  });

  it("control: fires on the same call with the same answer, once", async () => {
    const host = await makeHost();
    await host.run("start ship it");
    const grep = { tool: "grep", text: "no matches", input: { pattern: "foo" } };
    for (const text of ["Looking", "Searching once more", "Checking usages"]) {
      await host.turn(text, { tools: [grep] });
    }
    assert.equal(stuckNotices(host).length, 1);
    assert.match(stuckNotices(host)[0], /same grep calls/);

    await host.turn("Here is the plan for the printer instead");
    assert.equal(stuckNotices(host).length, 1, "a turn that called nothing repeated no call");
    await host.run("end");
  });
});

describe("detectDegenerateRepetition", () => {
  it("counts a repeated line that has no full stop", () => {
    assert.equal(detectDegenerateRepetition("I will now check the build output again\n".repeat(20), 4)?.repeats, 20);
  });

  it("control: different lines are not repetition", () => {
    const lines = ["the lexer", "a parser", "the printer", "some docs", "a benchmark", "the release"];
    const text = lines.map((what) => `Next I will write and then review ${what} for this project`).join("\n");
    assert.equal(detectDegenerateRepetition(text, 4), undefined);
  });
});

describe("branchEndsInCompaction", () => {
  for (const type of ["label", "usage", "session_info", "custom"]) {
    it(`looks past a ${type} entry`, () => {
      assert.equal(branchEndsInCompaction([{ type: "message" }, { type: "compaction" }, { type }]), true);
    });
  }

  it("control: a message after the compaction ends it", () => {
    assert.equal(branchEndsInCompaction([{ type: "compaction" }, { type: "message" }, { type: "label" }]), false);
  });
});
