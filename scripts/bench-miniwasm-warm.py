#!/usr/bin/env python3
"""Measure fixed, local MiniWasm research fixtures under a per-child 128 MiB cap.

sensitivity substitutes two ordinary loop opcodes on the *same* binary.
candidate compares exact MiniWasm binaries without changing fixture bytes.
Neither mode measures Wasmi, changes product behavior, or attributes time
to a stack implementation, compiler instruction, or single source line.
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
import stat
import sys
import tempfile
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
shared = runpy.run_path(str(HERE / "bench-miniwasm.py"))
runner_sample = shared["runner_sample"]
distribution = shared["distribution"]
invoke = shared["invoke"]
BenchmarkError = shared["BenchmarkError"]

FIXTURES = {
    "rolling-checksum": (100, "735d124d3a040ce0cb193ec6c62f32af383188bb1c0f05c96b7df0f2e196298d"),
    "mix64": (90, "3788953bf44d1aa81cda67efe68412de53a00447fa4c21a613a32badd5dbc6d5"),
    "sample-rate": (45, "c242613149cfb24d6e499a36978c3e2ed7b8f0cc9f8942387e551024ef617183"),
}
CONTROL_SHA = "4221c9accf525b09a85e68dcb724720ae82f372ed17f91a9f5c0937902866367"
ROLLING_SEED = 2026
ROLLING_ITERATIONS = 100_000
ROLLING_RESULT = -610_002_929  # pinned reviewed fixture independent arithmetic oracle
ROLLING_FUEL = 1_400_016
OPCODE_SWAPS = {0x4D: 0x73, 0x53: 0x6C}  # hot i32.xor and i32.mul; initial digest XOR unchanged
DROP = 0x1A
MAX_BINARY_BYTES = 4 << 20
UNIT = "miniwasm_ir_step"


def need(condition, message):
    if not condition:
        raise BenchmarkError(message)


def fingerprint(data):
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def reviewed_bytes(path, digest, maximum, *, exact_size=False):
    need(stat.S_ISREG(path.lstat().st_mode), "expected a reviewed regular file")
    with path.open("rb") as stream:
        data = stream.read(maximum + 1)
    need(0 < len(data) <= maximum and (not exact_size or len(data) == maximum)
         and fingerprint(data)["sha256"] == digest, "reviewed SHA-256 or byte count disagrees")
    return data


def drop_control(original):
    control = bytearray(original)
    for offset, expected in OPCODE_SWAPS.items():
        need(control[offset] == expected, "reviewed opcode offset does not match")
        control[offset] = DROP
    need(len(control) == len(original)
         and [i for i, (a, b) in enumerate(zip(original, control)) if a != b]
         == sorted(OPCODE_SWAPS), "control must only replace the two reviewed one-byte opcodes")
    need(fingerprint(control)["sha256"] == CONTROL_SHA, "unexpected control fixture checksum")
    return bytes(control)


def case(module, arguments, arg_type, runs, grant, tally, *, value=None, trap=None):
    need((value is not None) != (trap is not None), "case must specify an exact terminal outcome")
    outcome = ({"kind": "returned", "type": arg_type, "value": str(value)} if trap is None
               else {"kind": "trap", "reason": trap})
    return {
        "fixture": module, "arg": arguments, "types": [arg_type] * len(arguments),
        "runs": runs, "grant": grant, "fuel_steps": tally, "outcome": outcome,
    }


def validated_plan(mode):
    rolling = case("rolling-checksum", [ROLLING_SEED, ROLLING_ITERATIONS], "i32",
                   5, 20_000_000, ROLLING_FUEL, value=ROLLING_RESULT)
    if mode == "sensitivity":
        # Dropping the right operand at each replaced binary op leaves the
        # incoming digest unchanged in every iteration; count still decreases.
        unsigned_seeded = (ROLLING_SEED ^ 0x811C9DC5) & 0xFFFFFFFF
        signed_seeded = unsigned_seeded - (1 << 32) if unsigned_seeded >> 31 else unsigned_seeded
        return {"rolling": (rolling, {**rolling, "fixture": "rolling-drop",
                                       "outcome": {"kind": "returned", "type": "i32",
                                                   "value": str(signed_seeded)}})}
    cases = {
        "rolling": rolling,
        "mix64-repeat": case("mix64", [-(1 << 63), 1, 65], "i64", 4096, 1000, 22,
                             value=1_238_037_819_975_657_858),
        "rate-cold": case("sample-rate", [9, 2, 3], "i32", 1, 1000, 6, value=-2),
        "rate-trap-cold": case("sample-rate", [10, 19, 0], "i32", 1, 1000, 5,
                               trap="divide_by_zero"),
    }
    return {name: (c, c) for name, c in cases.items()}


def one(exe, fixture, helper, scratch, env, settings, byte_size, timeout):
    config = SimpleNamespace(
        fuel=settings["grant"], runs=settings["runs"], arg=settings["arg"], timeout=timeout,
        expect_return=None, expect_trap=None, expect_exhaustion=False,
    )
    row = runner_sample(exe, helper, "miniwasm", fixture, scratch, env, config, byte_size)
    need(row["parameter_types"] == settings["types"] and row["result_type"] == settings["types"][0]
         and row["outcome"] == settings["outcome"] and row["fuel_used_per_run"] == settings["fuel_steps"]
         and row["fuel_unit"] == UNIT, "observed ABI, outcome, or exact fuel differs from reviewed case")
    return row


def stage(path, data, mode):
    with path.open("xb") as stream:
        stream.write(data)
    path.chmod(mode)


def metric(row, key):
    if key.endswith("_total") or key == "prepare":
        return row["timing_ns"][key]
    return row[key]


METRICS = (
    "prepare", "instantiate_total", "execute_total", "iterations_total",
    "wall_ns", "child_cpu_us", "peak_rss_kib",
)


def summary(pairs, runs):
    result = {"baseline": {}, "comparison": {}, "paired": {}}
    for key in METRICS:
        a, b = ([metric(pair[label], key) for pair in pairs] for label in ("baseline", "comparison"))
        med_a, med_b = (distribution(items) for items in (a, b))
        result["baseline"][key], result["comparison"][key] = med_a, med_b
        result["paired"][key] = {
            "change_pct_between_medians": ((med_b["median"] / med_a["median"] - 1) * 100
                                            if med_a["median"] else None),
            "per_pair_change_pct": (distribution([(right / left - 1) * 100 for left, right in zip(a, b)])
                                    if all(a) else None),
            "paired_comparison_minus_baseline": distribution([right - left for left, right in zip(a, b)]),
            "comparison_lower_pairs": sum(right < left for left, right in zip(a, b)),
        }
    for side in ("baseline", "comparison"):
        result[side]["execute_ns_per_run"] = distribution(
            [pair[side]["timing_ns"]["execute_total"] / runs for pair in pairs]
        )
    return result


def benchmark(options):
    plan = validated_plan(options.mode)
    operands = {"baseline": (options.baseline, options.baseline_sha256)}
    if options.mode == "candidate":
        operands["comparison"] = (options.candidate, options.candidate_sha256)
    needed = {c["fixture"] for settings in plan.values() for c in settings}
    guests = {
        name: reviewed_bytes(options.fixtures_dir / f"{name}.wasm", digest, length, exact_size=True)
        for name, (length, digest) in FIXTURES.items() if name in needed
    }
    if options.mode == "sensitivity":
        guests["rolling-drop"] = drop_control(guests["rolling-checksum"])
    pairs = {name: [] for name in plan}

    with tempfile.TemporaryDirectory(prefix="toyboxes-miniwasm-warm-") as new:
        scratch = Path(new).resolve()
        empty = scratch / "empty-path"
        empty.mkdir(mode=0o700)
        env = {"PATH": str(empty), "HOME": str(scratch), "TMPDIR": str(scratch), "LC_ALL": "C"}
        executables = {}
        exe_fingerprints = {}
        for label, (source, digest) in operands.items():
            data = reviewed_bytes(source, digest, MAX_BINARY_BYTES)
            executables[label] = scratch / ("miniwasm-" + label)
            exe_fingerprints[label] = fingerprint(data)
            stage(executables[label], data, 0o700)
        if options.mode == "sensitivity":
            executables["comparison"] = executables["baseline"]
            exe_fingerprints["comparison"] = exe_fingerprints["baseline"]

        helper = scratch / "bench-rss"
        cc = shlex.split(os.environ.get("CC", "cc"))
        need(bool(cc), "CC must name a trusted build compiler")
        status, _, _ = invoke([*cc, "-std=c11", "-Os", HERE / "bench-rss.c", "-o", helper],
                              scratch, dict(os.environ), options.timeout)
        need(status == 0, "could not build current wait4 helper")
        helper_identity = fingerprint(helper.read_bytes())
        for name, data in guests.items():
            stage(scratch / f"{name}.wasm", data, 0o600)

        names = tuple(plan)
        for index in range(options.rounds):
            shift = index % len(names)
            for name in names[shift:] + names[:shift]:
                order = ("baseline", "comparison") if (index + names.index(name)) % 2 == 0 else (
                    "comparison", "baseline"
                )
                trial = {"round": index + 1, "launch_order": order}
                for label in order:
                    cfg = plan[name][label == "comparison"]
                    fixture = cfg["fixture"]
                    trial[label] = one(
                        executables[label], scratch / f"{fixture}.wasm", helper, scratch, env,
                        cfg, len(guests[fixture]), options.timeout,
                    )
                pairs[name].append(trial)
        for label, path in executables.items():
            need(fingerprint(path.read_bytes()) == exe_fingerprints[label], "staged binary changed")
        for name, data in guests.items():
            need((scratch / f"{name}.wasm").read_bytes() == data, "staged fixture changed")

    summaries = {name: summary(rows, plan[name][0]["runs"]) for name, rows in pairs.items()}
    rolling = summaries["rolling"]
    effects = rolling["paired"]

    def paired_change(key):
        observed = effects[key]["per_pair_change_pct"]
        return observed["median"] if observed is not None else None

    exec_delta = paired_change("execute_total")
    cpu_delta = paired_change("child_cpu_us")
    floor_exec, floor_cpu = (8, 8) if options.mode == "sensitivity" else (15, 10)
    decision = {
        "required_rolling_paired_median_improvement_pct": {"execute": floor_exec, "cpu": floor_cpu},
        "rolling_execution_reached_threshold": exec_delta is not None and exec_delta <= -floor_exec,
        "rolling_whole_child_cpu_reached_threshold": cpu_delta is not None and cpu_delta <= -floor_cpu,
    }
    if options.mode == "candidate":
        rss_increase = rolling["comparison"]["peak_rss_kib"]["median"] - rolling["baseline"]["peak_rss_kib"]["median"]
        size_increase = exe_fingerprints["comparison"]["bytes"] / exe_fingerprints["baseline"]["bytes"] - 1
        decision.update({
            "rolling_peak_rss_median_increase_kib": rss_increase,
            "rolling_peak_rss_median_increase_at_most_512_kib": rss_increase <= 512,
            "runner_file_growth_pct": size_increase * 100,
            "runner_file_growth_at_most_2_percent": size_increase <= 0.02,
            "controls": "read median changes and paired dispersion (10% when measurable); no hard cold bound",
        })
    return {
        "schema_version": 1, "mode": options.mode,
        "platform": {"os": platform.system(), "architecture": platform.machine()},
        "per_child_address_space_mib": shared["shared"]["CAP_MIB"],
        "executables": exe_fingerprints, "wait4_helper": helper_identity,
        "fixtures": {name: fingerprint(data) for name, data in guests.items()},
        "rounds_per_case": options.rounds, "case_count": len(plan),
        "timed_child_invocations": 2 * len(plan) * options.rounds, "fuel_unit": UNIT,
        "timing_units": {"timing_ns": "ns elapsed", "wall_ns": "ns elapsed including launcher",
                         "child_cpu_us": "us user+system (wait4)",
                         "peak_rss_kib": "KiB peak for one native child (wait4)"},
        "plan": {name: dict(zip(("baseline", "comparison"), setup)) for name, setup in plan.items()},
        "summary": summaries, "samples": pairs, "rolling_timing_screen": decision,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("sensitivity", "candidate"))
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--baseline-sha256", required=True)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--candidate-sha256")
    parser.add_argument("--fixtures-dir", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=21)
    parser.add_argument("--timeout", type=int, default=20)
    parser.add_argument("--output", type=Path, required=True, help="fresh structured result file")
    options = parser.parse_args()
    if not (sys.platform == "linux" and os.geteuid() != 0 and 1 <= options.rounds <= 63
            and 1 <= options.timeout <= 60):
        parser.error("expected nonroot Linux and bounded rounds/timeout")
    def pin(value):
        return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value)

    if not pin(options.baseline_sha256):
        parser.error("provide the exact lowercase baseline SHA-256")
    if options.mode == "candidate":
        if options.candidate is None or not pin(options.candidate_sha256):
            parser.error("candidate mode requires exact candidate executable and SHA-256")
        if options.candidate_sha256 == options.baseline_sha256:
            parser.error("candidate mode requires different exact binaries")
    elif options.candidate is not None or options.candidate_sha256 is not None:
        parser.error("sensitivity mode necessarily uses the baseline executable twice")
    try:
        need(not os.path.lexists(options.output), "use a fresh output path")
        result = benchmark(options)
        with options.output.open("x", encoding="utf-8", newline="\n") as out:
            json.dump(result, out, indent=2, allow_nan=False)
            out.write("\n")
    except (BenchmarkError, OSError, TypeError, ValueError, KeyError) as error:
        sys.exit(f"MiniWasm warm benchmark failed: {error}")


if __name__ == "__main__":
    main()
