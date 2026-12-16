#!/usr/bin/env python3
"""Functional gate for one optional rebuilt PocketPy guest. No timing claims.

Only exact reviewed host/guest bytes are launched. Python candidate source is
checked against the Wasm data, not executed natively or prepended to the tests.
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
CLI_SHA = "7bf4bf1a2d97aaff6c7f007412fd5f4c08926ee4d6a8ea1b160cf4d1832e4b86"
OLD_GUEST_SHA = "f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c"
OLD_SOURCE_SHA = "44f8b78a3ff3b7209071962236980f423efc414d070b99360f981eb4892f270f"
NEW_SOURCE_SHA = "546ad3c38c7d0fef303ffc5daacc896edc4a67f87bd2cecac7420721c213df74"
NEW_GUEST_SHA = "7c9eea20f5a269e66a728addb382b88e8396a2a2b84f6f7c8e93f3ee4b04e315"
NEW_GUEST_SIZE = 371_177
BUILD_RECORD_SHA = "4b23f4e4bc4c716b01609c2a8579de575950ed93066fca6c4d53c9ffde37008d"
POCKETPY_ARCHIVE_SHA = "077a6df5d9adc5bdcb1f1f59f9e5910ee2d1b16ab62816f58b1d152baaa20287"
SDK_ARCHIVE_SHA = "92848e3c1e3ba924d88489232ab916af7e7ff143ae9dd5f0e437ee0ba4e88d72"
RECIPE_SHA = {
    "csv.py": OLD_SOURCE_SHA,
    "deny.c": "1303d28e5aba8f1fad696a042b525c52d6800a1b5d871fe5bca86d542e675c86",
    "guest.c": "32cc000b85a253beadb9499a35fa3ce6816abf8d940498cafe529330d7e69cab",
    "rebuild.py": "c7a89d424a491782c2eece8b533024f2f04f1d6ba37622acbdc3e888b0705ed5",
}
STATIC_ZIP_SHA = "4f47b188d798239df6e9e637f700d60d77f0b57fdd879829640550d3158d8a43"
STATIC_EXE_SHA = "6c004cc885e786f172d270ab3c1895d8886a0f9d3b794d1fd6928828de7f04c4"
DEFAULT = 100_000_000
DIAGNOSTIC = 300_000_000
SEMANTIC = 600_000_000
ADDRESS_BYTES = 128 << 20
PRLIMIT = Path("/usr/bin/prlimit")
SELECTED = {
    "plain-100-sum-reader": (
        "6c815d2f7e4f092e9c46d4a839b1a1c42d40d8e399819d28ea3fa24ec6d4a190",
        "count=100;sum=1954\n",
    ),
    "plain-100-reader": (
        "2b6ca65b6765a54ba456c008068ad8846825fb286c65e21428bb4e39d04d3740",
        "count=100;sum=1954;checksum=1417724\n",
    ),
    "plain-100-dictreader": (
        "86a49924f4fad65b499818642b2e6823f063e23f5b0dd4790c0b3c740b6dc0d7",
        "count=100;sum=1954;checksum=1417724\n",
    ),
}
SHIPPED_REPORT = "West, shed: 27 C\n北口: 33 C\nGreenhouse: 29 C\n"
REPORT_SOURCE_SHA = "b0ea8022b71ed85d1c6751a995b5a4d89bb4037f07d4e52148945a9fb50d7ac1"
REPORT_MANIFEST_SHA = "c5bb2267565546ac09d1a48d1ae2a705ff968a61fff158e35ffcdc668412258f"
PRIVATE_CSV = b"""import csv
import json
import toyboxes

assert toyboxes.env("HOST_ONLY") is None
assert toyboxes.read("totals.json") is None
rows = list(csv.DictReader(["name,value", "north,7", "south,8"], strict=True))
encoded = json.dumps({"rows": len(rows), "first": rows[0]["name"],
                      "total": int(rows[0]["value"]) + int(rows[1]["value"])}).encode()
assert toyboxes.write("totals.json", encoded) == len(encoded)
saved = json.loads(toyboxes.read("totals.json").decode())
print("rows", saved["rows"], "first", saved["first"], "total", saved["total"])
"""


def need(test, reason):
    if not test:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pinned(path, expected, bound):
    path = path.absolute()
    need(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= bound,
         f"expected a bounded regular file: {path.name}")
    with path.open("rb") as fh:
        data = fh.read(bound + 1)
    need(0 < len(data) <= bound and sha(data) == expected, f"unexpected digest: {path.name}")
    return data


def select_cases():
    # Same source bytes as the profile; verify independently fixed outputs and
    # source hashes before the functional run, without calling its timing path.
    profile = runpy.run_path(str(ROOT / "scripts/bench-pocketpy-csv.py"))
    cases = profile["cases"](None) + profile["cases"](None, sum_only=True)
    selected = {}
    for case in cases:
        if case.name in SELECTED:
            digest, expected = SELECTED[case.name]
            need(sha(case.source) == digest and case.expected == expected
                 and case.memory_mib == 10 and case.source.startswith(b"import csv\n"),
                 f"reviewed workload changed: {case.name}")
            selected[case.name] = case.source
    need(selected.keys() == SELECTED.keys(), "reviewed workload is missing")
    return selected


def manifest(directory, source, *, memory=10, files=False):
    (directory / "case.py").write_bytes(source)
    storage = "32KiB" if files else "0B"
    filesystem = "private" if files else "none"
    path = directory / "case.toybox"
    path.write_text(
        'name = "case"\nentry = "case.py"\nruntime = "python"\n'
        f'memory = "{memory}MiB"\nstorage = "{storage}"\nfilesystem = "{filesystem}"\n'
        'network = "deny"\n', encoding="ascii",
    )
    return path


def shipped(directory):
    examples = ROOT / "examples/python"
    source = pinned(examples / "csv_report.py", REPORT_SOURCE_SHA, 64 << 10)
    config = pinned(examples / "csv-report.toybox", REPORT_MANIFEST_SHA, 64 << 10)
    (directory / "csv_report.py").write_bytes(source)
    path = directory / "csv-report.toybox"
    path.write_bytes(config)
    return path


def invoke(binary, cwd, entry, override=None, *, fuel=None, error=None, expected=None):
    # The explicit manifest and absent --fuel implement the literal default.
    env = {
        "HOME": str(cwd), "PATH": str(cwd / "empty-path"), "TMPDIR": str(cwd), "LC_ALL": "C",
        "TOYBOXES_HOME": str(cwd / "absent-pool"), "HOST_ONLY": "must not be inherited",
    }
    if override is not None:
        env["TOYBOXES_PYTHON"] = str(override)
    args = [str(PRLIMIT), f"--as={ADDRESS_BYTES}:{ADDRESS_BYTES}", "--",
            str(binary), "run", str(entry), "--cpu", "1core", "--json"]
    if fuel is not None:
        args.extend(["--fuel", str(fuel)])
    budget = DEFAULT if fuel is None else fuel
    before = sorted(p.name for p in cwd.iterdir())
    proc = subprocess.run(args, cwd=cwd, env=env, capture_output=True, timeout=20)
    need(not proc.stderr, f"unexpected stderr: {proc.stderr[:256]!r}")
    output = json.loads(proc.stdout)
    if error is None:
        need(proc.returncode == 0 and output["ok"] is True and output.get("error") is None,
             f"case failed: {output!r}")
    else:
        need(proc.returncode == 1 and output["ok"] is False
             and output.get("error", {}).get("code") == error,
             f"expected {error}, got {output!r}")
    need(sorted(p.name for p in cwd.iterdir()) == before and not (cwd / "absent-pool").exists(),
         "standalone run changed host directory entries")
    data = output.get("data")
    if error == "E_PYTHON_RUNTIME":
        need(data is None, "invalid override reached guest execution")
        return {"status": error, "default_budget": fuel is None}
    need(isinstance(data, list) and len(data) == 1, "expected one guest report")
    report = data[0]
    need(type(report["fuel_used"]) is int and 0 < report["fuel_used"] <= budget,
         "guest fuel exceeded the granted budget")
    need(report["error"] == output.get("error"), "guest and CLI error differ")
    if expected is not None:
        need(report["logs"] == expected, f"incorrect guest stdout: {report['logs'][:256]!r}")
    return {"status": "ok" if error is None else error, "fuel_used": report["fuel_used"],
            "default_budget": fuel is None, "logs": report["logs"]}


def check_static(archive, wasm, scratch):
    helper = runpy.run_path(str(ROOT / "scripts/smoke-package.py"))
    need(helper["check_sidecar"](archive) == STATIC_ZIP_SHA, "unexpected static Slim ZIP")
    parent = scratch / "static-package"
    parent.mkdir()
    root = helper["extract"](archive, parent)
    meta, exe = helper["inspect_package"](root, "slim")
    need(meta["target"] == helper["MUSL_TARGET"] and exe.stat().st_mode & stat.S_IXUSR
         and helper["sha"](exe) == STATIC_EXE_SHA and not helper["linux_dependencies"](exe, static=True),
         "unexpected static Slim executable")
    case_dir = scratch / "static-operator"
    case_dir.mkdir()
    (case_dir / "empty-path").mkdir()
    chosen = shipped(case_dir)
    good = invoke(exe, case_dir, chosen, wasm, expected=SHIPPED_REPORT)
    unset = invoke(exe, case_dir, chosen, error="E_PYTHON_RUNTIME")
    need(helper["check_sidecar"](archive) == STATIC_ZIP_SHA, "static archive changed during smoke")
    return {"archive_sha256": STATIC_ZIP_SHA, "binary_sha256": STATIC_EXE_SHA,
            "report": good, "unset_override": unset}


def check(args):
    binary, candidate = (p.absolute() for p in (args.binary, args.candidate_wasm))
    baseline = ROOT / "runtimes/python/pocketpy.wasm"
    pinned(binary, CLI_SHA, 4 << 20)
    old = pinned(baseline, OLD_GUEST_SHA, 1 << 20)
    new = pinned(candidate, NEW_GUEST_SHA, 1 << 20)
    # The language build compared two fresh extractions before retaining one payload.
    # Independently verify its exact record and the actual retained bytes, not a third build.
    record = json.loads(pinned(args.build_record, BUILD_RECORD_SHA, 8 << 10))
    need(record["candidate"] == {
            "byte_identical_builds": 2, "bytes": NEW_GUEST_SIZE, "sha256": NEW_GUEST_SHA,
        } and record["candidate_csv_sha256"] == NEW_SOURCE_SHA
        and record["original"] == {"bytes": 370_569, "sha256": OLD_GUEST_SHA}
        and record["recipe_files_sha256"] == RECIPE_SHA
        and record["pocketpy"] == {"archive_sha256": POCKETPY_ARCHIVE_SHA, "version": "2.2.1"}
        and record["wasi_sdk"] == {"archive_sha256": SDK_ARCHIVE_SHA,
                                  "target": "x86_64-linux", "version": "35.0"},
        "unexpected reproducible build record")
    for name, expected in RECIPE_SHA.items():
        pinned(ROOT / "runtimes/python" / name, expected, 64 << 10)
    old_source = pinned(ROOT / "runtimes/python/csv.py", OLD_SOURCE_SHA, 64 << 10)
    new_source = pinned(args.candidate_csv, NEW_SOURCE_SHA, 64 << 10)
    need(len(new) == NEW_GUEST_SIZE and len(old) == 370_569 and new != old,
         "wrong candidate or baseline payload sizes")
    need(old[:8] == new[:8] == b"\x00asm\x01\x00\x00\x00"
         and old.count(old_source + b"\x00") == new.count(new_source + b"\x00") == 1
         and old_source not in new and new_source not in old,
         "exact reviewed sources are not isolated to their expected guest payloads")

    helpers = runpy.run_path(str(ROOT / "scripts/check-csv-profile.py"))
    samples = select_cases()
    passed = {}
    with tempfile.TemporaryDirectory(prefix="toyboxes-rebuilt-csv-conformance-") as temp:
        scratch = Path(temp).resolve()
        (scratch / "empty-path").mkdir()
        combined = helpers["programs"](scratch, "imported-corpus.py")
        cp_env = {"HOME": str(scratch), "PATH": str(scratch / "empty-path"), "LC_ALL": "C"}
        reference = helpers["native"](combined, scratch, cp_env)
        semantic = {}
        for name, blob in [("baseline", baseline), ("candidate", candidate)]:
            outcome = invoke(binary, scratch, combined, blob, fuel=SEMANTIC)
            result = helpers["observations"](outcome.pop("logs"))
            helpers["check_reference"](reference, result)
            semantic[name] = (result, outcome)
        need(semantic["baseline"][0] == semantic["candidate"][0],
             "real imported CSV diverged from frozen guest")
        passed["semantic"] = {
            "expanded_cases": len(semantic["baseline"][0]["boundaries"]),
            "historical_shared_fixture": True, "reference": f"CPython {sys.version.split()[0]}",
            "boundaries_different_by_design": sorted(helpers["TOY_LIMITS"]),
            "preexisting_api_difference": "explicit tuple headers copied to list",
            "baseline": semantic["baseline"][1], "candidate": semantic["candidate"][1],
        }

        for name, source in samples.items():
            path = manifest(scratch, source)
            text = SELECTED[name][1]
            backed = invoke(binary, scratch, path, baseline, error="E_FUEL", expected="")
            old_diag = invoke(binary, scratch, path, baseline, fuel=DIAGNOSTIC, expected=text)
            if name == "plain-100-sum-reader":
                accepted = invoke(binary, scratch, path, candidate, expected=text)
                passed[name] = {"old_default": backed, "old_diagnostic": old_diag,
                                "candidate_default": accepted}
            else:
                still_exhausted = invoke(binary, scratch, path, candidate, error="E_FUEL", expected="")
                new_diag = invoke(binary, scratch, path, candidate, fuel=DIAGNOSTIC, expected=text)
                passed[name] = {"old_default": backed, "old_diagnostic": old_diag,
                                "candidate_default": still_exhausted, "candidate_diagnostic": new_diag}
        # A present optional pack is not picked up without an explicit override.
        sum_manifest = manifest(scratch, samples["plain-100-sum-reader"])
        passed["unset_gnu_override_stays_baseline"] = invoke(
            binary, scratch, sum_manifest, error="E_FUEL", expected="",
        )
        need(passed["unset_gnu_override_stays_baseline"] ==
             passed["plain-100-sum-reader"]["old_default"], "GNU embedded default changed")

        private = manifest(scratch, PRIVATE_CSV, memory=16, files=True)
        private_out = "rows 2 first north total 15\n"
        passed["private_csv_round_trip"] = {
            "baseline": invoke(binary, scratch, private, baseline, expected=private_out),
            "candidate": invoke(binary, scratch, private, candidate, expected=private_out),
        }
        shipped_entry = shipped(scratch)
        passed["shipped_csv"] = {
            "baseline": invoke(binary, scratch, shipped_entry, baseline, expected=SHIPPED_REPORT),
            "candidate": invoke(binary, scratch, shipped_entry, candidate, expected=SHIPPED_REPORT),
        }
        passed["invalid_override"] = {
            "relative": invoke(binary, scratch, shipped_entry, os.path.relpath(candidate, scratch),
                               error="E_PYTHON_RUNTIME"),
            "missing": invoke(binary, scratch, shipped_entry, scratch / "missing-guest.wasm",
                              error="E_PYTHON_RUNTIME"),
        }
        denied = {}
        for module in ("os", "socket", "asyncio"):
            import_only = manifest(scratch, f'import {module}\nprint("unexpected module")\n'.encode())
            denied[module] = {}
            for name, blob in [("baseline", baseline), ("candidate", candidate)]:
                rejected = invoke(binary, scratch, import_only, blob, error="E_TRAP")
                logs = rejected.pop("logs")
                need("ImportError" in logs and "unexpected module\n" not in logs,
                     "unsupported module did not fail on import")
                denied[module][name] = rejected
        passed["unsupported_imports"] = denied
        if args.static_slim_archive is not None:
            passed["archived_static_slim"] = check_static(args.static_slim_archive.absolute(),
                                                        candidate, scratch)

    pinned(binary, CLI_SHA, 4 << 20)
    pinned(baseline, OLD_GUEST_SHA, 1 << 20)
    pinned(candidate, NEW_GUEST_SHA, 1 << 20)
    pinned(args.build_record, BUILD_RECORD_SHA, 8 << 10)
    return {
        "gnu_cli_sha256": CLI_SHA, "baseline_guest_sha256": OLD_GUEST_SHA,
        "candidate_guest_sha256": NEW_GUEST_SHA, "candidate_guest_bytes": NEW_GUEST_SIZE,
        "candidate_csv_sha256": NEW_SOURCE_SHA, "build_record_sha256": BUILD_RECORD_SHA,
        "recorded_identical_rebuilds": 2,
        "per_process_address_space_mib": ADDRESS_BYTES >> 20,
        "functional_checks": passed,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--candidate-wasm", required=True, type=Path)
    parser.add_argument("--build-record", required=True, type=Path)
    parser.add_argument("--candidate-csv", required=True, type=Path)
    parser.add_argument("--static-slim-archive", type=Path)
    args = parser.parse_args()
    try:
        need(platform.system() == "Linux" and platform.machine().lower() in {"x86_64", "amd64"}
             and os.geteuid() != 0 and PRLIMIT.is_file() and sys.implementation.name == "cpython",
             "expected unprivileged Linux x86-64, CPython, and /usr/bin/prlimit")
        print(json.dumps(check(args), ensure_ascii=False))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, IndexError) as exc:
        sys.exit(f"Rebuilt CSV functional gate failed: {exc}")


if __name__ == "__main__":
    main()
