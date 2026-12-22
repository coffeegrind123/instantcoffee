#!/usr/bin/env python3
"""Stop ONE thread of llama-server, the way a hung GPU call does: HTTP keeps answering, inference does not.

    docker run --rm -i --pid container:instantcoffee-llama --network container:instantcoffee-llama --cap-add SYS_PTRACE python:3-alpine python - < hang_thread.py

SIGSTOP would stop every thread, /health included, and test the old watchdog instead. The main thread runs the decode.
A GPU call hangs where the server still answers /slots, but a stop lands anywhere, and between two calls /slots goes
silent. So a stop that silences it is released and tried again; the count of both is printed. Holds the thread until
the process is gone.
"""
import ctypes, os, random, sys, time, urllib.request
SEIZE, INTERRUPT, DETACH, WALL = 0x4206, 0x4207, 17, 0x40000000
libc = ctypes.CDLL(None, use_errno=True)
libc.ptrace.argtypes = [ctypes.c_long, ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p]
pid = next(int(p) for p in os.listdir("/proc") if p.isdigit() and open(f"/proc/{p}/comm").read().strip() == "llama-server")


def ptrace(request):
    if libc.ptrace(request, pid, None, None):
        sys.exit(f"ptrace {request:#x} on {pid}: {os.strerror(ctypes.get_errno())}")


def slots_answer():
    try:
        return b'"is_processing":true' in urllib.request.urlopen("http://127.0.0.1:8080/slots", timeout=3).read()
    except OSError:
        return False


for silent in range(40):
    ptrace(SEIZE); ptrace(INTERRUPT); os.waitpid(pid, WALL)
    if slots_answer():
        break
    ptrace(DETACH); time.sleep(random.uniform(0.2, 0.7))
else:
    sys.exit("no stop landed inside a GPU call")
print(f"holding thread {pid} inside a GPU call, after {silent} stops outside one", flush=True)
while os.path.exists(f"/proc/{pid}") and open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[0] != "Z":
    time.sleep(1)
print("process gone", flush=True)
