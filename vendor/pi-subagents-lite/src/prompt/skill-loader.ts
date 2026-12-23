/**
 * skill-loader.ts — The skills an agent file names, found where pi finds them.
 *
 * pi's package manager lists every skill location for a workspace: configured
 * packages, the `skills` setting, `.pi/skills`, ancestor `.agents/skills` and
 * the user directories, filtered by project trust. So a name in `skills:` or
 * `preload_skills:` means what it means in the operator's own session. An agent
 * that names none never comes through here: pi's loader lists its skills.
 */

import { readFileSync } from "node:fs";
import {
  DefaultPackageManager,
  getAgentDir,
  loadSkills,
  type SettingsManager,
  type Skill,
} from "@earendil-works/pi-coding-agent";
import { isDeniedSkillName } from "../agents/subagent-denylist.ts";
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
}

/** Every skill a child in `cwd` may name, under these settings and their project trust. */
export async function resolveSkills(cwd: string, settingsManager: SettingsManager): Promise<Skill[]> {
  const agentDir = getAgentDir();
  // "skip": building a prompt must not install a package that is missing.
  const resolved = await new DefaultPackageManager({ cwd, agentDir, settingsManager }).resolve(async () => "skip");
  const skillPaths = resolved.skills.filter((resource) => resource.enabled).map((resource) => resource.path);
  // The resolver has already listed the default directories.
  const { skills } = loadSkills({ cwd, agentDir, skillPaths, includeDefaults: false });
  return skills.filter((skill) => !isDeniedSkillName(skill.name));
}

/** The full text of each named skill, or a line saying why it is not there. */
export function preloadSkills(available: Skill[], names: string[]): PreloadedSkill[] {
  return names.map((name) => {
    if (isUnsafeName(name)) {
      return { name, description: "", content: `(Skill "${name}" skipped: name contains path traversal characters)` };
    }
    const skill = available.find((s) => s.name === name);
    if (!skill) {
      return { name, description: "", content: `(Skill "${name}" not found)` };
    }
    try {
      return { name, description: skill.description, content: readFileSync(skill.filePath, "utf-8").trim() };
    } catch {
      return { name, description: "", content: `(Skill "${name}" was found but could not be read)` };
    }
  });
}

/** Metadata only: the agent reads a listed skill's file on demand. */
export function loadSkillMeta(available: Skill[], names: string[]): SkillMeta[] {
  return names.map((name) => {
    const skill = available.find((s) => s.name === name);
    if (!skill) {
      return { name, description: `(Skill "${name}" not found)`, location: "", disableModelInvocation: false };
    }
    return {
      name,
      description: skill.description,
      location: skill.filePath,
      disableModelInvocation: skill.disableModelInvocation,
    };
  });
}
