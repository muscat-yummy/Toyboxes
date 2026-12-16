#!/usr/bin/env python3
"""Verify the finite-input Python recipe against one reviewed GNU archive binary.

The recipe does not connect input() or standard input to the guest. This is a
local functional check, not a runtime change, resource guarantee, or benchmark.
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
AS_BYTES = 128 << 20
CLI_SHA = "0e0c1453d9d2a5da06c51104e8541cc20266abc9198f57ea19c1ce8c9efc45fe"
CLI_BYTES = 2_326_672
SOURCE_SHA = "246c4463dff6938c7e80cc63aaeb0378a4535911dc220f598b2cf05c9ea1f072"
MANIFEST_SHA = "393b61de7e74c504d321ffd9bfea4c1201afd38cfd74498ccb3db5824edfdb6c"
F203_SHA = "f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c"
HOST_TEXT = "host-only-input-never-visible-to-the-guest"
PIPE = b"host-only-stdin-never-visible-to-the-guest\n"


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pinned(path, digest, size):
    need(path.is_file() and not path.is_symlink() and path.stat().st_size == size,
         f"wrong pinned type/size: {path.name}")
    with path.open("rb") as stream:
        data = stream.read(size + 1)
    need(len(data) == size and sha(data) == digest, f"wrong pinned bytes: {path.name}")
    return data


def write_new(path, data):
    with path.open("xb") as stream:
        stream.write(data)


def snapshot(path):
    result = {}
    for item in path.iterdir():
        meta = item.lstat()
        need(not item.is_symlink(), "unexpected symlink in owned test directory")
        if item.is_dir():
            need(not list(item.iterdir()), "unexpected writes into an owned directory")
            content = None
        else:
            need(item.is_file() and meta.st_size < 65_536, "unexpected filesystem object")
            content = sha(item.read_bytes())
        result[item.name] = (meta.st_mtime_ns, content)
    return result


def summary(lines, blanks, characters, longest):
    return json.dumps({
        "lines": lines, "blank_lines": blanks, "characters": characters,
        "max_line_characters": longest,
    }, separators=(",", ":")) + "\n"


def invoke(binary, directory, name, manifest, source, *, want=None, error=None, message=None):
    work = directory / name
    work.mkdir()
    path = work / "empty-path"
    path.mkdir()
    write_new(work / "finite-input.toybox", manifest)
    write_new(work / "finite-input.py", source)
    before = snapshot(work)
    process = subprocess.run(
        [str(PRLIMIT), f"--as={AS_BYTES}:{AS_BYTES}", "--", str(binary),
         "run", "finite-input.toybox", "--json"],
        cwd=work, env={"HOME": str(work), "PATH": str(path), "LC_ALL": "C", "TMPDIR": str(work),
                       "TOYBOXES_HOME": str(work / "unused-pool"), "INPUT_TEXT": HOST_TEXT},
        input=PIPE, capture_output=True, timeout=10,
    )
    need(snapshot(work) == before, f"{name}: host inputs changed or host state was created")
    need(not process.stderr and len(process.stdout.splitlines()) == 1,
         f"{name}: invalid JSON stdout/stderr arrangement")
    need(HOST_TEXT.encode() not in process.stdout and PIPE.strip() not in process.stdout,
         f"{name}: inherited host input was exposed")
    result = json.loads(process.stdout)
    if error is None:
        need(process.returncode == 0 and result.get("ok") is True and result.get("error") is None,
             f"{name}: expected success, observed {result.get('error')!r}")
    else:
        need(process.returncode == 1 and result.get("ok") is False
             and result.get("error", {}).get("code") == error,
             f"{name}: expected {error}, observed {result.get('error')!r}")
    if error == "E_CONFIG":
        need(result.get("data") is None and message in result["error"]["message"],
             f"{name}: manifest failed at wrong stage")
        return {"case": name, "error": error, "guest_started": False}
    rows = result["data"]
    need(isinstance(rows, list) and len(rows) == 1, f"{name}: expected one guest report")
    row = rows[0]
    need(row["name"] == "finite-input" and 0 < row["fuel_used"] < 100_000_000,
         f"{name}: invalid report name or budget")
    if error is None:
        need(row.get("error") is None and row["logs"] == want,
             f"{name}: wrong result: {row['logs']!r}")
    else:
        need(row["error"]["code"] == error and message in row["logs"]
             and not row["logs"].startswith('{"lines":'), f"{name}: not the expected guest refusal")
    evidence = {"case": name, "error": error, "fuel_used": row["fuel_used"],
                "stdout_sha256": sha(row["logs"].encode())}
    if error is None:
        evidence["guest_output"] = want
    return evidence


def configured(manifest, value):
    prefix, marker, _ = manifest.partition(b"\n[env]\n")
    need(marker, "lost the reviewed manifest section")
    if value is None:
        return prefix + b"\n"
    return prefix + marker + b"INPUT_TEXT = " + json.dumps(value, ensure_ascii=False).encode() + b"\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path, help="reviewed GNU Default archive executable")
    args = parser.parse_args()
    try:
        need(platform.system() == "Linux" and platform.machine() == "x86_64" and os.geteuid() != 0,
             "expected non-root Linux x86-64")
        need(PRLIMIT.is_file(), "the outer Linux process cap requires /usr/bin/prlimit")
        exe = args.binary.absolute()
        binary = pinned(exe, CLI_SHA, CLI_BYTES)
        guest = pinned(ROOT / "runtimes/python/pocketpy.wasm", F203_SHA, 370_569)
        need(binary.count(guest) == 1, "reviewed default binary must embed the exact Python guest")
        source = pinned(ROOT / "examples/python/finite-input.py", SOURCE_SHA, 1_736)
        manifest = pinned(ROOT / "examples/python/finite-input.toybox", MANIFEST_SHA, 156)
        marker = b"\ndef main():\n"
        need(source.count(marker) == 1, "lost the reviewed helper boundary")
        helper = source.partition(marker)[0]
        probe = helper + b'''
reader = LineInput(toyboxes.env("INPUT_TEXT"))
assert reader.read_line() == "A"
assert reader.read_line() == ""
assert reader.read_line() == "\xe7\xb5\x82"
assert reader.read_line() is None
assert reader.read_line() is None
print("blank is not EOF; EOF repeats")
'''
        stock = b'''value = input()
assert value == ""
print("stock input() returned an empty string")
'''
        at_cap = "港" * 1365 + "x"
        above_cap = at_cap + "y"
        need((len(at_cap.encode()), len(above_cap.encode())) == (4096, 4097), "fixture byte limits")
        with tempfile.TemporaryDirectory(prefix="toyboxes-recipe-input-check-") as temporary:
            work = Path(temporary).resolve()
            receipts = [invoke(exe, work, "shipped", manifest, source, want=summary(4, 1, 6, 2))]
            for name, value, want in [
                ("missing", None, summary(0, 0, 0, 0)),
                ("empty", "", summary(0, 0, 0, 0)),
                ("true-blank", "\n", summary(1, 1, 0, 0)),
                ("crlf-blank-with-final-terminator", "a\r\n\r\n", summary(2, 1, 1, 1)),
                ("unicode-and-unterminated", "北\u2028口\n🚉", summary(2, 0, 4, 3)),
                ("exact-32-logical-lines", "x\n" * 31 + "y", summary(32, 0, 32, 1)),
                ("exact-4096-utf8-bytes", at_cap, summary(1, 0, 1366, 1366)),
            ]:
                receipts.append(invoke(exe, work, name, configured(manifest, value), source, want=want))
            for name, value, error, message in [
                ("bare-cr", "one\r\ntwo\rthree", "E_TRAP", "INPUT_TEXT contains a bare CR"),
                ("too-many-logical-lines", "x\n" * 32 + "y", "E_TRAP", "INPUT_TEXT must have at most 32 lines"),
                ("manifest-byte-ceiling", above_cap, "E_CONFIG", "at most 4096 bytes and contain no NUL"),
            ]:
                receipts.append(invoke(exe, work, name, configured(manifest, value), source,
                                       error=error, message=message))
            receipts.append(invoke(exe, work, "repeated-eof", configured(manifest, "A\r\n\n終"), probe,
                                   want="blank is not EOF; EOF repeats\n"))
            receipts.append(invoke(exe, work, "stock-builtin-input", configured(manifest, "explicit text"),
                                   stock, want="stock input() returned an empty string\n"))
        need(pinned(exe, CLI_SHA, CLI_BYTES) == binary, "executable bytes changed")
        print(json.dumps({"binary_sha256": CLI_SHA, "embedded_guest_sha256": F203_SHA,
                          "source_sha256": SOURCE_SHA, "manifest_sha256": MANIFEST_SHA,
                          "per_process_address_space_mib": AS_BYTES >> 20, "cases": receipts}))
    except (OSError, subprocess.SubprocessError, TypeError, KeyError, ValueError) as error:
        sys.exit(f"Finite input recipe acceptance failed: {error}")


if __name__ == "__main__":
    main()
