/** The decision after a turn, rule by rule and in the order the rules win. */

import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { defaultState, type LoopState } from "../src/loop-state.ts";
import {
  decideInterrupted,
  decideNext,
  isEmptyTurn,
  NO_PROGRESS_WINDOW,
  saysGoalReady,
  type FinishedTurn,
  type NextStep,
  type TurnEvidence,
} from "../src/next-step.ts";

const TURN: FinishedTurn = {
  hasAssistant: true,
  stopReason: "stop",
  outputTokens: 50,
  contextPercent: 10,
  answer: "Moved the parser",
  emittedChars: 16,
  toolCalls: 1,
  degenerateAbort: false,
};
const running = (over: Partial<LoopState> = {}): LoopState => ({
  ...defaultState(),
  active: true,
  status: "running",
  iterationCount: 1,
  ...over,
});
/** The decision, and proof that making it changed nothing. */
function decide(turn: Partial<FinishedTurn & TurnEvidence>, over: Partial<LoopState> = {}): NextStep {
  const state = running(over);
  const before = structuredClone(state);
  const step = decideNext({ ...TURN, ...turn }, state);
  assert.deepEqual(state, before);
  return step;
}
function interrupted(turn: Partial<FinishedTurn>, over: Partial<LoopState> = {}): NextStep | undefined {
  const state = running(over);
  const before = structuredClone(state);
  const step = decideInterrupted({ ...TURN, ...turn }, state);
  assert.deepEqual(state, before);
  return step;
}
const failing = { passed: false, couldNotRun: false, regressed: false };

describe("decideInterrupted", () => {
  it("has nothing to say about a turn that completed", () => {
    assert.equal(interrupted({}), undefined);
  });

  it("ends on a soft stop whatever the turn was, and counts only a completed one", () => {
    const soft = { softStopRequested: true };
    assert.deepEqual(interrupted({}, soft), { type: "soft-stop", turnCompleted: true });
    assert.deepEqual(interrupted({ stopReason: "error" }, soft), { type: "soft-stop", turnCompleted: false });
    assert.deepEqual(interrupted({ stopReason: "aborted" }, soft), { type: "soft-stop", turnCompleted: false });
    assert.deepEqual(interrupted({ hasAssistant: false }, soft), { type: "soft-stop", turnCompleted: false });
  });

  it("tells an overflow from a provider error", () => {
    assert.equal(interrupted({ stopReason: "error", errorMessage: "prompt is too long" })?.type, "recover-context");
    assert.deepEqual(interrupted({ stopReason: "error", errorMessage: "503" }), { type: "await-provider", reason: "503" });
    assert.deepEqual(interrupted({ hasAssistant: false, stopReason: undefined, answer: "" }), {
      type: "await-provider",
      reason: "no assistant message",
    });
  });

  it("reads an empty turn on a full context as starvation, and names its kind", () => {
    const empty = { answer: "", toolCalls: 0, contextPercent: 90 };
    const silent = interrupted({ ...empty, emittedChars: 0 });
    const thinking = interrupted({ ...empty, emittedChars: 126 });
    assert.match(silent?.type === "recover-context" ? silent.reason : "", /^empty response at 90%/);
    assert.match(thinking?.type === "recover-context" ? thinking.reason : "", /^reasoning-only response at 90%.*126 chars/);
    assert.equal(interrupted({ ...empty, contextPercent: 20 }), undefined);
  });

  it("tells the loop's own abort from the operator's", () => {
    assert.equal(interrupted({ stopReason: "aborted" })?.type, "operator-abort");
    const own = interrupted({ stopReason: "aborted", degenerateAbort: true });
    assert.equal(own?.type === "intervene" && own.runAborted, true);
  });
});

describe("decideNext", () => {
  it("continues when nothing stands out", () => {
    assert.deepEqual(decide({}), { type: "continue" });
  });

  it("ends a rescue turn before judging it", () => {
    assert.deepEqual(decide({ answer: "LOOP_DONE: x" }, { rescueActive: true, untilDone: true }), { type: "rescue-over" });
  });

  it("completes until-done on the check, or on the marker when there is none", () => {
    const passed = { passed: true, couldNotRun: false, regressed: false };
    assert.deepEqual(decide({ check: passed }, { untilDone: true }), { type: "complete", by: "check" });
    assert.deepEqual(decide({ answer: "LOOP_DONE: x" }, { untilDone: true }), { type: "complete", by: "marker" });
    assert.deepEqual(decide({ check: passed }), { type: "continue" }, "endless mode has no completion");
  });

  it("never completes on the claim while a check is configured", () => {
    const claim = { answer: "LOOP_DONE: x" };
    const until = { untilDone: true, checkErrorStreak: 1, lastCheckPassed: true };
    const rejected = { type: "directive", kind: "check_failed" };
    assert.deepEqual(decide({ ...claim, check: failing }, until), rejected);
    assert.deepEqual(decide({ ...claim, check: { ...failing, couldNotRun: true } }, until), rejected);
  });

  it("pauses when the check has not run three times", () => {
    const check = { ...failing, couldNotRun: true };
    assert.deepEqual(decide({ check }, { checkErrorStreak: 3 }), { type: "pause", because: "check" });
    assert.deepEqual(decide({ check }, { checkErrorStreak: 2 }), { type: "continue" });
  });

  it("puts the cap below completion and above everything that continues", () => {
    const capped = { maxIterations: 1 };
    const pause = { type: "pause", because: "cap" };
    assert.deepEqual(decide({ answer: "LOOP_DONE: x" }, { ...capped, untilDone: true }), { type: "complete", by: "marker" });
    for (const turn of [
      {},
      { answer: "LOOP_DONE: x" },
      { answer: "LOOP_BLOCKED: x" },
      { stuckReason: "again" },
      { check: { ...failing, regressed: true } },
    ]) {
      assert.deepEqual(decide(turn, capped), pause);
    }
    assert.deepEqual(decide({ answer: "LOOP_DONE: x", check: failing }, { ...capped, untilDone: true }), pause);
  });

  it("answers a claim with its directive, or with the ladder when the turn repeated itself", () => {
    assert.deepEqual(decide({ answer: "LOOP_DONE: x" }), { type: "directive", kind: "improve" });
    assert.deepEqual(decide({ answer: "LOOP_BLOCKED: x" }), { type: "directive", kind: "unblock" });
    assert.deepEqual(decide({ answer: "LOOP_DONE: x", stuckReason: "again" }), {
      type: "intervene",
      reason: "again",
      claim: "done",
    });
    assert.deepEqual(decide({ answer: "LOOP_BLOCKED: x", stuckReason: "again" }), {
      type: "intervene",
      reason: "again",
      claim: "blocked",
    });
    assert.deepEqual(decide({ answer: "LOOP_DONE: x", stuckReason: "again", check: failing }, { untilDone: true }), {
      type: "intervene",
      reason: "again",
      claim: "check_failed",
    });
  });

  it("asks for a regression first, then for a change of approach, then for progress", () => {
    const idle = { iterationCount: NO_PROGRESS_WINDOW };
    const regressed = { ...failing, regressed: true };
    assert.deepEqual(decide({ check: regressed, stuckReason: "again" }, idle), { type: "directive", kind: "regression" });
    assert.deepEqual(decide({ stuckReason: "again" }, idle), { type: "intervene", reason: "again" });
    assert.deepEqual(decide({}, idle), { type: "directive", kind: "audit" });
    assert.deepEqual(decide({}, { ...idle, lastStateChangeIteration: 1 }), { type: "continue" });
  });
});

describe("the markers", () => {
  it("are words with a colon, inside emphasis or not", () => {
    for (const text of ["GOAL_READY: x", "**GOAL_READY**: x", "done.\n`GOAL_READY` : x"]) {
      assert.equal(saysGoalReady(text), true, text);
    }
    for (const text of ["GOAL_READY", "NOT_GOAL_READY: x", "GOAL_READYNESS: x"]) {
      assert.equal(saysGoalReady(text), false, text);
    }
  });
});

describe("isEmptyTurn", () => {
  it("needs a message with neither an answer nor a tool call", () => {
    assert.equal(isEmptyTurn({ ...TURN, answer: " ", toolCalls: 0 }), true);
    assert.equal(isEmptyTurn(TURN), false);
    assert.equal(isEmptyTurn({ ...TURN, answer: "" }), false, "a tool call is something");
    assert.equal(isEmptyTurn({ ...TURN, hasAssistant: false, answer: "", toolCalls: 0 }), false);
  });
});
