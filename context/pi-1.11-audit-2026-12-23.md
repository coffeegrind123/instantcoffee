# pi setup audit against 1.11.0, 2026-12-23

Follows `pi-1.4-audit-2026-10-31.md`. The box had pi 1.8.0; `PI_AUTO_UPDATE` installs
npm latest (1.11.0) at the next launch, so 1.11.0 was the target. Every extension,
the launchers, team-solve and the Ovis scripts were read in full. Each defect was
reproduced on the old code before it was fixed, and its test fails there.

## What changed in pi since 1.4 that this stack depended on

| pi | Change | Effect here |
| --- | --- | --- |
| 1.5 | `pi.exec` reports 143, not 0, for a killed child; `truncated` added | verdicts already read `killed` first; comments and stubs corrected |
| 1.6.1 | `showCacheMissNotices` became `notices.*`; pi migrates the old key once | `PI_SHOW_CACHE_MISS_NOTICES` had stopped working |
| 1.7 | `PI_TELEMETRY` and `enableInstallTelemetry` removed | both dropped here |
| by 1.8 | a tool's returned `isError` counts; MCP results keep it | failures no longer have to be recognised from their text |
| by 1.8 | a `tool_result` hook that replaces `content` drops `structuredContent` | codemode scripts got a string instead of an object |
| 1.11 | the `pi` binary links to `dist/bundle/` | a test that looked beside it skipped in CI, and hid a failure |

## Rules that came out of it

- **A `tool_result` hook leaves nested calls alone** (`parentToolCallId`): the script
  reads that result, and what the script returns passes the hook itself.
- **The launcher names what it exports** (`stack_export`, `PI_STACK_LAUNCH_EXPORTS`).
  Scripts in a session otherwise read those values as an operator's override.
- **Trust is a required field on a spawn.** Optional, and absent meaning trusted, is
  how a declined project ran its extensions in a child.
- **A rollback keeps a copy** of what it replaces, under `refs/team-solve`.
- **CI typechecks every extension against the newest pi**
  (`scripts/typecheck-extensions.sh`), and the extension tests may not skip.

## rtk, measured before removal (0.45.0, a repo with 61 commits)

| Command | Real | Through rtk |
| --- | --- | --- |
| `git log --oneline` | 61 commits | 50, no marker |
| `git log` | 61 commits | 10, no marker |
| `git diff --exit-code` | the diff, rc 1 | nothing, rc 1 |
| `find . -name '*.tmp'` with a hidden match | both files | the hidden one missing |
| `pytest --collect-only -q` | 35 lines | "No tests collected", rc 0 |

## Not covered

- Real Ovis and herdr: tested with fakes; the bundle exists only in the pi image.
- A live Matrix homeserver, and model quality with rtk gone.
- The model can still start a new, uncapped `/loop` after a capped one ends. It can
  no longer resume the capped one.
