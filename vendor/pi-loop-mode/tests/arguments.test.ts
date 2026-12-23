/** The `/loop` argument grammar: what is accepted, what is refused, and that nothing is dropped. */

import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { LOOP_FLAGS, parseStartArgs, splitGoal } from "../src/arguments.ts";
import { completedCheck } from "./exec-shapes.ts";
import { edit, makeHost } from "./host.ts";

describe("parseStartArgs", () => {
  it("reads durations with a unit", () => {
    const seconds = (args: string) => parseStartArgs(`g ${args}`);
    assert.equal(seconds("--delay 30").delaySeconds, 30);
    assert.equal(seconds("--delay=45s").delaySeconds, 45);
    assert.equal(seconds("--delay 5m").delaySeconds, 300);
    assert.equal(seconds("--check-timeout 1h").checkTimeoutSeconds, 3600);
    assert.deepEqual(seconds("--delay 5m").errors, []);
  });

  for (const args of [
    "--max ten",
    "--max -5",
    "--max 1e3",
    "--max=",
    "--max",
    "--delay 5d",
    "--delay 1.5m",
    "--delay 1000h",
    "--check-timeout soon",
    "--check-timeout 0",
    "--model",
    "--model --max 5",
    '--check ""',
    "--check",
    "--check --max 5",
    '--check "npm test',
    "--until-done=yes",
  ]) {
    it(`refuses ${args}`, () => {
      const { errors, description } = parseStartArgs(`ship it ${args}`);
      assert.equal(errors.length, 1, errors.join("; "));
      assert.match(errors[0], /^--/);
      assert.equal(description, "ship it", "a bad flag is not goal text either");
    });
  }

  it("says which flags were given, not only their values", () => {
    const { given } = parseStartArgs('g --max 0 --check "eslint --delay 3"');
    assert.deepEqual([...given].sort(), ["--check", "--max"]);
  });

  it("lists every flag it reads", () => {
    for (const flag of LOOP_FLAGS) {
      assert.ok(parseStartArgs(`g ${flag} 5`).given.has(flag === "--goal-file" ? "--file" : flag), flag);
    }
  });

  it("leaves other dashed words in the goal", () => {
    const { description, errors } = parseStartArgs("support --watch and --max-warnings in the CLI");
    assert.equal(description, "support --watch and --max-warnings in the CLI");
    assert.deepEqual(errors, []);
  });
});

describe("splitGoal", () => {
  it("finds the criteria on a line of their own", () => {
    assert.deepEqual(splitGoal("Port the parser.\nKeep the API.\nDone when: tests pass\nand lint is clean"), {
      description: "Port the parser.\nKeep the API",
      criteria: "tests pass\nand lint is clean",
    });
  });
});

describe("/loop hands the parser the line as typed", () => {
  for (const verb of ["start", "goal"]) {
    it(`${verb} keeps whitespace inside --check`, async () => {
      const host = await makeHost();
      await host.run(`${verb} ship it --check "grep 'a  b' f\nmake test"`);
      assert.ok((await host.status()).includes("Check: grep 'a  b' f\nmake test (timeout"));
      await host.run("end");
    });
  }

  it("changes nothing when a flag is refused", async () => {
    const host = await makeHost();
    await host.run("start old goal --max 9");
    await host.run("start new goal --max ten");
    assert.match(host.notices.at(-1) ?? "", /--max/);
    assert.match(await host.status(), /Active: true[^]*Goal: old goal[^]*Iterations: 0\/9/);
    await host.run("stop");
    for (const verb of ["run", "resume", "goal other"]) {
      await host.run(`${verb} --delay soon`);
      assert.match(host.notices.at(-1) ?? "", /--delay/, verb);
    }
    assert.match(await host.status(), /Active: false[^]*Goal: old goal/);
    await host.run("end");
  });
});

describe("/loop run and /loop resume apply their flags", () => {
  const FLAGS = '--max 5 --delay 9 --until-done --check "make test" --check-timeout 5m --file SPEC.md';
  const EXPECTED = [
    /Mode: until-done/,
    /Iterations: 0\/5/,
    /Delay: 9s/,
    /Check: make test \(timeout 300s\)/,
    /Goal file: SPEC\.md/,
  ];

  it("run", async () => {
    const host = await makeHost();
    await host.run("goal ship it");
    await host.run(`run ${FLAGS}`);
    const status = await host.status();
    for (const line of EXPECTED) {
      assert.match(status, line);
    }
    await host.run("end");
  });

  it("resume", async () => {
    const host = await makeHost();
    await host.run("start ship it");
    await host.run("stop");
    await host.run(`resume ${FLAGS}`);
    const status = await host.status();
    for (const line of EXPECTED) {
      assert.match(status, line);
    }
    await host.run("end");
  });

  it("run without flags keeps what /loop goal set", async () => {
    const host = await makeHost();
    await host.run(`goal ship it ${FLAGS}`);
    await host.run("run");
    const status = await host.status();
    for (const line of EXPECTED) {
      assert.match(status, line);
    }
    await host.run("end");
  });

  it("resume does not take a --max inside the check for its own", async () => {
    const host = await makeHost();
    await host.run("start ship it --max 50");
    await host.run("stop");
    await host.run('resume --check "eslint --max-warnings 0 ."');
    assert.match(await host.status(), /Iterations: 0\/50/);
    await host.run("end");
  });

  it("a new check is not scored against the old one", async () => {
    let score = 90;
    const host = await makeHost({ check: () => completedCheck(1, `SCORE: ${score}`) });
    await host.run('start ship it --check "./old.sh"');
    await host.turn("Edited a", { tools: [edit("a.ts")] });
    await host.run("stop");
    score = 10;
    await host.run('resume --check "./new.sh"');
    await host.turn("Edited b", { tools: [edit("b.ts")] });
    assert.notEqual(host.sent.at(-1)?.details.kind, "regression");
    assert.match(await host.status(), /score 10 \(best 10/);
    await host.run("end");
  });

  it("control: the same check is", async () => {
    let score = 90;
    const host = await makeHost({ check: () => completedCheck(1, `SCORE: ${score}`) });
    await host.run('start ship it --check "./old.sh"');
    await host.turn("Edited a", { tools: [edit("a.ts")] });
    await host.run("stop");
    score = 10;
    await host.run('resume --check "./old.sh"');
    await host.turn("Edited b", { tools: [edit("b.ts")] });
    assert.equal(host.sent.at(-1)?.details.kind, "regression");
    await host.run("end");
  });
});
