/**
 * The bridge's preview of a pi session pi has not written yet
 * (.pi/extensions/ovis-bridge.ts), for the chat to read until pi writes the file.
 * Pure: no Ovis imports, so this stack's CI tests it with plain node.
 */
import { lstatSync, statSync } from "node:fs";
import { basename, join } from "node:path";

export const PREVIEW_DIR_DEFAULT = "/tmp/ovis/preview";

/** pi's own name for a session file: `<time>_<uuid>.jsonl`. Unique, so the name alone finds the preview. */
const SESSION_FILE = /^[\w-]+_[0-9a-f-]{36}\.jsonl$/i;

interface SessionReport {
  agent?: unknown;
  kind?: unknown;
  value?: unknown;
}

function exists(path: string): boolean {
  try {
    lstatSync(path);
    return true;
  } catch {
    return false;
  }
}

/** The preview for the session herdr reports in a pane; null once pi has written it, or when there is none. */
export function piSessionPreview(
  report: SessionReport | null | undefined,
  dir = process.env.OVIS_PI_PREVIEW_DIR || PREVIEW_DIR_DEFAULT,
): { path: string; identity: string } | null {
  if (report?.agent !== "pi" || report.kind !== "path" || typeof report.value !== "string") return null;
  const name = basename(report.value);
  if (!SESSION_FILE.test(name) || exists(report.value)) return null;
  const path = join(dir, name);
  try {
    const stat = statSync(path, { bigint: true });
    return stat.isFile() && stat.size > 0n ? { path, identity: `${stat.dev}:${stat.ino}` } : null;
  } catch {
    return null;
  }
}
