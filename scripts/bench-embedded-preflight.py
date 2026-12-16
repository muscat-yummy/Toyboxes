#!/usr/bin/env python3
"""Pair test-only embedded preflight observations on one fixed Linux fixture."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import re
import runpy
import stat
import statistics
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SHARED = runpy.run_path(str(HERE / "bench-batch.py"))
invoke = SHARED["invoke"]
BenchmarkError = SHARED["BenchmarkError"]

TEST = "managed::preflight_probe::embedded_preflight_sample"
MARKER = b"TOYBOXES_PREFLIGHT "
JOBS = (1, 4, 8)
WASM_SHA = "f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c"
SOURCE_SHA = "177b846fb6a638be19fbdc4e85c9b28ccbdc133c3714f7bef627d0e98a706fa5"
OUTPUT = b"Above 30 : [33, 37]\n"
FUEL_USED = 15_615_749
THRESHOLD_NS = 1_000_000
THRESHOLD_FRACTION = 0.10
TIMEOUT = 30
CALIBRATION_CALLS = 8


def need(condition, message):
    if not condition:
        raise BenchmarkError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def limited(path, cap):
    info = path.lstat()
    need(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= cap,
         f"expected bounded regular input: {path.name}")
    with path.open("rb") as stream:
        data = stream.read(cap + 1)
    need(len(data) == info.st_size and len(data) <= cap, f"file changed during read: {path.name}")
    return data


def executable(path, expected):
    path = path.resolve(strict=True)
    data = limited(path, 64 << 20)
    need(sha(data) == expected and data.startswith(b"\x7fELF\x02\x01\x01")
         and data[18:20] == b"\x3e\0", f"wrong pinned Linux x86-64 executable: {path.name}")
    return path, data


def wait4(stderr):
    result = {}
    for line in stderr.splitlines():
        match = re.fullmatch(rb"(maxrss_kib|child_cpu_us)=(\d+)", line)
        need(match is not None, "unexpected test/helper stderr")
        key = match.group(1).decode("ascii")
        need(key not in result, "duplicate wait4 metric")
        result[key] = int(match.group(2))
    need(set(result) == {"maxrss_kib", "child_cpu_us"} and result["maxrss_kib"] > 0,
         "missing wait4 process CPU/RSS")
    return {"peak_rss_kib": result["maxrss_kib"], "child_cpu_us": result["child_cpu_us"]}


def probe_record(stdout, jobs, phase, wall):
    need(len(stdout) <= 16384, "unexpected ignored test output size")
    rows = [line.split(MARKER, 1)[1] for line in stdout.splitlines() if MARKER in line]
    need(len(rows) == 1 and b"test result: ok. 1 passed; 0 failed" in stdout,
         "expected one successful ignored study test")
    try:
        row = json.loads(rows[0])
    except (UnicodeError, ValueError) as error:
        raise BenchmarkError("bad study JSON") from error
    need(isinstance(row, dict) and row.get("schema_version") == 1
         and row.get("jobs") == jobs and row.get("probe") == phase
         and row.get("fuel_per_job") == FUEL_USED and row.get("pool_released") is True,
         "ignored test identity, fuel or resource release differs")
    if "reports_verified" in row:
        need(row["reports_verified"] == jobs, "wrong number of verified reports")
    if "zero_resource_counters" in row:
        need(row["zero_resource_counters"] is True, "nonzero resource counters")
    prepare, schedule = row.get("prepare_ns"), row.get("schedule_managed_ns")
    need(type(prepare) is int and type(schedule) is int and min(prepare, schedule) > 0
         and prepare + schedule <= wall, "invalid measured preparation/scheduling wall spans")
    for key in ("calibration_on_ns", "calibration_off_ns"):
        need(type(row.get(key)) is int and 0 < row[key] <= wall, "invalid timer calibration")
    scans, empty = row.get("scan_ns"), row.get("empty_scan_ns")
    need(isinstance(scans, list) and len(scans) == (jobs if phase == "on" else 0)
         and all(type(ns) is int and ns >= 0 for ns in scans)
         and sum(scans) <= prepare, "unexpected shape scan count or duration")
    need(isinstance(empty, list) and len(empty) == CALIBRATION_CALLS
         and all(type(ns) is int and 0 <= ns <= wall for ns in empty), "invalid empty scan timings")
    return {
        "prepare_ns": prepare, "schedule_managed_ns": schedule,
        "scan_ns": scans, "empty_scan_ns": empty,
        "calibration_on_ns": row["calibration_on_ns"], "calibration_off_ns": row["calibration_off_ns"],
        "pool_released": True, "fuel_per_job": row["fuel_per_job"],
    }


def sample(binary, helper, work, jobs, phase):
    with tempfile.TemporaryDirectory(prefix="child-", dir=work) as directory:
        home = Path(directory)
        empty_path = home / "empty-path"
        empty_path.mkdir()
        env = {
            "HOME": str(home), "PATH": str(empty_path), "TMPDIR": str(home),
            "LC_ALL": "C", "TOYBOXES_STUDY_JOBS": str(jobs), "TOYBOXES_STUDY_PROBE": phase,
        }
        args = [helper, binary, "--ignored", "--exact", TEST, "--nocapture", "--test-threads=1"]
        start = time.perf_counter_ns()
        rc, stdout, stderr = invoke(args, home, env, TIMEOUT)
        wall = time.perf_counter_ns() - start
        need(rc == 0, "exact release ignored test failed")
        result = probe_record(stdout, jobs, phase, wall)
        result.update(wait4(stderr), command_wall_ns=wall)
        return result


def distribution(values):
    ordered = sorted(values)
    n = len(ordered)
    median = statistics.median(ordered)
    return {
        "min": ordered[0], "p05_nearest_rank": ordered[math.ceil(n * 0.05) - 1],
        "median": median, "p95_nearest_rank": ordered[math.ceil(n * 0.95) - 1],
        "max": ordered[-1], "mad": statistics.median(abs(x - median) for x in ordered),
    }


def paired(jobs, pair, ordered):
    phases = {name: row for name, row in ordered}
    need(set(phases) == {"off", "on"}, "missing adjacent matched probe modes")
    on, off = phases["on"], phases["off"]
    # This is the direct upper-cost proxy for *scans after the first one*
    # in this very batch, divided by the measured enclosing phase of the
    # same instrumented process. Neither a sum of scan medians nor a ratio
    # to a different process's preparation time achieves that.
    repeats = sum(on["scan_ns"][1:])
    empty_median = statistics.median(on["empty_scan_ns"])
    return {
        "jobs": jobs, "pair": pair, "launch_order": [name for name, _ in ordered],
        "probe_off": off, "probe_on": on,
        "repeat_scan_ns": repeats, "repeat_share_of_prepare": repeats / on["prepare_ns"],
        "empty_span_adjusted_repeat_scan_ns": max(0, repeats - (jobs - 1) * empty_median),
        "prepare_probe_delta_ns": on["prepare_ns"] - off["prepare_ns"],
        "prepare_probe_delta_fraction": (on["prepare_ns"] - off["prepare_ns"]) / off["prepare_ns"],
    }


def summarize(rows):
    summary = {}
    for jobs in JOBS:
        subset = [r for r in rows if r["jobs"] == jobs]
        q = {k: distribution([r[k] for r in subset]) for k in (
            "repeat_scan_ns", "repeat_share_of_prepare", "empty_span_adjusted_repeat_scan_ns",
            "prepare_probe_delta_ns", "prepare_probe_delta_fraction",
        )}
        q.update(
            measured_pairs=len(subset),
            first_scan_ns=distribution([r["probe_on"]["scan_ns"][0] for r in subset]),
        )
        for phase in ("probe_off", "probe_on"):
            cells = [r[phase] for r in subset]
            q[phase] = {k: distribution([r[k] for r in cells]) for k in (
                "prepare_ns", "schedule_managed_ns", "command_wall_ns", "child_cpu_us", "peak_rss_kib",
                "calibration_on_ns", "calibration_off_ns",
            )}
            q[phase]["empty_span_median_ns"] = distribution(
                [statistics.median(r["empty_scan_ns"]) for r in cells])
            q[phase]["calibration_loop_delta_ns"] = distribution(
                [r["calibration_on_ns"] - r["calibration_off_ns"] for r in cells])
            q[phase]["calibration_probe_delta_ns_per_call"] = distribution(
                [(r["calibration_on_ns"] - r["calibration_off_ns"]) / CALIBRATION_CALLS
                 for r in cells])
        summary[jobs] = q
    return summary


def benchmark(opts):
    need(platform.system() == "Linux" and platform.machine() == "x86_64",
         "requires Linux x86-64 for the wait4 helper and release test")
    binary, test = executable(opts.test_binary, opts.test_sha256)
    helper, helper_data = executable(opts.rss_helper, opts.rss_helper_sha256)
    wasm_path, source_path = ROOT / "runtimes/python/pocketpy.wasm", ROOT / "examples/python/main.py"
    wasm, source = limited(wasm_path, 2 << 20), limited(source_path, 1 << 20)
    need(sha(wasm) == WASM_SHA and sha(source) == SOURCE_SHA,
         "embedded PocketPy or finite report source changed")
    need(test.count(wasm) == 1 and test.count(source) == 1,
         "exact embedded guest/report bytes not found once in release test binary")
    test_info = {"sha256": opts.test_sha256, "bytes": len(test), "ignored_test": TEST}
    helper_info = {"sha256": opts.rss_helper_sha256, "bytes": len(helper_data)}
    del test, helper_data
    rows = []
    with tempfile.TemporaryDirectory(prefix="toyboxes-preflight-study-") as tmp:
        work = Path(tmp)
        for i in range(opts.pairs):
            offset = i % len(JOBS)
            order = JOBS[offset:] + JOBS[:offset]
            if i % 2:
                order = tuple(reversed(order))
            for jobs in order:
                phases = ("off", "on") if i % 2 == 0 else ("on", "off")
                observations = []
                for phase in phases:
                    try:
                        observations.append((phase, sample(binary, helper, work, jobs, phase)))
                    except BenchmarkError as error:
                        raise BenchmarkError(f"{jobs} jobs, probe {phase}, pair {i + 1}: {error}") from error
                rows.append(paired(jobs, i + 1, observations))
    need(sha(limited(binary, 64 << 20)) == opts.test_sha256
         and sha(limited(helper, 64 << 20)) == opts.rss_helper_sha256
         and sha(limited(source_path, 1 << 20)) == SOURCE_SHA
         and sha(limited(wasm_path, 2 << 20)) == WASM_SHA, "measurement inputs changed")
    summary = summarize(rows)
    eight = summary[8]
    absolute = eight["repeat_scan_ns"]["median"] >= THRESHOLD_NS
    fraction = eight["repeat_share_of_prepare"]["median"] >= THRESHOLD_FRACTION
    direction = (0 < summary[4]["repeat_scan_ns"]["median"] <= eight["repeat_scan_ns"]["median"])
    return {
        "schema_version": 1, "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release()},
        "study_only": True, "pairs_per_size": opts.pairs, "rlimit_as_mib_per_child": SHARED["CAP_MIB"],
        "test_binary": test_info, "wait4_helper": helper_info,
        "wait4_source_sha256": sha(limited(HERE / "bench-rss.c", 16 * 1024)),
        "driver_sha256": sha(limited(Path(__file__), 128 << 10)),
        "study_source_sha256": {
            name: sha(limited(ROOT / name, 1 << 20))
            for name in ("src/managed/preflight_probe.rs", "src/managed/mod.rs", "src/engine.rs")
        },
        "timer_calibration": {
            "calls_per_loop": CALIBRATION_CALLS,
            "scope": "measure_scan wrapper with black_box; excludes arming and taking the probe",
            "empty_spans": "inner Instant span only, not the full observer wrapper",
        },
        "fixture": {"embedded_wasm_sha256": WASM_SHA, "python_source_sha256": SOURCE_SHA,
                    "expected_log_sha256": sha(OUTPUT), "fuel_per_job": FUEL_USED,
                    "memory_mib_per_job": 10, "storage_kib_per_job": 32,
                    "cpu_millicores_per_job": 250, "total_fuel_limit_per_job": 100_000_000},
        "verification": "exact selected test internally checks all named logs, fuel, succeeded states and zero counters",
        "measurement_scope": {
            "order": "one new child per observation; adjacent AB/BA and rotated job-count order",
            "wall": "Rust inner spans are elapsed wall; outer process wall includes setup and scheduling",
            "cpu": "wait4 whole-child CPU only, not a prepare or scan CPU measurement",
            "rss": "wait4 maximum RSS of an individual child, not host or logical reserved memory",
            "paired_prepare_delta": "observer effect/jitter control; probe-off still performs all scans",
            "empty_span_adjustment": "subtract (jobs-1) times same-process median empty span; sensitivity only",
        },
        "preregistered_direct_probe_screen": {
            "eight_min_median_repeat_ns": THRESHOLD_NS,
            "eight_min_median_share": THRESHOLD_FRACTION,
            "absolute_threshold_met": absolute, "share_threshold_met": fraction,
            "four_repeat_median_positive_and_no_larger_than_eight": direction,
            "passed": absolute and fraction and direction,
            "scope": "estimate only; pass would not establish end-to-end speedup or approve a runtime change",
        },
        "summary": summary, "pairs_in_launch_order": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("test-binary", "rss-helper"):
        parser.add_argument(f"--{name}", type=Path, required=True, help="trusted pinned Linux test/helper executable")
    parser.add_argument("--test-sha256", required=True)
    parser.add_argument("--rss-helper-sha256", required=True)
    parser.add_argument("--pairs", type=int, default=21, help="adjacent independent probe-off/on pairs per job count")
    parser.add_argument("--output", type=Path, required=True, help="new benchmark JSON, never overwritten")
    opts = parser.parse_args()
    if not (21 <= opts.pairs <= 61 and all(re.fullmatch(r"[0-9a-f]{64}", x)
                                            for x in (opts.test_sha256, opts.rss_helper_sha256))):
        parser.error("need 21–61 pairs and both exact lowercase SHA-256 values")
    try:
        need(not opts.output.exists() and not opts.output.is_symlink(), "use a fresh output file")
        result = benchmark(opts)
        with opts.output.open("x", encoding="ascii", newline="\n") as stream:
            stream.write(json.dumps(result, sort_keys=True, ensure_ascii=True, indent=2) + "\n")
    except (BenchmarkError, OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"embedded preflight study: {error}\n")


if __name__ == "__main__":
    main()
