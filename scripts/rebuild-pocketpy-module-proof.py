#!/usr/bin/env python3
"""Reproduce an opt-in PocketPy guest with two fixed, source-linked modules."""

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
MODULE_ROOT = ROOT / "research" / "python-module-freeze"
MODULE_PINS = {
    "toy_station_scale": "622ca04ef214012835a4eee1267bede428ca9c6d0c77967c8cebb3899763a5f4",
    "toy_station_summary": "6311ef534a5b0a3ffd2bccff4004d6718690fe97b5ffbdf211d6e5abe987edc9",
}
MODULE_MAX = 2 << 10
MODULE_TOTAL_MAX = 4 << 10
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


def module_inputs(staged):
    # No directory scans, arbitrary names, .pyc files or user search paths.
    module_dir = staged / "first-party"
    module_dir.mkdir(mode=0o700)
    modules = {}
    for name, pin in MODULE_PINS.items():
        filename = name + ".py"
        target = module_dir / filename
        copy_pinned(MODULE_ROOT / filename, target, pin, MODULE_MAX)
        data = target.read_bytes()
        if b"\0" in data:
            raise ValueError(f"Embedded NUL: {filename}")
        data.decode("utf-8")
        modules[name] = data
    if sum(map(len, modules.values())) > MODULE_TOTAL_MAX:
        raise ValueError("Linked source exceeds the aggregate size limit")
    return modules


def linked_recipe(stock_recipe, modules):
    # Only extend the same generated-C dispatch that stock uses for CSV.
    # Fixed-width octal escapes preserve each source byte, including UTF-8,
    # without interpreting the module text as host Python or C syntax.
    declarations = []
    lookups = []
    for name, data in modules.items():
        symbol = "toyboxes_linked_" + name
        fragments = [
            '"' + "".join(f"\\{byte:03o}" for byte in data[pos:pos + 48]) + '"'
            for pos in range(0, len(data), 48)
        ]
        declarations.append(f"static const char {symbol}[] =\n" + "\n".join(fragments) + ";\n\n")
        lookups.append(f'    if (strcmp(name, "{name}") == 0) return {symbol};\n')
    dispatch = "const char* load_kPythonLib(const char* name) {\n"
    extension = (
        '        generated = root / "src/common/_generated.c"\n'
        '        content = generated.read_text(encoding="utf-8")\n'
        f"        dispatch = {dispatch!r}\n"
        "        if content.count(dispatch) != 1:\n"
        '            raise SystemExit("Unexpected linked-module dispatcher")\n'
        f"        additions = {''.join(declarations)!r} + dispatch + {''.join(lookups)!r}\n"
        '        generated.write_text(content.replace(dispatch, additions, 1), encoding="utf-8")\n'
    ).encode("utf-8")
    marker = b"        embed_csv(root)\n"
    if stock_recipe.count(marker) != 1:
        raise ValueError("Frozen recipe must contain one CSV insertion")
    return stock_recipe.replace(marker, marker + extension, 1)


def build(staged, original, entries, label, recipe_bytes):
    # Every invocation gets trusted source files in a fresh directory and a
    # fresh extraction of the same two pinned artifacts.
    stage = staged / label
    stage.mkdir(mode=0o700)
    recipe = stage / "rebuild.py"
    with recipe.open("xb") as stream:
        stream.write(recipe_bytes)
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
    return wasm(output)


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
        modules = module_inputs(staged)
        stock_recipe = (original / "rebuild.py").read_bytes()
        candidate_recipe = linked_recipe(stock_recipe, modules)
        baseline = build(staged, original, entries, "baseline", stock_recipe)
        if baseline != wasm(original / "pocketpy.wasm"):
            raise ValueError("Stock recipe did not reproduce the frozen guest")
        candidate = build(staged, original, entries, "candidate-first", candidate_recipe)
        repeated = build(staged, original, entries, "candidate-repeat", candidate_recipe)
        if candidate != repeated or candidate == baseline:
            raise ValueError("Linked candidate must reproduce and differ from Pack 1")
        if any(baseline.count(module) or candidate.count(module) != 1
               for module in modules.values()):
            raise ValueError("Linked source bytes do not match the two pinned modules")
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
        "source_files": {name + ".py": {"sha256": MODULE_PINS[name], "bytes": len(data)}
                         for name, data in modules.items()},
        "source_size": {"per_module_max": MODULE_MAX, "total_max": MODULE_TOTAL_MAX,
                        "actual_total": sum(map(len, modules.values()))},
        "baseline": {"sha256": FROZEN_SHA, "bytes": len(baseline),
                     "recipe_sha256": entries["rebuild.py"], "matches_frozen": True},
        "candidate": {"sha256": sha256(candidate).hexdigest(), "bytes": len(candidate),
                      "recipe_sha256": sha256(candidate_recipe).hexdigest(),
                      "byte_identical_builds": 2},
    }



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pocketpy", type=Path, help="local pinned PocketPy 2.2.1 source archive")
    parser.add_argument("sdk", type=Path, help="local pinned WASI SDK 35.0 Linux x86_64 archive")
    parser.add_argument("--out", type=Path, required=True, help="fresh local module-proof Wasm output")
    opts = parser.parse_args()
    if platform.system() != "Linux" or platform.machine() != "x86_64" or sys.version_info < (3, 12):
        parser.error("need Linux x86_64 and Python 3.12 or later")
    try:
        record = reproduce(opts.pocketpy, opts.sdk, opts.out)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"PocketPy module-proof rebuild failed: {exc}\n")
    print(json.dumps(record, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
