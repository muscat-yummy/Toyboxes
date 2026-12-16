#!/usr/bin/env python3
"""Verify one trusted PocketPy pack revision and optionally exercise exact Slim builds.

Only known archive and guest hashes authorize runtime execution. This is a
standalone Linux test of local offline behavior, not an installer.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import runpy
import stat
import subprocess
import sys
import tempfile
import zipfile

REPO = Path(__file__).resolve().parents[1]
ROOT = "ToyBoxes-PocketPy-2.2.1-pack1"
GUEST = "pocketpy.wasm"
GUEST_BYTES = 370_569
GUEST_SHA = "f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c"
INDEX_SHA = "67e2156e95252aa27241a97cb31f3f508d8eb2f940a9b906918b99911c3c92bb"
PACK_LIMIT = 1 << 20
MEMBER_LIMIT = 512 << 10
HEX = re.compile(r"[0-9a-f]{64}\Z")
JSON_LOG = "Above 34 : [37]\n"
CSV_LOG = "West, shed: 27 C\n北口: 33 C\nGreenhouse: 29 C\n"
JSON_FUEL = 15_560_953
CSV_FUEL = 37_955_789
LICENSES = {
    "LICENSE": "e8f72e5c52c02d3f6131d3a5257545bd40d840344c704f6254c03cb19095759c",
    "licenses/OpenLibm.txt": "c70b891e430a3fdde93278cd530c1ed7df1801f87d70e62b258d7845a04c45c9",
    "licenses/PocketPy.txt": "5ad14c41f26ed1b8c9a0039ae566bc7ce00277aec1634220eae5db2bb8fc54ef",
    "licenses/Wuffs.txt": "dff2a6d05ace57c93b52b25e546674cdf44f6963079cb5aecf8ce31f21720651",
    "licenses/Zig.txt": "5c537d6853e005298a285d508cff9ac7192cea23576c840d485b2b586a7ff177",
    "licenses/cloudlibc.txt": "c8b789cf5a746611e6300a0cc7750dbf92b61912a709d04e639245f7290656d0",
    "licenses/compiler-rt.txt": "1a8f1058753f1ba890de984e48f0242a3a5c29a6a8f2ed9fd813f36985387e8d",
    "licenses/dlmalloc.txt": "f75194bd249c169a7932268424558483eb1bde1ebab206ce1f23205f303ce2c2",
    "licenses/musl.txt": "b870108ec5e7790e9f9919064f1b9421d62d5f9b0e6c230c6adf7ea2da62e97b",
    "licenses/wasi-libc-MIT.txt": "23f18e03dc49df91622fe2a76176497404e46ced8a715d9d2b67a7446571cca3",
    "licenses/wasi-libc.txt": "2711a8b5a5cdfef0e639f96c1aca12ae23d7d64a02d0507f1bdf14d2b27bbc3a",
}
TEXT_SOURCES = {
    "README.md": "docs/python-pack-readme.md",
    **{
        f"examples/{name}": f"examples/python/{name}"
        for name in ("main.py", "report.toybox", "csv_report.py", "csv-report.toybox")
    },
}
REQUIRED = {GUEST, "PACK.json", "SHA256SUMS"} | LICENSES.keys() | TEXT_SOURCES.keys()
EXPECTED_METADATA = {
    "schema_version": 1,
    "pack": "ToyBoxes-PocketPy",
    "pack_revision": 1,
    "pocketpy_version": "2.2.1",
    "runtime": "python",
    "module_format": "wasm-core",
    "guest": GUEST,
    "guest_sha256": GUEST_SHA,
    "guest_bytes": GUEST_BYTES,
    "required_imports": [
        "toyboxes.env", "toyboxes.log", "toyboxes.read", "toyboxes.source", "toyboxes.write",
    ],
}
ARCHIVES = {
    "x86_64-unknown-linux-gnu": {
        "sha": "90d34a62334311453939d82bea027e24db21f3e1f68be141d245e0026b3162e0",
        "exe": "1c7112d7f90e031430de84eac2793d376faf34df3912fc93efa92997bbce1951",
    },
    "x86_64-unknown-linux-musl": {
        "sha": "4f47b188d798239df6e9e637f700d60d77f0b57fdd879829640550d3158d8a43",
        "exe": "6c004cc885e786f172d270ab3c1895d8886a0f9d3b794d1fd6928828de7f04c4",
    },
}
APP_VERSION = "0.1.0-alpha.1"


def need(test, message):
    if not test:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def unique_keys(items):
    value = {}
    for key, item in items:
        need(key not in value, "duplicate JSON key")
        value[key] = item
    return value


def read_small(path, limit):
    need(path.is_file() and not path.is_symlink() and path.stat().st_size <= limit,
         f"missing, oversized or nonregular file: {path.name}")
    with path.open("rb") as fh:
        data = fh.read(limit + 1)
    need(0 < len(data) <= limit, f"empty or oversized file: {path.name}")
    return data


def verify_pack(path, requested_sha, check_sidecar):
    need(path.name == f"{ROOT}.zip" and path.is_file() and not path.is_symlink()
         and 0 < path.stat().st_size <= PACK_LIMIT, "unexpected pack ZIP name or size")
    actual_sha = check_sidecar(path)
    if requested_sha is not None:
        need(HEX.fullmatch(requested_sha) and actual_sha == requested_sha,
             "pack ZIP SHA-256 does not match the trusted pin")

    # An exact member allowlist rejects every path other than these portable
    # names, including alternate casing and extra directory, link or device entries.
    data = {}
    with zipfile.ZipFile(path) as archive:
        members = archive.infolist()
        need(not archive.comment and len(members) == len(REQUIRED), "wrong pack member count")
        expected = [f"{ROOT}/{relative}" for relative in sorted(REQUIRED)]
        need([info.orig_filename for info in members] == expected, "noncanonical pack member name or order")
        expanded = 0
        for info, relative in zip(members, sorted(REQUIRED)):
            need(info.filename == info.orig_filename and not info.is_dir()
                 and info.create_system == 3
                 and info.external_attr >> 16 == (stat.S_IFREG | 0o644)
                 and info.compress_type == zipfile.ZIP_STORED and info.flag_bits == 0
                 and not info.comment and not info.extra
                 and info.date_time == (1980, 1, 1, 0, 0, 0)
                 and 0 < info.file_size <= MEMBER_LIMIT and info.compress_size == info.file_size,
                 "unexpected pack member type, encoding or size")
            expanded += info.file_size
            need(expanded <= PACK_LIMIT, "expanded pack exceeds its size bound")
            with archive.open(info) as fh:
                blob = fh.read(info.file_size + 1)
            need(len(blob) == info.file_size, "pack member length changed")
            data[relative] = blob

    index = "".join(f"{digest(blob)}  {name}\n" for name, blob in sorted(data.items())
                    if name != "SHA256SUMS").encode("ascii")
    need(data["SHA256SUMS"] == index, "inner SHA256SUMS does not cover every selected file")
    need(digest(index) == INDEX_SHA, "pack revision member seal differs from the trusted pin")

    need(len(data["PACK.json"]) <= 4096, "pack metadata is oversized")
    metadata = json.loads(data["PACK.json"].decode("utf-8"), object_pairs_hook=unique_keys)
    need(metadata == EXPECTED_METADATA
         and all(type(metadata[key]) is int for key in ("schema_version", "pack_revision", "guest_bytes")),
         "unexpected pack identity, schema, guest hash or ABI")
    guest = data[GUEST]
    need(len(guest) == GUEST_BYTES and digest(guest) == GUEST_SHA
         and guest[:8] == b"\x00asm\x01\x00\x00\x00", "wrong compiled core Wasm guest")

    for name, expected_digest in LICENSES.items():
        need(digest(data[name]) == expected_digest, f"mismatched notice: {name}")
    for name, source in TEXT_SOURCES.items():
        reviewed = read_small(REPO / source, 64 << 10).decode("utf-8")
        reviewed = reviewed.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")
        need(data[name] == reviewed, f"mismatched review source for {name}")

    need(check_sidecar(path) == actual_sha, "ZIP changed during inspection")
    return actual_sha, data


def materialize_pack(dest, data):
    # Paths come from the fixed verified map, never from ZIP path extraction.
    dest.mkdir()
    for name, blob in sorted(data.items()):
        target = dest.joinpath(*name.split("/"))
        target.parent.mkdir(exist_ok=True, parents=True)
        with target.open("xb") as out:
            out.write(blob)
    return dest / GUEST


def smoke_cli(path, guest, scratch, helpers):
    need(platform.system() == "Linux" and platform.machine().lower() in {"x86_64", "amd64"}
         and os.geteuid() != 0, "archived Slim runs require unprivileged x86-64 Linux")
    digest_zip = helpers["check_sidecar"](path)
    target = next((name for name, expected in ARCHIVES.items() if digest_zip == expected["sha"]), None)
    need(target is not None, "Slim ZIP is not a known immutable build")
    root = helpers["extract"](path, scratch)
    metadata, exe = helpers["inspect_package"](root, "slim")
    need(metadata["target"] == target and metadata["version"] == APP_VERSION,
         "unexpected archived Slim target or version")
    need(helpers["sha"](exe) == ARCHIVES[target]["exe"] and exe.stat().st_mode & stat.S_IXUSR,
         "extracted Slim executable hash or mode differs from the trusted pin")
    need(read_small(guest, MEMBER_LIMIT) not in read_small(exe, 4 << 20),
         "Slim executable unexpectedly includes the exact guest payload")
    needed = helpers["linux_dependencies"](exe, static=target.endswith("-musl"))

    cwd = scratch / "operator data"
    home = scratch / "empty home"
    pathless = scratch / "empty PATH"
    for directory in (cwd, home, pathless):
        directory.mkdir()
    pool = cwd / "absent pool"
    env = {
        "HOME": str(home), "PATH": str(pathless), "TMPDIR": str(cwd), "LC_ALL": "C",
        "TOYBOXES_HOME": str(pool), "LIMIT": "999",
    }
    preexec = helpers["linux_child_limit"](128)
    examples = root / "examples"
    fixtures = guest.parent / "examples"
    source = fixtures / "main.py"
    hello = examples / "hello.wasm"
    unsupported = cwd / "unsupported.py"
    unsupported.write_text('import asyncio\nprint("unexpected ambient Python")\n', encoding="utf-8")
    snapshots = {p: sorted(child.name for child in p.iterdir()) for p in (cwd, home, pathless)}
    inputs = {p: helpers["sha"](p) for p in
              (guest, hello, source, unsupported, fixtures / "report.toybox",
               fixtures / "csv_report.py", fixtures / "csv-report.toybox")}

    def invoke(*args, override=None, error=None):
        clean_env = dict(env)
        if override is not None:
            clean_env["TOYBOXES_PYTHON"] = str(override)
        child = subprocess.run(
            [str(exe), *map(str, args), "--json"], env=clean_env, cwd=cwd,
            capture_output=True, timeout=10, preexec_fn=preexec,
        )
        need(not child.stderr, f"unexpected stderr on {args[0]}")
        envelope = json.loads(child.stdout, object_pairs_hook=unique_keys)
        if error is None:
            need(child.returncode == 0 and envelope.get("ok") is True and envelope.get("error") is None,
                 f"{args[0]} did not succeed: {envelope!r}")
        else:
            need(child.returncode == 1 and envelope.get("ok") is False
                 and envelope.get("error", {}).get("code") == error,
                 f"{args[0]} must fail with {error}: {envelope!r}")
        return envelope.get("data")

    def report(data, text, fuel):
        need(isinstance(data, list) and len(data) == 1, "expected one run report")
        only = data[0]
        need(only["error"] is None and only["logs"] == text and only["fuel_used"] == fuel,
             f"runtime output or fuel differs: {only!r}")

    need(invoke("--version") == APP_VERSION, "CLI version mismatch")
    report(invoke("run", hello), "Hello, ToyBoxes!\n", 70)
    report(invoke("run", fixtures / "csv-report.toybox", override=guest), CSV_LOG, CSV_FUEL)
    report(invoke("run", fixtures / "report.toybox", override=guest), JSON_LOG, JSON_FUEL)

    rejected = {
        "unset_override": (source, "32MiB", None, "E_PYTHON_RUNTIME"),
        "relative_override": (source, "32MiB", os.path.relpath(guest, cwd), "E_PYTHON_RUNTIME"),
        "missing_absolute_override": (source, "32MiB", cwd / "missing.wasm", "E_PYTHON_RUNTIME"),
        "unrelated_valid_wasm": (source, "32MiB", hello, "E_IMPORT"),
        "insufficient_logical_memory": (source, "4MiB", guest, "E_CONFIG"),
    }
    for label, (sample, memory, override, code) in rejected.items():
        need(invoke("run", sample, "--memory", memory, override=override, error=code) is None,
             f"{label} unexpectedly produced guest data")
    trap = invoke("run", unsupported, "--memory", "32MiB", override=guest, error="E_TRAP")
    need(isinstance(trap, list) and len(trap) == 1 and trap[0]["error"]["code"] == "E_TRAP"
         and 0 < trap[0]["fuel_used"] <= 100_000_000
         and "unexpected ambient Python" not in trap[0]["logs"],
         "unsupported import did not trap cleanly")
    need(not pool.exists(), "standalone invocation created a managed pool")
    need(all(sorted(p.name for p in directory.iterdir()) == entries
             for directory, entries in snapshots.items()), "unexpected host filesystem output")
    need(all(helpers["sha"](p) == sha for p, sha in inputs.items()), "runtime changed its input files")
    need(helpers["check_sidecar"](path) == digest_zip, "Slim archive changed during the test")

    return {
        "target": target, "archive_sha256": digest_zip, "binary_sha256": ARCHIVES[target]["exe"],
        "linux_needed": needed, "per_process_address_space_mib": 128,
        "csv_fuel": CSV_FUEL, "json_fuel": JSON_FUEL,
        "rejected": {key: value[3] for key, value in rejected.items()} | {"unsupported_import": "E_TRAP"},
        "standalone_created_pool": False, "ambient_limit_used": False,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pack", required=True, type=Path)
    ap.add_argument("--pack-sha256", help="additional trusted ZIP SHA-256 pin")
    ap.add_argument("--slim-archive", action="append", default=[], type=Path,
                    help="an exact reviewed Slim archive, repeatable")
    args = ap.parse_args()
    helpers = runpy.run_path(str(REPO / "scripts" / "smoke-package.py"))
    try:
        need(len(args.slim_archive) <= len(ARCHIVES), "too many Slim archive arguments")
        package_sha, members = verify_pack(args.pack.absolute(), args.pack_sha256, helpers["check_sidecar"])
        tests = []
        for archive in args.slim_archive:
            with tempfile.TemporaryDirectory(prefix="toyboxes-detached-python-") as temp:
                scratch = Path(temp).resolve()
                guest = materialize_pack(scratch / ROOT, members)
                assessed = smoke_cli(archive.absolute(), guest, scratch, helpers)
                need(all(item["target"] != assessed["target"] for item in tests), "duplicate Slim target")
                tests.append(assessed)
        print(json.dumps({
            "pack": ROOT, "sha256": package_sha, "guest_sha256": GUEST_SHA,
            "members": len(members), "validated": True, "native_slim_runs": tests,
        }))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, IndexError,
            zipfile.BadZipFile) as exc:
        sys.exit(f"PocketPy pack verification failed: {exc}")


if __name__ == "__main__":
    main()
