/**
 * What the loop does after a turn, decided without doing any of it.
 *
 * `decideInterrupted` reads a turn that did not run to its end; `decideNext`
 * reads one that did, together with what was measured afterwards. Both only read
 * the state, so the order of the rules below is the whole of the policy, and the
 * extension carries out whichever step comes back.
 */

import { isContextPressure } from "./context-recovery.ts";
import { MAX_CHECK_ERRORS } from "./goal-check.ts";
import type { LoopState } from "./loop-state.ts";
import { snippet } from "./repetition.ts";

/** Iterations without a change to the project before the loop asks for one. */
export const NO_PROGRESS_WINDOW = 8;

/** One agent run as `agent_end` leaves it. */
export interface FinishedTurn {
  hasAssistant: boolean;
  stopReason?: string;
  errorMessage?: string;
  outputTokens?: number;
  contextPercent: number | null;
  /** The last text the turn answered with; not always its last message, which can be reasoning only. */
  answer: string;
  /** Characters of everything the turn emitted, reasoning included. */
  emittedChars: number;
  toolCalls: number;
  /** The loop itself aborted this run, for degenerate repetition. */
  degenerateAbort: boolean;
}

/** What was measured once the turn had completed. */
export interface TurnEvidence {
  stuckReason?: string;
  /** Absent when no check is configured. */
  check?: { passed: boolean; couldNotRun: boolean; regressed: boolean };
}

export type DirectiveKind = "improve" | "unblock" | "check_failed" | "regression" | "audit";
/** A marker the turn carried although the run goes on. */
export type Claim = "done" | "blocked" | "check_failed";

export type NextStep =
  | { type: "soft-stop"; turnCompleted: boolean }
  | { type: "recover-context"; reason: string }
  | { type: "await-provider"; reason: string }
  | { type: "operator-abort" }
  | { type: "rescue-over" }
  | { type: "pause"; because: "check" | "cap" }
  | { type: "complete"; by: "check" | "marker" }
  | { type: "intervene"; reason: string; claim?: Claim; runAborted?: boolean }
  | { type: "directive"; kind: DirectiveKind }
  | { type: "continue" };

/** A marker at a word start, with the emphasis a model may put around the word but not the colon. */
function markerPattern(word: string): RegExp {
  return new RegExp(`(?<![A-Za-z0-9]_?)${word}[*_\`]*\\s*:`, "i");
}
const DONE_MARKER = markerPattern("LOOP_DONE");
const BLOCKED_MARKER = markerPattern("LOOP_BLOCKED");
const GOAL_READY_MARKER = markerPattern("GOAL_READY");

export function saysGoalReady(text: string): boolean {
  return GOAL_READY_MARKER.test(text);
}

/** No answer and nothing called. Reasoning is neither, so a turn that only thought is empty too. */
export function isEmptyTurn(turn: FinishedTurn): boolean {
  return turn.hasAssistant && !turn.answer.trim() && turn.toolCalls === 0;
}

export function iterationCapReached(state: LoopState): boolean {
  return state.maxIterations > 0 && state.iterationCount >= state.maxIterations;
}

function pressureReason(turn: FinishedTurn): string {
  if (turn.errorMessage !== undefined) {
    return turn.errorMessage;
  }
  if (!isEmptyTurn(turn) || turn.stopReason !== "stop") {
    return `stop reason ${turn.stopReason}`;
  }
  const percent = Math.round(turn.contextPercent ?? 0);
  return turn.emittedChars > 0
    ? `reasoning-only response at ${percent}% context (${turn.emittedChars} chars of thinking, no answer, no tool call)`
    : `empty response at ${percent}% context (no text, no thinking, no tool call)`;
}

/** The step after a turn that did not complete, or undefined for one that did. */
export function decideInterrupted(turn: FinishedTurn, state: LoopState): NextStep | undefined {
  const failed = !turn.hasAssistant || turn.stopReason === "error";
  if (state.softStopRequested) {
    return { type: "soft-stop", turnCompleted: !failed && turn.stopReason !== "aborted" };
  }
  // Before the error rule: an overflow arrives as an error, and waiting for a
  // provider that refuses this context would wait forever.
  if (turn.hasAssistant && isContextPressure({ ...turn, emptyResponse: isEmptyTurn(turn) })) {
    return { type: "recover-context", reason: snippet(pressureReason(turn), 140) };
  }
  if (failed) {
    return { type: "await-provider", reason: snippet(turn.errorMessage || turn.answer || "no assistant message", 140) };
  }
  if (turn.stopReason !== "aborted") {
    return undefined;
  }
  if (turn.degenerateAbort) {
    return {
      type: "intervene",
      reason: "response degenerated into repeating a sentence, word, or phrase; turn aborted mid-stream",
      runAborted: true,
    };
  }
  return { type: "operator-abort" };
}

/** The step after a turn that completed. `state` already counts it. */
export function decideNext(turn: FinishedTurn & TurnEvidence, state: LoopState): NextStep {
  const { stuckReason, check } = turn;
  if (state.rescueActive) {
    return { type: "rescue-over" };
  }
  if (check?.couldNotRun && state.checkErrorStreak >= MAX_CHECK_ERRORS) {
    return { type: "pause", because: "check" };
  }
  if (state.untilDone && check?.passed) {
    return { type: "complete", by: "check" };
  }

  const done = DONE_MARKER.test(turn.answer);
  // With a check configured the claim alone never completes the run: the check
  // just failed or could not run, or the rule above would have returned.
  if (state.untilDone && done && !check) {
    return { type: "complete", by: "marker" };
  }
  // Above the claims: every one of them continues the run.
  if (iterationCapReached(state)) {
    return { type: "pause", because: "cap" };
  }

  // A claim is not a way past the stuck ladder: endless mode asks for LOOP_DONE
  // by name, so a fixated model says it every turn.
  if (done) {
    const kind = state.untilDone ? "check_failed" : "improve";
    return stuckReason
      ? { type: "intervene", reason: stuckReason, claim: state.untilDone ? "check_failed" : "done" }
      : { type: "directive", kind };
  }
  if (BLOCKED_MARKER.test(turn.answer)) {
    return stuckReason
      ? { type: "intervene", reason: stuckReason, claim: "blocked" }
      : { type: "directive", kind: "unblock" };
  }

  if (check?.regressed) {
    return { type: "directive", kind: "regression" };
  }
  if (stuckReason) {
    return { type: "intervene", reason: stuckReason };
  }
  if (state.iterationCount - state.lastStateChangeIteration >= NO_PROGRESS_WINDOW) {
    return { type: "directive", kind: "audit" };
  }
  return { type: "continue" };
}
