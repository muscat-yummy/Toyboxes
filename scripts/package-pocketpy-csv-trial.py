#!/usr/bin/env python3
"""Assemble the reviewed optional PocketPy CSV research r1 ZIP, offline."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import stat
import zipfile

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "runtimes/python"
STEM = "ToyBoxes-PocketPy-CSV-research-r1"
GUEST = "pocketpy.wasm"
GUEST_SHA = "7c9eea20f5a269e66a728addb382b88e8396a2a2b84f6f7c8e93f3ee4b04e315"
GUEST_BYTES = 371177
BUILD_SHA = "4b23f4e4bc4c716b01609c2a8579de575950ed93066fca6c4d53c9ffde37008d"
SOURCE_SHA = "546ad3c38c7d0fef303ffc5daacc896edc4a67f87bd2cecac7420721c213df74"
BENCH_SHA = "d8cb62a1006409774851c0de8a7ae5d744696d5f58be529a23577b1dcb8aaa8e"
SUM_CASE_SHA = "6c815d2f7e4f092e9c46d4a839b1a1c42d40d8e399819d28ea3fa24ec6d4a190"
MIT_SHA = "e8f72e5c52c02d3f6131d3a5257545bd40d840344c704f6254c03cb19095759c"
NOTICE_INVENTORY_SHA = "22f3b83877e41a131d70ed67888601336f5c64253abf13bd3ca1a0b5dd1338d8"
REPORT_SHA = "b0ea8022b71ed85d1c6751a995b5a4d89bb4037f07d4e52148945a9fb50d7ac1"
REPORT_MANIFEST_SHA = "c5bb2267565546ac09d1a48d1ae2a705ff968a61fff158e35ffcdc668412258f"
R1_SUMS_SHA = "1da6a2dbe360e7ae957db10a9151baf2438b0abb544c7cce09fa81871c187018"
NOTICE_NAMES = (
    "OpenLibm.txt", "PocketPy.txt", "Wuffs.txt", "Zig.txt", "cloudlibc.txt",
    "compiler-rt.txt", "dlmalloc.txt", "musl.txt", "wasi-libc-MIT.txt", "wasi-libc.txt",
)
SUM_MANIFEST = b"""name = "csv-sum-100"
entry = "csv_sum_100.py"
runtime = "python"
memory = "10MiB"
cpu = "1core"
storage = "0B"
filesystem = "none"
network = "deny"
"""
EPOCH = (1980, 1, 1, 0, 0, 0)
TEXT_CAP = 64 * 1024


def ensure(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_regular(path, limit=TEXT_CAP):
    before = path.lstat()
    ensure(stat.S_ISREG(before.st_mode) and 0 < before.st_size <= limit,
           f"not a bounded regular file: {path.name}")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        ensure(stat.S_ISREG(opened.st_mode) and os.path.samestat(before, opened),
               f"file changed before read: {path.name}")
        data = stream.read(limit + 1)
    ensure(len(data) == before.st_size, f"file changed during read: {path.name}")
    return data


def pinned(path, sha, limit=TEXT_CAP):
    data = read_regular(path, limit)
    ensure(digest(data) == sha, f"reviewed digest mismatch: {path.name}")
    return data


def checksums(members):
    return "".join(f"{digest(data)}  {name}\n"
                   for name, data in sorted(members.items())).encode("ascii")


def collect_members(guest_path):
    guest = pinned(guest_path, GUEST_SHA, GUEST_BYTES)
    ensure(len(guest) == GUEST_BYTES and guest.startswith(b"\0asm\x01\0\0\0"),
           "expected the reviewed core Wasm v1 module")
    parser = pinned(ROOT / "tests/fixtures/pocketpy_csv_fast_first.py", SOURCE_SHA)
    ensure(guest.count(parser) == 1, "reviewed CSV source not found once in the guest")
    build = pinned(ROOT / "docs/csv-rebuilt-build.json", BUILD_SHA)
    record = json.loads(build)
    ensure(record["candidate"] == {"sha256": GUEST_SHA, "bytes": GUEST_BYTES,
                                   "byte_identical_builds": 2}
           and record["candidate_csv_sha256"] == SOURCE_SHA,
           "build record does not identify this reproducible guest")

    inventory = pinned(RUNTIME / "SHA256SUMS", NOTICE_INVENTORY_SHA).decode("ascii")
    claims = {}
    for line in inventory.splitlines():
        sha, name = line.split("  ", 1)
        ensure(name not in claims, "duplicate source inventory path")
        claims[name] = sha
    expected = {f"licenses/{name}" for name in NOTICE_NAMES}
    ensure({name for name in claims if name.startswith("licenses/")} == expected,
           "source license coverage differs from reviewed r1")
    license_dir = RUNTIME / "licenses"
    ensure(stat.S_ISDIR(license_dir.lstat().st_mode)
           and {p.name for p in license_dir.iterdir()} == set(NOTICE_NAMES),
           "source license directory differs from reviewed r1")
    members = {name: pinned(RUNTIME / name, claims[name]) for name in sorted(expected)}

    # Reuse the measured real-import program; reject a regenerated program
    # that happens to print the same answer from a different input/body.
    benchmark = ROOT / "scripts/bench-pocketpy-csv.py"
    pinned(benchmark, BENCH_SHA)
    sum_case, = runpy.run_path(str(benchmark))["cases"](None, sum_only=True)
    ensure(digest(sum_case.source) == SUM_CASE_SHA
           and sum_case.expected == "count=100;sum=1954\n",
           "measured sum-only program has changed")

    metadata = {
        "schema_version": 1, "kind": "research", "revision": 1,
        "name": "ToyBoxes-PocketPy-CSV-research", "pocketpy_version": "2.2.1",
        "guest": GUEST, "guest_bytes": GUEST_BYTES, "guest_sha256": GUEST_SHA,
        "guest_csv_source_sha256": SOURCE_SHA, "build_record": "BUILD.json",
        "build_record_sha256": BUILD_SHA,
    }
    readme = read_regular(ROOT / "docs/csv-research-zip-readme.md").decode("utf-8")
    members.update({
        GUEST: guest, "BUILD.json": build,
        "LICENSE": pinned(ROOT / "LICENSE", MIT_SHA),
        "README.md": readme.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8"),
        "RESEARCH.json": (json.dumps(metadata, indent=2, sort_keys=True) + "\n").encode("ascii"),
        "examples/csv_sum_100.py": sum_case.source,
        "examples/csv-sum-100.toybox": SUM_MANIFEST,
        "examples/csv_report.py": pinned(ROOT / "examples/python/csv_report.py", REPORT_SHA),
        "examples/csv-report.toybox": pinned(ROOT / "examples/python/csv-report.toybox",
                                            REPORT_MANIFEST_SHA),
    })
    return members


def archive(members):
    sums = checksums(members)
    ensure(digest(sums) == R1_SUMS_SHA,
           "members differ from verified research r1; use a new research revision and seal")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED, allowZip64=False) as zipped:
        for name, data in sorted({**members, "SHA256SUMS": sums}.items()):
            info = zipfile.ZipInfo(f"{STEM}/{name}", date_time=EPOCH)
            info.create_system = 3
            info.create_version = info.extract_version = 20
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            zipped.writestr(info, data)
    return output.getvalue()


def write_output(directory, data):
    directory.mkdir(parents=True, exist_ok=True)
    ensure(stat.S_ISDIR(directory.lstat().st_mode), "output must be a plain directory")
    zipped = directory / f"{STEM}.zip"
    sidecar = directory / f"{STEM}.zip.sha256"
    made = []
    try:
        for path, payload in ((zipped, data), (sidecar, f"{digest(data)}  {zipped.name}\n".encode("ascii"))):
            with path.open("xb") as file:
                made.append(path)
                file.write(payload)
    except BaseException:
        for path in reversed(made):
            path.unlink(missing_ok=True)
        raise
    return zipped, sidecar


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--guest", required=True, type=Path, help="exact reviewed candidate Wasm")
    parser.add_argument("--output-dir", required=True, type=Path,
                        help="trusted writable directory; never overwrite existing outputs")
    args = parser.parse_args()
    try:
        for path in write_output(args.output_dir, archive(collect_members(args.guest))):
            print(path)
    except (OSError, ValueError) as error:
        parser.exit(1, f"package-pocketpy-csv-trial: {error}\n")


if __name__ == "__main__":
    main()
