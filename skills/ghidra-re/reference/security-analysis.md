# Security Analysis

Phase 7 in depth: malware triage, vulnerability triage from dangerous calls, and Android
native libraries. Every step names the tool that does it; each ends with a check.

## Malware: ordered steps

Work in this order. Do not decrypt or unpack before triage says where the payload is.

1. **Triage note.** `get_database_info`, `list_memory_blocks`, `list_imports`,
   `list_exports`, `list_strings(min_length=6)`. Then the capability pass:
   - `find_capabilities` (capa rules over the open program: ATT&CK and MBC per
     function; needs the server's capa extra and a rules directory) and
     `mark_capabilities` to bookmark every match.
   - `find_crypto_constants` for AES, SHA, CRC, zlib and other table-driven
     algorithms. It cannot see table-free ciphers (XOR loops, RC4, a hand-written
     ChaCha): for those, read the loops `find_capabilities` flags as encoding.
   - `find_import_references(name=...)` on the APIs that matter (allocation with
     execute permission, process injection, registry, network, crypto).

   Check: one paragraph naming the packer verdict (below), the capabilities found and
   the functions they point at.

2. **Packed or not.** Call it packed when two or more hold:
   - sections with odd names, or a block both writable and executable;
   - imports that are mostly LoadLibrary / GetProcAddress / VirtualAlloc (or
     dlopen / dlsym / mmap);
   - few functions for the file size, few readable strings;
   - a large high-entropy block no code reads directly.

   Search for embedded files: `search_bytes(pattern="4D 5A 90 00")` (PE),
   `"7F 45 4C 46"` (ELF), `"50 4B 03 04"` (zip). Rule out a stock installer before
   hunting for an unpacking entry point: a large overlay, 100-300 imports, and strings
   such as `Inno Setup Setup Data (` or `Nullsoft` mean the payload is the installer's
   archive, not a custom stub.
   Check: the verdict and, when packed, the address of the payload and the code that
   reads it.

3. **Is the blob reachable?** Before decrypting a high-entropy resource, section or
   overlay, find what reads it: `get_xrefs_to` on its start; the resource name searched
   as UTF-16LE (`search_bytes` on the encoded bytes); references to resource-enumeration
   APIs; `find_code_gaps` for code no function covers. An overlay that is only an
   Authenticode signature is not a payload.
   Check: the function that reads the blob, or the evidence that nothing does.

4. **Decrypt and verify.** Read the decoder's arguments from its callers, not from its
   own `param_N`: `get_call_arguments(function=<decoder>)` lists every call with each
   argument's constant, string or expression; `find_register_value` reads one register
   at one call. Re-read the ciphertext two ways (the data as typed, and `read_bytes`).
   To get the plaintext without reimplementing the decoder, run it:
   `emulate_function(address=<decoder>, arguments=[{"hex": "<ciphertext>"},
   {"size": 256}, {"value": <len>}])` returns the return value and every buffer after
   the run (`buffers[i].text`). Check `stubbed_calls` first: calls into imports return
   0 and their effects are missing. A decoder inlined into a large function cannot be
   run this way; read its loop instead.
   Write recovered strings into the program in one batch, `patch_bytes` then
   `create_string`, with a label: every xref then reads as plaintext, and `undo` removes
   it. No copy and no reimport are needed.
   Check: each recovered string at its address, and the batch's undo name.

5. **Document.** Phase 2 on every flagged function, callees first.

6. **Findings.** One bookmark per finding, in the order a reader should walk them:
   `set_bookmark(address, category="F-01 C2 config", description=...)`. Verify with
   `list_bookmarks(category="F-")`. For C2 and DGA code record: the algorithm, its seed
   and iteration count, each endpoint's fields, and how a bot ID is derived.

### Malware pitfalls

- Stack strings and ciphertext built from immediates: order the stores by their stack
  offset, not by the order they are written. Compilers reorder the stores.
- One sample often uses several single-byte XOR keys, one per kind of data. Check every
  XOR-with-immediate site: `search_text(pattern="XOR.*,0x[0-9a-f]{2}$")`.
- Go: package paths survive even when `main.*` names are randomised. Linked does not mean
  reachable: confirm a capability through the call graph from `main.main`.
- Go stack-based ABI0: the decompiler's `param_N` do not match the arguments. Read them
  at the call site.
- Stripped MinGW: `main` is the call whose result feeds `exit` after `_initterm`; its first
  call is `__main`. Stripped Cygwin: climb from an application string instead.
- A decoder inlined into a huge function: find its loop by a distinctive constant
  (`find_constant_uses`) and read only that loop's blocks (`get_basic_blocks`).

## Vulnerability triage: from dangerous calls back to input

1. List the sinks present: `list_imports` filtered to the table below, then
   `get_call_arguments(function=<sink>)` for each.

   | Bug class | Sinks |
   |---|---|
   | Overflow | `strcpy`, `strcat`, `sprintf`, `vsprintf`, `gets`, `memcpy`, `memmove`, `strncpy`, `read`, `recv` |
   | Format string | `printf`, `fprintf`, `sprintf`, `snprintf`, `syslog` |
   | Command injection | `system`, `popen`, `execl`, `execve`, `ShellExecute*`, `CreateProcess*`, `WinExec` |
   | Path / file | `fopen`, `open`, `CreateFile*`, `unlink`, `rename` |
   | Memory lifetime | `free`, `realloc`, `delete` |

2. Discard the safe calls: a size argument that is a constant no larger than the
   destination, a format argument that is a constant string, a command that is a
   constant. `get_call_arguments` reports `kind` = constant / string per argument.
3. For each remaining call, follow the non-constant argument back to input
   (`get_call_graph` callers, `analyze_dataflow`): network reads, file reads,
   environment, command line, IPC.
4. Check the guards in the assembly, not only the C: a signed compare (`jl`, `jg`, `b.lt`)
   on a length later used unsigned, and `movsxd` / `movzx` / `sxtw` truncation of a 64-bit
   length to 32 bits. `disassemble_function` around the compare.
5. Bookmark each candidate with its sink, input source and guard, as in step 6 above.

## Android native libraries (.so)

1. **Library type first.** `list_exports`, `list_entry_points`:
   - a business library: many `Java_*` exports, few initializers;
   - a hardened shell: many `.init_array` entries, raw `svc` syscalls, flattened control
     flow, few exports beyond `JNI_OnLoad`;
   - statically linked third-party code: large, with library strings (OpenSSL, curl, ...).
2. **JNI.** `apply_jni_natives` types exported `Java_*` functions (`JNIEnv *env, jobject`;
   every argument when the overload's long name carries them), `JNI_OnLoad` /
   `JNI_OnUnload` (`JavaVM *vm`), and the local GetEnv fills, so JNI calls read
   `(*env)->FindClass(...)`. For natives registered at run time, `find_jni_natives` finds
   the RegisterNatives arrays and the same `apply_jni_natives` names and types them.
3. **Read initializers before `JNI_OnLoad`.** `DT_INIT` and `.init_array` entries run first,
   and string decryption and anti-debug usually live there.
4. **Anti-debug and environment checks.** `list_strings(filter_pattern=...)` for
   `TracerPid`, `/proc/self/maps`, `/proc/self/status`, `frida`, `xposed`, `gdbserver`,
   `ro.debuggable`, `magisk`, `su`. Inline syscalls: `search_text(pattern="^svc")`, then
   `find_register_value(address=<svc>, register_name="x8")` at each hit for the syscall
   number (129 kill, 93 exit, 172 getpid, 117 ptrace, 56 openat, 48 faccessat).
5. **Crypto findings.** Trace each one from the Java method, through the JNI entry, to the
   native function that uses the key. Record where the key, IV and salt come from
   (hard-coded, device-derived, passed from Java, computed at run time) and how the output
   is encoded. Mark values seen only at run time as needing dynamic analysis.

### .so pitfalls

- An `.init_array` entry or a pointer-table target can land inside a function (a block of
  a flattened function). The decompiled code then shows `unaff_x19`-style registers and
  broken flow. The real start is the containing function's entry.
- Under control-flow flattening, do not infer parameters from the registers a function
  reads before writing: the dispatcher reads them all.
- A library dumped from memory holds run-time absolute pointers. Undo them before
  reading: for each `R_AARCH64_RELATIVE` (or `R_ARM_RELATIVE`) entry `list_relocations`
  shows, write the addend back with `patch_bytes` (one batch), then look for leftover
  words inside `[load base, load base + size)` with `search_bytes`.
