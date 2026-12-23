import { getPiInstance, getSessionCtx, getWidget } from "../shell.js";
import { SHORT_ID_LENGTH } from "../types.js";

import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import type { AgentRecord, LiveView, SpawnConfig, ToolActivity } from "../types.js";
import type { AgentManager, SpawnOptions } from "../agents/agent-manager.js";
import { buildAgentDetails, formatResultContent } from "../agents/tool-execution.js";
import { capBackgroundResult } from "./result-cap.js";
import { describeNudgeDrop, describeNudgeHold, RECOVERY_ADVICE, type NudgeDropReason } from "./nudge-drop.js";
import { compactionInFlight } from "./compaction-lock.ts";
import { NudgeSchedule } from "./nudge-schedule.ts";

/**
 * spawn-coordinator.ts — Spawn-and-track coordination for subagents.
 *
 * Single entry point for both LLM tool and menu spawn paths.
 * Owns: Nudge system (schedule/batch/emit), background agent tracking. Live-view
 * state rides on the record (attached here at spawn) so continuations re-feed it.
 * Delegates concurrency and record lifecycle to AgentManager (peers, not ownership).
 *
 * Decision refs: D3 (forward events to live-view), D4 (stats on record only),
 * D6 (Nudge owned here), D2 (peers with AgentManager).
 */

// --- Types ---

/** Input for spawn(). Built by each caller from its own validation. */
export interface SpawnIntent extends SpawnConfig {
  type: string;
  prompt: string;
  runInBackground: boolean;
  /**
   * Parent run's interrupt signal, forwarded to the manager for foreground
   * spawns only. Background and menu-wizard spawns never carry one.
   */
  signal?: AbortSignal;
  /** Narrowed to required — all callers resolve this before spawn. */
  graceTurns: number;
}

export interface SpawnResult {
  agentId: string;
  record: AgentRecord;
}

// --- Constants ---

/** Batch delay for nudges — only emit one update per batch window (ms). */
const NUDGE_DELAY_MS = 200;

/**
 * How long to wait before asking again when somebody else is compacting (ms).
 *
 * Forge fork, seventeenth pass (AH1). Five seconds, the same number
 * `pi-loop-mode`'s `COMPACTION_WAIT_MS` uses for the same decision, and chosen
 * the same way: long enough that a real compaction is not polled a hundred
 * times, short enough that the answer it holds back is delayed rather than
 * stale. The wait cannot become a stall — `compaction-lock.ts` treats a holder
 * older than `STALE_MS` (five minutes) as absent — so the worst case is one
 * five-minute pause and then the result goes.
 */
const COMPACTION_WAIT_MS = 5_000;

/** How long to wait before asking again whether a busy parent is free, when no turn boundary says so (ms). */
const PARENT_BUSY_WAIT_MS = 5_000;

/**
 * One settlement's result, read off the record when it settled.
 *
 * Delivery can be minutes later (a compaction, a long parent turn), and by then
 * the record may have been cleared, or continued and be running again.
 */
interface SettledResult {
  agentId: string;
  type: string;
  status: string;
  text: string;
  details: Record<string, unknown>;
  outputFile?: string;
  spawnCtx?: ExtensionContext;
}

/** What `pi.sendMessage` takes. */
type ResultMessage = Parameters<ExtensionAPI["sendMessage"]>[0];

// --- SpawnCoordinator ---

export class SpawnCoordinator {
  /**
   * Who is owed a nudge and when the batch fires — `./nudge-schedule.ts`.
   *
   * Extracted in the twenty-second pass because both of its rules are about
   * ORDER and neither could be tested here: the one-shot background gate that
   * `dispose()` used to clear one statement before the settlements that needed
   * it (AM5), and the single timer whose delay was decided by whichever caller
   * happened to be first (AM6).
   */
  private nudges = new NudgeSchedule();

  /** Results not delivered yet, by agent; a continuation's replaces the earlier one. */
  private results = new Map<string, SettledResult>();

  private nudgeTimer: ReturnType<typeof setTimeout> | null = null;

  /** Set during dispose to prevent nudge emission after session replacement. */
  private disposed = false;

  /**
   * Records whose nudge is being held for somebody else's compaction (AH1).
   *
   * Only so the operator is told ONCE per record rather than every
   * `COMPACTION_WAIT_MS`. Cleared when the result is actually delivered, and by
   * `dispose()`.
   */
  private heldForCompaction = new Set<string>();

  constructor(private manager: AgentManager) {}

  /**
   * Spawn + wire tracking + (foreground) await.
   * Single entry point for LLM tool executor and menu wizard.
   */
  async spawn(pi: ExtensionAPI, ctx: ExtensionContext, intent: SpawnIntent): Promise<SpawnResult> {
    // Create live view BEFORE spawn so callbacks can close over it
    const liveView: LiveView = {
      activeTools: new Map(),
      responseText: "",
    };
    const liveViewCallbacks = this.createLiveViewCallbacks(liveView);

    // SpawnConfig fields pass through unchanged; only the intent-only fields
    // (type/prompt/runInBackground/signal) are forwarded explicitly.
    const { type, prompt, runInBackground, signal, ...config } = intent;
    const spawnOptions: SpawnOptions = {
      ...config,
      isBackground: runInBackground,
      signal,
      ...liveViewCallbacks,
    };

    const agentId = this.manager.spawn(pi, ctx, type, prompt, spawnOptions);
    const record = this.manager.getRecord(agentId)!;
    // Spawn-time state rides on the record so it survives settlement: the
    // live view is re-fed by continuations, and the ctx keeps the UI-notify
    // fallback reachable for any later nudge (continuations included).
    record.execution.liveView = liveView;
    record.execution.spawnCtx = ctx;

    // Ensure widget timer is running so it displays the new agent
    // (menu path calls this explicitly, but tool path doesn't)
    const widget = getWidget();
    if (widget) {
      widget.ensureTimer();
    }

    if (intent.runInBackground) {
      this.nudges.markBackground(agentId);
    } else {
      await record.execution.promise;
    }

    return { agentId, record };
  }

  /** Read the live view for an agent. Widget calls this. */
  liveView(id: string): LiveView | undefined {
    return this.manager.getRecord(id)?.execution.liveView;
  }

  isBackground(agentId: string): boolean {
    return this.nudges.isBackground(agentId);
  }

  /**
   * Schedule a nudge for an agent.
   * Batches with NUDGE_DELAY_MS window to coalesce rapid completions.
   */
  scheduleNudge(agentId: string): void {
    this.scheduleNudgeIn(agentId, NUDGE_DELAY_MS);
  }

  /**
   * Queue a nudge to fire after `delayMs`.
   *
   * `NUDGE_DELAY_MS` coalesces rapid completions; `COMPACTION_WAIT_MS` and
   * `PARENT_BUSY_WAIT_MS` are the re-asks after a deferral. An id put back while the
   * timer is already armed rides the existing one, which widens the batch window
   * and is the behaviour a batch wants.
   */
  private scheduleNudgeIn(agentId: string, delayMs: number): void {
    // AM6: the EARLIEST due time wins. This used to be `if (this.nudgeTimer)
    // return`, so a record held for somebody else's compaction re-armed the one
    // timer at five seconds and every delegation that settled inside that window
    // waited it out — twenty-five times its own delay, for a hold that was not
    // about it. A batch window should widen because more work arrived, not
    // because unrelated work is blocked.
    const plan = this.nudges.add(agentId, delayMs);
    if (plan.armInMs === null) return;
    if (this.nudgeTimer) clearTimeout(this.nudgeTimer);

    this.nudgeTimer = setTimeout(() => {
      this.nudgeTimer = null;
      const due = this.nudges.drain();
      if (getSessionCtx()?.isIdle?.() !== false) {
        this.deliver(due, true);
        return;
      }
      // Not into pi's queue: Esc empties it. A turn boundary delivers these
      // (onParentTurnEnd, onParentSettled); the timer covers a parent that is
      // busy without one, such as a manual compaction.
      for (const id of due) {
        this.scheduleNudgeIn(id, PARENT_BUSY_WAIT_MS);
      }
    }, plan.armInMs);
  }

  /**
   * Called by AgentManager's onComplete callback (wired at session_start).
   * Owns the completion side-effects: nudge scheduling. The live view stays
   * on the record — a settled agent can be continued and re-feeds it.
   */
  onAgentComplete(record: AgentRecord): void {
    // One-shot background gate: the first settlement of a background agent
    // nudges and consumes the set entry. Continuation settlements (ordinal
    // >= 2, written by the manager before this callback fires) nudge for both
    // spawn classes — the coordinator never observes steers itself.
    if (this.nudges.owes(record.id, record.execution.settlementCount)) {
      this.results.set(record.id, {
        agentId: record.id,
        type: record.display.type,
        status: record.lifecycle.status,
        text: formatResultContent(record),
        details: buildAgentDetails(record, { includeStats: true, includeStatus: true }),
        outputFile: record.display.outputFile,
        spawnCtx: record.execution.spawnCtx,
      });
      this.scheduleNudge(record.id);
    }
  }

  /**
   * The parent finished a turn. When it was the last one, hand over what is
   * waiting and ask pi for one more turn, inside the same run.
   *
   * Only the last: a turn that called tools is the middle of the parent's own
   * work, and a result it chose not to wait for is not urgent.
   */
  onParentTurnEnd(event: { outcome: string; toolResults: readonly unknown[] }): { continue: true } | undefined {
    if (event.outcome !== "completed" || event.toolResults.length > 0) {
      return undefined;
    }
    return this.deliver([...this.results.keys()], false) ? { continue: true } : undefined;
  }

  /**
   * The parent's run is over. After Esc the results still go into its context,
   * but do not restart what the operator just stopped.
   */
  onParentSettled(aborted: boolean): void {
    this.deliver([...this.results.keys()], !aborted);
  }

  /**
   * Tear the coordinator down at `session_shutdown`.
   *
   * Forge fork, eighteenth pass (AI1): **a queued nudge is a finished
   * delegation's only answer, and clearing the set is a drop.**
   *
   * `pendingNudges` is the batch set and `nudgeTimer` is the one timer that
   * drains it. Everything below used to be four `clear()` calls, so any id
   * sitting in that set when a session ended was discarded with nothing said —
   * not to the model, not to the operator, not to the log. That is precisely the
   * failure §11.1 (fifteenth pass) closed for the three guards INSIDE
   * `prepareResult`, under AC1's rule:
   *
   *   > A delivery that did not happen is the loudest thing this class can
   *   > report; it must not be the quietest.
   *
   * And the `session-replaced` guard at the top of `prepareResult` was
   * written for this very case — its own docstring says "`session_shutdown`, or
   * a session replaced under it" — but it can only fire for a record that
   * settles AFTER the dispose, because the ids that were already queued are
   * cleared here and their timer is cancelled. The report existed and the path
   * to it did not.
   *
   * **AH1 made the window large.** Before it, an id sat in this set for
   * `NUDGE_DELAY_MS` — 200 milliseconds. Since the seventeenth pass a nudge held
   * for somebody else's compaction is put back with `COMPACTION_WAIT_MS`, over
   * and over, for as long as the lock is held — up to `STALE_MS`, five minutes.
   * A `/loop` that delegates in the background and is stopped while a compaction
   * is running is the ordinary shape of that.
   *
   * The control is thirty lines away in the same package: `AgentManager.dispose`
   * fails its QUEUED records honestly rather than dropping them, "so the waiting
   * tool call resumes with an explicit error instead of hanging (US-9)". Same
   * teardown, same kind of pending work, opposite treatment.
   *
   * Reported before `disposed` is set, so the drop is attributed to the session
   * ending rather than to a session that was replaced under a live nudge — two
   * different sentences for two different facts (see `nudge-drop.ts`).
   */
  dispose(): void {
    if (this.nudgeTimer) {
      clearTimeout(this.nudgeTimer);
      this.nudgeTimer = null;
    }
    // AM5: `retire()` drops the BATCH and leaves the background one-shot alone.
    //
    // It used to clear `backgroundAgentIds` too, and this runs at
    // `session_shutdown` BEFORE `AgentManager.dispose()` — which is what
    // actually ends the runs. So every background delegation still running was
    // stripped of the flag that says its answer is owed, and then settled into
    // an `onAgentComplete` that scheduled nothing: no delivery, and no report of
    // one. The `session-replaced` guard below was written for exactly those
    // records ("`session_shutdown`, or a session replaced under it") and this
    // line was the reason nothing could reach it. See `./nudge-schedule.ts`.
    const undelivered = this.nudges.retire();
    this.heldForCompaction.clear();
    this.disposed = true;
    for (const agentId of undelivered) {
      this.reportDrop("session-ending", agentId);
    }
  }

  // ── Private ──

  /** Create callbacks that bridge manager events to a specific live view. */
  private createLiveViewCallbacks(view: LiveView): Pick<SpawnOptions, "onToolActivity" | "onTextDelta"> {
    return {
      onToolActivity: (activity: ToolActivity) => {
        // Forge fork, fourteenth pass: keyed by `toolCallId`, which is the id pi
        // already gives every call, not by a timestamp.
        //
        // `${toolName}_${Date.now()}` claims to identify one call and identifies
        // a millisecond: two calls to the same tool that start in the same one
        // collapse to a single entry, the second `end` finds nothing to delete,
        // and the widget shows a tool still running after it has finished — for
        // the rest of the child's run, because nothing else clears the map. pi
        // dispatches a turn's tool calls together, so same-tool-same-millisecond
        // is the ordinary case for a parallel batch rather than a rare one.
        //
        // `Watchdog.recordActivity` has keyed on `toolCallId` since it was
        // written, and carries the note this branch needs: a SYNTHETIC end event
        // (`extension-error:…`, emitted by `createAndConfigureSession`'s
        // `bindExtensions` handler) has no id, so the by-name fallback below is
        // kept for exactly that case rather than deleted.
        if (activity.type === "start") {
          view.activeTools.set(activity.toolCallId ?? `${activity.toolName}_${Date.now()}`, activity.toolName);
        } else if (activity.toolCallId) {
          view.activeTools.delete(activity.toolCallId);
        } else {
          for (const [key, name] of view.activeTools) {
            if (name === activity.toolName) {
              view.activeTools.delete(key);
              break;
            }
          }
        }
      },
      onTextDelta: (_delta: string, fullText: string) => {
        view.responseText = fullText;
      },
    };
  }

  /**
   * Say that a background result was not delivered — §11.1, closed.
   *
   * Forge fork, fifteenth pass. The three guards below are each correct: there is
   * genuinely nothing to send through, or nothing to send. Each of them also used
   * to drop a finished delegation's answer in silence, which is the one thing
   * AC1 established this class of failure must never be:
   *
   *   > A delivery that did not happen is the loudest thing this class can
   *   > report; it must not be the quietest.
   *
   * AC1 built exactly that for the `catch` around the send. The guards return
   * before the `try`, so they bypassed it. The sentences are in
   * `nudge-drop.ts`, which imports nothing and can therefore be tested; the
   * `console.warn` runs whether or not there is a UI, because
   * `noOpUIContext.notify` is `() => {}` headless.
   */
  private reportDrop(reason: NudgeDropReason, agentId: string): void {
    const result = this.results.get(agentId);
    this.results.delete(agentId);
    const drop = describeNudgeDrop(
      reason,
      agentId.slice(0, SHORT_ID_LENGTH),
      result?.type,
      // AI1: only `session-ending` reads it, and only when the operator turned
      // the transcript on — see describeNudgeDrop.
      result?.outputFile,
    );
    console.warn(`[pi-subagents-lite] ${drop.log}`);
    const ctx = result?.spawnCtx ?? getSessionCtx();
    try {
      ctx?.ui?.notify?.(drop.notice, "warning");
    } catch {
      // A session that is going away is exactly the case here; the line above is
      // the record.
    }
  }

  /**
   * Send these results to the parent; true when at least one went.
   *
   * With `triggerTurn` only the last one starts a turn, so a batch is one turn
   * and none of it is queued behind the turn its first message started.
   */
  private deliver(agentIds: readonly string[], triggerTurn: boolean): boolean {
    const ready = agentIds.flatMap((agentId) => {
      const message = this.prepareResult(agentId);
      return message ? [{ agentId, message }] : [];
    });
    let sent = false;
    ready.forEach(({ agentId, message }, index) => {
      const last = index === ready.length - 1;
      if (this.sendResult(agentId, message, triggerTurn && last)) {
        sent = true;
      }
    });
    return sent;
  }

  /** The message for one result, or undefined when it is held back or cannot go. */
  private prepareResult(agentId: string): ResultMessage | undefined {
    const result = this.results.get(agentId);
    if (!result) {
      // A turn boundary delivered it before its timer fired.
      return undefined;
    }

    // Skip if disposed — prevents stale pi usage after session replacement
    if (this.disposed) {
      this.reportDrop("session-replaced", agentId);
      return undefined;
    }

    // Read pi from shell at call time so we get a fresh reference after reload.
    if (!getPiInstance()) {
      this.reportDrop("no-runtime", agentId);
      return undefined;
    }

    // Read at call time for the same reason; the cap and both notices need it.
    const ctx = getSessionCtx();

    // Not into a compaction that is already running (AH1): pi refuses only a
    // `prompt()` then, so the message would be spent on a context about to be
    // replaced. The lock names a compaction another extension announced; pi's
    // own makes the parent busy, which the caller has already asked about.
    //
    // Held, never dropped, and bounded by the lock's five-minute staleness.
    // Above the cap on purpose: until the compaction ends, `getContextUsage()`
    // still reports the old window.
    const holder = compactionInFlight();
    if (holder) {
      if (!this.heldForCompaction.has(agentId)) {
        this.heldForCompaction.add(agentId);
        const hold = describeNudgeHold(holder.owner, agentId.slice(0, SHORT_ID_LENGTH), result.type);
        console.warn(`[pi-subagents-lite] ${hold.log}`);
        try {
          (result.spawnCtx ?? ctx)?.ui?.notify?.(hold.notice, "info");
        } catch {
          // Headless is fine; the console.warn above is the record.
        }
      }
      this.scheduleNudgeIn(agentId, COMPACTION_WAIT_MS);
      return undefined;
    }
    this.heldForCompaction.delete(agentId);

    // Forge fork: bound the result against the parent's REMAINING window
    // before it is injected. This message never passes through the
    // `tool_result` hook that compaction-guard uses to bound everything else
    // — see src/spawn/result-cap.ts for why there is no generic hook here and
    // why the numbers are imported rather than restated.
    const capped = capBackgroundResult(result.text, ctx, result.type, agentId);
    if (capped.applied && ctx?.ui?.notify) {
      try {
        ctx.ui.notify(
          `Subagent result capped ${capped.applied.originalChars} -> ${capped.applied.keptChars} chars.`,
          "info",
        );
      } catch {
        // Headless is fine; the cap still applied.
      }
    }

    return {
      customType: "subagent-result",
      content: `[Subagent "${result.type}" ${agentId.slice(0, SHORT_ID_LENGTH)} ${result.status}]\n\n${capped.text}`,
      details: result.details,
      display: true,
    };
  }

  /**
   * No `deliverAs`: pi reads it only for its queues, and nothing here is queued.
   * At a turn boundary pi appends the message once the turn is over; while idle
   * it is appended at once, or starts a turn.
   */
  private sendResult(agentId: string, message: ResultMessage, triggerTurn: boolean): boolean {
    const result = this.results.get(agentId);
    this.results.delete(agentId);
    try {
      getPiInstance().sendMessage(message, { triggerTurn });
      return true;
    } catch (error) {
      // sendMessage failed (shared runtime overwritten by subagent bindCore).
      // Fall back to UI notification using the captured spawning-session context.
      //
      // Forge fork (AC1): the reason is in the line, and `console.warn` runs
      // whether or not there is a UI. A delivery that did not happen is the
      // loudest thing this class can report; it must not be the quietest.
      const reason = error instanceof Error ? error.message : String(error);
      console.warn(`[pi-subagents-lite] could not deliver the result of ${agentId}: ${reason}`);
      try {
        result?.spawnCtx?.ui?.notify?.(
          `[Subagent "${result.type}" ${result.status}] result NOT delivered to the model (${reason}) — ${RECOVERY_ADVICE}`,
          "warning",
        );
      } catch {
        // ctx may also be stale if session was replaced
      }
      return false;
    }
  }
}
