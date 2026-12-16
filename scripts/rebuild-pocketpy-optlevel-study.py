#!/usr/bin/env python3
"""Reproduce the frozen PocketPy guest and test exactly one compiler flag."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "runtimes" / "python"
SOURCE_SHA = "077a6df5d9adc5bdcb1f1f59f9e5910ee2d1b16ab62816f58b1d152baaa20287"
SDK_SHA = "92848e3c1e3ba924d88489232ab916af7e7ff143ae9dd5f0e437ee0ba4e88d72"
INVENTORY_SHA = "22f3b83877e41a131d70ed67888601336f5c64253abf13bd3ca1a0b5dd1338d8"
FROZEN_SHA = "f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c"
WASM_CAP = 2 << 20
RECIPE_FILES = ("rebuild.py", "guest.c", "deny.c", "csv.py")
NOTICE_FILES = (
    "OpenLibm.txt", "PocketPy.txt", "Wuffs.txt", "Zig.txt", "cloudlibc.txt",
    "compiler-rt.txt", "dlmalloc.txt", "musl.txt", "wasi-libc-MIT.txt", "wasi-libc.txt",
)
PREPARATION_FILES = {*RECIPE_FILES, "pocketpy.wasm", *("licenses/" + name for name in NOTICE_FILES)}


def copy_pinned(source, output, expected_sha, limit):
    # Read regular files only. The original recipe re-verifies the exact
    # staged archives before extraction. No network is used by this script.
    fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
            raise ValueError(f"Expected a bounded regular file: {source.name}")
        remaining = info.st_size
        digest = sha256()
        with output.open("xb") as dst:
            while remaining:
                data = stream.read(min(1 << 20, remaining))
                if not data:
                    raise ValueError(f"Input changed while reading: {source.name}")
                remaining -= len(data)
                digest.update(data)
                dst.write(data)
            if stream.read(1) or digest.hexdigest() != expected_sha:
                raise ValueError(f"Unexpected SHA-256: {source.name}")


def runtime_inputs(staged):
    original = staged / "original"
    original.mkdir(mode=0o700)
    (original / "licenses").mkdir(mode=0o700)
    inventory_path = original / "SHA256SUMS"
    copy_pinned(RUNTIME / "SHA256SUMS", inventory_path, INVENTORY_SHA, 16 << 10)
    entries = {}
    for line in inventory_path.read_text(encoding="ascii").splitlines():
        digest, name = line.split("  ", 1)
        if name not in PREPARATION_FILES or name in entries or len(bytes.fromhex(digest)) != 32:
            raise ValueError("Unexpected runtime source or notice inventory")
        entries[name] = digest
        copy_pinned(RUNTIME / name, original / name, digest,
                    WASM_CAP if name == "pocketpy.wasm" else 64 << 10)
    if entries.keys() != PREPARATION_FILES or entries["pocketpy.wasm"] != FROZEN_SHA:
        raise ValueError("Incomplete or unexpected runtime inventory")
    return original, entries


def wasm(path):
    with path.open("rb") as stream:
        blob = stream.read(WASM_CAP + 1)
    if not 8 < len(blob) <= WASM_CAP or not blob.startswith(b"\0asm\x01\0\0\0"):
        raise ValueError("Build did not produce core Wasm within the two MiB size cap")
    return blob


def build(staged, original, entries, label, flag):
    # Each invocation gets a fresh recipe directory and temporary SDK/source
    # extraction. Stdin, ambient proxies and user compiler flags are absent.
    stage = staged / label
    stage.mkdir(mode=0o700)
    recipe = stage / "rebuild.py"
    original_recipe = (original / "rebuild.py").read_bytes()
    old_flag = b'"-Os"'
    new_flag = f'"{flag}"'.encode("ascii")
    if original_recipe.count(old_flag) != 1:
        raise ValueError("Frozen recipe must contain one -Os flag")
    expected_recipe = original_recipe.replace(old_flag, new_flag, 1)
    with recipe.open("xb") as stream:
        stream.write(expected_recipe)
    for name in RECIPE_FILES[1:]:
        copy_pinned(original / name, stage / name, entries[name], 64 << 10)
    output = stage / "artifact.wasm"
    subprocess.run(
        [sys.executable, "-IB", str(recipe), str(staged / "pocketpy.tar.gz"),
         str(staged / "wasi-sdk.tar.gz"), "--out", str(output)],
        cwd=stage,
        env={"HOME": str(stage), "TMPDIR": str(stage), "LC_ALL": "C",
             "SOURCE_DATE_EPOCH": "0"},
        stdin=subprocess.DEVNULL,
        stdout=sys.stderr,
        check=True,
    )
    return wasm(output), sha256(expected_recipe).hexdigest()


def reproduce(source_archive, sdk_archive, output):
    if output.exists() or output.is_symlink():
        raise ValueError("Output already exists")
    if not output.parent.is_dir():
        raise ValueError("Output parent must already exist")
    with TemporaryDirectory(prefix="toyboxes-pocketpy-optlevel-") as temp:
        staged = Path(temp)
        copy_pinned(source_archive, staged / "pocketpy.tar.gz", SOURCE_SHA, 32 << 20)
        copy_pinned(sdk_archive, staged / "wasi-sdk.tar.gz", SDK_SHA, 256 << 20)
        original, entries = runtime_inputs(staged)
        baseline, baseline_recipe = build(staged, original, entries, "baseline", "-Os")
        if baseline != wasm(original / "pocketpy.wasm") or baseline_recipe != entries["rebuild.py"]:
            raise ValueError("-Os did not reproduce the frozen guest and recipe")
        candidate, candidate_recipe = build(staged, original, entries, "candidate-first", "-O2")
        repeated, repeated_recipe = build(staged, original, entries, "candidate-repeat", "-O2")
        if candidate != repeated or candidate_recipe != repeated_recipe or candidate == baseline:
            raise ValueError("-O2 candidate must reproduce and differ from the frozen guest")
        # Exclusive final local output, published only after all comparisons.
        with output.open("xb") as stream:
            stream.write(candidate)
    return {
        "builder": {"host": "Linux x86_64", "python": platform.python_version()},
        "pocketpy": {"version": "2.2.1", "archive_sha256": SOURCE_SHA},
        "wasi_sdk": {"version": "35.0", "target": "x86_64-linux", "archive_sha256": SDK_SHA},
        "runtime_inventory_sha256": INVENTORY_SHA,
        "verified_runtime_entries": len(entries),
        "recipe_inputs": {name: entries[name] for name in RECIPE_FILES},
        "baseline": {"flag": "-Os", "sha256": FROZEN_SHA, "bytes": len(baseline),
                     "recipe_sha256": baseline_recipe, "matches_frozen": True},
        "candidate": {"flag": "-O2", "sha256": sha256(candidate).hexdigest(), "bytes": len(candidate),
                      "recipe_sha256": candidate_recipe, "byte_identical_builds": 2},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pocketpy", type=Path, help="local pinned PocketPy 2.2.1 source archive")
    parser.add_argument("sdk", type=Path, help="local pinned WASI SDK 35.0 Linux x86_64 archive")
    parser.add_argument("--out", type=Path, required=True, help="fresh local O2 Wasm output")
    opts = parser.parse_args()
    if platform.system() != "Linux" or platform.machine() != "x86_64" or sys.version_info < (3, 12):
        parser.error("need Linux x86_64 and Python 3.12 or later")
    try:
        record = reproduce(opts.pocketpy, opts.sdk, opts.out)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"PocketPy optlevel study failed: {exc}\n")
    print(json.dumps(record, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
