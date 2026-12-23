/**
 * §11.12, closed — two extensions cannot compact the same session at once.
 *
 * `pi-loop-mode`'s `agent_settled` handler runs FIRST and may ask for an
 * emergency compaction; `prinny-channel`'s runs SECOND and may drain a `/compact`
 * a Matrix sender asked for mid-turn (AD3). pi's `compact()` does not refuse a
 * second call — `await this.abort()` is its first statement and it overwrites
 * `_compactionAbortController` — so the second call cancels the first one's work.
 *
 * Recorded by the fourteenth pass as §11.7 and by the fifteenth as §11.12, closed
 * by neither, because the fix is a flag NEITHER PACKAGE CAN OWN. The protocol is
 * `src/compaction-lock.ts` in each package over one `globalThis` key — the same
 * arrangement `shell.ts` uses to publish `__PI_SUBAGENT_SPAWN_DEPTH__`, and for
 * the same reason: vendor packages must not import each other.
 *
 * This suite therefore does the one thing the shipped code must not: it imports
 * BOTH copies and drives them against each other. Two duplicated
 * implementations are only as good as the assertion that they agree, which is the
 * arrangement `stateDir()` already has in `prinny-channel/src/config.ts` and
 * `server/src/state.ts`.
 *
 * Executed end to end, through both real extensions in one process, in
 * `context/testing/probes/s5-two-extensions-one-compaction.mjs`.
 */

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { beforeEach, describe, it } from "node:test";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import {
  COMPACTION_LOCK_KEY,
  LOOP_OWNER,
  STALE_MS,
  beginCompaction,
  compactionInFlight,
  endCompaction,
  resetCompactionLock,
} from "../src/compaction-lock.ts";
import { makeHost, type Host } from "./host.ts";
import * as prinny from "../../prinny-channel/src/compaction-lock.ts";
import * as subagents from "../../pi-subagents-lite/src/spawn/compaction-lock.ts";
import * as guard from "../../../.pi/extensions/compaction-guard/src/compaction-lock.ts";

const PACKAGE_ROOT = dirname(dirname(fileURLToPath(import.meta.url)));

describe("the compaction lock", () => {
  beforeEach(() => {
    resetCompactionLock();
  });

  it("is free to begin with", () => {
    assert.equal(compactionInFlight(), undefined);
  });

  it("hands the lock to the first asker and refuses the second", () => {
    assert.equal(beginCompaction(LOOP_OWNER), true);
    assert.equal(beginCompaction("somebody-else"), false);
    assert.equal(compactionInFlight()?.owner, LOOP_OWNER);
  });

  it("is re-entrant for the same owner", () => {
    // Two call sites in this package ask — the context ladder and the stuck
    // ladder — and they are 450 lines apart. Refusing our own second ask would
    // turn a harmless double request into a stall.
    assert.equal(beginCompaction(LOOP_OWNER), true);
    assert.equal(beginCompaction(LOOP_OWNER), true);
  });

  it("only the owner can release it", () => {
    beginCompaction(LOOP_OWNER);
    endCompaction("somebody-else");
    assert.equal(compactionInFlight()?.owner, LOOP_OWNER, "a non-owner's release must do nothing");
    endCompaction(LOOP_OWNER);
    assert.equal(compactionInFlight(), undefined);
  });

  it("releasing a lock nobody holds is harmless", () => {
    endCompaction(LOOP_OWNER);
    assert.equal(compactionInFlight(), undefined);
  });

  it("expires, so a lost release costs one wait and not the session", () => {
    // pi's ctx.compact always calls back (its wrapper is a try/catch around
    // `this.compact()`), so this is a backstop rather than the expected path —
    // for a process that outlives its session, or a future pi that changes it.
    const t0 = 1_000_000;
    beginCompaction(LOOP_OWNER, t0);
    assert.equal(compactionInFlight(t0 + STALE_MS - 1)?.owner, LOOP_OWNER, "still held just inside the bound");
    assert.equal(compactionInFlight(t0 + STALE_MS), undefined, "and absent at it");
    assert.equal(beginCompaction("somebody-else", t0 + STALE_MS), true, "so somebody else can take it");
  });

  it("ignores a global somebody else wrote", () => {
    // The key is a plain global: anything in the process can write it, and a
    // shape this module does not recognise must read as "free" rather than throw
    // in the middle of a context recovery.
    (globalThis as unknown as Record<string, unknown>)[COMPACTION_LOCK_KEY] = "held";
    assert.equal(compactionInFlight(), undefined);
    (globalThis as unknown as Record<string, unknown>)[COMPACTION_LOCK_KEY] = { owner: 5, at: "now" };
    assert.equal(compactionInFlight(), undefined);
    assert.equal(beginCompaction(LOOP_OWNER), true, "and the lock is still usable afterwards");
  });
});

describe("the four implementations agree", () => {
  beforeEach(() => {
    resetCompactionLock();
  });

  it("on the key and the bound", () => {
    // Four copies since AM2: this one, prinny's, the READ-ONLY one in
    // pi-subagents-lite, and compaction-guard's — which is the only one that
    // takes the lock on pi's OWN behalf. A protocol with four implementations is
    // worth exactly as much as the assertion that they agree.
    for (const other of [prinny, subagents, guard]) {
      assert.equal(other.COMPACTION_LOCK_KEY, COMPACTION_LOCK_KEY);
      assert.equal(other.STALE_MS, STALE_MS);
    }
  });

  it("and the owner names are four different strings", () => {
    const owners = [LOOP_OWNER, prinny.PRINNY_OWNER, guard.PI_OWNER];
    assert.equal(new Set(owners).size, owners.length, "an owner name that collides cannot be released safely");
    // The guard's is the HOST's name, not the extension's: every reader prints
    // `${holder.owner} is compacting`, and the compaction really is pi's.
    assert.equal(guard.PI_OWNER, "pi");
    // pi-subagents-lite deliberately has no owner and no writers — see its header.
    assert.equal((subagents as Record<string, unknown>).beginCompaction, undefined);
    assert.equal((subagents as Record<string, unknown>).endCompaction, undefined);
  });

  it("so the guard's hold for pi is seen by every reader, and released by none of them", () => {
    assert.equal(guard.beginCompaction(guard.PI_OWNER), true);
    assert.equal(compactionInFlight()?.owner, "pi", "the loop's sendLoopTurn sees it");
    assert.equal(prinny.compactionInFlight()?.owner, "pi", "prinny's continuation sees it");
    assert.equal(subagents.compactionInFlight()?.owner, "pi", "the nudge sees it");
    endCompaction(LOOP_OWNER);
    prinny.endCompaction(prinny.PRINNY_OWNER);
    assert.equal(compactionInFlight()?.owner, "pi", "and neither can release it");
    guard.endCompaction(guard.PI_OWNER);
    assert.equal(compactionInFlight(), undefined);
  });

  it("and are genuinely two modules, not one import", () => {
    // If this ever becomes false the duplication has been replaced by a
    // cross-vendor import, which is the thing the protocol exists to avoid.
    const source = readFileSync(join(PACKAGE_ROOT, "src", "compaction-lock.ts"), "utf8");
    assert.doesNotMatch(source, /from ["'].*prinny-channel/, "this package must not import that one");
    assert.ok(!("LOOP_OWNER" in prinny), "the other copy has its own owner name");
    assert.equal(prinny.PRINNY_OWNER, "prinny-channel");
  });

  it("so one package's hold really does refuse the other", () => {
    assert.equal(beginCompaction(LOOP_OWNER), true);
    assert.equal(prinny.beginCompaction(prinny.PRINNY_OWNER), false, "prinny must see our hold");
    assert.equal(prinny.compactionInFlight()?.owner, LOOP_OWNER);
    endCompaction(LOOP_OWNER);
    assert.equal(prinny.beginCompaction(prinny.PRINNY_OWNER), true, "and take it once we release");
    assert.equal(compactionInFlight()?.owner, prinny.PRINNY_OWNER, "which we then see");
    prinny.endCompaction(prinny.PRINNY_OWNER);
  });
});

describe("the loop's own compactions use the lock", () => {
  /** Three narration-only turns on a full context: the stuck ladder's compaction rung. */
  async function saturatedAndStuck(host: Host) {
    await host.run("start ship it");
    for (const word of ["alpha", "beta", "gamma"]) {
      await host.turn(`Thinking about ${word}`);
    }
  }
  const overflow = { stopReason: "error", errorMessage: "prompt is too long: 40000 tokens" };

  it("the context ladder adopts another extension's compaction rather than racing it", async () => {
    const host = await makeHost();
    await host.run("start ship it");
    prinny.beginCompaction(prinny.PRINNY_OWNER);
    await host.turn("", overflow);
    assert.equal(host.compactions.length, 0);
    assert.match(host.notices.join("\n"), /prinny-channel was already compacting/);
    assert.equal(compactionInFlight()?.owner, prinny.PRINNY_OWNER, "and leaves its hold alone");
    await host.run("end");
  });

  it("the stuck ladder waits for it instead of asking again", async (t) => {
    t.mock.timers.enable({ apis: ["setTimeout"] });
    const host = await makeHost({ percent: 90 });
    prinny.beginCompaction(prinny.PRINNY_OWNER);
    await saturatedAndStuck(host);
    assert.equal(host.compactions.length, 0);
    assert.match(host.notices.join("\n"), /prinny-channel is already compacting — waiting/);
    host.sent.length = 0;
    prinny.endCompaction(prinny.PRINNY_OWNER);
    t.mock.timers.tick(60_000);
    assert.equal(host.sent.at(-1)?.details.kind, "stuck", "the turn is still scheduled");
    await host.run("end");
  });

  const requests: [string, () => Promise<Host>][] = [
    [
      "the context ladder",
      async () => {
        const host = await makeHost();
        await host.run("start ship it");
        await host.turn("", overflow);
        return host;
      },
    ],
    [
      "the stuck ladder",
      async () => {
        const host = await makeHost({ percent: 90 });
        await saturatedAndStuck(host);
        return host;
      },
    ],
  ];
  for (const [name, ask] of requests) {
    it(`${name} holds it until pi reports back`, async () => {
      for (const finish of ["onComplete", "onError"] as const) {
        const host = await ask();
        assert.equal(compactionInFlight()?.owner, LOOP_OWNER);
        host.compactions[0][finish]?.(new Error("summarizer failed"));
        assert.equal(compactionInFlight(), undefined, finish);
        await host.run("end");
      }
    });

    it(`${name} releases it when the run was stopped meanwhile, and starts nothing`, async () => {
      const host = await ask();
      await host.run("stop");
      host.sent.length = 0;
      host.compactions[0].onComplete?.(new Error("unused"));
      assert.equal(compactionInFlight(), undefined);
      assert.equal(host.sent.length, 0);
      await host.run("end");
    });
  }

  it("a compact() that throws releases it and the loop goes on", async (t) => {
    t.mock.timers.enable({ apis: ["setTimeout"] });
    const host = await makeHost({ percent: 90 });
    host.ctx.compact = () => {
      throw new Error("stale runtime");
    };
    await saturatedAndStuck(host);
    assert.equal(compactionInFlight(), undefined);
    host.sent.length = 0;
    t.mock.timers.tick(60_000);
    assert.equal(host.sent.at(-1)?.details.kind, "stuck");
    await host.run("end");
  });
});
