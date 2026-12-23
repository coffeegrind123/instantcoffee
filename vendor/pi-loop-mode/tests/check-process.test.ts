/** The goal check as a process: nothing it started outlives its timeout, and its verdict reaches the model. */

import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";
import { describe, it } from "node:test";

import { readCheckCompletion, wrapCheckCommand } from "../src/goal-check.ts";
import { completedCheck, overflowedCheck } from "./exec-shapes.ts";
import { edit, makeHost } from "./host.ts";

/** What pi does on a timeout: SIGTERM to the bash it spawned, and to nothing else. */
async function terminated(command: string): Promise<{ stdout: string; survivors: number }> {
  const child = spawn("bash", ["-c", wrapCheckCommand(command)], { stdio: ["ignore", "pipe", "pipe"] });
  let stdout = "";
  child.stdout.on("data", (chunk) => (stdout += chunk));
  const exited = new Promise((resolve) => child.once("exit", resolve));
  await sleep(300);
  child.kill("SIGTERM");
  await exited;
  // Longer than the wrapper's own SIGTERM-to-SIGKILL grace.
  await sleep(2_500);
  const survivors = spawnSync("pgrep", ["-fx", "sleep 987[12]"], { encoding: "utf8" }).stdout.split("\n").filter(Boolean);
  for (const pid of survivors) {
    process.kill(Number(pid), "SIGKILL");
  }
  return { stdout, survivors: survivors.length };
}

describe("a check killed on its timeout", () => {
  it("takes its child processes with it", async () => {
    const { stdout, survivors } = await terminated("sleep 9871; echo unreachable");
    assert.equal(survivors, 0);
    assert.equal(readCheckCompletion(stdout).completed, true, "the marker is still printed");
  });

  it("takes one that ignores SIGTERM too", async () => {
    assert.equal((await terminated("trap '' TERM; sleep 9872; echo unreachable")).survivors, 0);
  });
});

describe("the check's output", () => {
  it("is quoted from the end, where a test runner puts the failure", async () => {
    const log = `${"   Compiling crate v0.1\n".repeat(60)}test parser ... FAILED at src/p.rs:12`;
    const host = await makeHost({ check: () => completedCheck(1, log) });
    await host.run('start ship it --until-done --check "cargo test"');
    await host.turn("LOOP_DONE: all of it", { tools: [edit("a.ts")] });
    assert.equal(host.sent.at(-1)?.details.kind, "check_failed");
    assert.match(host.sent.at(-1)?.content ?? "", /FAILED at src\/p\.rs:12/);
    await host.run("end");
  });

  it("is reported as too large when pi cut it off, not as a timeout", async () => {
    const host = await makeHost({ check: () => overflowedCheck("y\n".repeat(50)) });
    await host.run('start ship it --check "yes"');
    await host.turn("Edited a", { tools: [edit("a.ts")] });
    const notice = host.notices.find((line) => /could not run/.test(line)) ?? "";
    assert.match(notice, /too much output/);
    assert.doesNotMatch(notice, /did not finish within/);
    await host.run("end");
  });
});
