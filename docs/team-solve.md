# Team solve in Anthropic mode

`/team-solve` is a durable workflow for work that benefits from several fresh
Claude contexts. It ports the GVS5H/Memdoor
plan → ideate → solve → verify loop from the Codex team-solve project into pi,
with what Memdoor's built-in team-solve and team-solve-fanout measured after it
(Nov 2026): direct attempts first, a reproduction beside the check, an
independent judge, and a net that never ends on a tree worse than one the check
already passed.

The task can be just a sentence. A verification command, when there is one, is
the authority on completion: a planner, manager, reviewer, or judge can explain
a result, but none can turn a nonzero exit status into success, and the judge
can fail a change the check passes. The orchestrator stores and reruns the
command without rewriting it. When no command can check the work, the review
and a fresh judge must both pass it, and the result says **judged, not
checked**.

## Requirements

- Anthropic mode is active: `STACK_BACKEND=anthropic`.
- `ANTHROPIC_API_KEY` is present in the environment or gitignored `.env.local`.
- `/team-solve` is enabled with `TEAM_SOLVE_ENABLED=1` (the default).
- `python3` and the `git` binary are available. The workspace itself need not be
  a git repository: outside one, a private shadow repository tracks the run.

The extension is loaded only by the Anthropic launcher path. Switching the
configuration back to local mode requires the usual pi relaunch; the running
session keeps the command it launched with.

## Quick start

From the project pi should edit:

```text
/team-solve run "Implement the missing parser and cover its edge cases" --check "python3 -m pytest -q"
/team-solve run "Rename ReadConfig to LoadConfig everywhere; go test ./... must pass"
/team-solve run "Write docs/branching.md for new teammates" --until "it names the feature/ prefix and the review rule"
```

- With `--check`, that command is the check.
- Without it, the planner settles one: the command the task names ("Check:
  `go test ./x/` passes"), else the project's own tests scoped to the task.
  When nothing can be run, the check is **the judge**.
- `--until "sentence"` is your end condition in your own words. It goes into
  the task every role reads and becomes the first line of Done when, word for
  word; the review and the judge fail the work while it does not hold.

The command starts a detached orchestrator and returns immediately. It does not
hold the pi session open for a multi-hour or multi-day run.

The process survives leaving or replacing the interactive pi session. It does
not survive a host reboot or container teardown; launch pi again in the same
workspace and use `/team-solve resume`, which reuses the persisted role ledger.

```text
/team-solve status
/team-solve logs
/team-solve logs --role solve
/team-solve check
/team-solve resume
/team-solve stop
```

Use `/team-solve preview --check "pytest -q"` to print the role/model allocation
without spending tokens.

## Workflow

Every role is a new `pi --mode json --no-session` process. Roles do not share a
conversation; they communicate through the run ledger. The role processes also
disable discovered extensions, skills, context files, and MCP servers so a
team run is reproducible and does not recursively start another team.

The method follows Memdoor's built-in team-solve (Nov 2026): start with the
single call, and spend the team only when it does not pass.

```
base snapshot ─ [baseline] ─ route ─ plan ─ [baseline] ─ reproduce? ─ attempt a ─ attempt b ─ attempt c ─ pick ─ test-0
                                                                                                         │
                      ┌──────────────────────── passed ──────────────────────────────────────────────────┤
                      ▼                                                                                   ▼ did not pass
            review ─(FAIL)─ fix ─ recheck ─ judge ─ keep                 ideate A ‖ B ─ solve ─ check ─ triage ─ review ─ manager ─ repair … (rounds)
                      │                                                                      └──────────── judge ─ keep ──┘
                      └──────────────────────────────── final check ─ audit ─────────────────────────────┘
```

1. **Base snapshot and baseline.** The tree as found is snapshotted (see *The
   keep net*). With `--check`, the check runs once on it.
2. **Route and plan.** Haiku picks the workload profile. The planner, one call
   with no tools on an outline of the project, writes `plan.md`, and its first
   sections become `contract.md`: the Deliverable, the Check, whether to
   reproduce, the Scope (the paths the work may touch), and Done when. A section
   the planner leaves out is filled safely: the Scope from the paths the task
   names, else `.`; Done when from the prompt itself. `--until "sentence"` is
   the first line of Done when, word for word.
   **The Check.** `--check` is the Check, and the planner copies it. Without
   one, the planner settles a command from the project (its tests, build or
   linters, scoped to the task); else the command the prompt names
   (`Check: go test ./x/ passes.`); else `judge`, when nothing here can check
   the work. A command the planner settled runs once on the tree as found
   before any attempt: its baseline. A command the shell cannot run there
   (exit 126 or 127) is dropped and the judge decides, with a warning.
3. **Reproduce.** When the planner reads a defect in the prompt, or the check
   already passes before any change, one worker writes `repro`. It is an
   executable in the run directory that exits non-zero while the defect is
   there. It is run on the tree as found: one that passes there reproduces
   nothing and is set aside, and so is one that cannot run (exit 126 or 127).
   The proven text is kept in `state.json` and written back before every use, so
   a role that edits the file changes nothing. From then on it runs beside the check, and the
   work passes only when both do.
4. **Direct attempts.** Three agents (`--attempts`, default 3) each do the
   task as the prompt is written, one after another on the tree as found. Each
   also writes its own small check that fails on the tree as found. Each attempt
   is snapshotted and the tree goes back to the start for the next.
   What a role or a check leaves running is stopped when it ends, so it cannot
   write into the next candidate.
5. **Pick.** Every attempt runs under the check, and every attempt's own check
   runs on every other attempt. The pick ranks by the operator's check, then by
   points from the other attempts' checks, then by the smaller change. The
   winner goes into the tree.
6. **test-0.** The check, the scope report, and the replay of edited tests run
   on the pick. A pass goes to the review. Anything else goes to the team, which
   starts from the picked attempt.
7. **Direct path.** One tool-less review call on the diff, the check output,
   and the scope report. When nothing ran that could decide (no command, or a
   check that cannot decide), a review PASS goes to the judge too. A review
   FAIL, or a judge FAIL there, gets one `fix` turn. The fix replaces the
   attempt only when it passes the check, the judge does not fail it, *and* the
   reproduction passes. Without a reproduction both pass the tests, and it is
   the review's word against the attempt. With no command, the judge is that
   check: a fix the judge passes replaces the attempt. Otherwise the attempt
   goes back and the fix is saved at `refs/team-solve/<run>/fix`.
8. **Team path.** Two tool-less ideators propose in parallel. The solver
   corrects the picked attempt. Then check, triage, review, and manager run each
   round, and repair rounds continue until the check passes and the manager says
   DONE, for up to ten rounds by default. Every round that passes the check is
   snapshotted. With no command to decide, a round the review passes goes to
   the judge, and a judged PASS is snapshotted the same way.
9. **Judge and keep.** One fresh tool-less call that has seen none of the
   team's reasoning judges the final change against the prompt. It can rule
   the reproduction `wrong`, which discards it, and the check becomes the
   command alone. If the final tree is not proven, the latest snapshot that
   passed goes back, and the final tree is saved at
   `refs/team-solve/<run>/team-final`.
10. **Final check and audit.** The final check (with the reproduction and the
    replay) decides, and the audit writes the handoff.

**Done when holds only what the prompt asks.** The planner's contract is a
reading of the prompt. The reviewer, manager, and judge fail work only on what
the prompt asks for. A Done when line marked `(inferred)`, or one asking for
what the prompt does not (a changelog entry, docs, a test of some shape), is a
note, never a FAIL.

**The scope report** lists every changed file with lines added and removed. A
file outside the contract's Scope is reported, not reverted. The Scope is the
planner's guess, and a fix may need a sibling file. Edits to agent instruction
files (`AGENTS.md`, `CLAUDE.md`, `.pi/`, `.claude/`) are always flagged.

**Edited tests are replayed.** When a change edits a test file that existed
before, the check runs again with those files as they were. Tests that fail
there, and pass both on the tree as found and on the change, go to one
tool-less call that decides, for each, whether the prompt asks for that case to
change. A broken test the prompt does not ask about fails the work: the attempt
goes to the team, a round does not count as passing, and the final status is
failed.

**HEAD stays put.** A role that commits, checks out, or switches branches is
undone after its turn. A commit, on the run's branch or on a new one, is undone
with `reset --soft`, so the work stays in the tree. The change is recorded as a
warning. While a run is stopped HEAD is yours: `resume` goes on from wherever
your commits or a branch switch left it.

**A role failure is one failed attempt.** Planner, ideator, attempt, solver,
reviewer, manager, judge, and audit failures (timeouts, crashes, cut-offs that
cannot be summarized) are recorded as warnings, and the run goes on. Operator
stop and the total budget still end the run.

### Fanout

`--fanout` (or `TEAM_SOLVE_FANOUT=1`) adds upstream's team-solve-fanout steps:

- **survey** (before the plan): every code path the task goes through,
  siblings included. The planner's outline includes it.
- **cases**: what the task leaves unstated, each case settled by the task's
  words, else by sibling code, else `unclear`.
- **paths**: one check per surveyed code path, each proven to fail on the tree
  as found. They only rank attempts and never decide the run.
- **attempts**: attempt a is the plain call; the others read the survey and
  the case list. After three, attempts continue (five at most) while the leaders
  tie on checks that tell attempts apart.
- **pick**: a tie goes to consensus (the leader whose added lines the other
  leaders share most), then to attempt a, not to the smaller change.
- **diverge**: after a failed pick, one tool-less call reads every attempt's
  change and the pick's record and writes `divergence.md`. The first solve
  becomes a rework that keeps the favoured skeleton and settles the deciding
  cases.
- **fallback**: when the review failed, or the final check fails the work keep
  kept, the next-ranked attempt replaces it if it passes the check and the
  judge.

A check the planner settled counts only the failures a change adds, as
`--baseline-failures allow` does for the operator's: it was the planner's
choice, not a promise that the tree passes it.

A passing baseline short-circuits the run only when no goal was given (the task
is then "make the check pass"). With a goal, a check that already passes proves
nothing, and a reproduction is written instead. Completed stages, and the
finished parts of each round (work, check, triage, review, judge, manager), are
recorded in `state.json` and never rerun, so a resume goes on in the part it
stopped in. Completed role markers are reused only when both the prompt and the
evidence files the role read are unchanged.

## Model allocation

The `coding` profile is the primary path:

| Role | Claude model | Effort | Access |
| --- | --- | --- | --- |
| Router, failure triage, cut-off summary | Haiku 5.5 | medium | read tools only |
| Plan | Fable 5.2 | high | no tools (gathered outline) |
| Manager, final audit | Fable 5.2 | high | read tools only |
| Judge | Fable 5.2 | high | no tools (task, contract, diff, reproduction) |
| Diverge (`--fanout`) | Fable 5.2 | high | no tools |
| Independent ideators, review, readonly-justify | Sonnet 5.5 | high | no tools (gathered evidence) |
| Survey, cases (`--fanout`) | Sonnet 5.5 | high | read tools only |
| Direct attempts, implementation | Opus 5.5 | high | read/write/bash |
| Reproduce, fix, repair, path checks (`--fanout`) | Opus 5.5 | high | read/write/bash |

New roles take the model of the role whose work they share: the attempts follow
`solve`; reproduce, fix, and paths follow `repair`; readonly-justify, survey,
and cases follow `review`; the judge follows `audit`; diverge follows
`manager`. The no-tool roles run `pi --no-tools` with one `@file` holding the
evidence: an agent planner or reviewer took minutes to read what the
orchestrator gathers in a second, and an agent ideator did the task instead of
proposing.

Other profiles preserve the same separation while shifting cost:

| Profile | Intended work |
| --- | --- |
| `auto` | Classify the task with Haiku, then select one of the profiles below |
| `coding` | Complex implementation, debugging, tests, builds, and agents |
| `everyday` | Routine fixes, small implementations, tests, and build chores |
| `research` | Fable plans and solves; Sonnet supplies a second research path |
| `writing` | Sonnet plans, solves, and repairs; Opus reviews; Fable audits |
| `general` | Mixed work without a clear category |
| `high-volume` | Haiku handles most roles; Sonnet manages and reviews |

The planner emits an initial checklist and the manager owns it thereafter,
marking items done, merging or dropping stale work, adding new work, and saving
the curated list to `tasks.json`. An Opus or Fable worker cut off at its output
limit is summarized by Haiku; the partial reasoning, summary, and any workspace
changes remain available to the next manager instead of being discarded.

Runs with a multi-day horizon promote planning, management, and audit to Fable
on every profile, even when execution stays on Sonnet or Haiku. The Haiku
router classifies that horizon from the task; force it for an explicit-profile
run with `--multi-day`.

The model ids and effort levels are configurable in `.env` or `.env.local`:

```dotenv
TEAM_SOLVE_FABLE_MODEL=claude-fable-5-2
TEAM_SOLVE_OPUS_MODEL=claude-opus-5-5
TEAM_SOLVE_SONNET_MODEL=claude-sonnet-5-5
TEAM_SOLVE_HAIKU_MODEL=claude-haiku-5-5

TEAM_SOLVE_FABLE_THINKING=high
TEAM_SOLVE_OPUS_THINKING=high
TEAM_SOLVE_SONNET_THINKING=high
TEAM_SOLVE_HAIKU_THINKING=medium
```

The Fable tier is deliberately reserved for long-horizon planning, management,
and audit; the coding profile gives actual file-writing work to Opus. Haiku is
used where latency and cost matter more than sustained reasoning. The
`high-volume` profile is selected by the router for explicit batch, bulk, or
high-volume classification and extraction work, and can also be forced with
`--profile high-volume`.

## Budgets and controls

Defaults are sized for unattended work:

| Key | Default | Meaning |
| --- | --- | --- |
| `TEAM_SOLVE_MAX_HOURS` | `72` | Total wall-clock budget for the run |
| `TEAM_SOLVE_MAX_ROUNDS` | `10` | Maximum solve/repair rounds |
| `TEAM_SOLVE_ROLE_TIMEOUT` | `4h` | Per-role process limit |
| `TEAM_SOLVE_CHECK_TIMEOUT` | `1h` | Per-check limit |
| `TEAM_SOLVE_ROLE_RETRIES` | `1` | Retries after a failed role process |
| `TEAM_SOLVE_MULTI_DAY` | auto | Set `1` to promote long-horizon roles to Fable |
| `TEAM_SOLVE_ATTEMPTS` | `3` | Direct single-call attempts before the team (0-5; 0 turns them off) |
| `TEAM_SOLVE_FANOUT` | `0` | Set `1` for the fanout steps on every run |
| `TEAM_SOLVE_BASELINE_FAILURES` | `strict` | `allow`: a check failing before the run counts only new failures |

The total budget bounds every child call and check. Expiring it stops the run
with a resumable error rather than starting another expensive role. When a state
already passed the check, that state goes back into the tree, and the unfinished
work is saved at `refs/team-solve/<run>/team-final`; `resume --max-hours N`
takes it up again.

Pass `--max-hours`, `--rounds`, `--role-timeout`, and `--check-timeout` to
override them for one run. `--improve` runs the full team even when the baseline
check already passes and continues through the requested rounds instead of
stopping at the first passing check. `/team-solve stop` lets a git command in
progress finish, terminates the active role or check and its descendants, then
records the run as stopped. It leaves the tree as it is.
`/team-solve resume --max-hours N` continues an unfinished run with a fresh
total budget. A failed run, or a solved one whose check no longer passes, goes
on with up to `--rounds` new rounds. If you changed the tree since it finished,
those rounds start from your tree and never put an older candidate back.

## The check contract

The check is a shell command, supplied by the operator or settled by the
planner, run in the workspace with `bash --noprofile --norc -c`. Use an
existing objective test, build, or reproduction command:

```text
/team-solve run "Fix the race" --check "go test ./..."
/team-solve run "Reproduce and fix issue 42" --check "python3 scripts/repro.py"
```

The command does not get `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` or
`ANTHROPIC_OAUTH_TOKEN`: it runs project and model-written code, and what it
prints goes into prompts and logs. A check that calls the API has to read its key
from somewhere else, such as a file or another variable.

Exit 0 is the only success signal from the command. A timeout is a failure, and
so is more than 50 MB of output (exit 125).
The work passes when the command exits 0, the reproduction (when there is one)
exits 0, and the replay of edited tests finds no test broken that the prompt
does not ask to change. A judge FAIL fails a run whose check passes. Nothing
turns a failing check into a pass, except one explicit option:

With no command, the review and the judge decide, and `status`, the summary and
`result.json` (`check_kind: judge`) say **judged, not checked**.

`--baseline-failures allow` is for a check that already fails before the run
for reasons unrelated to the task. The failing tests are read from the log
(pytest's summary, unittest's and Django's `FAIL:`/`ERROR:` headers, `go test`'s
`--- FAIL` and package lines). The change passes when it adds no failing test,
and the summary says how many failures were already there. A change that fails
exactly as before while touching nothing in the Scope still fails, and so does
one after which the log no longer lists its failing tests although it did before:
the test run itself broke. When the log named no tests before the run either, the check cannot decide, and only a judge PASS passes the run.
The default, `strict`, takes the exit status as it is. Point the check at the
task's own tests when you use `allow`. Roles are told not to weaken tests, delete coverage, or special-case
sample inputs. If the check does not already exist, create or review it before
starting an unattended run.

The implementation and repair roles receive `bash`, `edit`, and `write`. Their
prompts forbid changing the check or expected test data, and the orchestrator
does not alter them. There is no integrity manifest or filesystem sandbox
around those tools, so an operator-supplied check should be reviewed before
unattended use just like the repository it tests.

## Isolation boundary

Each role gets a fresh pi process, no session, no project extensions, no MCP
servers, an isolated `HOME`, and an allowlisted environment. Read-tool roles do
not receive `bash`, `edit`, or `write`, so they cannot modify the workspace
through pi's tools.

This is capability separation, not a filesystem jail. Pi reads files as the
same operating-system user, and the writable implementation and repair roles
can access paths that user can access. Use a container, VM, or other
filesystem policy when the task itself must be confined to the workspace.

## The keep net

Snapshots are git tree objects, never stashes or commits on your branch. The
working tree is added to a temporary copy of the index, so your own index is
never written. The tree is kept alive under `refs/team-solve/<run-id>/<name>`.
A restore applies the difference between the tree now and the snapshot to the
working tree only. Ignored files, secret-looking files (the same exclusions as
the diffs), and `.team-solve/` are never captured or touched, and HEAD never
moves. That holds when a role edits `.gitignore` too: the ignore rules go back
first.

A restore never discards content no snapshot holds, such as an edit you made
while the run was stopped: it saves the replaced tree as
`refs/team-solve/<run-id>/replaced-<tree>` and names that ref in the log, and in
a warning when it is the first restore after a start or resume. A change that appears while `survey` or `cases` runs is yours, since they cannot
write, and becomes part of the tree as found.

Two things are outside the snapshots. Files inside a **submodule** are not rolled
back between attempts and the review does not see them; the run warns when the
project has any. A git repository a role creates inside the workspace is left
where it is.

Snapshots: `base`, `attempt-a`…`e`, `direct`, `round-NN` (each round that
passed), `fix`, `team-final`, `pre-fallback`, `replaced-*`, and `readonly-*`
(taken around a replay of edited tests). List them with
`git for-each-ref refs/team-solve/<run-id>`. Restore one with
`git diff <now-tree> <ref>^{tree} | git apply`, or read a file with
`git show <ref>:<path>`. Delete them with
`git for-each-ref --format='%(refname)' refs/team-solve/<run-id> | xargs -n1 git update-ref -d`.

Outside git, or in a directory its repository ignores, a bare shadow repository in `.team-solve/shadow.git` with the
workspace as its work tree holds the same snapshots and refs, so a plain folder
gets every attempt, the keep net, the scope report, and the replay of edited
tests; run the commands above with
`GIT_DIR=.team-solve/shadow.git GIT_WORK_TREE=.`. The project never becomes a
repository.

## Artifacts

Each run writes under `.team-solve/runs/<run-id>/`:

```text
task.md                 task statement given to every role (the Prompt, and --until)
contract.md             Deliverable, Check, Reproduce, Scope, Done when, from the plan
repro                   the reproduction, when one was written and proven
repro.unproven          a reproduction that passed on the tree as found
repro.rejected          a reproduction the judge ruled misreads the prompt
keep.txt                which candidate the run kept, and why
survey.md, cases.md     --fanout inputs; paths/ holds the path checks
attempts/<x>/check      each direct attempt's own check
base.index              git index of the base snapshot, the start of every later one
state.json              durable phase, stage, role, usage, budget, and check state
result.json             final machine-readable handoff
tasks.json              manager-curated task ledger
round-NN/plan.md        planner output
round-NN/*.context.md   the evidence file each no-tool role received
round-01/attempts/      each direct attempt's summary
round-01/pick.txt       the pick: every check on every attempt
round-01/pick/          the logs of those checks
round-01/direct-check.log, direct-scope.txt
                        test-0 on the picked attempt
round-NN/scope.txt      the scope report for that round
round-NN/readonly.md    tests broken and hidden by edits, when any
round-NN/judge.md       the judge's verdict
round-NN/tasks-initial.json
round-NN/tasks-before.json
round-NN/proposals/     ideator A and B outputs
round-NN/*.jsonl        raw pi event streams per attempt
round-NN/check.log      captured verification output
round-NN/diff.txt       every change since the run started, with the scope report
round-NN/scope.txt      each changed file against the Scope
round-NN/judge.md       the judge's verdict, when it ran
round-NN/*.cutoff.md    partial output from a role cut off at its limit
round-NN/cutoff.md      Haiku summary of the cut-off attempt
round-NN/*.md           triage, review, manager, repair, and audit ledgers
final-check.log         authoritative final check
final-diff.txt          final change snapshot
```

`.team-solve/` is private runtime state. It carries its own `.gitignore` because
it can contain source diffs, prompts, logs, and workspace paths. It should not be
published or copied into a public repository.

**Snapshots.** Each state of the workspace is a git tree written through a
private index, so the project's index, branch and stash are never touched, and
the diff since the start shows neither the operator's own uncommitted work nor
a file untracked before the run as the team's. Sensitive paths are excluded from every
snapshot, so their contents never enter the object store: `.env*`, `*.pem`,
`*.key`, `*.p12`, `*.pfx`, `id_rsa`, `id_ed25519`, `credentials`, and data files
(`.json`, `.yaml`, `.toml`, `.ini`, `.txt`, ...) with `secret` or `credential` in
their name, in any case. A source file such as `secret_utils.py` is snapshotted,
rolled back and reviewed like any other. A role that moves
HEAD has it put back. Outside a git repository the shadow repository provides
the same diffs and snapshots. The run's refs (`refs/team-solve/<run>/`) stay
until you delete them (see *The keep net*).

## Direct command-line use

The pi command wraps the same orchestrator:

```bash
python3 /path/to/checkout/scripts/team-solve/team_solve.py \
  run --dir /path/to/project \
  "Fix the failing build" \
  --check "make test"
```

This is useful for automation that does not have a live pi session. The
backend and credential checks are the same.

## Failure behavior

- Missing Anthropic mode or key, another process that owns the run, or nothing to
  resume: immediate preflight error in the session, no model call.
- Role process failure: one retry by default, then a warning; the run goes on
  without that role's output.
- Provider outage (rate limit, overload, connection failure) after pi's own
  retries: the role waits 30 s, doubling up to 15 minutes, for as long as the
  budget lasts, and no retry is used up. An empty credit balance, a reached
  spending limit or a rejected key ends the run at once with a resumable error.
- Solver/repair output limit: the partial reasoning and text are saved, Haiku
  summarizes them, and the check still decides whether the work succeeded.
- Failed check: the manager must continue; `STATUS: DONE` cannot override it.
- A later round breaks a passing tree: keep puts back the latest snapshot that
  passed and saves the final tree aside.
- A run made by the previous state version: `resume` refuses it, because it has
  no snapshot of the tree as found. Start again with `--fresh`.
- Malformed JSONL, a missing `agent_settled`, an aborted run, or a non-`stop`
  assistant stop reason fails that attempt instead of treating partial output
  as a completed role.
- Budget or timeout: the current process group is stopped and the state is saved.
- Final audit failure: the check verdict remains authoritative and the warning
  is recorded in `state.json` and `result.json`.

Anthropic pricing applies to every role process. `/team-solve preview` and
`/team-solve status` are free ways to inspect the allocation and progress.
