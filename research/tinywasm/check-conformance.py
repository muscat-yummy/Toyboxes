#!/usr/bin/env python3
"""Untimed comparison for trusted TinyWasm/Wasmi fixed-fixture runners.

TinyWasm reports what the harness requested, not fuel spent by the interpreter.
Only compiled-in IDs are passed. No arbitrary Wasm files are executed.
"""

import argparse
import json
import os
from pathlib import Path
import platform
import runpy
import subprocess
import sys
import tempfile

PARENT = Path(__file__).resolve().parents[1]
REFERENCE = runpy.run_path(str(PARENT / "inplace-wasm/check-conformance.py"))
need = REFERENCE["require"]
pinned = REFERENCE["pinned"]
run = REFERENCE["run"]
returned = REFERENCE["returned"]
FIXTURES = REFERENCE["FIXTURES"]
FULL = REFERENCE["FULL"]
WASMI_SHA = "04f2da28b04e9321393c4d4a7ed39b81f9a70380a49aa184fc5053edcf0aec36"
GROW_BYTES = 82
GROW_SHA = "5e78c812a967e9ef86e581a3f782a889661e1d282ffa0c7faf81e5436ecc3e2c"
UNIT = "tinywasm_requested_cooperative_units"
LIMITER_FIELDS = ("initial_allowed", "initial_denied", "growth_allowed", "growth_denied")


def tiny_call(binary, root, fixture, args, *, fuel=FULL, slice_=FULL, calls=1, mode="warm", cap=None):
    argv = [fixture, "--fuel", fuel, "--slice", slice_, "--runs", calls, "--mode", mode]
    if cap is not None:
        argv.extend(["--memory-pages", cap])
    result = run(binary, root, [*argv, "--", *args])
    need(result.returncode == 0 and not result.stderr,
         f"{fixture}: unexpected TinyWasm CLI error: {result.stderr[:256]!r}")
    row = json.loads(result.stdout, object_pairs_hook=REFERENCE["strict_object"])
    size = GROW_BYTES if fixture == "grow" else FIXTURES[fixture][0]
    need(row["schema_version"] == 1 and row["engine"] == "tinywasm"
         and row["engine_version"] == "0.11.0" and row["fixture"] == fixture
         and row["fixture_bytes"] == size and row["mode"] == mode and row["args"] == list(args)
         and row["runs_requested"] == calls and row["fuel_budget_per_run"] == fuel
         and row["slice_fuel"] == slice_ and row["fuel_unit"] == UNIT
         and row["memory_pages"] == (cap if cap is not None else (2 if fixture == "grow" else 1))
         and row["fuel_used"] is None, "incorrect requested-budget data or an exact fuel claim")
    done = row["runs_completed"]
    requested = row["requested_fuel"]
    suspensions = row["suspensions"]
    need(type(done) is int and 0 <= done <= calls
         and type(requested) is int and 0 <= requested <= fuel * min(calls, done + 1)
         and type(suspensions) is int and 0 <= suspensions <= ((fuel + slice_ - 1) // slice_) * calls,
         "cooperative requests exceed the configured host bound")
    limits = row["limiter"]
    need(set(limits) == set(LIMITER_FIELDS)
         and all(type(limits[key]) is int and limits[key] >= 0 for key in LIMITER_FIELDS),
         "unexpected resource-limiter counters")
    return {key: row[key] for key in (
        "runs_completed", "requested_fuel", "fuel_used", "suspensions", "outcome", "limiter",
    )}


def shared(tiny, wasmi, root):
    calib, rolling, window = (REFERENCE[k] for k in ("calibrate", "rolling", "window"))
    arithmetic = (-23, -3)
    loop = (0x12345678, 1024)
    state = (3, 0)
    cases = [
        ("signed-calibration", "calibrate", arithmetic, returned([calib(*arithmetic)]), FULL, 1, "warm"),
        ("loop-full", "rolling-checksum", loop, returned([rolling(*loop)]), FULL, 1, "warm"),
        ("loop-sliced", "rolling-checksum", loop, returned([rolling(*loop)]), 127, 1, "warm"),
        ("state-warm", "state-window", state, returned(window(3, 2, "warm")), FULL, 2, "warm"),
        ("state-fresh", "state-window", state, returned(window(3, 2, "fresh")), FULL, 2, "fresh"),
        ("state-null-slot", "state-window", (3, 1), {"kind": "trap", "code": "indirect_null"}, FULL, 2, "warm"),
        ("state-fresh-after-null", "state-window", state, returned(window(3, 1, "fresh")), FULL, 1, "fresh"),
    ]
    reports = {}
    for name, fixture, argv, expect, slice_, calls, mode in cases:
        tiny_report = tiny_call(tiny, root, fixture, argv, slice_=slice_, calls=calls, mode=mode)
        reference = REFERENCE["invoke"](wasmi, root, "wasmi", fixture, argv, mode=mode,
                                        runs=calls, budget=FULL, slice_=slice_)
        need(tiny_report["outcome"] == reference["outcome"] == expect,
             f"{name}: independent typed result differs: {tiny_report['outcome']!r}")
        need(tiny_report["runs_completed"] == reference["runs_completed"]
             == (calls if expect["kind"] == "returned" else 0), f"{name}: wrong completed count")
        need(tiny_report["requested_fuel"] > 0, f"{name}: no positive cooperative grant")
        reports[name] = tiny_report
    need(reports["loop-full"]["suspensions"] == 0
         and reports["loop-sliced"]["suspensions"] > 1,
         "one-large/several-small comparison did not exercise resumption")

    spent = tiny_call(tiny, root, "rolling-checksum", (2026, 200_000), fuel=31, slice_=7, calls=3)
    need(spent["outcome"] == {"kind": "cooperative_budget_exhausted"}
         and spent["runs_completed"] == 0 and spent["requested_fuel"] == 31
         and 0 < spent["suspensions"] <= 5, "continued beyond the cooperative request ceiling")
    reports["cooperative-budget-terminal"] = spent
    later = tiny_call(tiny, root, "rolling-checksum", loop, mode="fresh")
    need(later["outcome"] == returned([rolling(*loop)]) and later["runs_completed"] == 1,
         "fresh invocation after abandoning execution has wrong result")
    reports["fresh-after-abandonment"] = later
    return reports


def growth(tiny, root):
    # The pinned grow fixture additionally traps if a refused grow changes
    # memory.size. These are ordinary requests with a fixture-local Wasm store;
    # no inference about process RSS or a general rollback guarantee is made.
    expected_rows = [
        ("initial-blocked-zero-cap", 0, 0, None, "warm", (0, 1, 0, 0)),
        ("initial-one-page", 1, 0, [1], "warm", (1, 0, 0, 0)),
        ("one-page-host-refusal", 1, 1, [-1, -1], "warm", (1, 0, 0, 2)),
        ("two-page-host-refusal", 2, 1, [1, -1, -1], "warm", (1, 0, 1, 2)),
        ("two-pages-fresh-instances", 2, 1, [1, 1, 1], "fresh", (3, 0, 3, 0)),
        ("two-page-host-refusal-before-growth", 2, 2, [-1, -1], "warm", (1, 0, 0, 2)),
        ("declared-max-before-host-hook", 3, 1, [1, 2, -1], "warm", (1, 0, 2, 0)),
        ("grow-two-pages-then-module-refusal", 3, 2, [1, -1], "warm", (1, 0, 1, 0)),
    ]
    reports = {}
    for name, cap, delta, values, mode, counts in expected_rows:
        calls = len(values) if values is not None else 3
        observed = tiny_call(tiny, root, "grow", (delta, 0), cap=cap, mode=mode, calls=calls)
        expected = (returned(values) if values is not None
                    else {"kind": "admission_denied", "code": "initial_memory"})
        need(observed["outcome"] == expected and observed["runs_completed"] == (calls if values else 0),
             f"{name}: wrong memory outcome: {observed['outcome']!r}")
        need(observed["limiter"] == dict(zip(LIMITER_FIELDS, counts, strict=True)),
             f"{name}: wrong host limiter counts: {observed['limiter']!r}")
        need((observed["requested_fuel"] > 0) == (values is not None),
             f"{name}: initialization refusal used guest execution")
        reports[name] = observed
    return reports


def denied(tiny, root):
    cases = {
        "unknown-fixture-file": ["grow.wasm", "--", 1, 0],
        "argument-outside-i32": ["calibrate", "--", 2_147_483_648, 0],
        "missing-argument": ["grow", "--", 1],
        "cap-outside-reviewed-range": ["grow", "--memory-pages", 4, "--", 1, 0],
        "cap-outside-growth-fixture": ["calibrate", "--memory-pages", 1, "--", 1, 0],
        "slice-over-budget": ["grow", "--fuel", 2, "--slice", 3, "--", 1, 0],
    }
    checks = {}
    for name, args in cases.items():
        actual = run(tiny, root, args)
        need(actual.returncode != 0 and not actual.stdout and actual.stderr,
             f"{name}: invalid argv got through the research guard")
        checks[name] = {"rejected": True, "guest_report": False}
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tinywasm", type=Path, required=True, help="trusted exact research binary")
    parser.add_argument("--tinywasm-sha256", required=True)
    parser.add_argument("--wasmi", type=Path, required=True, help="trusted Wasmi reference runner")
    parser.add_argument("--wasmi-sha256", default=WASMI_SHA,
                        help="trusted local Wasmi build hash (default: archived measurement identity)")
    parser.add_argument("--fixtures", type=Path, required=True, help="three previously pinned raw Wasm fixtures")
    parser.add_argument("--growth-fixture", type=Path, required=True, help="sealed raw growth fixture for identity")
    args = parser.parse_args()
    try:
        need(platform.system() == "Linux" and platform.machine().lower() in {"x86_64", "amd64"}
             and REFERENCE["PRLIMIT"].is_file() and os.geteuid() != 0,
             "checks require unprivileged Linux x86-64")
        blobs = {name: pinned(args.fixtures / f"{name}.wasm", size, sha)[1]
                 for name, (size, sha) in FIXTURES.items()}
        grow = pinned(args.growth_fixture, GROW_BYTES, GROW_SHA)[1]
        need(len(grow) == GROW_BYTES and all(len(blobs[name]) == size for name, (size, _) in FIXTURES.items()),
             "fixture size mismatch")
        tiny, tiny_bytes = pinned(args.tinywasm, 64 << 20, args.tinywasm_sha256)
        wasmi, wasmi_bytes = pinned(args.wasmi, 64 << 20, args.wasmi_sha256)
        need(all(blob in tiny_bytes and blob in wasmi_bytes for blob in blobs.values())
             and grow in tiny_bytes, "reviewed raw fixtures not present in runner binaries")
        with tempfile.TemporaryDirectory(prefix="toyboxes-tinywasm-conformance-") as directory:
            root = Path(directory).resolve()
            (root / "empty-path").mkdir()
            common = shared(tiny, wasmi, root)
            allocation = growth(tiny, root)
            rejects = denied(tiny, root)
        pinned(tiny, 64 << 20, args.tinywasm_sha256)
        pinned(wasmi, 64 << 20, args.wasmi_sha256)
        print(json.dumps({
            "tinywasm_sha256": args.tinywasm_sha256, "wasmi_sha256": args.wasmi_sha256,
            "fixture_sha256": {name: sha for name, (_, sha) in FIXTURES.items()} | {"grow": GROW_SHA},
            "per_process_address_space_mib": REFERENCE["LIMIT"] >> 20,
            "shared_and_budget": common, "memory_growth": allocation, "invalid_arguments": rejects,
        }))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError, TypeError) as error:
        sys.exit(f"TinyWasm conformance failed: {error}")


if __name__ == "__main__":
    main()
