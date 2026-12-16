#!/usr/bin/env python3
"""Exercise the trusted, freshly built offline-report example on its native host."""

import argparse
import hashlib
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_SHA = "95eabe37306a852da860d798537407f8eca51be8f1662afe182de2f9a56479e9"
REPORT = b'{"count":3,"sum":54,"min":-4,"max":31}\n'
ALTERNATE = b"station,temperature\r\nother,10\r\n"
CONFLICT = b"produce_report: output already exists\n"
TIMEOUT = 45


def need(condition, message):
    if not condition:
        raise ValueError(message)


def exact_tree(root, files, folders):
    entries = {path.name: path for path in root.iterdir()}
    need(entries.keys() == files.keys() | folders, "unexpected or missing test files, or a staging file remains")
    for name, expected in files.items():
        path = entries[name]
        info = path.lstat()
        need(stat.S_ISREG(info.st_mode) and info.st_size == len(expected)
             and path.read_bytes() == expected, f"{name} is not the expected unchanged file")
    for name in folders:
        folder = entries[name]
        need(stat.S_ISDIR(folder.lstat().st_mode) and not any(folder.iterdir()),
             f"{name} must remain an empty ordinary directory")


def check(exe, fixture):
    # CWD, input and output contain spaces and non-ASCII text on all hosts.
    with tempfile.TemporaryDirectory(prefix="toyboxes-native-report-") as temp:
        root = Path(temp).resolve() / "report test 北口"
        root.mkdir()
        empty_path = root / "empty PATH"
        empty_path.mkdir()
        inbound = root / "source UTF-8 北.csv"
        alternate = root / "different reading.csv"
        outbound = root / "result 北.json"
        inbound.write_bytes(fixture)
        alternate.write_bytes(ALTERNATE)
        creates = {inbound.name: fixture, alternate.name: ALTERNATE}
        folders = {empty_path.name}
        exact_tree(root, creates, folders)
        env = {
            "PATH": str(empty_path), "HOME": str(root), "USERPROFILE": str(root),
            "TEMP": str(root), "TMP": str(root), "TMPDIR": str(root), "LC_ALL": "C",
            "CSV_TEXT": "station,temperature\nambient,100\n",
            "TOYBOXES_HOME": str(root / "must not be created"),
        }
        if os.name == "nt":
            system_root = os.environ.get("SystemRoot")
            need(bool(system_root), "Windows runner is missing SystemRoot")
            env["SystemRoot"] = system_root
            env["WINDIR"] = os.environ.get("WINDIR", system_root)

        def launch(source):
            return subprocess.run(
                [exe, source, outbound], cwd=root, env=env, stdin=subprocess.DEVNULL,
                capture_output=True, timeout=TIMEOUT, check=False,
            )

        result = launch(inbound)
        need((result.returncode, result.stdout, result.stderr) == (0, b"", b""),
             f"first publication returned {result.returncode}: {result.stderr[:300]!r}")
        final = creates | {outbound.name: REPORT}
        exact_tree(root, final, folders)
        result = launch(alternate)
        # Keep the diagnostic text exact while accepting a native CRLF line ending.
        diagnostic = result.stderr.replace(b"\r\n", b"\n") if os.name == "nt" else result.stderr
        need((result.returncode, result.stdout, diagnostic) == (1, b"", CONFLICT),
             f"existing destination was not refused as expected: {result.returncode}: {result.stderr[:300]!r}")
        exact_tree(root, final, folders)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--examples-dir", required=True, type=Path,
                        help="trusted Cargo output containing the native example")
    args = parser.parse_args()
    exe = args.examples_dir.absolute() / ("produce_report.exe" if os.name == "nt" else "produce_report")
    try:
        need(stat.S_ISREG(exe.lstat().st_mode), "expected a locally built, regular example executable")
        fixture = (ROOT / "examples/offline-report/input.csv").read_bytes()
        need(len(fixture) == 72 and hashlib.sha256(fixture).hexdigest() == FIXTURE_SHA,
             "shipped UTF-8 CSV bytes do not match the CRLF fixture")
        check(exe, fixture)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        sys.exit(f"Native offline report smoke failed: {error}")
    print("Native offline report: exact JSON; existing destination preserved; no staging or pool state left.")


if __name__ == "__main__":
    main()
