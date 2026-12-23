/**
 * The loop's memory of recent turns, and the rules that read a repeat out of it.
 *
 * One entry per TURN, not per message or per call: every rule here is about turns.
 */

import { PERSISTED_WINDOW, type LoopState, type ToolSnapshot } from "./loop-state.ts";
import {
  DEGENERATE_REPEATS,
  detectDegenerateRepetition,
  fingerprint,
  normalizeText,
  snippet,
  textSimilarity,
} from "./repetition.ts";

/** Near-duplicate threshold for consecutive assistant responses (Jaccard on word trigrams). */
const SIMILARITY_THRESHOLD = 0.8;
/** Same fingerprint seen this many times in the recent window counts as stuck. */
const REPEAT_WINDOW_COUNT = 3;
/** Turns without any tool call before a stuck intervention fires. */
const MAX_TOOLLESS_TURNS = 3;
/** Opens the narration-only verdict, so {@link isToollessVerdict} can tell which rule fired. */
const TOOLLESS_REASON_PREFIX = "no tool usage for";

/** The label a signature carries when a turn used more than one distinct tool. */
const MIXED_TOOLS = "mixed";

function pushLimited<T>(items: T[], item: T, max: number): void {
  items.push(item);
  while (items.length > max) items.shift();
}

/**
 * One turn's tool activity as a single comparable entry.
 *
 * The fingerprint covers the ordered (tool, result) pairs, so two turns match
 * only when the model made the same calls and got the same answers back — which
 * is a much stronger "stuck" signal than three identical results in a row, and
 * cannot be tripped by one turn that happened to run the same search three times.
 */
function turnToolSignature(calls: readonly ToolSnapshot[]): ToolSnapshot {
  const names = [...new Set(calls.map((call) => call.tool))];
  return {
    tool: names.length === 1 ? names[0] : MIXED_TOOLS,
    fingerprint: fingerprint(calls.map((call) => `${call.tool}:${call.fingerprint}`).join("|")),
    snippet: snippet(calls[calls.length - 1].snippet),
    isError: calls.every((call) => call.isError),
    time: Date.now(),
  };
}

/**
 * Commit ONE turn to the repetition windows: its final answer, and one signature
 * for everything it called.
 *
 * A turn with no tool calls contributes no tool entry — three narration-only
 * turns are already `MAX_TOOLLESS_TURNS`' business, and pushing three identical
 * empty signatures would report the same fact twice under a worse name.
 *
 * Returns the text it committed, or undefined when the turn had none. The caller
 * compares THAT string, so the window and the rules that read it agree.
 *
 * `answers` holds the turn's text, `texts` its text or, failing that, its
 * reasoning. The last answer wins: a turn can end on a message that only thinks
 * (pi runs one more message when a steer arrives in mid-turn), and committing
 * that thought hid four identical answers in one run and invented a repeat out
 * of four different ones in another. A turn that never answered is compared on
 * its reasoning.
 */
export function commitTurnMemory(
  state: LoopState,
  texts: readonly string[],
  calls: readonly ToolSnapshot[],
  answers: readonly string[] = [],
): string | undefined {
  const lastNonEmpty = (items: readonly string[]) => [...items].reverse().find((text) => text.trim());
  const finalText = lastNonEmpty(answers) ?? lastNonEmpty(texts);
  if (finalText) {
    // The bounds come from PERSISTED_WINDOW so the in-memory window and the one
    // that survives a restart cannot drift apart.
    pushLimited(state.lastAssistantFingerprints, fingerprint(finalText), PERSISTED_WINDOW.fingerprints);
    pushLimited(state.lastAssistantSnippets, snippet(finalText), PERSISTED_WINDOW.snippets);
    pushLimited(state.lastAssistantTexts, finalText.slice(0, PERSISTED_WINDOW.textChars), PERSISTED_WINDOW.texts);
  }
  if (calls.length > 0) {
    pushLimited(state.recentToolResults, turnToolSignature(calls), PERSISTED_WINDOW.toolResults);
  }
  return finalText;
}

/** Was this verdict the narration-only rule's? Only a tool call is evidence against that one. */
export function isToollessVerdict(reason: string): boolean {
  return reason.startsWith(TOOLLESS_REASON_PREFIX);
}

/**
 * Why this turn counts as stuck, or undefined.
 *
 * `repetitionTexts` is one entry per message, because degenerate repetition is
 * about a single response and any message of the turn can be the one.
 */
export function detectStuck(
  state: LoopState,
  lastAssistantText: string,
  repetitionTexts: string | readonly string[] = lastAssistantText,
  emptyTurn = false,
  calledTools = true,
): string | undefined {
  const prints = state.lastAssistantFingerprints;

  // An empty turn is a failed turn, not narration, so it does not wait for three
  // of them: each can cost a full output budget (a tool call cut off at the token
  // cap arrives as no content at all), and there is no text for a rule to compare.
  if (emptyTurn) {
    return "the model produced no answer and called no tool (empty turn)";
  }

  // Degenerate generation: one sentence, word, or short phrase repeated many times within a single response.
  for (const text of typeof repetitionTexts === "string" ? [repetitionTexts] : repetitionTexts) {
    const degenerate = detectDegenerateRepetition(text, DEGENERATE_REPEATS);
    if (degenerate) {
      return `response degenerated: same ${degenerate.kind} repeated ${degenerate.repeats}× ("${snippet(degenerate.unit, 60)}")`;
    }
  }

  // Narration-only loops: several turns without a single tool call.
  if (state.turnsWithoutTools >= MAX_TOOLLESS_TURNS) {
    return `${TOOLLESS_REASON_PREFIX} ${state.turnsWithoutTools} turns (narration only)`;
  }

  const lastTwo = prints.slice(-2);
  if (lastTwo.length === 2 && lastTwo[0] === lastTwo[1] && normalizeText(lastAssistantText).length > 80) {
    return "assistant repeated the same response";
  }

  const lastThree = prints.slice(-3);
  if (lastThree.length === 3 && lastThree.every((p) => p === lastThree[0]) && normalizeText(lastAssistantText).length > 0) {
    return "assistant repeated the same response three times";
  }

  // Near-duplicate responses: exact fingerprints miss slight rephrasings ("…continue with improvements on X/Y").
  const texts = state.lastAssistantTexts;
  const previousText = texts.length >= 2 ? texts[texts.length - 2] : undefined;
  if (previousText && normalizeText(lastAssistantText).length > 60) {
    // The window stores a prefix, and similarity against a prefix falls with the
    // full text's length: beyond about 1,900 characters even an identical answer
    // scored below the threshold. So both sides are cut to the same bound.
    const similarity = textSimilarity(lastAssistantText.slice(0, PERSISTED_WINDOW.textChars), previousText);
    if (similarity >= SIMILARITY_THRESHOLD) {
      return `assistant response ~${Math.round(similarity * 100)}% similar to previous`;
    }
  }

  // Alternating repetition (A-B-A-B…): same fingerprint several times in the recent window.
  // Only for a turn that said something: on one that committed no text the last
  // entry is the previous turn's, which has already been charged.
  const currentPrint = prints[prints.length - 1];
  if (
    currentPrint &&
    normalizeText(lastAssistantText).length > 0 &&
    prints.filter((p) => p === currentPrint).length >= REPEAT_WINDOW_COUNT
  ) {
    return `same response repeated ${REPEAT_WINDOW_COUNT}+ times in recent turns`;
  }

  // One entry per TURN (see commitTurnMemory): three identical entries mean the
  // model made the same calls and got the same answers back three turns running.
  const recentTools = state.recentToolResults.slice(-REPEAT_WINDOW_COUNT);
  if (
    // A turn that called nothing adds no entry, so the window is still the last verdict's.
    calledTools &&
    recentTools.length === REPEAT_WINDOW_COUNT &&
    recentTools.every((result) => result.tool === recentTools[0].tool && result.fingerprint === recentTools[0].fingerprint)
  ) {
    const label = recentTools[0].tool === MIXED_TOOLS ? "tool" : recentTools[0].tool;
    return recentTools.every((result) => result.isError)
      ? `the same ${label} calls failed the same way ${REPEAT_WINDOW_COUNT} turns running`
      : `the same ${label} calls returned the same thing ${REPEAT_WINDOW_COUNT} turns running`;
  }

  const asksQuestion = /\?\s*$/.test(lastAssistantText.trim());
  const lastSnippets = state.lastAssistantSnippets.slice(-2);
  if (asksQuestion && lastSnippets.length === 2 && lastSnippets[0] === lastSnippets[1]) {
    return "same question repeated";
  }

  return undefined;
}
