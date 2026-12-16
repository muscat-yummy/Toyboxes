#!/usr/bin/env python3
"""Pair test-only ToyBoxes Wasm phase observations on fixed local workloads.

First = first normal start after off-clock init/create. Repeated = the
second sequential start in the *same* test process/catalog, not cached
compiled guest state or a cold filesystem experiment.
"""

import argparse
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import platform
import re
import runpy
import shlex
import stat
from statistics import median
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
shared = runpy.run_path(str(HERE / "bench-batch.py"))
BenchmarkError = shared["BenchmarkError"]
invoke = shared["invoke"]
LIMIT_MIB = shared["CAP_MIB"]

TEST = "managed::wasm_phase_test::wasm_phase_sample"
MARKER = b"TOYBOXES_WASM_PHASE "
RECIPE = {"receipt1": (1, 0), "station1": (0, 1), "mixed8": (4, 4)}
CYCLES = ("first", "repeated")
ARMS = ("off", "on")
FIXTURES = {
    "receipt": (276, "23fdc1bc97843caf42b86b9cd3ee9c26afbfc4168d99ff86a4acaa5d22a1b042"),
    "station": (33_218, "973e1ce37026ae372f97b85d60b995560db685a86189279e0fe102ffab39b5ab"),
}
RECEIPT_FUEL = 327
STATION_FUEL = 828_332
STATION_LOG = ('{"count":16128,"sum_tenths":537685,"min_tenths":-78,"max_tenths":165,'
               '"bins":[5661,4067,3737,2663],"weighted_tenths":4427045701}\n')
COUNTERS = (
    "admission", "preparation", "entry_read", "preflight", "compile", "instantiate",
    "schedule", "turn", "completion", "sleep",
)
RESIDUALS = ("preparation_residual_ns", "schedule_residual_ns", "foreground_residual_ns")
SCALARS = ("elapsed_ns", "entry_bytes", "completion_rows", *RESIDUALS)
MEASURED_SUBPHASES = ("entry_read", "preflight", "compile", "instantiate")
# Sleep is elapsed scheduler waiting; residual and inclusive parents do not
# independently identify a specific actionable code phase.
ACTIONABLE = ("admission", *MEASURED_SUBPHASES, "turn", "completion")


def need(condition, reason):
    if not condition:
        raise BenchmarkError(reason)


def whole(value):
    return type(value) is int and value >= 0


def reviewed(path, expected_sha, bound, exact=False):
    need(stat.S_ISREG(path.lstat().st_mode), "expected regular local reviewed file")
    with path.open("rb") as stream:
        data = stream.read(bound + 1)
    need(0 < len(data) <= bound and (not exact or len(data) == bound)
         and sha256(data).hexdigest() == expected_sha, "reviewed SHA-256 or byte count differs")
    return data


def stage(path, data, mode):
    with path.open("xb") as stream:
        stream.write(data)
    path.chmod(mode)


def pinned_reports(case):
    receipts, stations = RECIPE[case]
    return (
        [{"name": f"receipt-{i}", "logs": f"batch-{42 + i:03d}", "fuel_used": RECEIPT_FUEL}
         for i in range(receipts)]
        + [{"name": f"station-{i}", "logs": STATION_LOG, "fuel_used": STATION_FUEL}
           for i in range(stations)]
    )


def valid_ledger(ledger, case, arm):
    n = sum(RECIPE[case])
    need(isinstance(ledger, dict) and ledger.keys() == set(COUNTERS) | set(SCALARS)
         and all(whole(ledger[key]) for key in SCALARS) and ledger["elapsed_ns"] > 0,
         "invalid phase ledger or elapsed duration")
    for key in COUNTERS:
        c = ledger[key]
        need(isinstance(c, dict) and c.keys() == {"calls", "ns"}
             and all(whole(c[field]) for field in ("calls", "ns"))
             and (c["calls"] != 0 or c["ns"] == 0), f"invalid {key} count/time")

    if arm == "off":
        need(all(ledger[key] == {"calls": 0, "ns": 0} for key in COUNTERS)
             and all(ledger[key] == 0 for key in SCALARS[1:]), "off arm recorded inner phases")
        return
    need(all(ledger[key]["calls"] == 1 for key in ("admission", "preparation", "schedule"))
         and all(ledger[key]["calls"] == n for key in MEASURED_SUBPHASES)
         and ledger["turn"]["calls"] >= n and 1 <= ledger["completion"]["calls"] <= n
         and ledger["completion_rows"] == n
         and ledger["entry_bytes"] == sum(k * FIXTURES[name][0] for k, name in zip(RECIPE[case], ("receipt", "station"))),
         "wrong admitted/read/prepared/finished count")
    for parent, children, residual in (
        ("preparation", MEASURED_SUBPHASES, "preparation_residual_ns"),
        ("schedule", ("turn", "completion", "sleep"), "schedule_residual_ns"),
        (None, ("admission", "preparation", "schedule"), "foreground_residual_ns"),
    ):
        inclusive = ledger[parent]["ns"] if parent else ledger["elapsed_ns"]
        need(sum(ledger[key]["ns"] for key in children) + ledger[residual] == inclusive,
             "phase nesting or residual does not reconcile")


def wait_metrics(stderr):
    lines = stderr.splitlines()
    need(len(lines) == 2, "unexpected native diagnostic or missing wait4 output")
    results = {}
    for line in lines:
        m = re.fullmatch(rb"(maxrss_kib|child_cpu_us)=(\d+)", line)
        need(m is not None, "unexpected native diagnostic")
        results[m[1].decode("ascii")] = int(m[2])
    need(results.keys() == {"maxrss_kib", "child_cpu_us"} and results["maxrss_kib"] > 0,
         "invalid process peak RSS or CPU record")
    return {"peak_rss_kib": results["maxrss_kib"], "child_cpu_us": results["child_cpu_us"]}


def sample(helper, binary, receipt, station, env, scratch, case, arm, timeout):
    # One isolated filesystem root and one libtest case, reading only pinned fixtures.
    desired = dict(env, LC_ALL="C", TMPDIR=str(scratch), TOYBOXES_WASM_PHASE_CASE=case,
                   TOYBOXES_WASM_PHASE_PROBE=arm, TOYBOXES_WASM_PHASE_RECEIPT=str(receipt),
                   TOYBOXES_WASM_PHASE_STATION=str(station))
    argv = [helper, binary, "--ignored", "--exact", TEST, "--nocapture", "--test-threads=1"]
    start = time.perf_counter_ns()
    rc, stdout, stderr = invoke(argv, scratch, desired, timeout)
    wall = time.perf_counter_ns() - start
    need(rc == 0 and len(stdout) <= 32 << 10, f"{case}/{arm}: libtest failed or exceeded report bound")
    markers = [line.rsplit(MARKER, 1)[1] for line in stdout.splitlines() if MARKER in line]
    need(len(markers) == 1, "expected exactly one phase marker from one test")
    row = json.loads(markers[0])
    need(isinstance(row, dict) and row.keys() == {"schema_version", "case", "probe", "jobs", *CYCLES}
         and row["schema_version"] == 1 and row["case"] == case and row["probe"] == arm
         and row["jobs"] == sum(RECIPE[case]), "wrong phase case or mode")
    expected = pinned_reports(case)
    for cycle in CYCLES:
        observation = row[cycle]
        need(isinstance(observation, dict) and observation.keys() == {"ledger", "report", "released"}
             and observation["released"] is True and observation["report"] == expected,
             f"{case}/{arm}/{cycle}: run did not match exact success, logs, fuel and release")
        valid_ledger(observation["ledger"], case, arm)
    return {**row, "whole_child": {"launcher_inclusive_wall_ns": wall, **wait_metrics(stderr)}}


def stats(values):
    values = sorted(values)
    return {
        "min": values[0], "median": median(values), "p95_nearest_rank": values[math.ceil(len(values) * .95) - 1],
        "max": values[-1],
    }


def per_cycle(pairs, cycle):
    on = [pair["on"][cycle]["ledger"] for pair in pairs]
    off = [pair["off"][cycle]["ledger"]["elapsed_ns"] for pair in pairs]
    foreground = [ledger["elapsed_ns"] for ledger in on]
    return {
        "foreground_elapsed_ns": {"on": stats(foreground), "off": stats(off)},
        "paired_on_minus_off_ns": stats([new - old for new, old in zip(foreground, off)]),
        "paired_on_minus_off_pct": stats([(new / old - 1) * 100 for new, old in zip(foreground, off)]),
        "on_larger_count": sum(new > old for new, old in zip(foreground, off)),
        "probe_on_phases": {
            name: {
                "calls": stats([ledger[name]["calls"] for ledger in on]),
                "elapsed_ns": stats([ledger[name]["ns"] for ledger in on]),
                "same_trial_pct_of_foreground": stats(
                    [ledger[name]["ns"] / ledger["elapsed_ns"] * 100 for ledger in on]
                ),
            }
            for name in COUNTERS
        },
        "accounting": {name: stats([ledger[name] for ledger in on])
                       for name in ("entry_bytes", "completion_rows")},
        "residuals": {
            name: {"elapsed_ns": stats([ledger[name] for ledger in on]),
                   "same_trial_pct_of_foreground": stats(
                       [ledger[name] / ledger["elapsed_ns"] * 100 for ledger in on]
                   )}
            for name in RESIDUALS
        },
    }


def summarize(samples):
    result = {}
    for case, pairs in samples.items():
        summary = {cycle: per_cycle(pairs, cycle) for cycle in CYCLES}
        summary["whole_child"] = {
            arm: {key: stats([pair[arm]["whole_child"][key] for pair in pairs])
                  for key in ("launcher_inclusive_wall_ns", "peak_rss_kib", "child_cpu_us")}
            for arm in ARMS
        }
        result[case] = summary
    return result



def cli_control(helper, binary, receipt, station, scratch, env, timeout):
    """Seven separate stock mixed8 sequences, without attributing any CLI stage."""
    expected = pinned_reports("mixed8")
    names = [f"{kind}-{index}" for index in range(4) for kind in ("receipt", "station")]
    capacity = {"cpu": 2_000, "memory": 64 << 20, "storage": 16 << 10}
    idle = {"capacity": capacity, "used": {"cpu": 0, "memory": 0, "storage": 0}, "running": 0}
    samples = []
    for index in range(7):
        with tempfile.TemporaryDirectory(prefix="cli-control-", dir=scratch) as new:
            trial = Path(new)
            local = dict(env, TMPDIR=str(trial), LC_ALL="C", TOYBOXES_HOME=str(trial / "pool"))

            def call(*args):
                return shared["cli"](binary, args, trial, local, timeout, helper)

            stage(trial / "receipt.wasm", receipt, 0o600)
            stage(trial / "station.wasm", station, 0o600)
            init = call("init", "--memory", "64MiB", "--storage", "16KiB", "--cpu", "2core")
            need(init == capacity, "stock CLI control did not provision the exact pool")
            for name in names:
                kind = name.split("-")[0]
                private = kind == "receipt"
                storage = "4KiB" if private else "0B"
                fs = "private" if private else "none"
                text = (
                    f'name = "{name}"\nentry = "{kind}.wasm"\nruntime = "wasm"\n'
                    f'memory = "8MiB"\ncpu = "0.25core"\nstorage = "{storage}"\n'
                    f'filesystem = "{fs}"\nnetwork = "deny"\nrestart = "never"\n'
                )
                if private:
                    text += f'\n[env]\nBATCH = "batch-{42 + int(name[-1]):03d}"\n'
                manifest = trial / (name + ".toybox")
                stage(manifest, text.encode("ascii"), 0o600)
                call("create", manifest)

            results = {"round": index + 1}
            for label in ("first_fresh_cli", "second_fresh_cli_same_catalog"):
                begin = time.perf_counter_ns()
                rc, stdout, stderr = invoke([helper, binary, "start", *names, "--json"],
                                            trial, local, timeout)
                elapsed_ns = time.perf_counter_ns() - begin
                result = shared["envelope"](stdout, "stock CLI mixed8")
                need(rc == 0 and result["ok"] is True, "failed stock CLI mixed8 start")
                ordered = sorted(result["data"], key=lambda row: row["name"])
                need(ordered == [{**row, "error": None} for row in expected],
                     "stock CLI control did not produce exact successful reports")
                results[label] = {"launcher_inclusive_wall_ns": elapsed_ns, **wait_metrics(stderr)}
                need(call("stats") == idle, "stock CLI control left a resource reservation")
                saved = sorted(call("list"), key=lambda row: row["name"])
                need([(row["name"], row["state"], row["fuel_used"], row["error"]) for row in saved]
                     == [(row["name"], "succeeded", row["fuel_used"], None) for row in expected],
                     "stock CLI control did not persist the exact results")
                for row in expected:
                    need(call("logs", row["name"]) == row["logs"], "stock CLI persisted log mismatch")
            for name in names:
                call("remove", name)
            need(call("list") == [] and call("stats") == idle, "stock CLI test cleanup left state")
            samples.append(results)
    return {
        "scope": "mixed8 stock, fresh process each start, same per-trial catalog; no stage attribution",
        "rounds": len(samples), "summary": {
            phase: {key: stats([r[phase][key] for r in samples])
                    for key in ("launcher_inclusive_wall_ns", "child_cpu_us", "peak_rss_kib")}
            for phase in ("first_fresh_cli", "second_fresh_cli_same_catalog")
        },
        "exact_expected_reports_per_start": expected, "samples": samples,
    }


def compare(options):
    receipt_bytes = reviewed(ROOT / "examples" / "receipt.wasm", FIXTURES["receipt"][1], FIXTURES["receipt"][0], exact=True)
    station_bytes = reviewed(options.station, FIXTURES["station"][1], FIXTURES["station"][0], exact=True)
    binary_bytes = reviewed(options.test_binary, options.test_binary_sha256, 16 << 20)
    stock_bytes = reviewed(options.binary, options.binary_sha256, 16 << 20) if options.binary else None
    stock = None
    records = {case: [] for case in RECIPE}
    launch_sequence = []
    with tempfile.TemporaryDirectory(prefix="toyboxes-wasm-phases-") as new:
        scratch = Path(new).resolve()
        helper = scratch / "wait4-helper"
        cc = shlex.split(os.environ.get("CC", "cc"))
        need(bool(cc), "name a trusted C compiler")
        rc, _, _ = invoke([*cc, "-std=c11", "-Os", HERE / "bench-rss.c", "-o", helper],
                          scratch, dict(os.environ), options.timeout)
        need(rc == 0, "could not build current wait4 helper")
        helper_sha = sha256(helper.read_bytes()).hexdigest()
        binary = scratch / "wasm-phase-test"
        receipt = scratch / "receipt.wasm"
        station = scratch / "station.wasm"
        stage(binary, binary_bytes, 0o700)
        stage(receipt, receipt_bytes, 0o600)
        stage(station, station_bytes, 0o600)
        empty = scratch / "empty-path"
        empty.mkdir(mode=0o700)
        env = {"PATH": str(empty), "HOME": str(scratch)}
        cases = tuple(RECIPE)
        for index in range(options.rounds):
            shift = index % len(cases)
            for case in cases[shift:] + cases[:shift]:
                order = ARMS if (index + cases.index(case)) % 2 == 0 else ARMS[::-1]
                pair = {"round": index + 1, "launch_order": order}
                launch_sequence.append({"round": index + 1, "case": case, "arms": order})
                for arm in order:
                    # Reuse only a verified case executable and fixture bytes,
                    # never the test's registry, outputs or per-trial TMPDIR.
                    with tempfile.TemporaryDirectory(prefix="trial-", dir=scratch) as trial_dir:
                        pair[arm] = sample(helper, binary, receipt, station, env,
                                           Path(trial_dir), case, arm, options.timeout)
                records[case].append(pair)
        need(binary.read_bytes() == binary_bytes and station.read_bytes() == station_bytes
             and receipt.read_bytes() == receipt_bytes, "staged executable or fixture changed")
        if stock_bytes is not None:
            stock_exe = scratch / "stock-toyboxes"
            stage(stock_exe, stock_bytes, 0o700)
            stock = cli_control(helper, stock_exe, receipt_bytes, station_bytes,
                                scratch, env, options.timeout)
            need(stock_exe.read_bytes() == stock_bytes, "staged stock executable changed")
            stock.update(binary_sha256=options.binary_sha256, binary_bytes=len(stock_bytes))

    report = summarize(records)
    repeated = report["mixed8"]["repeated"]
    overhead = repeated["paired_on_minus_off_pct"]["median"]
    phases = repeated["probe_on_phases"]
    return {
        "schema_version": 1, "platform": f"{platform.system()} {platform.machine()}",
        "per_child_address_space_mib": LIMIT_MIB, "test_binary_sha256": options.test_binary_sha256,
        "test_binary_bytes": len(binary_bytes), "wait4_helper_sha256": helper_sha,
        "fixtures": {name: {"sha256": FIXTURES[name][1], "bytes": len(data)}
                     for name, data in (("receipt", receipt_bytes), ("station", station_bytes))},
        "rounds_per_case": options.rounds, "fresh_test_processes": 2 * len(RECIPE) * options.rounds,
        "mixed8_repeated_screen": {
            "preregistered_rounds_reached": options.rounds >= 21,
            "paired_on_overhead_median_pct": overhead,
            "instrumentation_overhead_exceeds_5_pct": overhead > 5,
            "disjoint_phases_at_least_1ms_and_20_pct_same_trial_median": [
                phase for phase in ACTIONABLE if phases[phase]["elapsed_ns"]["median"] >= 1_000_000
                and phases[phase]["same_trial_pct_of_foreground"]["median"] >= 20
            ],
        },
        "summary": report, "launch_sequence": launch_sequence, "samples": records,
        "optional_stock_cli_control": stock,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-binary", required=True, type=Path, help="exact reviewed release libtest executable")
    parser.add_argument("--test-binary-sha256", required=True)
    parser.add_argument("--station", required=True, type=Path, help="exact reviewed station-report WASM")
    parser.add_argument("--binary", type=Path, help="optional exact stock Slim CLI for separate mixed8 observation")
    parser.add_argument("--binary-sha256", help="SHA-256 of optional stock Slim CLI")
    parser.add_argument("--rounds", type=int, default=21)
    parser.add_argument("--timeout", type=int, default=15)
    parser.add_argument("--output", required=True, type=Path, help="fresh private JSON output")
    options = parser.parse_args()
    if not (sys.platform == "linux" and os.geteuid() != 0 and 1 <= options.rounds <= 63
            and 1 <= options.timeout <= 60 and re.fullmatch(r"[0-9a-f]{64}", options.test_binary_sha256)):
        parser.error("expected unprivileged Linux, bounded run parameters and exact executable SHA-256")
    if (options.binary is None) != (options.binary_sha256 is None) or (
        options.binary_sha256 is not None and not re.fullmatch(r"[0-9a-f]{64}", options.binary_sha256)
    ):
        parser.error("provide both stock CLI path and exact SHA-256, or neither")
    try:
        need(not os.path.lexists(options.output), "use a fresh report path")
        report = compare(options)
        with options.output.open("x", encoding="utf-8", newline="\n") as out:
            json.dump(report, out, indent=2, allow_nan=False)
            out.write("\n")
    except (OSError, BenchmarkError, ValueError, TypeError, KeyError) as error:
        sys.exit(f"Wasm phase measurement failed: {error}")


if __name__ == "__main__":
    main()
