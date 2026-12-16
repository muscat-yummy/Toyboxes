#!/usr/bin/env python3
"""Check a local, explicitly requested restart after the same entry is restored.

This verifies an operator-owned fixture on a known Linux binary. It adds no
supervisor, automatic restart, or authority to replace a registered program.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
CLI_SHA = "7bf4bf1a2d97aaff6c7f007412fd5f4c08926ee4d6a8ea1b160cf4d1832e4b86"
GUEST_SHA = "a62bd9bea6a738f741876f9ef579574e5d63cdcc82ae638a84e4b494e9e0eba5"
PRLIMIT = Path("/usr/bin/prlimit")
LIMIT = 128 << 20
HELLO = "Hello, ToyBoxes!\n"
EXPECTED = {"cpu": 125, "memory": 8 << 20, "storage": 32 << 10}
ZERO = {key: 0 for key in EXPECTED}
SPEC = """name = "hello"
entry = "hello.wasm"
runtime = "wasm"
memory = "8MiB"
cpu = "0.125core"
fuel = 100000
storage = "32KiB"
network = "deny"
restart = "never"
filesystem = "none"
"""


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def pinned_file(path, expected, limit):
    need(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= limit,
         "unexpected pinned input type or size")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    need(0 < len(data) <= limit and sha(data) == expected, "unexpected pinned input bytes")
    return data


def write_new(path, blob):
    with path.open("xb") as stream:
        stream.write(blob)


def check_once(exe, fixture, directory):
    entry = directory / "hello.wasm"
    manifest = directory / "hello.toybox"
    empty = directory / "empty-path"
    empty.mkdir()
    env = {
        "LC_ALL": "C", "PATH": str(empty), "HOME": str(directory),
        "TMPDIR": str(directory), "TOYBOXES_HOME": str(directory / "pool"),
    }
    write_new(entry, fixture)
    write_new(manifest, SPEC.encode("ascii"))

    def command(*args, error=None):
        process = subprocess.run(
            [str(PRLIMIT), f"--as={LIMIT}:{LIMIT}", "--", str(exe), *args, "--json"],
            env=env, cwd=directory, capture_output=True, timeout=5,
        )
        need(not process.stderr, "unexpected native stderr")
        result = json.loads(process.stdout)
        if error is None:
            need(process.returncode == 0 and result.get("ok") is True
                 and result.get("error") is None, f"{args[0]} did not succeed")
        else:
            need(process.returncode == 1 and result.get("ok") is False
                 and result.get("error", {}).get("code") == error,
                 f"{args[0]} did not reject with {error}")
        return result.get("data")

    def row():
        records = command("list")
        need(isinstance(records, list) and len(records) == 1, "unexpected registration count")
        only = records[0]
        need(only["name"] == "hello" and only["entry"] == str(entry)
             and only["runtime"] == "wasm" and only["limits"] == EXPECTED,
             "registration did not preserve the expected entry path and limits")
        return only

    def refunded():
        stats = command("stats")
        need(stats["capacity"] == EXPECTED and stats["used"] == ZERO
             and stats["running"] == 0, "unexpected remaining reservation")

    command("init", "--memory", "8MiB", "--cpu", "0.125core", "--storage", "32KiB")
    need(command("create", str(manifest)) == {"action": "created", "name": "hello"},
         "registration was not confirmed")
    created = row()
    need(created["state"] == "created" and created["fuel_used"] == 0,
         "create unexpectedly ran the guest")
    refunded()

    # Remove only the copy created in this round's private fixture directory.
    need(pinned_file(entry, GUEST_SHA, 1 << 20) == fixture, "fixture changed before the test gap")
    entry.unlink()
    need(command("start", "hello", error="E_IO") is None,
         "missing entry unexpectedly returned a guest execution report")
    failed = row()
    need(failed["state"] == "failed" and failed["error"]["code"] == "E_IO"
         and failed["fuel_used"] == 0, "missing entry did not persist a zero-fuel failure")
    need(command("logs", "hello") == "", "missing entry produced guest logs")
    refunded()

    restore = directory / "hello.stage"
    write_new(restore, fixture)
    need(pinned_file(restore, GUEST_SHA, 1 << 20) == fixture, "staged bytes do not match")
    os.replace(restore, entry)
    need(pinned_file(entry, GUEST_SHA, 1 << 20) == fixture, "restored bytes do not match")
    for n in range(2):
        if n:
            time.sleep(0.05)
        need(row() == failed and command("logs", "hello") == "",
             "restoring the file changed lifecycle state without an explicit restart")
        refunded()

    reports = command("restart", "hello")
    need(reports == [{"name": "hello", "fuel_used": 70, "logs": HELLO, "error": None}],
         "explicit restart did not produce the single exact expected report")
    finished = row()
    need(finished["state"] == "succeeded" and finished["fuel_used"] == 70
         and finished["error"] is None and command("logs", "hello") == HELLO,
         "persisted result is not the exact successful restart")
    refunded()
    return {
        "registered_entry_sha256": GUEST_SHA,
        "missing_entry": {"code": "E_IO", "state": "failed", "fuel_used": 0,
                          "log_sha256": sha(b""), "running_reservations": 0},
        "restored_without_restart": {"state": "failed", "observations": 2},
        "explicit_restart": {"state": "succeeded", "report_count": 1, "fuel_used": 70,
                             "log_sha256": sha(HELLO.encode("utf-8")),
                             "running_reservations": 0},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    try:
        need(platform.system() == "Linux" and platform.machine().lower() in {"x86_64", "amd64"}
             and os.geteuid() != 0 and PRLIMIT.is_file(),
             "expected unprivileged x86-64 Linux and /usr/bin/prlimit")
        need(1 <= args.rounds <= 8, "round count outside 1..8")
        exe = args.binary.absolute()
        pinned_file(exe, CLI_SHA, 4 << 20)
        fixture = pinned_file(ROOT / "examples/hello.wasm", GUEST_SHA, 1 << 20)
        evidence = []
        for _ in range(args.rounds):
            with tempfile.TemporaryDirectory(prefix="toyboxes-foreground-recovery-") as new:
                evidence.append(check_once(exe, fixture, Path(new).resolve()))
        pinned_file(exe, CLI_SHA, 4 << 20)
        print(json.dumps({
            "binary_sha256": CLI_SHA, "per_process_address_space_mib": LIMIT >> 20,
            "rounds": len(evidence), "observations": evidence,
        }))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
        sys.exit(f"Foreground recovery check failed: {exc}")


if __name__ == "__main__":
    main()
