# Gotchas

Non-obvious failure modes: Ghidra behaviour, this server's transaction model, and RE practice.
Read this when a tool behaves unexpectedly. Promote durable rules into SKILL.md.

## Transactions, batch and execute

- **One failing op discards the whole batch.** That is the point, but it means a single
  phantom variable or stale name costs every other edit in the batch. The error carries
  `op_index`, `tool` and `error_type`: fix that op and resend. `dry_run=true` checks a plan
  without keeping anything.
- **A renamed symbol's old name is gone inside the same batch.** `FUN_00401000` used as an
  address after `rename_function` fails with `NotFound`. Use `"$N.address"` from the rename.
- **`$N` must point backwards.** A reference to the current or a later op fails with
  `InvalidReference`. A whole-string `"$N.path"` keeps the JSON type (int stays int);
  `"${N.path}"` inside a longer string becomes text.
- **Refused inside batch (`InvalidOp`)**: `open_database`, `close_database`,
  `save_database`, `wait_for_analysis`, `undo`, `redo`, `run_auto_analysis`,
  `reanalyze_range`, `set_image_base`, `run_ghidra_script`, `list_targets`, and the meta
  tools. Most of these are also missing from `tools.<name>` inside `execute` (AttributeError).
  Call them on their own.
- **`revision` moves on every transaction, including rolled-back ones.** Take the revision
  from your latest result (success or error), not from an earlier read, before passing
  `if_revision`.
- **`operation_id` replays only successful writes.** A retry with the same id after a failure
  runs again. Results of the last 256 successful writes are kept per worker.
- **`execute` timeout is checked between Python lines.** One long Java call (a decompile of a
  huge function, a big memory scan) can overrun `timeout_s`. Break long work into Python-level
  loops.
- **`execute` returns `str()` of Java objects.** Build plain dicts, lists, ints and strings
  yourself. Java `byte` values are signed in Python: `b & 0xFF`.
- **`execute` output caps**: stdout 64 KiB, result 256 KiB (`truncated` says so). Return
  counts and the first N items, not everything.
- **`run_ghidra_script(timeout_s=...)` stops a Python script at its next line, but a Java
  script only where it checks the monitor** (`monitor.checkCancelled()` or a Ghidra API that
  takes it). A Java loop that never checks runs on and blocks that database. A timeout rolls
  the script's changes back.
- **Nothing is on disk until `save_database`.** Batches, execute and scripts change the open
  program only. `close_database` saves by default.

## Version Tracking

- **Opening or closing a Version Tracking session clears the target's undo history.**
  Ghidra joins the session to the program's transactions; `version_track`,
  `auto_version_track` and `match_functions(algorithm="vt"|"bsim")` report
  `undo_history_cleared`. Undo what you want undone first.
- **While a session is open, one undo step covers the program and the session**: undoing an
  apply reverts the copied markup and the accepted statuses together.
- **The source is read as last saved.** Unsaved edits in the source database are invisible to
  VT; `version_track` refuses (`UnsavedSource`) unless `save_source=true`.
- **Similarity scores are per correlator.** Exact and symbol-name correlators give 1.0; the
  reference correlators give less even for unchanged code. Compare scores within one
  correlator, and use `view="best"` for the merged one-to-one pairs.
- **A tool call that never returns**: restart the server with `GHIDRA_MCP_STALL_DUMP_S=<seconds>`
  and `RE_MCP_LOG_DIR=<dir>`; a call running that long writes every Python and Java thread's
  stack (with lock owners) to the worker's log. Do not use `jcmd` on a worker: the JVM prints
  its dump on stdout, which is the MCP channel, and the worker is lost.
- **Identical bodies cannot be told apart by body.** Two functions with the same code (two
  `*_end` cleanup routines) can be swapped by any body-based matcher, BSim included. Check
  names, callers or data references for such pairs.

## Decompiler variable edits

- **A wider type can silently delete a neighbouring stack variable** (measured, Ghidra 12.0):
  retyping a 4-byte local to 8 bytes over its neighbour keeps the edit and removes the
  neighbour. `edit_decompiler_variables` refuses with `EditDisplaced` unless
  `allow_displace=true`; it reads every edit back and reports what did not hold.
- **Decompiler storage strings are not unique** (two variables can both be `RBP:8`, several
  flags `ZF:1`). Address variables by name, or by storage plus the first-use address.

## Types and prototypes

- **`uint8_t`, `size_t` and SDK typedefs fail to parse** unless a type archive defines them:
  `int f(uint8_t *buf, size_t len)` raises a C ParseException; `int f(byte *buf, uint len)`
  works. Use Ghidra builtins.
- **Plate comments survive `set_function_prototype`** on this server (measured). Older notes
  that a prototype change wipes plate comments do not apply here.
- **Re-read locals after a prototype change.** It re-runs the decompiler; take local names
  from a fresh `list_decompiler_variables`, not from one read before the change.
- **The decompiler's display type can differ from the stored type.** Trust
  `list_decompiler_variables`, and set types explicitly.
- **`apply_type_at_address` needs the exact, case-sensitive type name**; `set_type` accepts C
  spellings (`char *`, `unsigned short`) and matches names case-insensitively.
- **Deleting a type that is still used is refused** (`TypeInUse`, with the uses listed):
  Ghidra would silently turn every use (data, return types, parameters, locals, members,
  typedefs) into `undefined`. Retype the uses first, or pass `force=true` and read
  `replaced_uses`.

## Wrongly non-returning callees

The "Non-Returning Functions - Discovered" analyzer marks a callee `noreturn` when enough
of its call sites look like dead ends (an error path, a call followed by padding). Every
call to it then loses its fall-through, and the code after each call is left undefined or
cleared: handlers vanish, functions end early, `find_code_gaps` grows. Symptom: a call with
no fall-through edge, no `ret` or epilogue after it, and a callee that plainly returns.

Fix: `set_function_flags(address=<callee>, noreturn=false)`, then
`clear_flow_and_repair(address=<a call site>)` to rebuild the code it cut off (one undo
step). On a fresh import of a binary where this keeps happening, turn the analyzer off
first: `configure_analyzer(name="Non-Returning Functions - Discovered", enabled=false)`,
then `run_auto_analysis`.

## Strings and xrefs

- **Strings and xrefs exist only after the analyzers that create them ran.** On a program
  opened without auto-analysis, `list_strings` and `get_xrefs_to` can be nearly empty. Run
  `run_auto_analysis`, or search raw bytes (`search_bytes` with the string's ASCII hex).
- **Test a negative with a positive control.** Before concluding "this string is never used",
  run the same search for a string you know is used.
- **`get_xrefs_to` reaching its `limit`** (default 100) is a signal: a global with 100+
  references is a central state or config variable.
- **`get_xrefs_to(context_lines=N)`** returns the decompiled lines around each reference,
  decompiling the page's referencing functions in parallel (a few seconds for ~50 callers).
  `context` is empty for references outside any function (pointer tables, unwind data).

## Addresses and porting between builds

- **How a string becomes an address.** `0x401000` is hex. Zero-padded digits (`00401000`,
  what Ghidra and `str(addr)` print) are hex. Other all-digit strings (`4198400`) are
  decimal. A word spelled like hex (`dead`, `cafe12`) is a symbol name when one exists,
  and the number only otherwise. When in doubt, write `0x`.

- **Ghidra addresses include the image base.** Read `image_base` from `get_database_info`;
  RVA = Ghidra address - image base, live address = runtime base + RVA. PE EXEs commonly base
  at `0x400000` and DLLs at `0x10000000`, but read the actual value: a relocated module loads
  at a different runtime base than its preferred one.
- **Porting offsets between two builds of one codebase**: anchor ONE global in the new build
  via a unique nearby string (find the string, follow its xref to the function that uses the
  global), then apply the known internal struct deltas from the reference build and check each
  derived address lands on a sane global. Deltas survive global-base shifts only if the struct
  layout is unchanged; after a major version bump, re-verify each field.

## Live-memory RE: match the exact binary the target maps

- **Reverse the exact binary the live process maps, not a same-named local copy.** Offsets
  from one build are garbage against another. Compare `md5sum` and size of the analyzed file
  against the one in `/proc/<pid>/maps` (or pull the mapped file out and analyze that). For a
  stable harness, pin the target's version and reverse that build once.
- **All-zero reads at a plausible base do not prove a wrong offset.** It usually means the
  wrong binary or a global not yet initialized. If several independent globals also read 0
  while the process clearly runs, suspect a build mismatch before your offset math.

## Wine crash-triage misreads

- **"Process terminated cleanly" does not mean no crash.** If a Wine guest installs a top-level
  handler (`SetUnhandledExceptionFilter` / a `__try` around the frame loop) that catches an
  access violation and exits through its own shutdown, the exit looks orderly and
  `winedbg --auto` / interactive winedbg break on nothing (they act only on unhandled or pass
  first-chance silently). Catch it with gdb attached and `catch signal SIGSEGV`: the host
  SIGSEGV fires before the guest handler. See [dynamic-analysis.md](dynamic-analysis.md) §2.
- **The post-crash "Missing shutdown function for X : Y" / "File ... never closed" storm is a
  red herring.** Those are `code=40010006` (`OutputDebugString`) lines from the application's
  normal shutdown audit, which runs on any quit. Grep for the single `code=c0000005` above
  them. A storm with no `c0000005` means a controlled exit, not a crash.
- **Do not NOP a guest's `SetUnhandledExceptionFilter` call to force the crash unhandled.** In
  an MSVCRT-static binary those call sites are CRT internals (install, then restore), and
  NOPping them breaks CRT exception setup and boot. Use a host-level SIGSEGV catcher.
