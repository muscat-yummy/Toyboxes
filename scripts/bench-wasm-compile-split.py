#!/usr/bin/env python3
"""Split the paired Wasm preparation study into Engine and Module::new work.

This makes no CLI measurements or changes. First/repeated starts refer to
the same process/catalog; repeat ordinals refer to equal reviewed module
bytes seen later in one batch, not to scheduler order or cached code.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import runpy
import shlex
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
PARENT = HERE / "bench-wasm-phases.py"
PARENT_SHA256 = "9607dd1fe491366f9150eaf0151d8cbb2e16dfdbc1d829717836cf95793d27f5"
if hashlib.sha256(PARENT.read_bytes()).hexdigest() != PARENT_SHA256:
    sys.exit("Wasm compile split requires the pinned original phase driver")
base = runpy.run_path(str(PARENT))
need, reviewed, stage, invoke, stats = (base[key] for key in ("need", "reviewed", "stage", "invoke", "stats"))
BenchmarkError = base["BenchmarkError"]
CYCLES, ARMS, FIXTURES = (base[key] for key in ("CYCLES", "ARMS", "FIXTURES"))

ORDINAL_FAMILIES = {
    "receipt1": ("receipt",),
    "station1": ("station",),
    "mixed8": ("receipt", "station") * 4,
}
CHILDREN = ("engine_create", "module_new")
WINDOWS = "module_new_by_ordinal_ns"
PER_CASE_PAIRS = 21
PHASE_MIN_NS = 1_000_000
PHASE_MIN_SHARE = 20.0
MIN_MATCHES = 15
OBSERVER_MAX_PCT = 5.0


def repeat_indices(families):
    seen = set()
    repeated = []
    for i, family in enumerate(families):
        digest = FIXTURES[family][1]
        if digest in seen:
            repeated.append(i)
        seen.add(digest)
    return repeated


def ledger_check(ledger, case, arm):
    need(isinstance(ledger, dict) and all(k in ledger for k in (*CHILDREN, WINDOWS)),
         "missing compile subphases or module windows")
    historical = {k: v for k, v in ledger.items() if k not in (*CHILDREN, WINDOWS)}
    base["valid_ledger"](historical, case, arm)
    jobs = len(ORDINAL_FAMILIES[case])
    for name in CHILDREN:
        c = ledger[name]
        need(isinstance(c, dict) and c.keys() == {"calls", "ns"}
             and all(base["whole"](v) for v in c.values())
             and c["calls"] == (jobs if arm == "on" else 0)
             and (arm == "on" or c["ns"] == 0), "unexpected " + name + " observations")
    need(ledger["compile"]["ns"] == sum(ledger[name]["ns"] for name in CHILDREN)
         and all(ledger[name]["calls"] == ledger["compile"]["calls"] for name in CHILDREN),
         "grouped compile must equal the two disjoint children")
    windows = ledger[WINDOWS]
    need(isinstance(windows, list) and len(windows) == 8 and all(base["whole"](ns) for ns in windows)
         and not any(windows[jobs if arm == "on" else 0:])
         and sum(windows) == ledger["module_new"]["ns"],
         "Module::new ordinal windows do not partition the observed duration")


def sample(helper, binary, payloads, env, cwd, case, arm, timeout):
    # The fixed file identities are checked before staging; two families
    # here mean distinct pinned bytes, not names or directory locations.
    env = dict(env, TMPDIR=str(cwd), TOYBOXES_WASM_PHASE_CASE=case, TOYBOXES_WASM_PHASE_PROBE=arm,
               TOYBOXES_WASM_PHASE_RECEIPT=str(payloads["receipt"]),
               TOYBOXES_WASM_PHASE_STATION=str(payloads["station"]))
    argv = [helper, binary, "--ignored", "--exact", base["TEST"], "--nocapture", "--test-threads=1"]
    began = time.perf_counter_ns()
    rc, out, err = invoke(argv, cwd, env, timeout)
    elapsed = time.perf_counter_ns() - began
    need(rc == 0 and len(out) <= 32 << 10, f"{case}/{arm}: test failed or report exceeded its bound")
    marker = base["MARKER"]
    rows = [line.rsplit(marker, 1)[1] for line in out.splitlines() if marker in line]
    need(len(rows) == 1, "expected one phase marker from the isolated libtest")
    row = json.loads(rows[0])
    families = ORDINAL_FAMILIES[case]
    kinds = {FIXTURES[name][1] for name in families}
    need(isinstance(row, dict)
         and row.keys() == {"schema_version", "case", "probe", "jobs", "distinct_modules", *CYCLES}
         and row["schema_version"] == 1 and row["case"] == case and row["probe"] == arm
         and type(row["jobs"]) is int and row["jobs"] == len(families)
         and type(row["distinct_modules"]) is int and row["distinct_modules"] == len(kinds),
         "case, probe, workload count or distinct byte family total differs")
    expected = base["pinned_reports"](case)
    for cycle in CYCLES:
        record = row[cycle]
        need(isinstance(record, dict) and record.keys() == {"ledger", "report", "released"}
             and record["released"] is True and record["report"] == expected,
             f"{case}/{arm}/{cycle}: output, fuel or release differs")
        ledger_check(record["ledger"], case, arm)
    return {**row, "whole_child": {"launcher_inclusive_wall_ns": elapsed, **base["wait_metrics"](err)}}


def metric(windows, elapsed, calls):
    shares = [100 * duration / outer for duration, outer in zip(windows, elapsed)]
    return {
        "calls": stats(calls), "elapsed_ns": stats(windows), "same_trial_pct_of_foreground": stats(shares),
        "observations_meeting_both_phase_floors": sum(
            duration >= PHASE_MIN_NS and share >= PHASE_MIN_SHARE
            for duration, share in zip(windows, shares)
        ),
    }


def split_summary(pairs_by_case):
    result = base["summarize"](pairs_by_case)
    for case, pairs in pairs_by_case.items():
        families = ORDINAL_FAMILIES[case]
        repeated = repeat_indices(families)
        result[case]["input_groups"] = {
            "family_by_preparation_ordinal": list(families), "distinct_exact_bytes": len(families) - len(repeated),
            "module_new_repeat_ordinals_zero_based": repeated,
        }
        for cycle in CYCLES:
            ledgers = [pair["on"][cycle]["ledger"] for pair in pairs]
            elapsed = [row["elapsed_ns"] for row in ledgers]
            result[case][cycle]["compile_split"] = {
                child: metric([row[child]["ns"] for row in ledgers], elapsed,
                              [row[child]["calls"] for row in ledgers])
                for child in CHILDREN
            }
            result[case][cycle]["compile_split"]["module_new_exact_repeat_only"] = metric(
                [sum(row[WINDOWS][i] for i in repeated) for row in ledgers],
                elapsed, [len(repeated)] * len(ledgers),
            )
            result[case][cycle]["module_new_windows"] = [
                {"ordinal_zero_based": i, "family": family, "repeat": i in repeated,
                 **metric([row[WINDOWS][i] for row in ledgers], elapsed, [1] * len(ledgers))}
                for i, family in enumerate(families)
            ]
    return result


def screen(result):
    repeated = result["mixed8"]["repeated"]
    observer = repeated["paired_on_minus_off_pct"]["median"]
    eligible = {
        key: {
            "elapsed_ns_median": measurement["elapsed_ns"]["median"],
            "share_pct_median": measurement["same_trial_pct_of_foreground"]["median"],
            "n_meeting_both": measurement["observations_meeting_both_phase_floors"],
            "time_and_consistency_floors_met": (
                measurement["elapsed_ns"]["median"] >= PHASE_MIN_NS
                and measurement["same_trial_pct_of_foreground"]["median"] >= PHASE_MIN_SHARE
                and measurement["observations_meeting_both_phase_floors"] >= MIN_MATCHES
            ),
        }
        for key, measurement in repeated["compile_split"].items()
        if key in ("engine_create", "module_new_exact_repeat_only")
    }
    return {
        "thresholds": {"observer_abs_paired_median_max_pct": OBSERVER_MAX_PCT,
                       "phase_median_min_ns": PHASE_MIN_NS, "phase_median_min_share_pct": PHASE_MIN_SHARE,
                       "individual_min_matches": MIN_MATCHES, "pairs_per_case": PER_CASE_PAIRS},
        "observer_median_paired_on_minus_off_pct": observer, "observer_screen_met": abs(observer) <= OBSERVER_MAX_PCT,
        "performance_only_subphase_checks": eligible,
        "performance_only_screen_passes": [
            key for key, verdict in eligible.items()
            if abs(observer) <= OBSERVER_MAX_PCT and verdict["time_and_consistency_floors_met"]
        ],
        "interpretation": "Review and scope needed; repeat windows are not promised savings or cache permission.",
    }


def benchmark(opts):
    files = {"receipt": HERE.parent / "examples" / "receipt.wasm", "station": opts.station}
    payloads = {k: reviewed(files[k], sha, size, exact=True) for k, (size, sha) in FIXTURES.items()}
    probe = reviewed(opts.test_binary, opts.test_binary_sha256, 16 << 20)
    records = {case: [] for case in ORDINAL_FAMILIES}
    sequence = []
    with tempfile.TemporaryDirectory(prefix="toyboxes-wasm-split-") as new:
        work = Path(new).resolve()
        helper = work / "wait4-helper"
        cc = shlex.split(os.environ.get("CC", "cc"))
        need(bool(cc), "identify a trusted C compiler for the existing helper")
        rc, _, _ = invoke([*cc, "-std=c11", "-Os", HERE / "bench-rss.c", "-o", helper],
                          work, dict(os.environ), opts.timeout)
        need(rc == 0, "could not build existing wait4 helper")
        helper_sha = hashlib.sha256(helper.read_bytes()).hexdigest()
        binary = work / "wasm-split-libtest"
        stage(binary, probe, 0o700)
        staged = {name: work / (name + ".wasm") for name in payloads}
        for name, data in payloads.items():
            stage(staged[name], data, 0o600)
        empty = work / "empty-path"
        empty.mkdir(mode=0o700)
        env = {"PATH": str(empty), "HOME": str(work), "LC_ALL": "C"}
        cases = tuple(ORDINAL_FAMILIES)
        for n in range(PER_CASE_PAIRS):
            rotate = n % len(cases)
            for case in cases[rotate:] + cases[:rotate]:
                arms = ARMS if (n + cases.index(case)) % 2 == 0 else ARMS[::-1]
                record = {"round": n + 1, "launch_order": arms}
                sequence.append({"round": n + 1, "case": case, "arms": arms})
                for arm in arms:
                    with tempfile.TemporaryDirectory(prefix="trial-", dir=work) as trial:
                        record[arm] = sample(helper, binary, staged, env, Path(trial), case, arm, opts.timeout)
                records[case].append(record)
        need(binary.read_bytes() == probe and all(staged[k].read_bytes() == v for k, v in payloads.items()),
             "staged binary or payload changed")

    summary = split_summary(records)
    return {
        "schema_version": 1, "mode": "test_only_wasm_compile_split",
        "platform": f"{platform.system()} {platform.machine()}",
        "per_child_address_space_mib": base["LIMIT_MIB"], "rounds_per_case": PER_CASE_PAIRS,
        "fresh_test_processes": 2 * len(records) * PER_CASE_PAIRS,
        "test_binary_sha256": opts.test_binary_sha256, "test_binary_bytes": len(probe),
        "prior_driver_sha256": PARENT_SHA256, "wait4_helper_sha256": helper_sha,
        "fixtures": {name: {"bytes": size, "sha256": sha} for name, (size, sha) in FIXTURES.items()},
        "mixed8_repeated_screen": screen(summary), "summary": summary,
        "launch_sequence": sequence, "samples": records,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-binary", type=Path, required=True)
    parser.add_argument("--test-binary-sha256", required=True)
    parser.add_argument("--station", type=Path, required=True, help="exact prior station-report fixture")
    parser.add_argument("--rounds", type=int, choices=(PER_CASE_PAIRS,), default=PER_CASE_PAIRS)
    parser.add_argument("--timeout", type=int, default=15)
    parser.add_argument("--output", type=Path, required=True, help="fresh private evidence path")
    opts = parser.parse_args()
    if not (sys.platform == "linux" and os.geteuid() != 0 and 1 <= opts.timeout <= 60
            and re.fullmatch(r"[0-9a-f]{64}", opts.test_binary_sha256)):
        parser.error("expected unprivileged Linux, bounded timeout and sealed test binary SHA-256")
    try:
        need(not os.path.lexists(opts.output), "use a fresh output path")
        result = benchmark(opts)
        with opts.output.open("x", encoding="utf-8", newline="\n") as out:
            json.dump(result, out, indent=2, allow_nan=False)
            out.write("\n")
    except (OSError, BenchmarkError, ValueError, TypeError, KeyError) as error:
        sys.exit(f"Wasm compile split failed: {error}")


if __name__ == "__main__":
    main()
