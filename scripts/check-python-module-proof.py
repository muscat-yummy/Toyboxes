#!/usr/bin/env python3
"""Independently exercise exact reviewed PocketPy module freezing and source linking.

Only local first-party artifacts and synthetic guest inputs are executed.
This is functional evidence on unprivileged Linux, not a deployment or RSS claim.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import runpy
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "research/python-module-freeze"
LINKER = ROOT / "scripts/link-python-module-example.py"
CLI_SHA = "308a47500175d80c560a504b5259fbbd4b6d15e8765eccc4a8560ce0de56a405"
GUEST_SHA = "f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c"
GUEST_BYTES = 370_569
CANDIDATE_SHA = "c8caf3214bfaf924d8f7c8144e304cb98a8bae6f2156ed8de87a7fd1dedaffbb"
CANDIDATE_BYTES = 371_501
BUILD_SHA = "f18d66f58eb2f087edf5519b5a094a67be08f1cbee2cf4243a33c0ccf8447938"
ABI_SHA = "5eb204cb126698e434adc7d0f2fb5b9a1eeba304147375436d8f41b90e3d9577"
LINKER_SHA = "a02078afb755ac4d51cc9e591e059f344386663b3639f451400e49822bab6370"
LINKED_SHA = "a7c994e9e8ecdf79514bcb2ba7cd71ada771f4d9e2f41fcc2e33cb879d4a11c4"
SOURCE_SHA = {
    "report.py": "00a18aff666d912cd85b1ff30a8d5d7606ade80de7f4de524c8aaba65beb6fdb",
    "toy_station_scale.py": "622ca04ef214012835a4eee1267bede428ca9c6d0c77967c8cebb3899763a5f4",
    "toy_station_summary.py": "6311ef534a5b0a3ffd2bccff4004d6718690fe97b5ffbdf211d6e5abe987edc9",
}
CLI_BYTES = 2_044_768
AS_BYTES = 128 << 20
DEFAULT_FUEL = 100_000_000
LOGICAL_MIB = 9
PRLIMIT = Path("/usr/bin/prlimit")
WASM_HEADER = b"\x00asm\x01\x00\x00\x00"
REPORT = '{"count":3,"peak_f10":878,"total_f10":1932}\n'
VFS_SOURCE = b'''import toyboxes
assert toyboxes.env("PYTHONPATH") is None
data = b"answer = 17\\n"
assert toyboxes.write("toy_vfs_note.py", data) == len(data)
assert toyboxes.read("toy_vfs_note.py") == data
print("private VFS note written and read")
import toy_vfs_note
print("unexpected autoload")
'''
BUILTIN_SOURCE = b'''import csv
import json
rows = list(csv.reader(["value", "7", "8"], strict=True))
result = json.loads(json.dumps({"count": len(rows) - 1, "sum": int(rows[1][0]) + int(rows[2][0])}))
print(result["count"], result["sum"])
'''


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_small(path, maximum):
    mode = path.lstat()
    need(stat.S_ISREG(mode.st_mode) and 0 < mode.st_size <= maximum,
         f"not an expected bounded regular input: {path.name}")
    with path.open("rb") as handle:
        data = handle.read(maximum + 1)
    need(0 < len(data) <= maximum and len(data) == mode.st_size, f"changed input: {path.name}")
    return data


def pinned(path, expected, maximum):
    data = read_small(path, maximum)
    need(sha(data) == expected, f"unexpected SHA-256: {path.name}")
    return data


def unique_keys(items):
    result = {}
    for key, value in items:
        need(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def parse_json(data):
    value = json.loads(data, object_pairs_hook=unique_keys)
    need(isinstance(value, dict), "expected a JSON object")
    return value


def exclusive_file(path, data, *, execute=False):
    with path.open("xb") as handle:
        handle.write(data)
    path.chmod(0o700 if execute else 0o600)
    return path


def file_tree(path):
    out = {}
    for item in path.rglob("*"):
        relative = item.relative_to(path).as_posix()
        mode = item.lstat().st_mode
        if stat.S_ISDIR(mode):
            out[relative] = None
        else:
            count = item.lstat().st_size
            need(stat.S_ISREG(mode) and 0 <= count <= 64 << 10, f"unexpected host entry: {relative}")
            body = item.read_bytes()
            need(len(body) == count, f"changing host entry: {relative}")
            out[relative] = sha(body)
    return out


def call(binary, scratch, label, source, override, *, output=None, error=None,
         diagnostics=(), files=False, fuel=None, memory=LOGICAL_MIB, siblings=None,
         host_path_only=False):
    """Run one fresh process and Store, with an operator-owned manifest."""
    cwd = scratch / label
    cwd.mkdir()
    for name in ("empty PATH", "empty home", "scratch tmp", "synthetic pythonpath"):
        (cwd / name).mkdir()
    search = cwd / "synthetic pythonpath"
    if host_path_only:
        exclusive_file(search / "toy_path_note.py", b"answer = 17\n")
    if siblings:
        for name, data in siblings.items():
            exclusive_file(cwd / name, data)
    exclusive_file(cwd / "case.py", source)
    mode, storage = ("private", "4KiB") if files else ("none", "0B")
    manifest = exclusive_file(
        cwd / "case.toybox",
        ('name = "case"\nentry = "case.py"\nruntime = "python"\n'
         f'memory = "{memory}MiB"\nstorage = "{storage}"\nfilesystem = "{mode}"\n'
         'network = "deny"\n').encode("ascii"),
    )
    before = file_tree(cwd)
    env = {
        "HOME": str(cwd / "empty home"), "TMPDIR": str(cwd / "scratch tmp"),
        "PATH": str(cwd / "empty PATH"), "LC_ALL": "C", "PYTHONPATH": str(search),
        "TOYBOXES_HOME": str(cwd / "absent pool"),
    }
    if override is not None:
        env["TOYBOXES_PYTHON"] = str(override)
    argv = [str(PRLIMIT), f"--as={AS_BYTES}:{AS_BYTES}", "--", str(binary), "run", str(manifest), "--json"]
    budget = DEFAULT_FUEL if fuel is None else fuel
    if fuel is not None:
        argv.extend(("--fuel", str(fuel)))
    child = subprocess.run(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=20, check=False)
    need(not child.stderr and 0 < len(child.stdout) <= 1 << 20,
         f"{label}: unexpected stderr or envelope")
    envelope = parse_json(child.stdout)
    need(file_tree(cwd) == before and not (cwd / "absent pool").exists(),
         f"{label}: stateless guest changed operator files")
    actual_error = envelope.get("error")
    if error is None:
        need(child.returncode == 0 and envelope.get("ok") is True and actual_error is None,
             f"{label}: expected success: {envelope!r}")
    else:
        need(child.returncode == 1 and envelope.get("ok") is False
             and isinstance(actual_error, dict) and actual_error.get("code") == error,
             f"{label}: expected {error}: {envelope!r}")
    observed = {"status": error or "ok", "logical_memory_mib": memory,
                "filesystem": mode, "storage_bytes": 4096 if files else 0,
                "fuel_budget": budget, "literal_default_fuel": fuel is None}
    if error in {"E_CONFIG", "E_PYTHON_RUNTIME"}:
        need("data" not in envelope, f"{label}: error unexpectedly reached the guest")
        return observed

    data = envelope.get("data")
    need(isinstance(data, list) and len(data) == 1, f"{label}: expected one guest report")
    report = data[0]
    spent, logs = report.get("fuel_used"), report.get("logs")
    need(report.get("name") == "case" and report.get("error") == actual_error
         and type(spent) is int and (0 if error == "E_FUEL" else 1) <= spent <= budget
         and isinstance(logs, str), f"{label}: unexpected guest report")
    need(not any(marker in logs for marker in ('"count":', "unexpected autoload")) or output == REPORT,
         f"{label}: a refused case emitted a summary or loaded an unchecked module")
    if output is not None:
        need(logs == output, f"{label}: different expected output: {logs!r}")
        observed["logs"] = logs
    for marker in diagnostics:
        need(marker in logs, f"{label}: missing expected diagnostic {marker}: {logs!r}")
    observed["fuel_used"] = spent
    observed["logs_sha256"] = sha(logs.encode("utf-8"))
    if diagnostics:
        observed["checked_log_markers"] = list(diagnostics)
    return observed


def check(args):
    need(platform.system() == "Linux" and platform.machine().lower() in {"x86_64", "amd64"}
         and os.getuid() != 0 and os.geteuid() != 0 and PRLIMIT.is_file(),
         "requires unprivileged x86-64 Linux and prlimit")
    binary_bytes = pinned(args.binary, CLI_SHA, 4 << 20)
    old = pinned(ROOT / "runtimes/python/pocketpy.wasm", GUEST_SHA, 2 << 20)
    new = pinned(args.candidate, CANDIDATE_SHA, 2 << 20)
    build = parse_json(pinned(args.build_record, BUILD_SHA, 16 << 10))
    abi = parse_json(pinned(args.abi_record, ABI_SHA, 24 << 10))
    need(len(binary_bytes) == CLI_BYTES and old not in binary_bytes and new not in binary_bytes
         and old.startswith(WASM_HEADER) and len(old) == GUEST_BYTES
         and new.startswith(WASM_HEADER) and len(new) == CANDIDATE_BYTES and old != new,
         "unexpected host or guest image")
    sources = {name: pinned(SOURCES / name, digest, 4 << 10) for name, digest in SOURCE_SHA.items()}
    report = sources.pop("report.py")
    need(all(old.count(source + b"\0") == 0 and new.count(source + b"\0") == 1
             for source in sources.values()) and report not in old and report not in new,
         "frozen modules or separate report do not match the reviewed guest layout")
    need(build["candidate"]["sha256"] == CANDIDATE_SHA
         and build["candidate"]["bytes"] == CANDIDATE_BYTES
         and build["candidate"]["byte_identical_builds"] == 2
         and build["baseline"]["sha256"] == GUEST_SHA
         and build["baseline"]["matches_frozen"] is True
         and build["source_files"] == {
             name: {"sha256": SOURCE_SHA[name], "bytes": len(source)}
             for name, source in sources.items()
         } and build["verified_runtime_entries"] == 15,
         "build receipt does not attest the exact frozen files")
    for name in ("csv.py", "deny.c", "guest.c", "rebuild.py"):
        pinned(ROOT / "runtimes/python" / name, build["recipe_inputs"][name], 64 << 10)
    pinned(ROOT / "runtimes/python/SHA256SUMS", build["runtime_inventory_sha256"], 16 << 10)
    need(abi["schema_version"] == 1 and abi["structural_gate"] == "passed"
         and abi["build_receipt_sha256"] == BUILD_SHA
         and abi["baseline"]["sha256"] == GUEST_SHA
         and abi["candidate"]["sha256"] == CANDIDATE_SHA
         and all(abi["candidate"][key] == abi["baseline"][key]
                 for key in ("imports", "exports", "table", "memory", "start_section")),
         "independent ABI receipt does not bind the expected guest pair")
    pinned(LINKER, LINKER_SHA, 16 << 10)
    records = {}

    with tempfile.TemporaryDirectory(prefix="toyboxes-module-proof-") as tmp:
        root = Path(tmp).resolve()
        binary = exclusive_file(root / "toyboxes", binary_bytes, execute=True)
        old_path = exclusive_file(root / "stock.wasm", old)
        new_path = exclusive_file(root / "frozen.wasm", new)
        smoke_package = runpy.run_path(str(ROOT / "scripts/smoke-package.py"))
        need(not smoke_package["linux_dependencies"](binary, static=True),
             "the exact trusted host is not static")
        linked = root / "linked-report.py"
        compiler = subprocess.run([sys.executable, str(LINKER), "--output", str(linked)],
                                  cwd=root, stdin=subprocess.DEVNULL, capture_output=True,
                                  timeout=10, check=False)
        need(compiler.returncode == 0 and not compiler.stderr, "the source linker failed")
        linked_source = pinned(linked, LINKED_SHA, 4 << 10)
        need(len(linked_source) == 1374, "wrong linked program length")

        def run(label, source, override, **options):
            records[label] = call(binary, root, label, source, override, **options)

        run("stock-normal-import", report, old_path, error="E_TRAP",
            diagnostics=("ImportError", "toy_station_summary"), siblings=sources)
        run("stock-explicit-namespaces", linked_source, old_path, output=REPORT)
        run("frozen-report-first", report, new_path, output=REPORT)
        run("frozen-report-fresh", report, new_path, output=REPORT)
        need(records["frozen-report-first"] == records["frozen-report-fresh"],
             "two fresh candidate runs differed")
        run("frozen-direct-scale",
            b"from toy_station_scale import fahrenheit_tenths\n"
            b"print(fahrenheit_tenths(-100), fahrenheit_tenths(100))\n",
            new_path, output="-1480 2120\n")
        run("frozen-unsupported-neighbor",
            b'import toy_next_note\nprint("unexpected autoload")\n',
            new_path, error="E_TRAP", diagnostics=("ImportError", "toy_next_note"),
            siblings={"toy_next_note.py": b"answer = 17\n"})
        run("frozen-unsupported-host-pythonpath",
            b'import toyboxes\nassert toyboxes.env("PYTHONPATH") is None\n'
            b'import toy_path_note\nprint("unexpected autoload")\n',
            new_path, error="E_TRAP", diagnostics=("ImportError", "toy_path_note"),
            host_path_only=True)
        # The 9 MiB no-storage admission leaves exactly 4 MiB of linear
        # memory. Reserving even 4 KiB drops it below the Python minimum.
        run("frozen-private-reservation-at-9mib", VFS_SOURCE, new_path,
            error="E_CONFIG", files=True)
        run("frozen-unsupported-vfs-autoload", VFS_SOURCE,
            new_path, error="E_TRAP", files=True, memory=10,
            diagnostics=("private VFS note written and read", "ImportError", "toy_vfs_note"))
        run("frozen-range-rejection",
            b"from toy_station_summary import summarize\nsummarize([-101])\n",
            new_path, error="E_TRAP",
            diagnostics=("ValueError", "temperature must be an integer from -100 to 100"))
        run("frozen-row-limit",
            b"from toy_station_summary import summarize\nsummarize([0] * 17)\n",
            new_path, error="E_TRAP", diagnostics=("ValueError", "expected a list of 1 to 16 readings"))
        run("frozen-tiny-fuel", report, new_path, fuel=1, error="E_FUEL", output="")
        run("frozen-too-little-logical-memory", report, new_path, memory=4, error="E_CONFIG")
        run("slim-unset-override", report, None, error="E_PYTHON_RUNTIME")
        run("slim-relative-override", report, "relative.wasm", error="E_PYTHON_RUNTIME")
        run("slim-missing-override", report, root / "missing.wasm", error="E_PYTHON_RUNTIME")
        run("stock-builtin-control", BUILTIN_SOURCE, old_path, output="2 15\n")
        run("frozen-builtin-control", BUILTIN_SOURCE, new_path, output="2 15\n")
        for path, digest, maximum in ((binary, CLI_SHA, 4 << 20), (old_path, GUEST_SHA, 2 << 20),
                                      (new_path, CANDIDATE_SHA, 2 << 20), (linked, LINKED_SHA, 4 << 10)):
            pinned(path, digest, maximum)

    return {"binary_sha256": CLI_SHA, "stock_guest_sha256": GUEST_SHA,
            "candidate_guest_sha256": CANDIDATE_SHA, "build_record_sha256": BUILD_SHA,
            "abi_record_sha256": ABI_SHA, "abi_record_schema": abi["schema_version"],
            "reproducible_candidate_builds": build["candidate"]["byte_identical_builds"],
            "sources_sha256": SOURCE_SHA, "linked_source_sha256": LINKED_SHA,
            "per_process_rlimit_as_mib": 128, "unprivileged": True, "empty_path": True,
            "cases": records}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--build-record", required=True, type=Path)
    parser.add_argument("--abi-record", required=True, type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(check(args), ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
        sys.exit(f"Module proof acceptance failed: {error}")


if __name__ == "__main__":
    main()
