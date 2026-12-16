"""Compare the two isolated integer examples on one reviewed finite fixture."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import runpy
import shlex
import statistics
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
shared = runpy.run_path(str(HERE / "bench-batch.py"))
invoke = shared["invoke"]
sha256 = shared["sha256"]
BenchmarkError = shared["BenchmarkError"]

ENGINE_UNITS = {"miniwasm": "miniwasm_ir_step", "wasmi": "wasmi_cost_unit"}
SIGNATURE = {"i32", "i64"}
MAX_BYTES = 16 * 1024
MAX_CALLS = 10_000
MAX_FUEL = 500_000_000
MAX_AGGREGATE = 2_000_000_000
TRAPS = {"divide_by_zero", "integer_overflow", "unreachable"}


def need(condition, message):
    if not condition:
        raise BenchmarkError(message)


def path_to_file(path):
    absolute = path.resolve(strict=True)
    need(absolute.is_file(), "expected a trusted regular file")
    return absolute


def number(stderr, name):
    lines = re.findall(rb"^" + name + rb"=(\d+)$", stderr, re.MULTILINE)
    need(len(lines) == 1, "missing or repeated wait4 observation")
    return int(lines[0])


def runner_sample(binary, helper, engine, module, scratch, env, options, byte_size):
    command = [
        helper, binary, module, "--fuel", str(options.fuel), "--runs", str(options.runs),
        "--", *map(str, options.arg),
    ]
    clock = time.perf_counter_ns()
    code, stdout, stderr = invoke(command, scratch, env, options.timeout)
    wall_ns = time.perf_counter_ns() - clock
    try:
        output = json.loads(stdout)
    except ValueError as error:
        raise BenchmarkError(f"{engine} did not report JSON") from error
    need(isinstance(output, dict) and output.get("schema_version") == 1 and output.get("engine") == engine,
         "unexpected report identity")
    if code != 0 or output.get("ok") is not True:
        error = output.get("error")
        safe = error.get("code") if isinstance(error, dict) else None
        safe = safe if isinstance(safe, str) and re.fullmatch(r"[a-z0-9_]{1,64}", safe) else "runner_error"
        raise BenchmarkError(f"{engine} refused fixture: {safe}")
    need(
        output.get("input_bytes") == byte_size and output.get("arguments") == [str(n) for n in options.arg]
        and output.get("runs") == options.runs and output.get("fuel_budget_per_run") == options.fuel
        and output.get("fuel_unit") == ENGINE_UNITS[engine],
        "runner did not execute the requested case with expected units",
    )
    signature = output.get("parameter_types")
    need(isinstance(signature, list) and len(signature) == len(options.arg)
         and all(isinstance(ty, str) and ty in SIGNATURE for ty in signature)
         and isinstance(output.get("result_type"), str) and output["result_type"] in SIGNATURE,
         "bad fixture signature in observation")
    outcome = output.get("outcome")
    need(isinstance(outcome, dict), "missing terminal outcome")
    kind = outcome.get("kind")
    if kind == "returned":
        value = outcome.get("value")
        need(outcome.get("type") == output["result_type"] and isinstance(value, str)
             and re.fullmatch(r"-?(0|[1-9][0-9]{0,18})", value),
             "unexpected return value")
    elif kind == "trap":
        reason = outcome.get("reason")
        need(isinstance(reason, str) and reason in TRAPS, "unknown trap category")
    else:
        need(kind == "fuel_exhausted", "unexpected terminal outcome")
    if options.expect_return is not None:
        need(kind == "returned" and outcome["value"] == str(options.expect_return),
             "does not match independent expected value")
    if options.expect_trap is not None:
        need(kind == "trap" and outcome["reason"] == options.expect_trap,
             "does not match independent expected trap")
    if options.expect_exhaustion:
        need(kind == "fuel_exhausted", "did not report expected fuel exhaustion")
    timing = output.get("timing_ns")
    need(isinstance(timing, dict) and all(type(timing.get(k)) is int and timing[k] >= 0 for k in (
        "prepare", "instantiate_total", "execute_total", "iterations_total",
    )), "invalid internal timing")
    fuel = output.get("fuel_used_per_run")
    need(type(fuel) is int and 0 <= fuel <= options.fuel, "invalid fuel tally")
    peak = number(stderr, b"maxrss_kib")
    need(peak > 0 and all(re.fullmatch(rb"(maxrss_kib|child_cpu_us)=\d+", line) for line in stderr.splitlines()),
         "unexpected diagnostics or missing process RSS")
    return {
        "parameter_types": signature, "result_type": output["result_type"], "outcome": outcome,
        "fuel_used_per_run": fuel, "fuel_unit": output["fuel_unit"],
        "wall_ns": wall_ns, "peak_rss_kib": peak,
        "child_cpu_us": number(stderr, b"child_cpu_us"), "timing_ns": timing,
    }


def distribution(values):
    values = sorted(values)
    return {
        "min": values[0], "median": statistics.median(values),
        "p95_nearest_rank": values[math.ceil(0.95 * len(values)) - 1],
        "max": values[-1],
    }


def compare(options):
    paths = {"miniwasm": path_to_file(options.mini), "wasmi": path_to_file(options.reference)}
    fingerprints = {name: {"sha256": sha256(path), "bytes": path.stat().st_size} for name, path in paths.items()}
    guest = path_to_file(options.guest)
    with guest.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    need(0 < len(data) <= MAX_BYTES, "fixture must be 1 to 16384 bytes")
    samples = []
    with tempfile.TemporaryDirectory(prefix="toyboxes-miniwasm-") as tmp:
        scratch = Path(tmp).resolve()
        module = scratch / "fixture.wasm"
        module.write_bytes(data)
        helper = scratch / "bench-rss"
        cc = shlex.split(os.environ.get("CC", "cc"))
        need(bool(cc), "CC must name a build-time compiler")
        rc, _, _ = invoke([*cc, "-std=c11", "-Os", HERE / "bench-rss.c", "-o", helper],
                          scratch, dict(os.environ), options.timeout)
        need(rc == 0, "could not build Linux wait4 launcher")
        (scratch / "empty-path").mkdir()
        env = {
            "PATH": str(scratch / "empty-path"), "HOME": str(scratch),
            "TMPDIR": str(scratch), "LC_ALL": "C",
        }
        canonical = None
        fuel_tallies = {}
        for round_no in range(options.rounds):
            order = tuple(paths) if round_no % 2 == 0 else tuple(reversed(paths))
            for launch, name in enumerate(order, 1):
                sample = runner_sample(paths[name], helper, name, module, scratch, env, options, len(data))
                result = (sample["parameter_types"], sample["result_type"], sample["outcome"])
                if canonical is None:
                    canonical = result
                need(result == canonical, "typed terminal outcomes differ")
                fuel = sample["fuel_used_per_run"]
                need(fuel == fuel_tallies.setdefault(name, fuel), "per-engine fuel changed between launches")
                samples.append({"round": round_no + 1, "launch": launch, "engine": name, **sample})
    need(all(sha256(path) == fingerprints[k]["sha256"] for k, path in paths.items()),
         "executable changed during benchmark")
    need(canonical is not None, "no observations")
    summary = {}
    for name in paths:
        rows = [r for r in samples if r["engine"] == name]
        summary[name] = {
            key: distribution([r[key] for r in rows])
            for key in ("wall_ns", "peak_rss_kib", "child_cpu_us")
        }
        for stage in ("prepare", "instantiate_total", "execute_total", "iterations_total"):
            stats = [r["timing_ns"][stage] for r in rows]
            summary[name][stage + "_ns"] = distribution(stats)
            if stage in ("instantiate_total", "execute_total", "iterations_total"):
                summary[name][stage.removesuffix("_total") + "_ns_per_run"] = distribution(
                    [value / options.runs for value in stats]
                )
        summary[name]["fuel"] = {"unit": ENGINE_UNITS[name], "used_per_run": fuel_tallies[name]}
    return {
        "schema_version": 1,
        "platform": {"os": platform.system(), "architecture": platform.machine()},
        "executables": fingerprints,
        "fixture": {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()},
        "signed_arguments": list(map(str, options.arg)),
        "abi": {"parameters": canonical[0], "result": canonical[1]},
        "outcome": canonical[2],
        "rounds": options.rounds, "runs_per_process": options.runs,
        "requested_fuel_per_run_each_in_own_units": options.fuel,
        "linux_address_space_limit_mib_per_child": shared["CAP_MIB"],
        "summary": summary, "samples_in_launch_order": samples,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mini", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--guest", type=Path, required=True)
    parser.add_argument("--arg", action="append", type=int, default=[])
    parser.add_argument("--rounds", type=int, default=15)
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--fuel", type=int, default=100_000)
    parser.add_argument("--timeout", type=int, default=20)
    expected = parser.add_mutually_exclusive_group()
    expected.add_argument("--expect-return", type=int)
    expected.add_argument("--expect-trap", choices=sorted(TRAPS))
    expected.add_argument("--expect-exhaustion", action="store_true")
    parser.add_argument("--output", type=Path, required=True, help="new JSON file; never overwritten")
    options = parser.parse_args()
    if not (
        sys.platform == "linux" and 1 <= options.rounds <= 100 and 1 <= options.runs <= MAX_CALLS
        and 1 <= options.fuel <= MAX_FUEL and options.fuel * options.runs <= MAX_AGGREGATE
        and 1 <= options.timeout <= 120 and len(options.arg) <= 4
        and all(-(1 << 63) <= n < 1 << 63 for n in options.arg)
    ):
        parser.error("invalid host, runs, rounds, typed arguments, fuel, or timeout")
    try:
        need(not options.output.exists(), "use a fresh output file")
        result = compare(options)
        with options.output.open("x", encoding="utf-8", newline="\n") as out:
            json.dump(result, out, indent=2)
            out.write("\n")
    except (BenchmarkError, OSError, ValueError) as error:
        sys.exit(f"comparison failed: {error}")


if __name__ == "__main__":
    main()
