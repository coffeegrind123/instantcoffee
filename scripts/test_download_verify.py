#!/usr/bin/env python3
"""Standalone unit tests for download_model.py's content verification.

    python3 scripts/test_download_verify.py

WHY THIS EXISTS

The thing being tested is a guard that only fires on a bad download, which is
precisely the case you cannot reach by running the real script on a good one.
Exercising it against the actual 17 GB GGUF would prove the happy path and
nothing else, at the cost of a full-file read per run. So the fixtures here are
a few bytes each and the interesting cases are the failures.

The case that matters most is SIZE MATCHES BUT CONTENT DOES NOT. Before
2026-08-25 the script compared sizes only — it fetched the Hub's LFS oid (which
IS a sha256) and threw it away — so that case passed silently and the stack
pinned itself to whatever bytes it happened to have.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# download_model.py writes to /models at import time only via constants, so it
# is safe to import here without the volume mounted.
import download_model as dm  # noqa: E402

FAILURES: list[str] = []
PASSES = 0


def check(name: str, got, want) -> None:
    global PASSES
    if got == want:
        PASSES += 1
    else:
        FAILURES.append(f"{name}: got {got!r}, want {want!r}")


def tmpfile(body: bytes) -> Path:
    fh = tempfile.NamedTemporaryFile(delete=False, suffix=".gguf")
    fh.write(body)
    fh.close()
    return Path(fh.name)


def main() -> int:
    body = b"gguf pretend weights" * 64
    sha = hashlib.sha256(body).hexdigest()
    size = len(body)
    p = tmpfile(body)

    # --- _sha256 agrees with hashlib, including across the chunk loop --------
    check("_sha256 matches hashlib", dm._sha256(p, "t"), sha)

    big = tmpfile(b"x" * (5 * 1024 * 1024))
    check("_sha256 on a multi-chunk file",
          dm._sha256(big, "t"), hashlib.sha256(b"x" * (5 * 1024 * 1024)).hexdigest())

    # --- reads stay small enough for a 9p mount under memory pressure ---------
    # 2026-10-04: the hash pass over a 29 GB GGUF on //d/ died with ENOMEM on a
    # 16 MiB read while the same file hashed cleanly in 1 MiB reads, zero
    # retries. The fake below fails any single read above 1 MiB the way the 9p
    # client did, so a chunk size that regresses fails here instead of at
    # hour three of a download.
    import builtins
    import errno
    real_open = builtins.open

    class NinePish:
        def __init__(self, fh):
            self.fh = fh
        def read(self, n=-1):
            if n < 0 or n > 1024 * 1024:
                raise OSError(errno.ENOMEM, "Cannot allocate memory")
            return self.fh.read(n)
        def __enter__(self):
            return self
        def __exit__(self, *a):
            self.fh.close()

    builtins.open = lambda f, mode="r", *a, **k: NinePish(real_open(f, mode, *a, **k)) if "b" in mode else real_open(f, mode, *a, **k)
    try:
        got = dm._sha256(big, "t")
    except OSError as e:
        got = f"OSError: {e}"
    finally:
        builtins.open = real_open
    check("_sha256 reads in chunks a 9p mount under pressure accepts",
          got, hashlib.sha256(b"x" * (5 * 1024 * 1024)).hexdigest())

    # --- the happy path ------------------------------------------------------
    check("size+sha both match -> ok", dm._verify(p, size, sha, "t.gguf"), True)

    # --- THE case size-only comparison could never catch ---------------------
    wrong = hashlib.sha256(b"different bytes entirely").hexdigest()
    check("size matches but sha does NOT -> reject",
          dm._verify(p, size, wrong, "t.gguf"), False)

    # --- ordinary staleness --------------------------------------------------
    check("size mismatch -> reject", dm._verify(p, size + 1, sha, "t.gguf"), False)
    check("size mismatch wins even with a good sha",
          dm._verify(p, size + 1, sha, "t.gguf"), False)

    # --- degraded metadata is 'cannot tell', never 'failed' ------------------
    check("no remote metadata at all -> tolerate",
          dm._verify(p, None, None, "t.gguf"), True)
    check("size known, no sha published -> tolerate",
          dm._verify(p, size, None, "t.gguf"), True)

    # --- the escape hatch ----------------------------------------------------
    os.environ["SKIP_HASH_CHECK"] = "1"
    try:
        check("SKIP_HASH_CHECK bypasses the hash but keeps the size check",
              dm._verify(p, size, wrong, "t.gguf"), True)
        check("SKIP_HASH_CHECK does NOT bypass a size mismatch",
              dm._verify(p, size + 1, wrong, "t.gguf"), False)
    finally:
        del os.environ["SKIP_HASH_CHECK"]

    # --- a verified file is recorded for versions.lock, a skipped one is not --
    dm.VERIFIED.clear()
    dm._verify(p, size, sha, "recorded.gguf")
    check("verified file is recorded", dm.VERIFIED.get("recorded.gguf"), sha)

    dm.VERIFIED.clear()
    dm._verify(p, size, None, "unhashed.gguf")
    check("file with no published sha is NOT recorded",
          "unhashed.gguf" in dm.VERIFIED, False)

    os.environ["SKIP_HASH_CHECK"] = "1"
    try:
        dm.VERIFIED.clear()
        dm._verify(p, size, sha, "skipped.gguf")
        check("file skipped by SKIP_HASH_CHECK is NOT recorded",
              "skipped.gguf" in dm.VERIFIED, False)
    finally:
        del os.environ["SKIP_HASH_CHECK"]

    for f in (p, big):
        f.unlink(missing_ok=True)

    # --- the draft-model pair guard -----------------------------------------
    # A half-set pair must be refused BEFORE anything is fetched. The failure it
    # prevents is silent: a DRAFT_GGUF_FILE with no DRAFT_MODEL_REPO would be
    # looked for in the TARGET's repo, where a near-namesake can exist and load.
    # These cases return before main() touches /models, so they run anywhere.
    def main_rc(**env) -> int:
        saved = {k: os.environ.get(k) for k in
                 ("MODEL_REPO", "GGUF_FILE", "MMPROJ_FILE",
                  "DRAFT_MODEL_REPO", "DRAFT_GGUF_FILE", "LORA_REPO", "LORA_FILE")}
        os.environ.update({"MODEL_REPO": "o/r", "GGUF_FILE": "m.gguf",
                           "MMPROJ_FILE": "",
                           "DRAFT_MODEL_REPO": "", "DRAFT_GGUF_FILE": "",
                           "LORA_REPO": "", "LORA_FILE": ""})
        os.environ.update(env)
        try:
            return dm.main()
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    check("draft repo without draft file is refused",
          main_rc(DRAFT_MODEL_REPO="o/draft"), 2)
    check("draft file without draft repo is refused",
          main_rc(DRAFT_GGUF_FILE="d.gguf"), 2)
    # On a box with no /models mount every pair ends in 2, so the message is
    # what tells the guard from the mount check.
    def refusal(**env) -> str:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            main_rc(**env)
        return err.getvalue().split(" must be set together")[0]

    check("LoRA repo without LoRA file is refused",
          refusal(LORA_REPO="o/lora"), "LORA_REPO and LORA_FILE")
    check("LoRA file without LoRA repo is refused",
          refusal(LORA_FILE="l.gguf"), "LORA_REPO and LORA_FILE")

    total = PASSES + len(FAILURES)
    if FAILURES:
        print(f"{PASSES}/{total} passed — FAILURES:")
        for f in FAILURES:
            print(f"  {f}")
        return 1
    print(f"{PASSES}/{total} passed — all good")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
