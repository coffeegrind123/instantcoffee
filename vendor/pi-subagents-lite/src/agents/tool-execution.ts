import { getStatusNote, formatStopReason } from "../status-note.js";
/**
 * tool-execution.ts — Agent tool execution handlers.
 *
 * Contains the execute callbacks registered for the Agent tool.
 * Spawn coordination, nudge scheduling, and live-view tracking have moved
 * to spawn-coordinator.ts. buildAgentDetails stays here as a pure helper.
 */

import { getAgentDir, type ExtensionContext, type ToolCallEvent } from "@earendil-works/pi-coding-agent";

import type { AgentRecord } from "../types.js";
import { SHORT_ID_LENGTH } from "../types.js";
import { ambiguousAgentIdMessage } from "./agent-id.ts";
import { resolveType, getAgentConfig, getToolNamesForType, discoverNewAgents, type TypeResolution } from "./agent-types.js";
import { getSessionContextPercent } from "./usage.js";
import { validateWorktreePath } from "../spawn/worktree-validator.js";
import { resolveSubagentTrust, createSubagentTrustDeps, untrustedProjectWarning } from "../spawn/project-trust.js";

import { isBusyRecord, isVerifyingRecord } from "./record-activity.ts";
import { parseModelKey, findModelInRegistry, parseThinkingLevel } from "../utils.js";
import { getPiInstance, getSessionCtx, getStore, getCoordinator, getManager } from "../shell.js";
import type { SpawnIntent } from "../spawn/spawn-coordinator.js";
import { resolveThinkingLevel } from "../models/thinking-resolution.ts";
import { effectiveTools, mayNest } from "../spawn/build-context.ts";

// --- Tool result helpers ---

function successResult(text: string, details?: Record<string, unknown>) {
  return { content: [{ type: "text", text }], details };
}

function errorResult(text: string, details?: Record<string, unknown>) {
  return { content: [{ type: "text", text }], isError: true as const, details };
}

/**
 * Build a details record from an AgentRecord. Always includes type and
 * description; includeStatus adds status/outputFile/stopReason, includeStats
 * adds turn/token/cost/context/compaction/model fields.
 */
export function buildAgentDetails(
  record: AgentRecord,
  opts?: { includeStats?: boolean; includeStatus?: boolean },
): Record<string, unknown> {
  const details: Record<string, unknown> = {
    type: record.display.type,
    description: record.display.description,
  };

  if (record.display.worktreePath) {
    details.worktreePath = record.display.worktreePath;
  }

  // Forge fork: whether the answer was checked, and what came back. A passing
  // check is deliberately invisible in the answer text — a passing answer must
  // not be decorated — which left no way to tell "checked and fine" from "never
  // checked", including for the operator reading a transcript. It is one field.
  if (record.verification) {
    details.verification = record.verification;
  }

  // Forge fork: what the check itself cost, when it cost anything. The judge
  // runs in a session of its own, so before this it was spent on the parent's
  // one slot and reported by nothing at all — the answer's own numbers describe
  // only the child's session. Absent when the verifier made no model call
  // (skipped, or off), which keeps "checked, cheap" distinguishable from
  // "never checked".
  if (record.stats.verifyUsage) {
    details.verifyInput = record.stats.verifyUsage.input;
    details.verifyOutput = record.stats.verifyUsage.output;
    if (record.stats.verifyUsage.cost > 0) details.verifyCost = record.stats.verifyUsage.cost;
  }

  if (opts?.includeStatus) {
    details.status = record.lifecycle.status;
    details.outputFile = record.display.outputFile;
    const stopReason = formatStopReason(record.lifecycle);
    if (stopReason) details.stopReason = stopReason;
  }

  if (opts?.includeStats) {
    const elapsedMs = record.lifecycle.completedAt ? record.lifecycle.completedAt - record.lifecycle.startedAt : 0;

    details.turnCount = record.stats.turnCount;
    details.maxTurns = record.stats.maxTurns;
    details.toolUses = record.stats.toolUses;
    details.input = record.stats.lifetimeUsage.input;
    details.output = record.stats.lifetimeUsage.output;
    details.contextPercent = getSessionContextPercent(record.execution.session);
    details.durationMs = elapsedMs;
    details.compactions = record.stats.compactionCount;
    details.modelName = record.execution.session?.model?.name ?? record.display.invocation?.modelName;
    details.modelId = record.execution.session?.model?.id ?? record.display.invocation?.modelName;
    details.thinkingLevel = record.execution.session?.thinkingLevel ?? record.display.invocation?.thinkingLevel;
    details.cost = record.stats.lifetimeUsage.cost;
  }

  return details;
}

/**
 * Result text plus status note, for display. For error status, appends the
 * recorded error message so the nudge explains the failure.
 *
 * Shared by the foreground tool result and the subagent-result nudge so both
 * callers stay in sync on the nullish default and separator handling — they
 * have diverged before. getStatusNote owns the leading separator.
 */
export function formatResultContent(record: AgentRecord): string {
  // Only the nudge path formats error-status records as text: the foreground
  // handler intercepts error status earlier and returns an errorResult instead.
  const errorNote = record.lifecycle.status === "error" && record.error ? `\n\nError: ${record.error}` : "";
  return (record.result ?? "") + errorNote + getStatusNote(record.lifecycle);
}

// --- Tool execute handlers ---

/**
 * Validate worktree_path and gate cross-repo trust, surfacing warnings via
 * ctx.ui. Errors are LLM-facing and self-correctable.
 */
async function resolveWorktree(
  ctx: ExtensionContext,
  rawWorktreePath: string | undefined,
): Promise<
  { ok: true; resolvedPath?: string; worktreeLabel?: string; projectTrusted: boolean } | { ok: false; error: string }
> {
  // Empty/whitespace → omitted: nothing to validate, nothing to gate.
  if (!rawWorktreePath || rawWorktreePath.trim() === "") {
    return { ok: true, projectTrusted: ctx.isProjectTrusted() };
  }
  try {
    const parentCwd = getSessionCtx()?.cwd ?? ctx.cwd;
    const warnings: string[] = [];
    const onWarning = (msg: string) => {
      warnings.push(msg);
    };
    const validation = await validateWorktreePath(getPiInstance(), rawWorktreePath, parentCwd, onWarning);
    if (!validation.ok) {
      for (const msg of warnings) {
        if (ctx.ui?.notify) ctx.ui.notify(`[pi-subagents-lite] ${msg}`, "warning");
      }
      return { ok: false, error: validation.error };
    }

    const resolvedPath = validation.resolvedPath!; // non-empty paths always resolve

    // Cross-repo targets are gated by pi's trust framework, same-repo ones by
    // this session's own trust. An untrusted target still spawns, with its
    // project resources ignored and a warning surfaced.
    const projectTrusted = resolveSubagentTrust({
      targetPath: resolvedPath,
      sameRepo: validation.sameRepo === true,
      parentTrusted: ctx.isProjectTrusted(),
      deps: createSubagentTrustDeps(getAgentDir(), parentCwd),
    });
    if (!projectTrusted && ctx.ui?.notify) {
      ctx.ui.notify(`[pi-subagents-lite] ${untrustedProjectWarning(resolvedPath)}`, "warning");
    }
    return {
      ok: true,
      resolvedPath,
      worktreeLabel: validation.label,
      projectTrusted,
    };
  } catch (err: unknown) {
    const msg = err instanceof Error ? err.message : String(err);
    return { ok: false, error: `worktree_path validation failed: ${msg}` };
  }
}

/**
 * Resolve a type name, rescanning the agent directories when it is not found:
 * agents added after startup, and `worktreeDir`'s own .pi/agents, become
 * resolvable on the retry.
 */
async function resolveTypeWithDiscovery(type: string, worktreeDir: string | undefined): Promise<TypeResolution> {
  const known = resolveType(type);
  if (known.kind !== "not-found") {
    return known;
  }
  await discoverNewAgents(worktreeDir, { disableDefaultAgents: getStore().agent.disableDefaultAgents });
  return resolveType(type, worktreeDir);
}

/**
 * Forge fork, fourteenth pass (AE6): one resolver, called from both ends.
 *
 * `toolCallListener` and `executeAgentTool` both have to answer "what model does
 * this spawn run on", and after AD1 made the listener's answer the one the spawn
 * obeys, the two were resolving it against different keys:
 *
 *   the listener  `input.agent` verbatim — the name the MODEL typed — against
 *                 the registry as it stands when the tool call is announced.
 *   the tool      `resolveTypeWithDiscovery(...)` — the CANONICAL registered
 *                 name, after a filesystem re-scan that can register agents the
 *                 listener could not see.
 *
 * Both differences are reachable and both were measured (see
 * `context/testing/probes/r2-the-name-the-override-is-keyed-on.mjs`):
 *
 *   · `resolveType` is deliberately case-insensitive, so `agent: "explore"`
 *     spawns the registered `Explore` — but `resolveModel` looks its per-type
 *     override up as `config.agent["explore"]` and `sessionOverrides["explore"]`,
 *     and `/agents` → models writes those keys from `getAllTypes()`, i.e. under
 *     `Explore`. So an operator's pin was silently skipped for a spawn that
 *     differed from the menu only in case — and `renderAgentToolCall` printed the
 *     unpinned model beside the call, so the display agreed with the miss.
 *   · An agent that only becomes resolvable on the discovery retry — one added to
 *     the filesystem after startup, or living in a worktree's `.pi/agents/`,
 *     which is the case that retry exists for — has no config at listener time.
 *     `resolveModel` then falls past its frontmatter rung to `parentModelId`,
 *     the tool honours that, and `agent-runner`'s own
 *     `options.model ?? findModelInRegistry(agentConfig?.model, …)` fallback
 *     cannot rescue it because the tool always supplies the left side. That is
 *     AD1's damage exactly — the child on the parent's model, holding the
 *     parent's concurrency slot — restored for one class of agent.
 *
 * So the question has one implementation, it takes the type it is asked about,
 * and the caller is responsible for asking about the right one. The listener
 * canonicalises what it can; the tool asks again with what discovery found.
 */
function canonicalAgentType(requested: string): string | undefined {
  const resolution = resolveType(requested);
  return resolution.kind === "resolved" ? resolution.key : undefined;
}

function parentModelKey(ctx: ExtensionContext): string {
  return ctx.model ? `${ctx.model.provider}/${ctx.model.id}` : "";
}

/** The six-level precedence, for one canonical type. See canonicalAgentType. */
function resolveSpawnModel(canonicalType: string, ctx: ExtensionContext, worktreeDir?: string): string {
  return getStore().modelFor(canonicalType, parentModelKey(ctx), getAgentConfig(canonicalType, worktreeDir));
}

/**
 * The explicit thinking level for one canonical type: its frontmatter, with
 * `parent` resolved against the caller's session. defaultThinking is NOT folded
 * in: this value is passed to pi as the explicit level, which would shadow pi's
 * per-model one. The runner resolves per-model and defaultThinking below it.
 */
function resolveSpawnThinking(canonicalType: string, ctx: ExtensionContext, worktreeDir?: string) {
  return resolveThinkingLevel({
    frontmatter: getAgentConfig(canonicalType, worktreeDir)?.thinkingLevel,
    parentLevel: ctx.thinkingLevel,
  });
}

type SharedIntent = Omit<SpawnIntent, "projectTrusted" | "runInBackground" | "signal" | "depth">;

/**
 * Everything a delegation decides about the agent itself, for both tools: the
 * type, and the model, thinking and limits that follow from it. `worktreeDir`
 * is the trusted directory whose own agent types may be named.
 */
async function resolveSpawnIntent(
  ctx: ExtensionContext,
  params: Record<string, unknown>,
  worktreeDir: string | undefined,
): Promise<{ ok: true; intent: SharedIntent } | { ok: false; error: string }> {
  const type = (params.agent as string) || "general-purpose";
  const resolution = await resolveTypeWithDiscovery(type, worktreeDir);
  if (resolution.kind === "ambiguous") {
    // Two or more registered types differ only by case — never a silent pick.
    const candidates = resolution.candidates.join(", ");
    return {
      ok: false,
      error: `Ambiguous agent type: ${type}. Candidates: ${candidates}. Use the exact registered name.`,
    };
  }
  if (resolution.kind === "not-found") {
    return { ok: false, error: `Unknown agent type: ${type}` };
  }
  const resolvedType = resolution.key;
  const agentConfig = getAgentConfig(resolvedType, worktreeDir);

  // `hidden` means not offered AND not callable here. The parameter is a plain
  // string, so the model can name a type it was never offered; the internal
  // callers (the judge, the /agents wizard) do not come through this function.
  if (agentConfig?.hidden === true) {
    return { ok: false, error: `Unknown agent type: ${type}` };
  }

  // `toolCallListener` writes model and thinking onto the arguments pi hands to
  // this call. They are the answer only while they are about the type being
  // spawned: the listener cannot see a type that the discovery above found.
  const listenerResolvedThisType = params._resolvedAgent === resolvedType;
  const modelSpec = listenerResolvedThisType
    ? (params.model as string | undefined)
    : resolveSpawnModel(resolvedType, ctx, worktreeDir);
  // The parent's own model needs no lookup. Any other one that is not found is
  // an error, not a fallback: the parent's model may be the one local slot the
  // override exists to keep children off.
  const inheritsModel = !modelSpec || modelSpec === parentModelKey(ctx);
  const model = inheritsModel ? ctx.model : findModelInRegistry(modelSpec, ctx.modelRegistry, undefined);
  if (!inheritsModel && !model) {
    return { ok: false, error: `Model not found for agent type ${resolvedType}: ${modelSpec}` };
  }

  // Per-model thinking and the operator's default are resolved by the runner.
  const thinkingLevel = listenerResolvedThisType
    ? (parseThinkingLevel(params.thinking as string | undefined) ?? resolveSpawnThinking(resolvedType, ctx, worktreeDir))
    : resolveSpawnThinking(resolvedType, ctx, worktreeDir);
  const maxTurns = agentConfig?.maxTurns ?? getStore().agent.defaultMaxTurns;
  const prompt = params.prompt as string;

  return {
    ok: true,
    intent: {
      type: resolvedType,
      prompt,
      description:
        (params.description as string | undefined) || prompt.split("\n")[0].slice(0, 80) || prompt.slice(0, 80),
      model,
      modelKey: model ? `${model.provider}/${model.id}` : undefined,
      maxTurns,
      maxTokens: agentConfig?.maxTokens,
      thinkingLevel,
      graceTurns: getStore().agent.graceTurns,
      invocation: { modelName: model?.id, thinkingLevel, maxTurns },
    },
  };
}

/** What a caller that waited for its agent gets back. */
function foregroundResult(record: AgentRecord) {
  const details = buildAgentDetails(record, { includeStats: true, includeStatus: true });
  if (record.lifecycle.status === "error") {
    return errorResult(`Agent failed: ${record.error || "unknown error"}`, details);
  }
  return successResult(formatResultContent(record), details);
}

export async function executeAgentTool(
  _toolCallId: string,
  params: Record<string, unknown>,
  signal: AbortSignal | undefined,
  _onUpdate: ((update: any) => void) | undefined,
  ctx: ExtensionContext,
): Promise<any> {
  const target = await resolveWorktree(ctx, params.worktree_path as string | undefined);
  if (!target.ok) {
    return errorResult(target.error);
  }

  // An untrusted target's own agent types stay hidden.
  const spawn = await resolveSpawnIntent(ctx, params, target.projectTrusted ? target.resolvedPath : undefined);
  if (!spawn.ok) {
    return errorResult(spawn.error);
  }

  // Background spawns (explicit or forceBackground) never bind to the parent
  // run's interrupt signal — only foreground spawns can be interrupted.
  const isBackground = Boolean(params.run_in_background) || getStore().agent.forceBackground;

  const { agentId, record } = await getCoordinator()!.spawn(getPiInstance(), ctx, {
    ...spawn.intent,
    worktreePath: target.resolvedPath,
    worktreeLabel: target.worktreeLabel,
    projectTrusted: target.projectTrusted,
    runInBackground: isBackground,
    signal: isBackground ? undefined : signal,
  });

  if (!isBackground) {
    return foregroundResult(record);
  }

  const suffix = `Success! You delegated to an agent. A notification will arrive when done - USER: do not poll, don't check status and don't duplicate the delegated work!\n\nAgent ID: ${agentId}`;
  const label = record.lifecycle.status === "queued" ? "Agent queued" : "Agent running";
  // Said in the details rather than left for the renderer to infer from the
  // text, or a spawn that has only started draws the tick of a finished one.
  return successResult(`[${label}] ${suffix}`, { ...buildAgentDetails(record), background: true });
}

// --- SubAgent: a subagent's own delegation (Forge fork) ---

/**
 * Execute a child's `SubAgent` call: one level down, in the foreground.
 *
 * Registered only in a child whose depth is below SUBAGENT_MAX_DEPTH (index.ts,
 * build-context.ts). Foreground because a background result is delivered to
 * the process-wide pi instance — the operator's session, not this child — and
 * because pi already runs one turn's tool calls in parallel, so a child that
 * delegates several items at once still gets them concurrently. The caller's
 * `signal` binds the grandchild to the child's run: stopping the child stops
 * it. The grandchild runs in the child's cwd (a worktree child's worktree), on
 * the model and thinking the store resolves for its type, in the depth+1 pool.
 */
export async function executeNestedAgentTool(
  callerDepth: number,
  callerType: string,
  callerId: string | undefined,
  params: Record<string, unknown>,
  signal: AbortSignal | undefined,
  ctx: ExtensionContext,
): Promise<any> {
  const coordinator = getCoordinator();
  if (!coordinator) {
    return errorResult("SubAgent is unavailable: the operator's session has no subagent coordinator.");
  }

  if (!params.prompt) {
    return errorResult("SubAgent needs a prompt.");
  }

  // The child's own directory: a worktree child may name that worktree's types.
  const worktreeDir = ctx.isProjectTrusted() ? ctx.cwd : undefined;
  const spawn = await resolveSpawnIntent(ctx, params, worktreeDir);
  if (!spawn.ok) {
    return errorResult(spawn.error);
  }
  const { intent } = spawn;

  if (
    !mayNest(
      effectiveTools(getAgentConfig(callerType, ctx.cwd)?.tools, getToolNamesForType(callerType, ctx.cwd)),
      effectiveTools(getAgentConfig(intent.type, worktreeDir)?.tools, getToolNamesForType(intent.type, worktreeDir)),
    )
  ) {
    return errorResult(
      `A read-only ${callerType} may only spawn read-only agent types; ${intent.type} can edit files.`,
    );
  }

  // Marked as a helper of its caller in every listing (widget, AgentStatus,
  // completion cards) — all of them read the description.
  const caller = callerId ? `[${callerId.slice(0, SHORT_ID_LENGTH)}] ` : "";
  const { record } = await coordinator.spawn(getPiInstance(), ctx, {
    ...intent,
    description: `\u21b3 ${caller}${intent.description}`,
    projectTrusted: ctx.isProjectTrusted(),
    runInBackground: false,
    signal,
    depth: callerDepth + 1,
  });
  return foregroundResult(record);
}

// --- Running agents list helper (used by executeStopAgentTool) ---

/**
 * Build a compact list of agents that are still busy.
 * Format: "short_id (type), short_id (type)" — one line, easy for LLM to parse.
 *
 * Forge fork, thirteenth pass (AD2): `isBusyRecord`, not a status test. A record
 * whose VERIFIER is still running has a terminal `lifecycle.status` — the
 * settlement chain classifies the child's run and only then awaits
 * `runVerification` — so a status filter drops the one agent that is holding the
 * llama slot. `record-activity.ts` exists so this question has one answer; this
 * was its fourth reader and the one that still had its own.
 */
function formatRunningAgents(): string {
  const agents = getManager()!.listAgents().filter(isBusyRecord);

  if (agents.length === 0) return "none";

  return agents.map((a) => `${a.id.slice(0, SHORT_ID_LENGTH)} (${a.display.type})`).join(", ");
}

// --- StopAgent execute handler ---

export async function executeStopAgentTool(
  _toolCallId: string,
  params: Record<string, unknown>,
  _signal: AbortSignal | undefined,
  _onUpdate: ((update: any) => void) | undefined,
  _ctx: ExtensionContext,
): Promise<any> {
  const requestedId = params.agent_id as string | undefined;

  if (!requestedId) {
    return errorResult("agent_id is required");
  }

  // Forge fork, twenty-fourth pass (AO1). Not `getRecord(requestedId)`, which is
  // an exact `Map` lookup on the full seventeen-character id — while every
  // model-facing surface in this package publishes the first eight, including
  // the "Running agents:" list in the refusal below. The model was handed a
  // spelling this call rejected, and told to try again with it. See
  // `agent-id.ts` for the ladder, which is `resolveType`'s one field over.
  const resolution = getManager()!.resolveId(requestedId);

  if (resolution.kind === "ambiguous") {
    return errorResult(ambiguousAgentIdMessage(requestedId, resolution.candidates, SHORT_ID_LENGTH));
  }
  if (resolution.kind === "not-found") {
    return errorResult(`Agent ${requestedId} not found. Running agents: ${formatRunningAgents()}`);
  }

  const agentId = resolution.id;
  const record = getManager()!.getRecord(agentId)!;

  // Forge fork, thirteenth pass (AD2): a record whose ANSWER is still being
  // checked is stoppable, and this precondition was what made it unreachable.
  //
  // T5 was closed in `AgentManager.stopAgent()`, which tests `isVerifyingRecord`
  // before it tests `status === "running"`, and its comment says the fix is for
  // "the operator's Esc, for `StopAgent`, and for anything else that asked". It
  // was not for `StopAgent`: this function has its own status guard one layer up
  // and returns on it, so the manager was never asked. Meanwhile the model was
  // told the agent was "already completed" while a judge and up to three repairs
  // held the single llama slot its own next call was queued behind — and the
  // answer it was waiting for had not been decided yet.
  //
  // `isBusyRecord` is the same predicate the widget and the `/agents` menu use
  // (`record-activity.ts`), and the sentence names which run is being stopped,
  // for the same reason the menu's label does: the child's own run really has
  // finished, and "Stopped agent X" alone would be a claim about that one.
  //
  // Measured: `context/testing/probes/q2-the-stop-the-tool-cannot-reach.mjs`.
  // AO1: the SHORT id here too. Every sentence this tool writes now names an
  // agent in the one spelling every other surface publishes and this call
  // accepts — a reply that identifies a record in a form the next call rejects
  // is what the finding was.
  const shortId = agentId.slice(0, SHORT_ID_LENGTH);

  if (!isBusyRecord(record)) {
    return successResult(
      `Agent ${shortId} is already ${record.lifecycle.status}. Running agents: ${formatRunningAgents()}`,
    );
  }

  const verifying = isVerifyingRecord(record);

  if (getManager()!.abort(agentId, "agent")) {
    return successResult(
      verifying
        ? `Stopped the answer check on agent ${shortId}. Its own run had already finished; the answer goes back unchecked.`
        : `Stopped agent ${shortId}`,
    );
  }

  return errorResult(`Failed to stop agent ${shortId}`);
}

// --- Tool_call listener — inject model into Agent tool calls ---

export async function toolCallListener(event: ToolCallEvent, ctx: ExtensionContext): Promise<void> {
  if (event.toolName !== "Agent") return;

  const input = event.input;
  const requestedType = (input.agent as string | undefined) ?? "general-purpose";

  // Forge fork, fourteenth pass (AE6): the CANONICAL registered name, not the
  // one the model typed.
  //
  // `resolveModel` looks a per-type override up as `config.agent[type]` and
  // `sessionOverrides[type]`, and `/agents` → models writes both from
  // `getAllTypes()` — the canonical names. `resolveType` is deliberately
  // case-insensitive, so `agent: "explore"` is a perfectly good spawn of
  // `Explore` whose operator pin this used to miss, silently, while
  // `renderAgentToolCall` printed the unpinned model beside the call.
  //
  // `undefined` when the name resolves to nothing — a worktree-local agent, or
  // one added to the filesystem since startup. Nothing is injected then, and the
  // stamp below says so, because `executeAgentTool` retries the resolution after
  // a discovery scan and is the only one of the two that can answer.
  const canonicalType = canonicalAgentType(requestedType);
  if (!canonicalType) return;

  // The key everything below was resolved against. `executeAgentTool` reads the
  // injected values only while this still names the type it is spawning.
  input._resolvedAgent = canonicalType;

  const effectiveModel = resolveSpawnModel(canonicalType, ctx);

  if (effectiveModel) {
    input.model = effectiveModel;
    // Always inject _modelOverride for renderCall
    const parsed = parseModelKey(effectiveModel);
    if (parsed) {
      input._modelOverride = parsed.modelId;
    }
  }

  // Inject thinking if not explicitly passed: the agent's frontmatter only.
  if (input.thinking === undefined) {
    input.thinking = resolveSpawnThinking(canonicalType, ctx);
  }
}
