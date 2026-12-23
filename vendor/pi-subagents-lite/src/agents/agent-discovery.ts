/**
 * agent-discovery.ts — Agent file discovery, parsing, and config merging.
 *
 * Scans:
 *   ~/.pi/agent/agents/*.md     (user agents)
 *   <project>/.agents/agents/*.md (shared workspace agents)
 *   <project>/.pi/agents/*.md   (project agents)
 *
 * Parses YAML frontmatter, extracts all fields, produces AgentConfig objects.
 * Merges with per-field precedence: default < user < shared < project.
 */

import * as fs from "node:fs";
import * as path from "node:path";
import { parseFrontmatter } from "@earendil-works/pi-coding-agent";
import type { AgentConfig } from "./types.js";
import { parseThinkingChoice, type ThinkingChoice } from "../models/thinking-resolution.ts";

// --- Types ---

export interface AgentConfigFromMd {
  name?: string;
  display_name?: string;
  description?: string;
  /**
   * Same shape as `extensions` / `skills`: `true`/`all`, `false`/`none`, or a
   * list. It used to be `string[]` only, read by `parseStringArray`, which
   * treats ANY non-empty scalar as a comma list — so `tools: true` became the
   * one-element allowlist `["true"]` and the agent ran with NO tools, which is
   * the opposite of what the word says. `extensions:` and `skills:` on the next
   * line of the same frontmatter block accept exactly those words and mean
   * "all". See parseExtensions.
   */
  tools?: boolean | string[];
  exclude_tools?: true | string[];
  extensions?: boolean | string[];
  exclude_extensions?: true | string[];
  skills?: boolean | string[];
  preload_skills?: string[] | false;
  model?: string;
  thinking?: ThinkingChoice;
  max_turns?: number;
  max_tokens?: number;
  hidden?: boolean;
  output_transcript?: boolean;
  include_context_files?: boolean;
  include_system_prompt?: boolean;
  include_environment?: boolean;
  systemPrompt: string;
  source: "user" | "project";
}

// --- Frontmatter ---

const FENCED = /^\uFEFF?---[ \t]*\r?\n([\s\S]*?)\r?\n---[ \t]*(?:\r?\n|$)([\s\S]*)$/;

/** Where one top-level `key:` entry ends and the next begins. */
const NEXT_ENTRY = /\r?\n(?=[\w-]+[ \t]*:)/;

/**
 * Split an agent file into its frontmatter and body.
 *
 * pi's YAML parser reads each entry by itself, so one that is not YAML — an
 * unquoted `description: Reviews: security` is the common one — is taken as
 * plain text and reported, instead of costing the file all its other fields.
 */
function splitAgentFile(
  content: string,
  onProblem: (message: string) => void,
): { frontmatter: Record<string, unknown>; body: string } {
  const match = content.match(FENCED);
  if (!match) {
    return { frontmatter: {}, body: content };
  }
  const frontmatter: Record<string, unknown> = {};
  for (const entry of match[1].split(NEXT_ENTRY)) {
    try {
      Object.assign(frontmatter, parseFrontmatter(`---\n${entry}\n---`).frontmatter);
    } catch {
      const colon = entry.indexOf(":");
      const key = entry.slice(0, colon).trim();
      frontmatter[key] = entry.slice(colon + 1).trim();
      onProblem(`\`${key}\` is not valid YAML and was read as plain text; quote its value`);
    }
  }
  return { frontmatter, body: match[2].trim() };
}

// --- parseExtensions ---

function splitCommaList(value: string): string[] {
  return value
    .split(",")
    .map((s) =>
      s
        .trim()
        .replace(/^\[|\]$/g, "")
        .trim(),
    )
    .filter((s) => s.length > 0);
}

/**
 * Parse the extensions/skills field from frontmatter.
 *
 * - false / "false" / "none" → false
 * - true / "true" / "all" → true
 * - Comma-separated string → string[]
 * - undefined → undefined
 */
export function parseExtensions(raw: unknown): boolean | string[] | undefined {
  if (raw === false || raw === "false" || raw === "none") {
    return false;
  }
  if (raw === true || raw === "true" || raw === "all") {
    return true;
  }
  if (typeof raw === "string" && raw.length > 0) {
    return splitCommaList(raw);
  }
  if (Array.isArray(raw)) {
    return raw.map(String);
  }
  // `tools:` with nothing after it is an empty allowlist. A value that is no
  // list at all is one too: it must not read as "everything".
  if (typeof raw === "object") {
    return [];
  }
  return undefined;
}

/**
 * The `exclude_*` keys, read with the same vocabulary as their whitelist twins.
 *
 * Forge fork: these went through `parseStringArray`, which treats ANY non-empty
 * scalar as a comma list — so `exclude_tools: none` became the one-element
 * exclusion `["none"]` (a phantom tool nobody has) and `exclude_tools: all`
 * became `["all"]`, which excludes nothing at all, i.e. the exact opposite of
 * the word. That is U6 one field over: `tools:`, `extensions:` and `skills:`
 * each accept `true|all|false|none` on the lines above, and these two did not.
 *
 *   false | "false" | "none"  →  undefined   exclude nothing
 *   true  | "true"  | "all"   →  true        exclude everything
 *   "a, b" | ["a","b"]        →  ["a","b"]
 *
 * `true` is representable because `resolveVisibleTools` and `buildExtOverride`
 * both handle it. Writing it is equivalent to `tools: false` / `extensions:
 * false`; it is accepted rather than reinterpreted so that the same four words
 * mean the same thing on all six keys.
 */
export function parseExcludeList(raw: unknown): true | string[] | undefined {
  if (raw === false || raw === "false" || raw === "none") return undefined;
  if (raw === true || raw === "true" || raw === "all") return true;
  if (typeof raw === "string" && raw.length > 0) return splitCommaList(raw);
  if (Array.isArray(raw)) return raw.map(String);
  return undefined;
}

/**
 * Parse the preload_skills field from frontmatter.
 * Unlike parseExtensions, does NOT accept true/"true"/"all" —
 * preload requires an explicit list of skill names.
 */
export function parsePreloadSkills(raw: unknown): string[] | false | undefined {
  if (raw === false || raw === "false" || raw === "none") {
    return false;
  }
  if (typeof raw === "string" && raw.length > 0) {
    return splitCommaList(raw);
  }
  if (Array.isArray(raw)) {
    return raw.map(String);
  }
  return undefined;
}

// --- Frontmatter value helpers ---

function parseString(frontmatter: Record<string, unknown>, key: string): string | undefined {
  const v = frontmatter[key];
  if (typeof v === "number" || typeof v === "boolean") {
    return String(v);
  }
  return typeof v === "string" && v.length > 0 ? v : undefined;
}

function parseBoolean(frontmatter: Record<string, unknown>, key: string): boolean | undefined {
  const v = frontmatter[key];
  if (v === true || v === "true") return true;
  if (v === false || v === "false") return false;
  return undefined;
}

function parseNumber(frontmatter: Record<string, unknown>, key: string): number | undefined {
  const v = frontmatter[key];
  if (typeof v === "number") return v;
  if (typeof v === "string" && v.length > 0) {
    const n = Number(v);
    if (!Number.isNaN(n)) return n;
  }
  return undefined;
}

function compactDefined<T extends Record<string, unknown>>(obj: T): Partial<T> {
  return Object.fromEntries(Object.entries(obj).filter(([_, v]) => v !== undefined)) as Partial<T>;
}

// --- parseAgentFile ---

export function parseAgentFile(
  content: string,
  source: "user" | "project",
  onProblem: (message: string) => void = () => {},
): AgentConfigFromMd {
  const { frontmatter, body } = splitAgentFile(content, onProblem);

  return {
    name: parseString(frontmatter, "name"),
    display_name: parseString(frontmatter, "display_name"),
    description: parseString(frontmatter, "description"),
    tools: parseExtensions(frontmatter.tools),
    exclude_tools: parseExcludeList(frontmatter.exclude_tools),
    extensions: parseExtensions(frontmatter.extensions),
    exclude_extensions: parseExcludeList(frontmatter.exclude_extensions),
    skills: parseExtensions(frontmatter.skills),
    preload_skills: parsePreloadSkills(frontmatter.preload_skills),
    model: parseString(frontmatter, "model"),
    thinking: parseThinkingChoice(parseString(frontmatter, "thinking")),
    max_turns: parseNumber(frontmatter, "max_turns"),
    max_tokens: parseNumber(frontmatter, "max_tokens"),
    hidden: parseBoolean(frontmatter, "hidden"),
    output_transcript: parseBoolean(frontmatter, "output_transcript"),
    include_context_files: parseBoolean(frontmatter, "include_context_files"),
    include_system_prompt: parseBoolean(frontmatter, "include_system_prompt"),
    include_environment: parseBoolean(frontmatter, "include_environment"),
    systemPrompt: body,
    source: source,
  };
}

// --- scanAgentFilesInDir ---

/** Problems already reported: an unknown agent name rescans every directory. */
const reported = new Set<string>();

function reportOnce(problem: string): void {
  if (reported.has(problem)) {
    return;
  }
  reported.add(problem);
  console.warn(`[pi-subagents-lite] agent file ${problem}`);
}

/** Scan a directory for .md agent files; empty array when the directory doesn't exist. */
export async function scanAgentFilesInDir(
  dirPath: string,
  source: "user" | "project" = "user",
): Promise<AgentConfigFromMd[]> {
  try {
    await fs.promises.access(dirPath);
  } catch {
    return [];
  }

  const entries = await fs.promises.readdir(dirPath, { withFileTypes: true });
  const mdFiles = entries.filter((e) => e.isFile() && e.name.endsWith(".md"));

  const agents: AgentConfigFromMd[] = [];
  for (const entry of mdFiles) {
    const filePath = path.join(dirPath, entry.name);
    try {
      const content = await fs.promises.readFile(filePath, "utf-8");
      const info = parseAgentFile(content, source, (problem) => reportOnce(`${filePath}: ${problem}`));
      if (info.name) {
        agents.push(info);
      }
    } catch {
      // Skip files that can't be read
    }
  }
  return agents;
}

// --- mergeAgents ---

/**
 * Merge default agents with user, shared, and project overrides.
 *
 * Per-field merge precedence (highest to lowest):
 *   1. project agents (.pi/agents/)
 *   2. shared agents (.agents/agents/)
 *   3. user agents (~/.pi/agent/agents/)
 *   4. default agents
 *
 * For each field, if a higher-precedence layer sets the field (not undefined),
 * it wins. Otherwise, the lower layer's value is preserved.
 *
 * @param defaults - Map of default agent configs
 * @param userAgents - User-defined agent configs
 * @param sharedAgents - Shared workspace agent configs (.agents/agents/)
 * @param projectAgents - Project-specific agent configs (.pi/agents/)
 * @returns Merged Map<string, AgentConfig> keyed by agent name
 */
export function mergeAgents(
  defaults: Map<string, AgentConfig>,
  userAgents: AgentConfigFromMd[],
  sharedAgents: AgentConfigFromMd[],
  projectAgents: AgentConfigFromMd[],
): Map<string, AgentConfig> {
  const result = new Map<string, AgentConfig>();

  for (const [name, config] of defaults) {
    result.set(name, { ...config });
  }

  mergeAgentOverrides(result, userAgents);
  mergeAgentOverrides(result, sharedAgents);
  mergeAgentOverrides(result, projectAgents);

  return result;
}

/** Merge configs onto the map; new agents are built from BASE_DEFAULTS. */
function mergeAgentOverrides(result: Map<string, AgentConfig>, agents: AgentConfigFromMd[]): void {
  for (const md of agents) {
    if (!md.name) continue;
    const existing = result.get(md.name);
    if (existing) {
      const merged = { ...existing, ...fromMd(md) };
      // "all" lifts the layer below's own tool list, not just its filter.
      if (md.tools === true) {
        delete merged.registeredTools;
      }
      result.set(md.name, merged);
    } else {
      result.set(md.name, { ...BASE_DEFAULTS, ...fromMd(md) });
    }
  }
}

/**
 * Translate AgentConfigFromMd fields to a Partial<AgentConfig> containing
 * only fields that are explicitly set in the frontmatter (not undefined).
 *
 * When merging into an existing AgentConfig, spread this result after the
 * existing config so frontmatter fields override defaults while undefined
 * fields fall through to the existing values.
 */
function fromMd(md: AgentConfigFromMd): Partial<AgentConfig> {
  const obj: Record<string, unknown> = {
    name: md.name,
    displayName: md.display_name,
    description: md.description,
    // `registeredTools` is a list of names or nothing; `true`/`false` are
    // statements about VISIBILITY and belong only on `tools`, where both
    // resolvers already honour them (`tools: false` -> no registry entries and
    // no visible tools; `tools: true` -> no filter).
    registeredTools: Array.isArray(md.tools) ? md.tools : undefined,
    tools: md.tools,
    excludeTools: md.exclude_tools,
    extensions: md.extensions,
    excludeExtensions: md.exclude_extensions,
    skills: md.skills,
    preloadSkills: md.preload_skills,
    model: md.model,
    thinkingLevel: md.thinking,
    maxTurns: md.max_turns,
    maxTokens: md.max_tokens,
    hidden: md.hidden,
    outputTranscript: md.output_transcript,
    includeContextFiles: md.include_context_files,
    includeSystemPrompt: md.include_system_prompt,
    includeEnvironment: md.include_environment,
    // A file with no body sets no prompt, so it keeps the one it overrides.
    systemPrompt: md.systemPrompt || undefined,
    source: md.source === "project" ? "project" : "global",
  };
  return compactDefined(obj) as Partial<AgentConfig>;
}

/**
 * Defaults used when creating a new AgentConfig from a .md file that has
 * no existing default to merge into. Satisfies all required AgentConfig
 * fields.
 */
const BASE_DEFAULTS: AgentConfig = {
  name: "unknown",
  description: "",
  // extensions and skills intentionally omitted — resolved by global default
  systemPrompt: "",
};
