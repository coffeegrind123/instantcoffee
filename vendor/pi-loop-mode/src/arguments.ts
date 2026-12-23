/**
 * The `/loop` argument grammar. No imports, so anything that has to recognise
 * these flags without loading pi can use it.
 */

/** Every flag `/loop` accepts, as typed. A value follows after a space or an `=`. */
export const LOOP_FLAGS = [
  "--max",
  "--delay",
  "--check",
  "--check-timeout",
  "--file",
  "--goal-file",
  "--model",
  "--rescue-model",
  "--until-done",
] as const;

export type LoopFlag = (typeof LOOP_FLAGS)[number];

export interface StartArgs {
  description: string;
  criteria: string;
  maxIterations: number;
  untilDone: boolean;
  delaySeconds: number;
  checkCommand: string;
  checkTimeoutSeconds: number;
  model: string;
  rescueModel: string;
  goalFile: string;
}

export interface ParsedArgs extends StartArgs {
  /** The flags on the line; a value alone cannot tell "not given" from its default. `--goal-file` reads as `--file`. */
  given: ReadonlySet<LoopFlag>;
  /** What could not be read, one sentence per flag. A caller that gets any must change nothing. */
  errors: string[];
}

export const DEFAULT_CHECK_TIMEOUT_SECONDS = 120;

/** Node fires a timer longer than this many milliseconds at once instead of late. */
const MAX_TIMER_MS = 2 ** 31 - 1;

const SECONDS_PER_UNIT: Readonly<Record<string, number>> = { "": 1, s: 1, m: 60, h: 3_600 };

/**
 * A double-quoted value may contain escaped quotes: `"grep \"foo\" bar"`.
 *
 * The naive `"([^"]*)"` stopped at the first backslash-quote and handed the loop
 * a truncated command — `grep \` — which then ran, failed, and was reported as a
 * failing goal check. It matters more since the `loop` TOOL landed: that path
 * builds this string with `JSON.stringify`, so every command containing a double
 * quote arrived pre-broken.
 *
 * `(?:[^"\\]|\\.)*` consumes an escape pair as one unit, which is the standard
 * shape and also exactly what `JSON.stringify` produces.
 */
const DOUBLE_QUOTED = String.raw`"((?:[^"\\]|\\.)*)"`;

/**
 * Undo only `\"` and `\\`.
 *
 * Deliberately not a general unescape: a Windows path in a check command
 * (`--check "C:\bin\test.exe"`) contains backslashes that are not escapes, and
 * turning `\b` into `b` would break a command that works today.
 */
function unescapeDoubleQuoted(text: string): string {
  return text.replace(/\\(["\\])/g, "$1");
}

function extractCheckCommand(text: string): { rest: string; checkCommand?: string; error?: string } {
  const match = text.match(new RegExp(String.raw`(?:^|\s)--check(?:=|\s+)(?:${DOUBLE_QUOTED}|'([^']*)'|(\S+))`));
  if (!match || match.index === undefined) {
    return { rest: text };
  }
  const [whole, doubleQuoted, singleQuoted, bare] = match;
  if (bare !== undefined && /^["']/.test(bare)) {
    // The rest of the line belongs to the unclosed quote, so none of it is goal text.
    return { rest: text.slice(0, match.index), error: "--check has a quote that is never closed" };
  }
  if (bare?.startsWith("--")) {
    // The next flag, not a command: put it back for the caller to read.
    return { rest: `${text.slice(0, match.index)} ${bare}${text.slice(match.index + whole.length)}`, error: "--check needs a command" };
  }
  const raw = doubleQuoted !== undefined ? unescapeDoubleQuoted(doubleQuoted) : (singleQuoted ?? bare ?? "");
  const checkCommand = raw.trim();
  return {
    rest: `${text.slice(0, match.index)} ${text.slice(match.index + whole.length)}`.trim(),
    checkCommand,
    error: checkCommand ? undefined : "--check needs a command",
  };
}

/**
 * Split a goal into the objective and its completion criteria at "Done when:".
 *
 * Extracted so a caller that already HAS a goal — the `loop` tool, whose schema
 * has a `goal` field — can use it without handing the text to the flag scanner
 * below. See `parseStartArgs`' warning. The marker may start a line of its own.
 */
export function splitGoal(text: string): { description: string; criteria: string } {
  const match = text.match(/^(.*?)(?:\bDone when\b\s*:?\s*)(.*)$/is);
  return {
    description: (match?.[1] ?? text).trim().replace(/[.\s]+$/, ""),
    criteria: (match?.[2] ?? "").trim(),
  };
}

/**
 * Parse a `/loop` argument line: flags anywhere, and whatever is left is the goal.
 *
 * **This scans the whole string for flags, so never hand it text that came from
 * a structured field.** The `loop` tool used to build a `/loop` line by splicing
 * its `goal` parameter into one and re-parsing it, which made every flag the
 * command accepts reachable from a text field: `--check "<shell>"` (run through
 * `bash -lc` once per iteration, forever), `--model` (switches the operator's
 * session model), `--max`, `--delay`, `--file`, `--until-done`. A goal's own
 * `--check` even won over the tool's declared `check` parameter, because
 * `extractCheckCommand` takes the first match and the goal is spliced in first.
 *
 * The tool now builds a `StartArgs` directly (see `startArgsFromToolParams` in
 * extensions/index.ts) and uses {@link splitGoal}. This function is for the
 * slash command, where a human typing flags is the intent.
 */
export function parseStartArgs(args: string): ParsedArgs {
  const check = extractCheckCommand(args.trim());
  const given = new Set<LoopFlag>();
  const errors: string[] = [];
  const parsed: StartArgs = {
    description: "",
    criteria: "",
    maxIterations: 0,
    untilDone: false,
    delaySeconds: 0,
    checkCommand: check.checkCommand ?? "",
    checkTimeoutSeconds: DEFAULT_CHECK_TIMEOUT_SECONDS,
    model: "",
    rescueModel: "",
    goalFile: "",
  };
  if (check.checkCommand !== undefined) {
    given.add("--check");
  }
  if (check.error) {
    errors.push(check.error);
  }

  const tokens = check.rest.split(/\s+/);
  const kept: string[] = [];
  for (let i = 0; i < tokens.length; i++) {
    const equals = tokens[i].indexOf("=");
    const flag = asLoopFlag(equals < 0 ? tokens[i] : tokens[i].slice(0, equals));
    if (!flag) {
      kept.push(tokens[i]);
      continue;
    }
    given.add(flag);
    if (flag === "--until-done") {
      if (equals >= 0) {
        errors.push("--until-done takes no value");
      }
      parsed.untilDone = true;
      continue;
    }

    let value = equals < 0 ? "" : tokens[i].slice(equals + 1);
    // A following flag is not this one's value: `--model --max 5` is a missing model.
    if (equals < 0 && tokens[i + 1] && !tokens[i + 1].startsWith("--")) {
      value = tokens[++i];
    }
    const error = applyValue(parsed, flag, value);
    if (error) {
      errors.push(`${flag} ${error}`);
    }
  }

  return { ...parsed, ...splitGoal(kept.join(" ").trim()), given, errors };
}

function asLoopFlag(text: string): LoopFlag | undefined {
  if (text === "--goal-file") {
    return "--file";
  }
  return LOOP_FLAGS.find((flag) => flag === text);
}

/** Store one flag's value; the return is what is wrong with it, if anything. */
function applyValue(parsed: StartArgs, flag: LoopFlag, value: string): string | undefined {
  if (!value) {
    return "needs a value";
  }
  switch (flag) {
    case "--max": {
      const count = Number(value);
      if (!/^\d+$/.test(value) || !Number.isSafeInteger(count)) {
        return `needs a whole number, not "${value}"`;
      }
      parsed.maxIterations = count;
      return undefined;
    }
    case "--delay":
    case "--check-timeout": {
      const seconds = parseDuration(value);
      if (seconds === undefined) {
        return `needs seconds or a duration such as 90, 45s, 5m or 1h, not "${value}"`;
      }
      if (seconds * 1_000 > MAX_TIMER_MS) {
        return `is longer than a timer can wait (about 24 days): "${value}"`;
      }
      if (flag === "--delay") {
        parsed.delaySeconds = seconds;
        return undefined;
      }
      if (seconds === 0) {
        return "must be at least one second";
      }
      parsed.checkTimeoutSeconds = seconds;
      return undefined;
    }
    case "--check":
      // The one on the line was taken out before the line was split into words.
      return "can be given only once";
    case "--file":
      parsed.goalFile = value;
      return undefined;
    case "--model":
      parsed.model = value;
      return undefined;
    case "--rescue-model":
      parsed.rescueModel = value;
      return undefined;
    default:
      return "is not a flag that takes a value";
  }
}

function parseDuration(value: string): number | undefined {
  const match = value.match(/^(\d+)([smh]?)$/);
  return match ? Number(match[1]) * SECONDS_PER_UNIT[match[2]] : undefined;
}
