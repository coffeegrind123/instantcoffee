#!/usr/bin/env python3
"""Drive a long-lived zendriver-mcp-next browser server from the shell.

Called through ./scripts/browser.sh, which resolves the .env knobs first. See
skills/browser/SKILL.md for the loop this is meant to be used with.

Why this exists rather than ./scripts/mcp.sh browser <tool>:

  1. A browser is STATEFUL. mcp2cli spawns the server per call and its
     --session-start daemon does not work here (measured 2026-08-12, see the
     README), so every call would get a fresh process and a fresh Chrome:
     `navigate` would open a page that `get_text_content` could never see. The
     server therefore runs once, over HTTP, and every call reaches that one
     process. Its BrowserSession is a module-level singleton, so the tab
     survives across calls that are separate OS processes.
  2. Latency. On this box, one mcp2cli invocation costs 11-43 s (it is a fat
     Python venv, and it pays that import cost on every call); one raw
     tools/call POST to the running server costs 24 ms. A browser task is
     20-plus calls, so that difference decides whether the model can use a
     browser at all.

The transport is MCP streamable-http in stateless mode, which needs no
initialize handshake: a single POST carries a whole tools/call. Everything here
is stdlib — no dependency to install, nothing to keep pinned.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request

# Sits beside this file. Imported by path rather than by package because the
# CLI is run as a script from anywhere, including through ./scripts/browser.sh.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import untrusted_content  # noqa: E402

# --- configuration -----------------------------------------------------------
# Every value is resolved by browser.sh from .env and handed over as an env var,
# so this file has no opinion about where the defaults live.
HOST = os.environ.get("BROWSER_MCP_HOST") or "127.0.0.1"
PORT = int(os.environ.get("BROWSER_MCP_PORT") or "8931")
PATH = os.environ.get("BROWSER_MCP_PATH") or "/mcp"
URL = f"http://{HOST}:{PORT}{PATH}"
# The zendriver-mcp-next command, from its own venv (it runs on the 2.x MCP
# SDK). The pi image installs it at the first candidate; a host install made
# for Claude Code is the second.
SERVER_CANDIDATES = (
    "/opt/zendriver-mcp-next/bin/zendriver-mcp",
    "/opt/mcp/zendriver-mcp-next/bin/zendriver-mcp",
)


def server_bin() -> str:
    given = os.environ.get("ZENDRIVER_MCP_BIN")
    if given:
        return given
    for candidate in SERVER_CANDIDATES:
        if os.access(candidate, os.X_OK):
            return candidate
    return shutil.which("zendriver-mcp") or SERVER_CANDIDATES[0]


SERVER_BIN = server_bin()
PYTHON = os.environ.get("BROWSER_MCP_PYTHON") or sys.executable or "python3"
DISPLAY = os.environ.get("BROWSER_MCP_DISPLAY") or ""
STATE_DIR = os.environ.get("BROWSER_MCP_STATE_DIR") or os.path.expanduser(
    "~/.cache/qwen-forge-browser"
)
AUTOSTART = (os.environ.get("BROWSER_MCP_AUTOSTART") or "1") == "1"
START_TIMEOUT = float(os.environ.get("BROWSER_MCP_START_TIMEOUT") or "60")
CALL_TIMEOUT = float(os.environ.get("BROWSER_MCP_TIMEOUT") or "180")

# Chrome's own DevTools endpoint has to answer this fast or it is considered
# wedged. It is a loopback GET against a process that is either alive or not;
# three seconds is already generous, and a long timeout here would reproduce the
# very failure this probe exists to detect.
CDP_PROBE_TIMEOUT = float(os.environ.get("BROWSER_MCP_CDP_TIMEOUT") or "3")
# How often the supervisor checks Chrome, and how many consecutive failures it
# takes to act. Two strikes, so a probe that loses a race with a Chrome restart
# does not cost a server restart.
WEDGE_CHECK_SECONDS = float(os.environ.get("BROWSER_MCP_WEDGE_CHECK") or "30")
WEDGE_STRIKES = int(os.environ.get("BROWSER_MCP_WEDGE_STRIKES") or "2")
# Open Chrome as part of `up`, so the first real tool call does not pay for it.
# Measured 2026-08-16: a cold Chrome launch took 74 s, which is longer than the
# MCP SDK's default per-request timeout — the first call would fail even though
# nothing is broken.
WARM = (os.environ.get("BROWSER_MCP_WARM") or "1") == "1"

PID_FILE = os.path.join(STATE_DIR, f"server-{PORT}.pid")
LOG_FILE = os.path.join(STATE_DIR, f"server-{PORT}.log")

# zendriver-mcp-next's stable code for "no browser open", carried in
# structuredContent.code, so that error can be recovered from instead of
# returned to the model as a failure.
NO_BROWSER_CODE = "browser_not_started"


def err(msg: str) -> None:
    print(msg, file=sys.stderr)


def die(msg: str, code: int = 1) -> "None":
    err(f"err  {msg}")
    raise SystemExit(code)


# --- transport ---------------------------------------------------------------
def rpc(method: str, params: dict | None = None, timeout: float = 30.0) -> dict:
    """One JSON-RPC call. Raises ConnectionError when nothing is listening."""
    body = json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    ).encode()
    req = urllib.request.Request(
        URL,
        data=body,
        headers={
            "Content-Type": "application/json",
            # Both are required by the streamable-http spec even though a
            # stateless server answers with plain JSON.
            "Accept": "application/json, text/event-stream",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = resp.headers.get("Content-Type", "")
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:  # server answered, but not with a result
        detail = e.read().decode("utf-8", "replace")[:400]
        raise RuntimeError(f"HTTP {e.code} from {URL}: {detail}") from e
    except urllib.error.URLError as e:
        # A refusal arrives wrapped; a READ TIMEOUT does not, and the two are
        # different verdicts — see the TimeoutError arm below.
        if isinstance(e.reason, TimeoutError):
            raise TimeoutError(f"no reply from {URL} within {timeout}s") from e
        raise ConnectionError(str(e.reason)) from e
    except TimeoutError as e:
        # The socket connected and the server then said nothing. That is the
        # wedged case, and it is NOT the same as nothing listening: `is_up`
        # caught ConnectionError and RuntimeError only, so this escaped as a
        # traceback out of `status` — the one command an operator runs when
        # calls have stopped returning. TimeoutError is an OSError, not a
        # ConnectionError, which is why the existing arm never saw it.
        raise TimeoutError(f"no reply from {URL} within {timeout}s") from e

    if "text/event-stream" in ctype:
        # A stateful server frames the reply as SSE; take the first data line.
        for line in raw.splitlines():
            if line.startswith("data:"):
                raw = line[5:].strip()
                break
    try:
        msg = json.loads(raw)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"unparseable reply from {URL}: {raw[:300]}") from e
    if "error" in msg:
        e = msg["error"]
        raise RuntimeError(f"{e.get('message', 'error')} (code {e.get('code')})")
    return msg.get("result") or {}


def probe_server(timeout: float = 3.0) -> str:
    """"up" | "down" | "hung".

    Three states because they have three fixes, and the version of this that
    could only say up/down raised an uncaught TimeoutError for the third —
    out of `status`, which is precisely what you run when calls stop returning.
    """
    try:
        rpc("tools/list", timeout=timeout)
        return "up"
    except TimeoutError:
        return "hung"
    except (ConnectionError, RuntimeError):
        return "down"


def is_up(timeout: float = 3.0) -> bool:
    """Kept for callers that only need a boolean. A hung server is not up."""
    return probe_server(timeout) == "up"


def list_tools() -> list[dict]:
    return rpc("tools/list").get("tools") or []


# --- chrome health -----------------------------------------------------------
# The MCP server answering is NOT evidence that the browser works. Measured
# 2026-08-16: `tools/list` returned instantly and `get_browser_status` cheerfully
# reported "Running, 1 tab" for a Chrome whose own CDP endpoint had stopped
# answering entirely — every `navigate` hung until the client gave up. The
# server was serving zendriver's cached view of a browser that was gone.
#
# So health is measured against Chrome itself, over the DevTools HTTP endpoint,
# which is the one thing that cannot be answered from cache.
def _read_cmdline(pid: int) -> str:
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as fh:
            return fh.read().replace(b"\0", b" ").decode("utf-8", "replace")
    except OSError:
        return ""


def _ppid(pid: int) -> int | None:
    try:
        with open(f"/proc/{pid}/stat", "rb") as fh:
            data = fh.read().decode("utf-8", "replace")
    except OSError:
        return None
    # comm can contain spaces and parentheses; ppid is the field after the ')'.
    try:
        return int(data[data.rindex(")") + 1 :].split()[1])
    except (ValueError, IndexError):
        return None


def _descends_from(pid: int, ancestor: int, limit: int = 12) -> bool:
    seen = pid
    for _ in range(limit):
        parent = _ppid(seen)
        if parent is None or parent <= 1:
            return False
        if parent == ancestor:
            return True
        seen = parent
    return False


def find_supervisor() -> int | None:
    """Locate the running server for OUR port when the pid file cannot name it.

    A STALE PID FILE IS NOT A STOPPED SERVER, and treating it as one is silent.
    Measured 2026-09-02: the pid file named a process that no longer existed
    while the real supervisor had been up for 26 hours. read_pid() correctly
    returned None, stop_server() took that as "nothing to stop" and returned,
    start_server() then found the port answering and printed "already up" — so
    `restart` reported success and changed nothing. A freshly deployed fix sat
    on disk, unloaded, and the only clue was that the pid file's mtime did not
    match the process's age.

    Matched on the port, not just the name: several agent sessions on this box
    run their own zendriver bridge, and killing one of those because it shares a
    script name would break somebody else's browser.
    """
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        pid = int(name)
        cmd = _read_cmdline(pid)
        if "zendriver-mcp" not in cmd or f"--port {PORT}" not in cmd:
            continue
        # The supervisor is what the pid file is supposed to name, and what has
        # the shutdown handler that closes Chrome; prefer it over its child.
        parent = _ppid(pid)
        if parent and parent > 1 and "browser_cli.py supervise" in _read_cmdline(parent):
            return parent
        return pid
    return None


def find_chrome() -> tuple[int, int] | None:
    """(pid, cdp_port) of the Chrome this server launched, or None if there is none.

    Ancestry is the discriminator, not the profile path: every zendriver on the
    box launches Chrome with a disposable `/tmp/uc_*` profile, and this container
    routinely runs several (each agent session spawns its own bridge). Matching
    on the profile alone would happily report someone else's browser as ours.
    """
    owner = read_pid()
    candidates: list[tuple[int, int, bool]] = []
    try:
        pids = [int(name) for name in os.listdir("/proc") if name.isdigit()]
    except OSError:
        return None
    for pid in pids:
        cmd = _read_cmdline(pid)
        if "--remote-debugging-port=" not in cmd or "chrome_crashpad_handler" in cmd:
            continue
        match = re.search(r"--remote-debugging-port=(\d+)", cmd)
        if not match:
            continue
        port = int(match.group(1))
        if port <= 0:
            continue
        candidates.append((pid, port, bool(owner) and _descends_from(pid, owner)))
    if not candidates:
        return None
    ours = [c for c in candidates if c[2]]
    if ours:
        return ours[0][0], ours[0][1]
    # No ancestry match: only answer when there is exactly one browser on the
    # box, so an ambiguous reading never becomes a confident wrong verdict.
    disposable = [c for c in candidates if "--user-data-dir=/tmp/uc_" in _read_cmdline(c[0])]
    if len(disposable) == 1:
        return disposable[0][0], disposable[0][1]
    return None


def cdp_ok(port: int, timeout: float = CDP_PROBE_TIMEOUT) -> tuple[bool, str]:
    """Ask Chrome itself whether it is alive. Never raises."""
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/json/version", timeout=timeout
        ) as resp:
            body = json.loads(resp.read().decode("utf-8", "replace"))
        return True, str(body.get("Browser") or "chrome")
    except Exception as exc:  # noqa: BLE001 — any failure means "not answering"
        return False, str(exc)


def chrome_health() -> tuple[str, str]:
    """('none' | 'ok' | 'wedged' | 'unknown', human-readable detail)."""
    found = find_chrome()
    if found is None:
        return "none", "no Chrome running (it opens on the first tool that needs one)"
    pid, port = found
    alive, detail = cdp_ok(port)
    if alive:
        return "ok", f"pid {pid}, CDP 127.0.0.1:{port}, {detail}"
    return (
        "wedged",
        f"pid {pid} is running but its CDP endpoint 127.0.0.1:{port} did not answer "
        f"within {CDP_PROBE_TIMEOUT:.0f}s ({detail})",
    )


# --- server lifecycle --------------------------------------------------------
def read_pid() -> int | None:
    try:
        with open(PID_FILE) as fh:
            pid = int(fh.read().strip())
    except (OSError, ValueError):
        return None
    try:
        os.kill(pid, 0)
    except OSError:
        return None
    return pid


def warm_browser(quiet: bool = False) -> None:
    """Open Chrome now, so the first real tool call does not pay for it.

    A cold launch measured 74 s on this box — longer than the MCP SDK's default
    per-request timeout, so a client's very first call would fail with a timeout
    while nothing was actually wrong. Paying it here, once, out of band, is the
    difference between "slow start" and "the browser is broken".
    """
    if not WARM:
        return
    state, _ = chrome_health()
    if state != "none":
        return
    if not quiet:
        print("  .. opening Chrome (first launch is slow; doing it now so calls are not)")
    started = time.time()
    try:
        result = call_tool("start_browser", {}, timeout=max(CALL_TIMEOUT, 120.0))
    except Exception as exc:  # noqa: BLE001 — warming is best effort
        err(f"warn could not warm the browser ({exc}); the first tool call will open it")
        return
    if result.get("isError"):
        err(f"warn could not warm the browser: {text_of(result)[:200]}")
        return
    if not quiet:
        print(f"  ok chrome open ({time.time() - started:.0f}s)")


def start_server(quiet: bool = False) -> None:
    if is_up():
        if not quiet:
            print(f"  ok browser MCP already up at {URL}")
        warm_browser(quiet)
        return

    if not os.access(SERVER_BIN, os.X_OK):
        die(
            f"no zendriver-mcp-next at {SERVER_BIN}.\n"
            "     Install it and point ZENDRIVER_MCP_BIN at its zendriver-mcp command:\n"
            "       uv venv /opt/zendriver-mcp-next && uv pip install --python /opt/zendriver-mcp-next/bin/python \\\n"
            "         'zendriver-mcp-next @ git+https://github.com/coffeegrind123/zendriver-mcp-next'"
        )

    env = dict(os.environ)
    # Chrome needs an X display even headless-adjacent: this stack runs it
    # against the Xvfb that is already in the container. Without it the launch
    # fails deep inside zendriver with an error that does not name the cause.
    if DISPLAY:
        env["DISPLAY"] = DISPLAY
    # The full tool surface is deliberate. The server's catalog surface exists to
    # shrink an MCP *schema* surface for a client that loads schemas; pi's
    # codemode indexes every tool itself, and this CLI is already lazy
    # (--search, then one --help). The catalog would only add a call_tool hop
    # and hide ~95 tools behind a search that both do better.
    env["ZENDRIVER_MCP_SURFACE"] = "full"
    # Open Chrome on the first tool that needs it, in the SERVER rather than in
    # this client, so every client gets it — the CLI, and pi's MCP adapter, which
    # would otherwise have to carry start_browser's 2.3 KB schema (~570 tokens,
    # the largest on the server) purely to satisfy a precondition.
    if AUTOSTART:
        env["ZENDRIVER_MCP_AUTOSTART_BROWSER"] = "1"

    os.makedirs(STATE_DIR, exist_ok=True)
    log = open(LOG_FILE, "ab", buffering=0)
    log.write(f"\n=== start {time.strftime('%Y-%m-%d %H:%M:%S')} {URL} ===\n".encode())
    # A supervisor, not the server itself. Nobody is watching this process: if
    # the server dies mid-session — a Chrome that takes it down, an OOM kill —
    # the next tool call would get a connection refused, and the model's job is
    # to read a web page, not to notice that a service needs restarting.
    proc = subprocess.Popen(
        [PYTHON, os.path.abspath(__file__), "supervise"],
        cwd=STATE_DIR,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=log,
        # Detach from this shell so the server outlives the CLI invocation that
        # started it — the whole point is that it stays up between calls.
        start_new_session=True,
    )
    with open(PID_FILE, "w") as fh:
        fh.write(str(proc.pid))

    deadline = time.time() + START_TIMEOUT
    while time.time() < deadline:
        if proc.poll() is not None:
            die(f"browser MCP server exited immediately (rc={proc.returncode}) — see {LOG_FILE}")
        if is_up(timeout=2.0):
            if not quiet:
                print(f"  ok browser MCP up at {URL} (pid {proc.pid}, log {LOG_FILE})")
            warm_browser(quiet)
            return
        time.sleep(0.5)
    die(f"browser MCP server did not answer within {START_TIMEOUT:.0f}s — see {LOG_FILE}")


def _wait_watching_chrome(child: subprocess.Popen) -> int:
    """Wait for the server to exit, restarting it if Chrome wedges underneath it.

    Returns the server's exit code, or a synthetic -1 when we terminated it
    ourselves because its browser had stopped answering.
    """
    strikes = 0
    while True:
        try:
            return child.wait(timeout=WEDGE_CHECK_SECONDS)
        except subprocess.TimeoutExpired:
            pass
        state, detail = chrome_health()
        if state != "wedged":
            if strikes:
                print(f"[supervisor] chrome recovered ({state}) after {strikes} strike(s)", flush=True)
            strikes = 0
            continue
        strikes += 1
        print(f"[supervisor] chrome not answering ({strikes}/{WEDGE_STRIKES}): {detail}", flush=True)
        if strikes < WEDGE_STRIKES:
            continue
        print("[supervisor] restarting the server to clear a wedged browser", flush=True)
        # Do NOT ask the server to stop_browser first: that is a tool call into
        # the process whose browser is the thing not responding, so it is exactly
        # the call that hangs. Terminating the group takes Chrome with it.
        child.terminate()
        try:
            child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
        return -1


def supervise() -> "None":
    """Run the server, and put it back when it dies. Never returns.

    Spawned detached by start_server(); this process is what PID_FILE names, so
    stopping it stops the server with it.
    """
    argv = [
        SERVER_BIN,
        "--transport",
        "streamable-http",
        "--host",
        HOST,
        "--port",
        str(PORT),
    ]
    child: subprocess.Popen | None = None

    def reap_group(proc: subprocess.Popen) -> None:
        """Kill everything the dead server spawned, Chrome included.

        The server is started in its own process group, so one killpg reaches
        the browser it launched. Without this a crashed server leaves Chrome
        resident and re-parented to init — measured: a SIGKILLed server left a
        Chrome with ppid=1 holding its profile, and the next server started a
        second one beside it.
        """
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    def shutdown(_signum: int, _frame: object) -> None:
        # Take the server with us, and let it close Chrome on the way: a SIGTERM
        # to the server alone leaves the browser resident with its profile open.
        if child and child.poll() is None:
            try:
                call_tool("stop_browser", {}, timeout=20.0)
            except Exception:  # noqa: BLE001 — shutting down either way
                pass
            child.terminate()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
            reap_group(child)
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    # A crash loop must not become a fork bomb against a browser that cannot
    # start at all (no X display, no Chrome). Back off, and give up loudly.
    restarts: list[float] = []
    delay = 1.0
    while True:
        # Its own process group, so reap_group() can take Chrome with it.
        child = subprocess.Popen(
            argv, cwd=STATE_DIR, stdin=subprocess.DEVNULL, start_new_session=True
        )
        # Watch CHROME, not just the server. The server exiting is the easy case
        # and the one this supervisor was written for; the case that actually
        # happened is the server staying perfectly healthy while the browser
        # underneath it stopped answering. Nothing was watching that half, so it
        # stayed broken for four hours and every tool call hung.
        rc = _wait_watching_chrome(child)
        reap_group(child)
        now = time.time()
        restarts = [t for t in restarts if now - t < 600] + [now]
        print(
            f"[supervisor] server exited rc={rc}; restart "
            f"{len(restarts)} of 10 in the last 10 min",
            flush=True,
        )
        if len(restarts) >= 10:
            print("[supervisor] giving up — 10 restarts in 10 minutes", flush=True)
            raise SystemExit(1)
        time.sleep(delay)
        delay = min(delay * 2, 30.0)
        if len(restarts) == 1:
            delay = 1.0  # a lone crash after a long healthy run is not a loop


def stop_server(quiet: bool = False) -> None:
    up = is_up()
    if up:
        # Kill Chrome through the server first. A SIGTERM to the server does NOT
        # take the browser with it — measured 2026-08-16: the server died and
        # Chrome stayed resident with its profile still open.
        try:
            call_tool("stop_browser", {}, timeout=30.0)
        except Exception as e:  # noqa: BLE001 — best effort, we are shutting down
            err(f"warn stop_browser failed ({e}); the Chrome process may be left behind")

    pid = read_pid()
    if pid is None and up:
        # The port answers, so something IS running; the pid file just cannot say
        # what. Find it rather than reporting a stop that did not happen.
        pid = find_supervisor()
        if pid is not None and not quiet:
            print(f"  .. pid file was stale; found the running server at pid {pid}")
    if pid is None:
        if not quiet:
            print("  ok browser MCP is not running" if not up else "  ok stopped (no pid file)")
        return
    os.kill(pid, signal.SIGTERM)
    deadline = time.time() + 15
    while time.time() < deadline:
        try:
            os.kill(pid, 0)
        except OSError:
            if not quiet:
                print(f"  ok browser MCP stopped (pid {pid})")
            _rm(PID_FILE)
            return
        time.sleep(0.3)
    os.kill(pid, signal.SIGKILL)
    _rm(PID_FILE)
    if not quiet:
        print(f"  ok browser MCP killed (pid {pid} ignored SIGTERM)")


def _rm(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def reap(dry_run: bool = False) -> int:
    """Clear leftovers from servers that died without stopping cleanly.

    Deliberately narrow. On this box several agent sessions each run their OWN
    zendriver bridge over stdio, and those have live parents — killing them
    because they are not ours would break somebody else's session. So a process
    is only reaped when its parent is gone (PPID 1) AND it is not the server we
    are supervising. A profile directory is only reaped when no live Chrome
    references it.
    """
    ours = read_pid()
    live_server = None
    for pid_name in os.listdir("/proc"):
        if not pid_name.isdigit():
            continue
        pid = int(pid_name)
        if "zendriver-mcp" in _read_cmdline(pid) and ours and _descends_from(pid, ours):
            live_server = pid

    killed: list[int] = []
    for pid_name in sorted(os.listdir("/proc"), key=lambda n: int(n) if n.isdigit() else 0):
        if not pid_name.isdigit():
            continue
        pid = int(pid_name)
        cmd = _read_cmdline(pid)
        if "zendriver-mcp" not in cmd and "browser_cli.py supervise" not in cmd:
            continue
        if pid in {ours, live_server}:
            continue
        if _ppid(pid) != 1:
            continue  # someone alive owns it — not ours to reap
        killed.append(pid)
        if dry_run:
            continue
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass

    if killed and not dry_run:
        time.sleep(2)
        for pid in killed:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

    live_profiles = set()
    for pid_name in os.listdir("/proc"):
        if not pid_name.isdigit():
            continue
        match = re.search(r"--user-data-dir=(/tmp/uc_\S+)", _read_cmdline(int(pid_name)))
        if match:
            live_profiles.add(match.group(1))

    freed_mb = 0
    removed: list[str] = []
    import glob
    import shutil

    for path in glob.glob("/tmp/uc_*"):
        if not os.path.isdir(path) or path in live_profiles:
            continue
        size = 0
        for root, _dirs, files in os.walk(path):
            for name in files:
                try:
                    size += os.path.getsize(os.path.join(root, name))
                except OSError:
                    pass
        freed_mb += size // (1024 * 1024)
        removed.append(path)
        if not dry_run:
            shutil.rmtree(path, ignore_errors=True)

    verb = "would reap" if dry_run else "reaped"
    print(f"  {verb} {len(killed)} orphan process(es): {killed or '-'}")
    print(f"  {verb} {len(removed)} stale Chrome profile(s), ~{freed_mb} MB")
    return 0


def status() -> int:
    """0 = healthy, 1 = server down, 2 = server up but Chrome wedged.

    The third exit code exists because those are three different problems with
    three different fixes, and the version of this function that could only say
    "up" reported a healthy browser for four hours while every call to it hung.
    """
    pid = read_pid()
    state = probe_server()
    if state == "hung":
        # The socket is open and nothing comes back. Every tool call will hang
        # exactly the same way, so this is operationally the wedged case and
        # gets the wedged exit code and the wedged fix.
        print(f"HUNG  {URL}  pid {pid or '?'}  — the server accepts connections and does not answer")
        print("      Tool calls will hang until this is cleared.")
        print("      Fix: ./scripts/browser.sh restart")
        return 2
    if state == "down":
        print(f"down  {URL}" + (f"  (stale pid {pid})" if pid else ""))
        print(f"      start it with: ./scripts/browser.sh up   (log: {LOG_FILE})")
        return 1
    tools = list_tools()
    print(f"up    {URL}  pid {pid or '?'}  {len(tools)} tools  log {LOG_FILE}")

    state, detail = chrome_health()
    if state == "wedged":
        print(f"WEDGED chrome: {detail}")
        print("      Tool calls will hang until this is cleared.")
        print("      Fix: ./scripts/browser.sh restart")
        return 2
    print(f"      chrome: {state} — {detail}")

    # zendriver's own view, printed AFTER the probe and clearly attributed: it is
    # useful colour (which tabs are open) but it is cached state, not evidence.
    if state == "ok" and any(t["name"] == "get_browser_status" for t in tools):
        try:
            print("      " + text_of(call_tool("get_browser_status", {}, timeout=15.0)).replace("\n", " ")[:300])
        except Exception as e:  # noqa: BLE001
            err(f"warn could not read browser status: {e}")
    return 0


# --- tool calls --------------------------------------------------------------
def call_tool(name: str, arguments: dict, timeout: float | None = None) -> dict:
    return rpc(
        "tools/call",
        {"name": name, "arguments": arguments},
        timeout=timeout if timeout is not None else CALL_TIMEOUT,
    )


def text_of(result: dict) -> str:
    """Flatten an MCP result to what a human (or a 27B model) should read."""
    out = []
    for block in result.get("content") or []:
        kind = block.get("type")
        if kind == "text":
            out.append(block.get("text", ""))
        elif kind == "image":
            # Never print base64 into the conversation: one screenshot is tens of
            # thousands of tokens. Tools that produce images take save_path.
            data = block.get("data") or ""
            out.append(
                f"[image {block.get('mimeType', 'image/png')}, {len(data)} base64 chars "
                "— pass save_path=<file> to write it to disk instead of returning it]"
            )
        else:
            out.append(json.dumps(block, separators=(",", ":")))
    return "\n".join(out)


def first_sentence(desc: str) -> str:
    text = " ".join((desc or "").split())
    i = text.find(". ")
    return text[: i + 1] if i != -1 else text


def normalise(name: str) -> str:
    """Accept get-text-content as well as get_text_content."""
    return name.replace("-", "_")


def coerce(value: str, spec: dict) -> object:
    """Turn a shell string into the JSON type the tool's schema asks for."""
    typ = spec.get("type")
    if typ is None:  # anyOf / union — let the server validate it
        for branch in spec.get("anyOf") or []:
            if branch.get("type") and branch.get("type") != "null":
                typ = branch["type"]
                break
    if typ == "integer":
        try:
            return int(value)
        except ValueError:
            die(f"expected an integer, got {value!r}")
    if typ == "number":
        try:
            return float(value)
        except ValueError:
            die(f"expected a number, got {value!r}")
    if typ == "boolean":
        low = value.strip().lower()
        if low in {"1", "true", "yes", "on"}:
            return True
        if low in {"0", "false", "no", "off"}:
            return False
        die(f"expected a boolean, got {value!r}")
    if typ in {"object", "array"}:
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            die(f"expected JSON for a {typ} parameter, got {value!r}")
    return value


def parse_tool_args(tool: dict, argv: list[str]) -> dict:
    """--url X / --url=X / --flag, validated against the tool's own schema.

    Unknown flags are an error rather than a silent drop: a mistyped parameter
    that vanishes produces a call that succeeds and does the wrong thing, which
    is the worst failure mode available here.
    """
    schema = tool.get("inputSchema") or {}
    props = schema.get("properties") or {}
    args: dict = {}
    i = 0
    while i < len(argv):
        token = argv[i]
        if token == "--stdin":
            blob = sys.stdin.read().strip()
            if blob:
                try:
                    args.update(json.loads(blob))
                except json.JSONDecodeError as e:
                    die(f"--stdin expects a JSON object: {e}")
            i += 1
            continue
        if token == "--args-json":
            if i + 1 >= len(argv):
                die("--args-json needs a JSON object")
            try:
                args.update(json.loads(argv[i + 1]))
            except json.JSONDecodeError as e:
                die(f"--args-json expects a JSON object: {e}")
            i += 2
            continue
        if not token.startswith("--"):
            die(f"unexpected argument {token!r} — parameters are passed as --name value")

        key, eq, inline = token[2:].partition("=")
        key = normalise(key)
        if key not in props:
            known = ", ".join(sorted(props)) or "(none)"
            die(f"{tool['name']} has no parameter '{key}'. It takes: {known}")
        spec = props[key]
        if eq:
            args[key] = coerce(inline, spec)
            i += 1
            continue
        # A bare --flag means true, but only where the schema says boolean;
        # anywhere else it is a missing value, not a shorthand.
        nxt = argv[i + 1] if i + 1 < len(argv) else None
        if nxt is None or (nxt.startswith("--") and spec.get("type") == "boolean"):
            if spec.get("type") != "boolean":
                die(f"--{key} needs a value")
            args[key] = True
            i += 1
            continue
        args[key] = coerce(nxt, spec)
        i += 2
    return args


def tool_help(tool: dict) -> str:
    schema = tool.get("inputSchema") or {}
    props = schema.get("properties") or {}
    required = set(schema.get("required") or [])
    sig = " ".join(
        f"--{n} <{(s.get('type') or 'any')}>" if n in required else f"[--{n} <{(s.get('type') or 'any')}>]"
        for n, s in props.items()
    )
    lines = [f"usage: ./scripts/browser.sh {tool['name']} {sig}".rstrip(), ""]
    lines.append(" ".join((tool.get("description") or "").split()))
    if props:
        lines.append("")
        lines.append("parameters:")
        for name, spec in props.items():
            typ = spec.get("type") or "any"
            mark = "required" if name in required else "optional"
            default = spec.get("default")
            tail = f", default {json.dumps(default)}" if default is not None else ""
            lines.append(f"  --{name} <{typ}>  ({mark}{tail})")
            desc = " ".join((spec.get("description") or "").split())
            if desc:
                lines.append(f"      {desc}")
    return "\n".join(lines)


def ensure_up() -> None:
    if is_up():
        return
    if not AUTOSTART:
        die("browser MCP is not running — start it with ./scripts/browser.sh up")
    err("==> browser MCP is not running; starting it")
    start_server(quiet=True)


# --- main --------------------------------------------------------------------
USAGE = """\
Drive a real Chrome from the shell. The server stays up between calls, so a page
you open in one call is still open in the next.

  ./scripts/browser.sh up | down | restart | status | logs
  ./scripts/browser.sh health                    probe Chrome itself (0 ok, 2 wedged)
  ./scripts/browser.sh reap [--dry-run]          clear leftovers from dead servers
  ./scripts/browser.sh --list --compact          every tool name (~2 tokens each)
  ./scripts/browser.sh --search <word>           find a tool by name or purpose
  ./scripts/browser.sh <tool> --help             that one tool's parameters
  ./scripts/browser.sh <tool> --name value       call it

  ./scripts/browser.sh start_browser
  ./scripts/browser.sh navigate --url https://example.com
  ./scripts/browser.sh get_interaction_tree      numbered, clickable elements
  ./scripts/browser.sh click --selector 3        click by that number
  ./scripts/browser.sh get_text_content          the page as text, paginated

Output flags: --json (full MCP envelope), --head N (first N lines).
"""


def main(argv: list[str]) -> int:
    if not argv or argv[0] in {"-h", "--help", "help"}:
        print(USAGE)
        return 0

    cmd, rest = argv[0], argv[1:]

    if cmd == "supervise":  # internal: what start_server() actually spawns
        supervise()
        return 0
    if cmd == "up":
        start_server()
        return 0
    if cmd == "down":
        stop_server()
        return 0
    if cmd == "restart":
        stop_server(quiet=True)
        start_server()
        return 0
    if cmd == "status":
        return status()
    if cmd == "health":
        # Just Chrome, machine-readable, for a watchdog or a CI check.
        state, detail = chrome_health()
        print(f"{state}\t{detail}")
        return {"ok": 0, "none": 0, "unknown": 1, "wedged": 2}.get(state, 1)
    if cmd == "reap":
        return reap(dry_run="--dry-run" in rest)
    if cmd == "logs":
        n = int(rest[0]) if rest and rest[0].isdigit() else 40
        if not os.path.isfile(LOG_FILE):
            print(f"no log yet at {LOG_FILE}")
            return 0
        with open(LOG_FILE, errors="replace") as fh:
            for line in fh.readlines()[-n:]:
                print(line.rstrip())
        return 0

    # Everything below talks to the server.
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--head", type=int, default=0)
    out_flags, rest = parser.parse_known_args(rest)

    if cmd in {"--list", "-l"}:
        ensure_up()
        compact = "--compact" in rest
        tools = list_tools()
        if compact:
            print(" ".join(t["name"] for t in tools))
        else:
            for t in tools:
                print(f"{t['name']:<28} {first_sentence(t.get('description') or '')[:90]}")
            err(f"\n{len(tools)} tools. Cheaper: --list --compact, or --search <word>.")
        return 0

    if cmd in {"--search", "-s"}:
        if not rest:
            die("--search needs a word")
        ensure_up()
        pat = re.compile(re.escape(rest[0]), re.I)
        hits = [
            t
            for t in list_tools()
            if pat.search(t["name"]) or pat.search(t.get("description") or "")
        ]
        if not hits:
            print(f"no tool matches '{rest[0]}' — try a broader word, or --list --compact")
            return 1
        for t in hits:
            print(f"{t['name']:<28} {first_sentence(t.get('description') or '')[:90]}")
        return 0

    # A tool call.
    name = normalise(cmd)
    ensure_up()
    tools = {t["name"]: t for t in list_tools()}
    tool = tools.get(name)
    if tool is None:
        near = [n for n in tools if name.split("_")[0] in n][:8]
        die(
            f"no tool named '{name}'."
            + (f" Close: {', '.join(near)}." if near else "")
            + " Find one with: ./scripts/browser.sh --search <word>"
        )

    if any(a in {"--help", "-h"} for a in rest):
        print(tool_help(tool))
        return 0

    arguments = parse_tool_args(tool, rest)
    result = call_tool(name, arguments)

    # One retry after opening a browser: on a fresh server every tool but
    # start_browser fails this way, and the recovery is unambiguous.
    body = text_of(result)
    if (
        result.get("isError")
        and (result.get("structuredContent") or {}).get("code") == NO_BROWSER_CODE
        and name != "start_browser"
        and AUTOSTART
    ):
        err("==> no browser open; calling start_browser first")
        start = call_tool("start_browser", {})
        if start.get("isError"):
            err(text_of(start))
            return 1
        result = call_tool(name, arguments)
        body = text_of(result)

    # Everything a browser tool returns is text from the internet. It is wrapped
    # in a nonce-delimited envelope so the model can tell page content from
    # instructions — see scripts/untrusted_content.py for why a rule in the
    # system prompt is not enough on its own. --json is NOT wrapped: it is a
    # machine-readable mode for scripts, and a caller that asked for JSON gets
    # JSON. An ERROR is not wrapped either: it comes from the CLI and the MCP
    # server, not from the page.
    if out_flags.json:
        print(json.dumps(result, separators=(",", ":")))
    else:
        if out_flags.head > 0:
            body = "\n".join(body.splitlines()[: out_flags.head])
        if not result.get("isError"):
            url = arguments.get("url") if isinstance(arguments, dict) else ""
            body = untrusted_content.wrap_if_needed(body, name, str(url or ""))
        print(body)
    return 1 if result.get("isError") else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except ConnectionError as exc:
        die(f"cannot reach the browser MCP server at {URL} ({exc}).\n"
            "     Start it with: ./scripts/browser.sh up")
    except RuntimeError as exc:
        die(str(exc))
    except KeyboardInterrupt:
        raise SystemExit(130) from None
