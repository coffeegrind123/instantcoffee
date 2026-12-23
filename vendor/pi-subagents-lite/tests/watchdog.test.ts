/**
 * An agent waiting for its helper is not stuck, however long the helper takes.
 */

import assert from "node:assert/strict";
import { describe, it } from "node:test";
import "./ts-hook.ts";

const { Watchdog } = await import("../src/agents/watchdog.ts");

const LIMIT = 1_000;

function watching(...tools: string[]) {
  let now = 0;
  const watchdog = new Watchdog(() => now);
  watchdog.start("agent");
  tools.forEach((toolName, i) => watchdog.recordActivity("agent", { type: "start", toolName, toolCallId: `${i}` }));
  return {
    end: (id: number, at: number) => {
      now = at;
      watchdog.recordActivity("agent", { type: "end", toolName: tools[id], toolCallId: `${id}` });
    },
    at: (time: number) => {
      now = time;
      return watchdog.check(LIMIT, LIMIT, () => true).get("agent");
    },
  };
}

describe("Watchdog and SubAgent", () => {
  it("control — any other tool past the limit stops the agent", () => {
    assert.equal(watching("bash").at(LIMIT).toolName, "bash");
  });

  it("a SubAgent call is neither a hung tool nor idleness", () => {
    assert.equal(watching("SubAgent").at(LIMIT * 10), undefined);
  });

  it("a tool hanging beside it is still caught", () => {
    assert.equal(watching("SubAgent", "bash").at(LIMIT).toolName, "bash");
  });

  it("the idle clock runs again once the helper has answered", () => {
    const agent = watching("SubAgent");
    agent.end(0, LIMIT * 10);
    assert.equal(agent.at(LIMIT * 11 - 1), undefined);
    assert.equal(agent.at(LIMIT * 11).kind, "idle");
  });
});
