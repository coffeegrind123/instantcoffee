/**
 * What pi's `execCommand` resolves for a goal check, in one place, so every
 * suite's `exec` stub has pi's real shape. Measured on pi 1.11.0, wrapped as the
 * module wraps it:
 *
 * ```
 *   exit 0                   → code 0    killed false   marker present
 *   exit 3                   → code 3    killed false   marker present
 *   ./missing                → code 127  killed false   marker present
 *   kill -9 $$               → code 137  killed false   marker ABSENT
 *   sleep 5, timeout 0.3s    → code 143  killed TRUE    marker present
 *   more output than it keeps → code 141  killed TRUE    truncated
 * ```
 */

import { CHECK_COMPLETION_MARKER } from "../src/goal-check.ts";

export type ExecResult = { code: number; stdout: string; stderr: string; killed: boolean; truncated?: boolean };

/**
 * A check whose bash reached its own exit — the marker is on stdout, after
 * whatever the check itself printed, which is where the trap puts it.
 */
export function completedCheck(code: number, stdout = "", stderr = ""): ExecResult {
  return {
    code,
    stdout: `${stdout}\n${CHECK_COMPLETION_MARKER}:${code}\n`,
    stderr,
    killed: false,
  };
}

/** A check whose process was SIGKILLed, as the OOM killer does: no EXIT trap, so no marker. */
export function signalledCheck(stdout = "", stderr = ""): ExecResult {
  return { code: 137, stdout, stderr, killed: false };
}

/** pi's own timeout: SIGTERM, so bash DOES print the marker, and `killed` is true. */
export function timedOutCheck(stdout = "", stderr = ""): ExecResult {
  return {
    code: 143,
    stdout: `${stdout}\n${CHECK_COMPLETION_MARKER}:143\n`,
    stderr,
    killed: true,
  };
}

/** More output than pi keeps: it stops reading, kills the child and says so in `truncated`. */
export function overflowedCheck(stdout: string): ExecResult {
  return { code: 141, stdout, stderr: "", killed: true, truncated: true };
}
