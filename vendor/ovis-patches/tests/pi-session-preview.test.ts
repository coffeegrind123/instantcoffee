/** When Ovis reads the bridge's preview instead of pi's session file. */

import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, test } from "node:test";

import { piSessionPreview } from "../pi-session-preview.ts";

const NAME = "2026-12-20T10-00-00-000Z_01a2a460-c4ee-75bf-b9ec-8f3a1483275c.jsonl";

function setup() {
  const root = mkdtempSync(join(tmpdir(), "ovis-preview-"));
  const [sessions, previews] = [join(root, "sessions"), join(root, "preview")];
  mkdirSync(sessions);
  mkdirSync(previews);
  const session = join(sessions, NAME);
  const report = { agent: "pi", source: "herdr:pi", kind: "path", value: session };
  return { session, previews, preview: join(previews, NAME), report };
}

describe("piSessionPreview", () => {
  test("a session pi has not written is read from its preview", () => {
    const s = setup();
    writeFileSync(s.preview, "{}\n");
    const found = piSessionPreview(s.report, s.previews);
    assert.equal(found?.path, s.preview);
    assert.match(found?.identity ?? "", /^\d+:\d+$/);
  });

  test("once pi wrote it, its own file is the one to read", () => {
    const s = setup();
    writeFileSync(s.preview, "{}\n");
    writeFileSync(s.session, "{}\n");
    assert.equal(piSessionPreview(s.report, s.previews), null);
  });

  test("no preview, or an empty one, is none", () => {
    const s = setup();
    assert.equal(piSessionPreview(s.report, s.previews), null);
    writeFileSync(s.preview, "");
    assert.equal(piSessionPreview(s.report, s.previews), null);
  });

  test("only pi's own report of a session file counts", () => {
    const s = setup();
    writeFileSync(s.preview, "{}\n");
    writeFileSync(join(s.previews, "notes.jsonl"), "{}\n");
    assert.equal(piSessionPreview(null, s.previews), null);
    assert.equal(piSessionPreview({ ...s.report, agent: "claude" }, s.previews), null);
    assert.equal(piSessionPreview({ ...s.report, kind: "id" }, s.previews), null);
    assert.equal(piSessionPreview({ ...s.report, value: "/s/notes.jsonl" }, s.previews), null);
  });
});
