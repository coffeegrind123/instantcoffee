/**
 * agent-types.ts — Unified agent type registry.
 *
 * Merges embedded default agents with user-defined agents from .md files
 * (user, shared, and project dirs). Precedence: default < user < shared < project.
 * Hidden agents are kept registered but excluded from spawning.
 */

import path from "node:path";
import { scanAgentFilesInDir, mergeAgents } from "./agent-discovery.js";
import { declaredRegisteredTools } from "./declared-resources.ts";
import { DEFAULT_AGENTS } from "./default-agents.js";
import type { AgentConfig } from "./types.js";

/**
 * All pi built-in tool names for validation/warning suppression.
 *
 * This set contains ALL built-in tools (including grep, find, ls)
 * and is used ONLY for name recognition in agent configs.
 * For the default active set, see DEFAULT_ACTIVE_TOOL_NAMES.
 */
export const BUILTIN_TOOL_NAMES: readonly string[] = ["read", "bash", "edit", "write", "grep", "find", "ls"];

/**
 * Pi's default active session tools, mirroring pi sdk.ts exactly.
 *
 * This is the registered-tools fallback for agent types without explicit
 * tool config. grep/find/ls are NOT included: they activate only when an
 * agent config whitelists them.
 */
export const DEFAULT_ACTIVE_TOOL_NAMES: readonly string[] = ["read", "bash", "edit", "write"];

const agents = new Map<string, AgentConfig>();

/**
 * Types from a worktree_path target's own `.pi/agents`, keyed by that
 * directory. Apart from `agents`, because two repos may each have a `reviewer`
 * and neither one's may answer for the other or for the operator's project.
 */
const worktreeAgents = new Map<string, Map<string, AgentConfig>>();

/**
 * Directories to scan for agent .md files at startup and on-demand.
 * Set by setAgentScanDirs() during session_start.
 */
let userAgentDir = "";
let projectAgentDir = "";
let sharedAgentDir = "";

export interface RegisterAgentsOptions {
  /** When true, skip built-in DEFAULT_AGENTS. */
  disableDefaultAgents?: boolean;
}

/** Register agents: defaults overlaid by user agents; hidden agents stay registered but unspawnable. */
export function registerAgents(userAgents: Map<string, AgentConfig>, options?: RegisterAgentsOptions): void {
  agents.clear();
  worktreeAgents.clear();

  if (!options?.disableDefaultAgents) {
    for (const [name, config] of DEFAULT_AGENTS) {
      agents.set(name, config);
    }
  }

  for (const [name, config] of userAgents) {
    agents.set(name, config);
  }
}

/** Set scan dirs for on-demand discovery; called during session_start. */
export function setAgentScanDirs(userDir: string, projectDir: string, sharedDir?: string): void {
  userAgentDir = userDir;
  projectAgentDir = projectDir;
  sharedAgentDir = sharedDir ?? "";
}

export async function scanAndMerge(options?: { disableDefaultAgents?: boolean }): Promise<Map<string, AgentConfig>> {
  // Forge fork: a launcher mode's own agent types (tests/mode-agents.test.ts).
  // Merged after the user's so they outrank them, before shared/project so a
  // repo's own definition still wins. Unset in every mode that does not name one.
  const modeAgentDir = process.env.SUBAGENT_MODE_AGENTS_DIR ?? "";
  const [userAgents, modeAgents, sharedAgents, projectAgents] = await Promise.all([
    scanAgentFilesInDir(userAgentDir, "user"),
    scanAgentFilesInDir(modeAgentDir, "user"),
    scanAgentFilesInDir(sharedAgentDir, "project"),
    scanAgentFilesInDir(projectAgentDir, "project"),
  ]);
  const defaults = options?.disableDefaultAgents ? new Map<string, AgentConfig>() : DEFAULT_AGENTS;
  return mergeAgents(defaults, [...userAgents, ...modeAgents], sharedAgents, projectAgents);
}
/**
 * Register agents added since startup, and rescan a worktree's own types.
 * @param worktreeDir - The worktree itself; its `.pi/agents` types are
 *   resolvable only with this directory as the scope.
 */
export async function discoverNewAgents(
  worktreeDir: string | undefined,
  options: { disableDefaultAgents: boolean },
): Promise<void> {
  const merged = await scanAndMerge(options);

  for (const [name, config] of merged) {
    if (!agents.has(name)) {
      agents.set(name, config);
    }
  }

  if (worktreeDir) {
    const own = await scanAgentFilesInDir(path.join(worktreeDir, ".pi", "agents"), "project");
    worktreeAgents.set(worktreeDir, mergeAgents(new Map(), [], [], own));
  }
}

/**
 * Result of resolving a type name against the registry.
 *
 * - resolved: the requested name is a registered name (exact) or a single
 *   registered name matches case-insensitively; key is the canonical name.
 * - ambiguous: two or more registered names differ only by case; candidates in
 *   registry order. Never a silent pick (US-2).
 * - not-found: no registered name matches, even after case folding.
 *
 * Registered names are the only resolution surface: displayName is display-only
 * (no synonym matching, per the case-folding-only constraint). Hidden agents
 * participate like any registered type here, because the internal callers that
 * need them — the verifier's judge via `getAgentConfig("__verifier")`, the
 * /agents wizard — go through this function. The MODEL-facing surface is
 * separately closed: `executeAgentTool` refuses a resolved type whose config is
 * `hidden`, so "not offered" and "not callable by the model" are the same thing.
 */
export type TypeResolution =
  { kind: "resolved"; key: string } | { kind: "ambiguous"; candidates: string[] } | { kind: "not-found" };

/**
 * Resolve a type name: the exact registered name wins, then a single
 * case-insensitive match; otherwise ambiguous or not-found. `worktreeDir` adds
 * that worktree's own types, behind the registered ones.
 */
export function resolveType(name: string, worktreeDir?: string): TypeResolution {
  const registered = resolveIn(agents, name);
  if (registered.kind !== "not-found" || !worktreeDir) {
    return registered;
  }
  return resolveIn(worktreeAgents.get(worktreeDir) ?? new Map(), name);
}

function resolveIn(registry: Map<string, AgentConfig>, name: string): TypeResolution {
  if (!name) {
    return { kind: "not-found" };
  }
  if (registry.has(name)) {
    return { kind: "resolved", key: name };
  }
  const lower = name.toLowerCase();
  const candidates: string[] = [];
  for (const key of registry.keys()) {
    if (key.toLowerCase() === lower) candidates.push(key);
  }
  if (candidates.length === 1) return { kind: "resolved", key: candidates[0] };
  if (candidates.length > 1) return { kind: "ambiguous", candidates };
  return { kind: "not-found" };
}

/** Get the agent config for a type (case-insensitive). */
export function getAgentConfig(name: string, worktreeDir?: string): AgentConfig | undefined {
  const resolution = resolveType(name, worktreeDir);
  if (resolution.kind !== "resolved") {
    return undefined;
  }
  return agents.get(resolution.key) ?? worktreeAgents.get(worktreeDir ?? "")?.get(resolution.key);
}

/** Get all visible type names (for spawning and tool descriptions). */
export function getAvailableTypes(worktreeDir?: string): string[] {
  const all = new Map([...(worktreeAgents.get(worktreeDir ?? "") ?? []), ...agents]);
  return [...all].filter(([_, config]) => config.hidden !== true).map(([name]) => name);
}

/** Get all type names including hidden (for UI listing). */
export function getAllTypes(): string[] {
  return [...agents.keys()];
}

/** Names of tools that subagents must NOT inherit (no sub-subagent policy, ADR 0001). */
export const EXCLUDED_TOOL_NAMES = ["Agent"];

function resolveToolEntries(
  entries: string[],
  extToolMap: Map<string, string[]> | undefined,
  notify?: (msg: string) => void,
): Set<string> {
  const resolved = new Set<string>();

  for (const entry of entries) {
    const slashIdx = entry.indexOf("/");
    if (slashIdx !== -1) {
      // ext/* or ext/tool syntax
      const extName = entry.slice(0, slashIdx);
      const toolPart = entry.slice(slashIdx + 1);
      if (toolPart === "*") {
        const extTools = extToolMap?.get(extName);
        if (extTools && extTools.length > 0) {
          for (const t of extTools) resolved.add(t);
        } else {
          notify?.(`extension "${extName}" is not loaded, "${entry}" will have no effect`);
        }
      } else {
        // ext/tool syntax: e.g. "tavily/web_search"
        resolved.add(toolPart);
      }
    } else {
      // Bare tool name
      resolved.add(entry);
    }
  }

  return resolved;
}

/**
 * Resolve the visible tool set for an agent type from its config.
 *
 * Single owner of tool visibility policy. Handles:
 *   - `tools: true` → all active tools (minus excluded)
 *   - `tools: string[]` → allowlist (minus excluded, with ext/* expansion)
 *   - `tools: false` → no tools
 *   - `tools: undefined` + `excludeTools` → denylist (minus excluded, with ext/* expansion)
 *   - `tools: undefined` → all active tools (minus EXCLUDED_TOOL_NAMES if any are present)
 *
 * `tools` and `excludeTools` are mutually exclusive. If both set, `tools` wins.
 *
 * Returns null when no filtering is needed, otherwise the filtered tool list.
 */
export function resolveVisibleTools(opts: {
  activeTools: string[];
  tools?: true | string[] | false;
  /** `true` means "exclude every tool" — the `all`/`true` spelling of `exclude_tools:`. */
  excludeTools?: true | string[];
  extToolMap?: Map<string, string[]>;
  notify?: (msg: string) => void;
}): string[] | null {
  const { activeTools, tools, excludeTools, extToolMap, notify } = opts;

  // Blacklist mode: excludeTools set and tools not set as whitelist
  if (excludeTools && !Array.isArray(tools)) {
    // `exclude_tools: all` — the same thing `tools: false` says, spelled the
    // other way round. Representable so the four words mean the same on every
    // resource key; see parseExcludeList.
    if (excludeTools === true) return [];
    const excludeSet = resolveToolEntries(excludeTools, extToolMap, notify);
    const filtered = activeTools.filter((t) => !EXCLUDED_TOOL_NAMES.includes(t) && !excludeSet.has(t));
    return filtered.length !== activeTools.length ? filtered : null;
  }

  if (Array.isArray(tools)) {
    const allBuiltinSet = new Set(BUILTIN_TOOL_NAMES);
    const allowedTools = resolveToolEntries(tools, extToolMap, notify);

    for (const entry of tools) {
      const slashIdx = entry.indexOf("/");
      if (slashIdx === -1 && !allBuiltinSet.has(entry)) {
        // Bare name, not a known built-in — check if it's an extension tool
        let foundInExt = false;
        for (const [, extToolNames] of extToolMap ?? []) {
          if (extToolNames.includes(entry)) {
            foundInExt = true;
            break;
          }
        }
        if (!foundInExt) {
          notify?.(`tool "${entry}" not found in any loaded extension`);
        }
      }
    }

    const visibleSet = new Set<string>();
    for (const t of activeTools) {
      if (EXCLUDED_TOOL_NAMES.includes(t)) continue;
      if (allowedTools.has(t)) {
        visibleSet.add(t);
      }
    }

    if (extToolMap) {
      for (const [extName, extTools] of extToolMap) {
        const hasAny = extTools.some((t) => allowedTools.has(t));
        if (!hasAny) {
          notify?.(`extension "${extName}" is loaded but none of its tools are in tools: [${tools.join(", ")}]`);
        }
      }
    }

    return [...visibleSet];
  }

  if (tools === false) {
    return [];
  }

  // tools: true or undefined — all tools visible (except excluded)
  const hasExcluded = activeTools.some((t) => EXCLUDED_TOOL_NAMES.includes(t));
  if (!hasExcluded) return null;
  return activeTools.filter((t) => !EXCLUDED_TOOL_NAMES.includes(t));
}

/**
 * Resolve the concrete tool names that may enter the session's tool registry.
 *
 * Pi's createAgentSession treats `tools` as an allowlist gate: any tool not
 * listed is filtered out of the registry AND the active set, so a whitelist of
 * built-in names alone silently drops every extension tool. This expands the
 * agent's tool config into concrete names (builtins + referenced extension
 * tools) so pi registers them. Final visibility is still owned by
 * resolveVisibleTools; this only seeds the registry gate.
 */
export function resolveSessionAllowedTools(opts: {
  registeredTools: string[];
  tools?: true | string[] | false;
  extToolMap?: Map<string, string[]>;
}): string[] {
  if (opts.tools === false) return [];

  // tools is a whitelist: the gate is exactly its expansion. Builtins and
  // extension tools are gated alike (a builtin not listed is NOT registered),
  // and raw wildcard entries ("tavily/*") never leak as bogus allowedToolNames.
  // registeredTools is not a base here.
  if (Array.isArray(opts.tools)) {
    return [...resolveToolEntries(opts.tools, opts.extToolMap)].filter((t) => !EXCLUDED_TOOL_NAMES.includes(t));
  }

  // No whitelist (true | undefined): register everything available so
  // resolveVisibleTools can select freely.
  const extTools = opts.extToolMap ? [...opts.extToolMap.values()].flat() : [];
  const names = new Set(opts.registeredTools);
  for (const t of extTools) {
    if (!EXCLUDED_TOOL_NAMES.includes(t)) names.add(t);
  }
  return [...names];
}

/**
 * What pi must never register in the session, late arrivals included.
 *
 * resolveVisibleTools filters the active set once, but pi re-activates every
 * allowlisted tool each time an extension registers one afterwards, which its
 * MCP extension does on connect. So an exclusion has to be pi's own.
 */
export function resolveSessionExcludedTools(opts: {
  tools?: true | string[] | false;
  excludeTools?: true | string[];
  extToolMap?: Map<string, string[]>;
}): string[] {
  if (Array.isArray(opts.tools) || !opts.excludeTools) {
    return [...EXCLUDED_TOOL_NAMES];
  }
  if (opts.excludeTools === true) {
    return ["*"];
  }
  return [...EXCLUDED_TOOL_NAMES, ...resolveToolEntries(opts.excludeTools, opts.extToolMap)];
}

/**
 * Registered-tool list for a type: the config's registeredTools, or the
 * default active set when the config declares none. Type resolution is
 * case-insensitive.
 *
 * Forge fork: the test was `config?.registeredTools?.length ? … : defaults`, and
 * `[].length` is 0, so an agent that explicitly declared an EMPTY allowlist got
 * `["read", "bash", "edit", "write"]` — the opposite of what the line says.
 * `__verifier` declares `registeredTools: []` and was saved only by `tools:
 * false`, which `resolveSessionAllowedTools` and `resolveVisibleTools` both
 * honour first; the declaration everyone reads as load-bearing was inert, and
 * loosening `tools` for any reason would have handed it four tools back with no
 * warning.
 *
 * The rule itself lives in `declared-resources.ts` with the other two
 * "which declaration governs a spawn" rules, because that module imports nothing
 * and can therefore be tested — this one cannot, since it pulls in
 * `agent-discovery.js` through a specifier plain node will not resolve.
 */
export function getToolNamesForType(type: string, worktreeDir?: string): string[] {
  return declaredRegisteredTools(getAgentConfig(type, worktreeDir)) ?? [...DEFAULT_ACTIVE_TOOL_NAMES];
}

export interface ResolvedAgentConfig {
  displayName: string;
  description: string;
  registeredTools: string[];
  /** Controls tool schema visibility. true = all, string[] = listed, false = none. */
  tools?: true | string[] | false;
  extensions: true | string[] | false;
  skills: true | string[] | false;
}

/**
 * Apply global implicit defaults to skills/extensions.
 * undefined means "not explicitly set" → resolve from global default.
 * Concrete values (true, false, string[]) pass through unchanged.
 */
function applyGlobalDefaults(
  skills: true | string[] | false | undefined,
  extensions: true | string[] | false | undefined,
  loadSkillsImplicitly: boolean,
  loadExtensionsImplicitly: boolean,
): { skills: true | string[] | false; extensions: true | string[] | false } {
  return {
    skills: skills === undefined ? loadSkillsImplicitly : skills,
    extensions: extensions === undefined ? loadExtensionsImplicitly : extensions,
  };
}

/** Find the first non-hidden config: resolved type, then general-purpose, then undefined. */
function findActiveConfig(type: string, worktreeDir: string | undefined): AgentConfig | undefined {
  const config = getAgentConfig(type, worktreeDir);
  if (config?.hidden !== true) return config;
  return agents.get("general-purpose");
}

/** Get config for a type (case-insensitive). Falls back to general-purpose. */
export function getConfig(
  type: string,
  loadSkillsImplicitly: boolean = true,
  loadExtensionsImplicitly: boolean = true,
  worktreeDir?: string,
): ResolvedAgentConfig {
  const config = findActiveConfig(type, worktreeDir);
  if (config) {
    const { skills, extensions, ...rest } = config;
    const defaults = applyGlobalDefaults(skills, extensions, loadSkillsImplicitly, loadExtensionsImplicitly);
    return {
      displayName: rest.displayName ?? rest.name,
      description: rest.description,
      registeredTools: rest.registeredTools ?? [...DEFAULT_ACTIVE_TOOL_NAMES],
      tools: rest.tools,
      ...defaults,
    };
  }

  // Absolute fallback — no config found at all
  const defaults = applyGlobalDefaults(undefined, undefined, loadSkillsImplicitly, loadExtensionsImplicitly);
  return {
    displayName: "Agent",
    description: "General-purpose agent for complex, multi-step tasks",
    registeredTools: [...DEFAULT_ACTIVE_TOOL_NAMES],
    ...defaults,
  };
}
