/**
 * skill-loader.ts — Load skills using Pi's exported APIs.
 *
 * Aligns skill discovery with Pi so subagents see the same skills as the parent session.
 *
 * Roots, in precedence order (first match wins by name):
 *   1. Ancestor .agents/skills (cwd → git root, root .md files filtered out)
 *   2. ~/.agents/skills (root .md files filtered out)
 *   3. <agent dir>/skills (Pi's user default — see `agentDir()`)
 *   4. <cwd>/.pi/skills (Pi's project default)
 *
 * ## Which `<agent dir>` — AO7, twenty-fourth pass
 *
 * Root 3 used to be a hardcoded `join(homedir(), ".pi", "agent")`, and it is the
 * third instance of AN7 in the same package: pi's own `getAgentDir()` is
 * `process.env[ENV_AGENT_DIR] ? expandTildePath(that) : join(homedir(),
 * CONFIG_DIR_NAME, "agent")`, and `PI_CODING_AGENT_DIR` is what a relocated
 * install sets. The twenty-third pass wrote `src/agent-dir.ts` so this question
 * has one answer, converted the two readers it had found, and did not scan for a
 * third. This was the third.
 *
 * ## Which children — corrected on the twenty-fifth pass, by measuring it
 *
 * This header used to say root 3 "decides which skills a SUBAGENT is given",
 * full stop. It does not. A child's ORDINARY discovery is pi's own
 * `DefaultResourceLoader`, built at `agents/agent-runner.ts:544` with
 * `agentDir: getAgentDir()` — pi's function, which honours the override and
 * always did. This module is reached only from `buildPrompt`, and only for an
 * agent whose frontmatter NAMES its skills (`skills:` or `preload_skills:`).
 * A default `general-purpose` child never comes through here, which is why the
 * defect went unnoticed for as long as it did — and why the first two hand-test
 * recipes for it produced the same answer in both columns.
 *
 * What it did cost, on a relocated install, for an agent that names its skills:
 *
 * ```
 *   old dir empty        (Skill "x" not found in .pi/skills/, …)  ← visible
 *   old dir still there  the OLD file's content, silently         ← worse
 * ```
 *
 * The second row is the one to remember. Nothing prints which directory
 * answered, so a relocation that left the old skills behind did not look like
 * "skills missing" — it looked like nothing at all.
 *
 * `tests/agent-dir.test.ts` now carries the scan, so a fourth cannot be added
 * quietly. It is a SOURCE scan, though, and would still pass if this call asked
 * `agentDir()` and threw the answer away — probe `ab11` is the behavioural half,
 * and §AI.7 of `context/testing/subagents-loop-verifier.md` is the run against a
 * real model.
 *
 * Pi's loadSkills handles: .gitignore/.ignore/.fdignore, symlinks (follow +
 * canonical-path dedup), YAML frontmatter, name validation.
 *
 * loadSkillsFromDir handles the same for individual .agents/skills directories.
 * Root .md files from .agents/skills are filtered out because Pi's "agents"
 * mode (no root files) is not exported.
 */

import { readFileSync, realpathSync, readdirSync } from "node:fs";
import { homedir } from "node:os";
import { join, resolve, sep } from "node:path";
import { loadSkills, loadSkillsFromDir, type Skill } from "@earendil-works/pi-coding-agent";
import { agentDir } from "../agent-dir.ts";
import { isUnsafeName } from "../utils.js";

export interface PreloadedSkill {
  name: string;
  description: string;
  content: string;
}

export interface SkillMeta {
  name: string;
  description: string;
  location: string;
  /** Whether the skill should be excluded from the <available_skills> prompt block. */
  disableModelInvocation: boolean;
  /** Full skill content — present when the skill is preloaded. */
  content?: string;
}

/** Load all skills in precedence order, deduped by canonical path and name (first match wins). */
export function loadAllSkills(cwd: string, projectTrusted: boolean): Skill[] {
  const resolvedCwd = resolve(cwd);

  const ancestorsSkills = projectTrusted ? loadAncestorAgentsSkills(resolvedCwd) : [];

  const homeAgentsResult = loadSkillsFromDir({
    dir: join(homedir(), ".agents", "skills"),
    source: "agents",
  });
  const homeAgentsSkills = filterRootMdFiles(homeAgentsResult.skills, join(homedir(), ".agents", "skills"));

  const defaultsResult = loadSkills({
    cwd: resolvedCwd,
    // AO7: `agentDir()`, not a hardcoded join — see the header.
    agentDir: agentDir(),
    skillPaths: [],
    includeDefaults: true,
  });

  // Merge in precedence order: ancestors first, then home, then defaults.
  // First match wins by name and by canonical path.
  // loadSkills takes no trust setting, so its project half is dropped here.
  const projectSkillsDir = join(resolvedCwd, ".pi", "skills") + sep;
  const defaultSkills = projectTrusted
    ? defaultsResult.skills
    : defaultsResult.skills.filter((skill) => !skill.filePath.startsWith(projectSkillsDir));

  const nameSet = new Set<string>();
  const realPathSet = new Set<string>();
  const result: Skill[] = [];

  for (const skill of [...ancestorsSkills, ...homeAgentsSkills, ...defaultSkills]) {
    const realPath = canonicalizePath(skill.filePath);
    if (realPathSet.has(realPath) || nameSet.has(skill.name)) continue;
    nameSet.add(skill.name);
    realPathSet.add(realPath);
    result.push(skill);
  }

  return result;
}

/**
 * Walk from cwd up to git root, loading skills from each .agents/skills directory.
 * Filters out root .md files (Pi's exported API doesn't support "agents" mode).
 */
function loadAncestorAgentsSkills(resolvedCwd: string): Skill[] {
  const gitRoot = findGitRoot(resolvedCwd);
  const result: Skill[] = [];
  let dir = resolvedCwd;

  while (true) {
    const agentsSkillsDir = join(dir, ".agents", "skills");
    const dirResult = loadSkillsFromDir({
      dir: agentsSkillsDir,
      source: "agents",
    });
    result.push(...filterRootMdFiles(dirResult.skills, agentsSkillsDir));

    if (dir === gitRoot) break;
    const parent = resolve(dir, "..");
    if (parent === dir) break; // filesystem root
    dir = parent;
  }

  return result;
}

/**
 * Filter out root .md files from .agents/skills directories.
 *
 * loadSkillsFromDir always includes root .md files (includeRootFiles: true),
 * but .agents/skills directories should only contain subdirectory skills.
 * A root .md skill has a filePath whose parent is the skills root itself.
 */
function filterRootMdFiles(skills: Skill[], skillsRoot: string): Skill[] {
  const normalizedRoot = resolve(skillsRoot);
  return skills.filter((skill) => {
    const parent = resolve(skill.filePath, "..");
    return parent !== normalizedRoot;
  });
}

function findGitRoot(dir: string): string {
  let current = resolve(dir);
  while (true) {
    try {
      const entries = readdirSync(current);
      if (entries.includes(".git")) return current;
    } catch {
      /* ignore */
    }
    const parent = resolve(current, "..");
    if (parent === current) return current; // filesystem root
    current = parent;
  }
}

/** Resolve path to canonical form, following symlinks. Falls back to raw path. */
function canonicalizePath(filePath: string): string {
  try {
    return realpathSync(filePath);
  } catch {
    return filePath;
  }
}

export function preloadSkills(skillNames: string[], cwd: string, projectTrusted: boolean): PreloadedSkill[] {
  const skills = loadAllSkills(cwd, projectTrusted);
  return skillNames.map((name) => {
    if (isUnsafeName(name)) {
      return { name, description: "", content: `(Skill "${name}" skipped: name contains path traversal characters)` };
    }
    const match = skills.find((s) => s.name === name);
    if (!match) {
      return {
        name,
        description: "",
        content: `(Skill "${name}" not found in .pi/skills/, .agents/skills/, or global skill locations)`,
      };
    }
    try {
      return { name, description: match.description, content: readFileSync(match.filePath, "utf-8").trim() };
    } catch {
      return {
        name,
        description: "",
        content: `(Skill "${name}" not found in .pi/skills/, .agents/skills/, or global skill locations)`,
      };
    }
  });
}

/**
 * Load skill metadata only (name, description, location) without full content.
 * Used for the skills whitelist — agent can read full content on-demand.
 */
export function loadSkillMeta(skillNames: string[], cwd: string, projectTrusted: boolean): SkillMeta[] {
  const skills = loadAllSkills(cwd, projectTrusted);
  return skillNames.map((name) => {
    const match = skills.find((s) => s.name === name);
    if (!match) {
      return { name, description: `(Skill "${name}" not found)`, location: "", disableModelInvocation: false };
    }
    return {
      name,
      description: match.description,
      location: match.filePath,
      disableModelInvocation: match.disableModelInvocation,
    };
  });
}
