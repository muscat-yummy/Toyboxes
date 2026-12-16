#!/usr/bin/env python3
"""Local functional checks for a trusted, freshly built produce_report example.

Build the reviewed example first, then pass its exact executable and SHA-256.
Only synthetic CSV and scratch destinations are used. No host/PSS promises.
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

ROOT = Path(__file__).resolve().parents[1]
PRLIMIT = Path("/usr/bin/prlimit")
LIMIT = 128 << 20
HEADER = b"station,temperature\n"
VALID = HEADER + b"north,27\nsouth,-4\neast,31\n"
THREE = {"count": 3, "sum": 54, "min": -4, "max": 31}
CRLF = (
    'station,temperature\r\n"北口,東",-100\r\n'
    '"across\r\nlines",100\r\n"quote ""test""",000'
).encode("utf-8")
THREE_EDGES = {"count": 3, "sum": 0, "min": -100, "max": 100}
# Sixteen otherwise ordinary rows. One shorter station puts the UTF-8
# payload exactly at the byte ceiling without violating character limits.
EMOJI = "🚉".encode("utf-8")
CAP = HEADER + EMOJI * 47 + b",0\n" + (EMOJI * 64 + b",0\n") * 15
CAP_PLUS_ONE = HEADER + b"x" + CAP[len(HEADER):]
SIXTEEN = {"count": 16, "sum": 0, "min": 0, "max": 0}
EXISTING = b"operator's original data\n"
GUEST_SHA = "f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c"
SCRIPT_SHA = "6eae0cd0070586f6d01a96c33972475661465f3c2f203b4760950e33e8b05268"
FIXTURE_SHA = "95eabe37306a852da860d798537407f8eca51be8f1662afe182de2f9a56479e9"
INVALID_RECORD = "report guest rejected the input or did not finish"
INVALID_UTF8 = "input must be UTF-8 without NUL bytes"
INVALID_SIZE = "input must contain 1 to 4096 bytes"
BUNDLED_ONLY = "this example requires bundled Python; unset TOYBOXES_PYTHON"


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def snapshot(directory):
    state = {}
    for path in directory.rglob("*"):
        name = path.relative_to(directory).as_posix()
        need(not path.is_symlink(), "example created an unexpected symlink")
        if path.is_dir():
            state[name] = "directory"
        elif path.is_file():
            state[name] = file_sha(path)
        else:
            raise ValueError("example left a nonregular path")
    return state


def expected_bytes(value):
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def run_case(binary, root, name, source, output="report.json", *, expected=None,
             existing=False, error=None, override=None):
    work = root / name
    work.mkdir()
    empty = work / "empty-path"
    empty.mkdir()
    inbound = work / "selected.csv"
    outbound = work / output
    if source is not None:
        with inbound.open("xb") as stream:
            stream.write(source)
    if existing:
        with outbound.open("xb") as stream:
            stream.write(EXISTING)
    before = snapshot(work)
    env = {
        "LC_ALL": "C", "PATH": str(empty), "HOME": str(work), "TMPDIR": str(work),
        "TOYBOXES_HOME": str(work / "absent-pool"),
        "CSV_TEXT": "station,temperature\nambient,100\n",
    }
    if override is not None:
        env["TOYBOXES_PYTHON"] = override
    process = subprocess.run(
        [str(PRLIMIT), f"--as={LIMIT}:{LIMIT}", "--", str(binary), str(inbound), str(outbound)],
        cwd=work, env=env, capture_output=True, timeout=15,
    )
    after = snapshot(work)
    need(not process.stdout, f"{name}: unexpectedly released report/guest text to stdout")
    if expected is not None:
        need(process.returncode == 0 and not process.stderr, f"{name}: failed: {process.stderr!r}")
        value = outbound.read_bytes()
        need(value == expected_bytes(expected), f"{name}: wrong canonical report bytes")
        need(after == (before | {output: sha(value)}), f"{name}: changed files other than new result")
        return {"case": name, "status": "passed", "result_sha256": sha(value), "report": expected}
    need(process.returncode == 1 and error is not None
         and process.stderr == f"produce_report: {error}\n".encode("utf-8"),
         f"{name}: wrong rejection: {process.stderr!r}")
    need(after == before, f"{name}: changed existing input/output or left files after failure")
    if existing:
        need(outbound.read_bytes() == EXISTING, "pre-existing destination changed")
    else:
        need(not outbound.exists(), f"{name}: failed request created an output")
    return {"case": name, "status": "rejected", "reason": error, "unchanged_host_tree": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path, help="trusted built produce_report")
    parser.add_argument("--binary-sha256", required=True)
    args = parser.parse_args()
    try:
        need(platform.system() == "Linux" and platform.machine().lower() in {"x86_64", "amd64"}
             and PRLIMIT.is_file() and os.geteuid() != 0, "expected unprivileged Linux x86-64")
        binary = args.binary.absolute()
        need(binary.is_file() and file_sha(binary) == args.binary_sha256, "wrong executable")
        need(file_sha(ROOT / "runtimes/python/pocketpy.wasm") == GUEST_SHA, "wrong bundled guest file")
        need((len(CAP), len(CAP_PLUS_ONE)) == (4096, 4097), "broken byte boundary fixture")
        bundled = ROOT / "examples/offline-report"
        need(file_sha(bundled / "guest.py") == SCRIPT_SHA, "wrong fixed report script")
        source = bundled / "input.csv"
        need(file_sha(source) == FIXTURE_SHA, "wrong shipped CSV fixture")
        positive = [
            ("shipped-crlf", source.read_bytes(), THREE),
            ("synthetic-lf", VALID, THREE),
            ("crlf-utf8-quoted", CRLF, THREE_EDGES),
            ("exact-4096-bytes", CAP, SIXTEEN),
        ]
        negative = [
            ("missing-input", None, "input must be a readable regular file"),
            ("empty-input", b"", INVALID_SIZE),
            ("oversized-input", CAP_PLUS_ONE, INVALID_SIZE),
            ("nul-input", VALID + b"\x00", INVALID_UTF8),
            ("invalid-utf8", HEADER + b"\xff,3\n", INVALID_UTF8),
            ("wrong-header", b"location,temperature\nNorth,2\n", INVALID_RECORD),
            ("no-data-row", HEADER, INVALID_RECORD),
            ("missing-field", HEADER + b"North\n", INVALID_RECORD),
            ("empty-station", HEADER + b'"   ",2\n', INVALID_RECORD),
            ("strict-quote", HEADER + b'"North,2\n', INVALID_RECORD),
            ("invalid-temperature", HEADER + b"North,+3\n", INVALID_RECORD),
            ("unicode-temperature", HEADER + "North,３\n".encode("utf-8"), INVALID_RECORD),
            ("out-of-range-temperature", HEADER + b"North,101\n", INVALID_RECORD),
            ("too-many-rows", HEADER + b"North,2\n" * 33, INVALID_RECORD),
        ]
        with tempfile.TemporaryDirectory(prefix="toyboxes-offline-report-check-") as temp:
            root = Path(temp).resolve()
            results = [run_case(binary, root, name, data, expected=want)
                       for name, data, want in positive]
            results.extend(run_case(binary, root, name, data, error=reason)
                           for name, data, reason in negative)
            results.append(run_case(binary, root, "existing-output", VALID, existing=True,
                                    error="output already exists"))
            results.append(run_case(binary, root, "missing-output-parent", VALID, "missing/result.json",
                                    error="could not stage output in its parent directory"))
            results.append(run_case(binary, root, "empty-runtime-override", VALID, override="",
                                    error=BUNDLED_ONLY))
            results.append(run_case(binary, root, "missing-runtime-override", VALID,
                                    override=str(root / "missing-guest.wasm"), error=BUNDLED_ONLY))
        need(file_sha(binary) == args.binary_sha256, "executable changed during QA")
        print(json.dumps({
            "binary_sha256": args.binary_sha256,
            "checked_in_guest_sha256": GUEST_SHA, "fixed_script_sha256": SCRIPT_SHA,
            "shipped_fixture_sha256": FIXTURE_SHA,
            "per_process_address_space_mib": LIMIT >> 20,
            "cases": results,
        }))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
        sys.exit(f"Offline report acceptance failed: {error}")


if __name__ == "__main__":
    main()
