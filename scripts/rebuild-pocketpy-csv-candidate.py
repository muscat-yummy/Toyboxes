#!/usr/bin/env python3
"""Reproduce the sealed CSV candidate offline; never change the bundled pack."""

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
CANDIDATE = ROOT / "tests" / "fixtures" / "pocketpy_csv_fast_first.py"
SOURCE_SHA = "077a6df5d9adc5bdcb1f1f59f9e5910ee2d1b16ab62816f58b1d152baaa20287"
SDK_SHA = "92848e3c1e3ba924d88489232ab916af7e7ff143ae9dd5f0e437ee0ba4e88d72"
ORIGINAL_SHA = "f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c"
CANDIDATE_SOURCE_SHA = "546ad3c38c7d0fef303ffc5daacc896edc4a67f87bd2cecac7420721c213df74"
RECIPE_FILES = {
    "rebuild.py": "c7a89d424a491782c2eece8b533024f2f04f1d6ba37622acbdc3e888b0705ed5",
    "guest.c": "32cc000b85a253beadb9499a35fa3ce6816abf8d940498cafe529330d7e69cab",
    "deny.c": "1303d28e5aba8f1fad696a042b525c52d6800a1b5d871fe5bca86d542e675c86",
    "csv.py": "44f8b78a3ff3b7209071962236980f423efc414d070b99360f981eb4892f270f",
}
WASM_CAP = 2 << 20
CHUNK_SIZE = 1 << 20


def copy_pinned(source, destination, digest, limit):
    # Stage only regular, bounded files, without following a terminal symlink.
    # The legacy recipe verifies both staged archives again before extraction.
    fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as origin:
        metadata = os.fstat(origin.fileno())
        if not stat.S_ISREG(metadata.st_mode) or not 0 < metadata.st_size <= limit:
            raise ValueError(f"Expected a bounded regular file: {source.name}")
        remaining = metadata.st_size
        hasher = sha256()
        with destination.open("xb") as target:
            while remaining:
                chunk = origin.read(min(remaining, CHUNK_SIZE))
                if not chunk:
                    raise ValueError(f"Input changed while reading: {source.name}")
                remaining -= len(chunk)
                hasher.update(chunk)
                target.write(chunk)
            if origin.read(1) or hasher.hexdigest() != digest:
                raise ValueError(f"Unexpected SHA-256: {source.name}")


def read_wasm(path):
    with path.open("rb") as stream:
        data = stream.read(WASM_CAP + 1)
    if len(data) > WASM_CAP or not data.startswith(b"\0asm\x01\0\0\0"):
        raise ValueError("Expected a core Wasm module within the two MiB limit")
    return data


def build(repo_copy, staged_inputs, destination):
    # The builder only calls the verified SDK compiler. Do not inherit network
    # proxy variables, shell startup settings, stdin or user build flags.
    subprocess.run(
        [sys.executable, "-B", str(repo_copy / "rebuild.py"),
         str(staged_inputs / "pocketpy.tar.gz"), str(staged_inputs / "sdk.tar.gz"),
         "--out", str(destination)],
        cwd=repo_copy,
        env={"HOME": str(repo_copy), "TMPDIR": str(staged_inputs),
             "LC_ALL": "C", "SOURCE_DATE_EPOCH": "0"},
        stdin=subprocess.DEVNULL,
        stdout=sys.stderr,
        check=True,
    )
    return read_wasm(destination)


def reproduce(pocketpy, sdk, output):
    if output.exists() or output.is_symlink():
        raise ValueError("Output already exists")
    if not output.parent.is_dir():
        raise ValueError("Output parent must already exist")
    with TemporaryDirectory(prefix="toyboxes-csv-rebuild-") as temporary:
        staged = Path(temporary)
        recipe = staged / "recipe"
        recipe.mkdir(mode=0o700)
        copy_pinned(pocketpy, staged / "pocketpy.tar.gz", SOURCE_SHA, 32 << 20)
        copy_pinned(sdk, staged / "sdk.tar.gz", SDK_SHA, 256 << 20)
        copy_pinned(RUNTIME / "pocketpy.wasm", staged / "frozen.wasm", ORIGINAL_SHA, WASM_CAP)
        for name, digest in RECIPE_FILES.items():
            copy_pinned(RUNTIME / name, recipe / name, digest, 64 << 10)
        copy_pinned(CANDIDATE, staged / "candidate.py", CANDIDATE_SOURCE_SHA, 64 << 10)

        baseline = build(recipe, staged, staged / "baseline.wasm")
        if baseline != read_wasm(staged / "frozen.wasm"):
            raise ValueError("Original recipe did not reproduce the frozen Pack 1 guest")

        (staged / "candidate.py").replace(recipe / "csv.py")
        candidate = build(recipe, staged, staged / "candidate-first.wasm")
        repeated = build(recipe, staged, staged / "candidate-repeat.wasm")
        if candidate != repeated or candidate == baseline:
            raise ValueError("Candidate result must be repeatable and differ from Pack 1")
        # Publish a single local output only after all three builds pass.
        # "xb" checks again and refuses to replace any file or symlink.
        with output.open("xb") as result:
            result.write(candidate)
        return {
            "pocketpy": {"version": "2.2.1", "archive_sha256": SOURCE_SHA},
            "wasi_sdk": {"version": "35.0", "target": "x86_64-linux", "archive_sha256": SDK_SHA},
            "recipe_files_sha256": RECIPE_FILES,
            "candidate_csv_sha256": CANDIDATE_SOURCE_SHA,
            "original": {"sha256": sha256(baseline).hexdigest(), "bytes": len(baseline)},
            "candidate": {"sha256": sha256(candidate).hexdigest(), "bytes": len(candidate),
                          "byte_identical_builds": 2},
            "builder": {"host": "Linux x86_64", "python": platform.python_version()},
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pocketpy", type=Path, help="local PocketPy 2.2.1 source tar.gz")
    parser.add_argument("sdk", type=Path, help="local WASI SDK 35.0 Linux x86_64 tar.gz")
    parser.add_argument("--out", type=Path, required=True, help="new candidate .wasm file")
    args = parser.parse_args()
    if platform.system() != "Linux" or platform.machine() != "x86_64" or sys.version_info < (3, 12):
        parser.error("need Linux x86_64 with Python 3.12 or later")
    try:
        result = reproduce(args.pocketpy, args.sdk, args.out)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"CSV candidate rebuild failed: {error}\n")
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
