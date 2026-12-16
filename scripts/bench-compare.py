"""Compare two trusted Linux ToyBoxes builds on identical finite guests."""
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
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
shared = runpy.run_path(str(HERE / "bench-batch.py"))
smoke = runpy.run_path(str(HERE / "smoke-package.py"))
cli = shared["cli"]
register = shared["register"]
envelope = shared["envelope"]
invoke = shared["invoke"]
core_string = shared["core_string"]
idle = shared["returns_to_idle"]
sha256 = shared["sha256"]
BenchmarkError = shared["BenchmarkError"]

MIB = 1 << 20
KIB = 1 << 10
COUNTS = (1, 2, 4, 8)


def obs_ns(start):
    return round((time.perf_counter_ns() - start) / 1e6, 3)


def regular(path):
    path = path.resolve(strict=True)
    if not path.is_file():
        raise BenchmarkError("expected regular files as input")
    return path


def fixture(path):
    path = regular(path)
    bounds = {".wasm": 2 * MIB, ".py": MIB}
    if path.suffix not in bounds:
        raise BenchmarkError("expected .wasm or .py fixture")
    with path.open("rb") as stream:
        data = stream.read(bounds[path.suffix] + 1)
    if len(data) > bounds[path.suffix]:
        raise BenchmarkError("fixture exceeds current CLI input limit")
    return data, path.suffix


def env_for(scratch, pool):
    home = scratch / "home"
    empty = scratch / "empty-path"
    for directory in (home, empty):
        directory.mkdir(exist_ok=True)
    return {
        "PATH": str(empty),
        "HOME": str(home),
        "TMPDIR": str(scratch),
        "TOYBOXES_HOME": str(pool),
        "LC_ALL": "C",
    }


def describe(response, names, budget):
    rows = response.get("data")
    if not isinstance(rows, list) or len(rows) != len(names):
        raise BenchmarkError("wrong number of guest reports")
    described = {}
    for row in rows:
        if not isinstance(row, dict):
            raise BenchmarkError("invalid guest report")
        name, fuel, log = row.get("name"), row.get("fuel_used"), row.get("logs")
        if (
            not isinstance(name, str) or name not in names or name in described
            or type(fuel) is not int or not 0 <= fuel <= budget or not isinstance(log, str)
            or "error" not in row or row["error"] is not None
        ):
            raise BenchmarkError("unexpected guest report")
        encoded = log.encode("utf-8")
        described[name] = {
            "fuel": fuel,
            "log_sha256": hashlib.sha256(encoded).hexdigest(),
            "log_bytes": len(encoded),
        }
    return [described[name] for name in names]


def number(stderr, key):
    values = re.findall(rb"^" + key + rb"=(\d+)$", stderr, re.MULTILINE)
    return int(values[0]) if len(values) == 1 else None


def trial(binary, helper, path, opts, guest, suffix, action, count, python_pack):
    path.mkdir()
    pool = path / "pool"
    env = env_for(path, pool)
    if python_pack is not None:
        env["TOYBOXES_PYTHON"] = str(python_pack)
    guest_name = "input" + suffix
    (path / guest_name).write_bytes(guest)
    row = {"action": action, "jobs": count, "ok": False}
    stage = "setup"
    started = time.perf_counter_ns()
    try:
        if action == "start":
            names, capacity = register(binary, path, env, opts, count, guest_name, helper)
            args = ["start", *names]
        else:
            names = ["run"]
            capacity = None
            args = [
                "run", guest_name, "--memory", f"{opts.memory_mib}MiB",
                "--storage", f"{opts.storage_kib}KiB",
                "--cpu", core_string(opts.cpu_millicores), "--fuel", str(opts.fuel),
            ]
        row["setup_cli_wall_ms"] = obs_ns(started)

        stage = action
        started = time.perf_counter_ns()
        status, out, err = invoke([helper, binary, *args, "--json"], path, env, opts.timeout)
        row["command_wall_ms"] = obs_ns(started)
        row["process_peak_rss_kib"] = number(err, b"maxrss_kib")
        row["child_cpu_us"] = number(err, b"child_cpu_us")
        # Reclamation matters even when the actual guest fails.
        stage = "reclaim"
        started = time.perf_counter_ns()
        if capacity is None:
            row["no_state_created"] = not pool.exists()
            if not row["no_state_created"]:
                raise BenchmarkError("one-shot command created a pool")
        else:
            row["pool_released"] = idle(cli(binary, ["stats"], path, env, opts.timeout, helper), capacity)
            if not row["pool_released"]:
                raise BenchmarkError("pool did not return to idle")
        row["verification_wall_ms"] = obs_ns(started)

        stage = action
        row["exit_code"] = status
        result = envelope(out, action)
        if status != 0 or result["ok"] is not True:
            error = result.get("error")
            code = error.get("code") if isinstance(error, dict) else None
            if isinstance(code, str) and re.fullmatch(r"E_[A-Z_0-9]{1,40}", code):
                row["error_code"] = code
            return {**row, "failed_stage": stage}
        if row["child_cpu_us"] is None or not row["process_peak_rss_kib"]:
            raise BenchmarkError("no usable wait4 measurement")
        if any(not re.fullmatch(rb"(maxrss_kib|child_cpu_us)=\d+", line) for line in err.splitlines()):
            raise BenchmarkError("unexpected CLI stderr")
        row["reports"] = describe(result, names, opts.fuel)
        row["ok"] = True
        return row
    except BenchmarkError:
        # Avoid raw interpreter logs, CLI output or paths in public JSON.
        return {**row, "failed_stage": stage}


def lifecycle(binary, helper, directory, timeout):
    """Independent behavior gate, not timed with the measured cases."""
    stop_case = directory / "stop"
    stop_case.mkdir(parents=True)
    env = env_for(stop_case, stop_case / "pool")
    stage = "selective_stop"
    try:
        def stop_command(*args):
            return cli(binary, args, stop_case, env, timeout, helper)
        stop_command("init", "--memory", "16MiB", "--storage", "0B", "--cpu", "0.002core")
        smoke["smoke_stop"](stop_command, binary, ROOT / "examples", stop_case, env, smoke["linux_child_limit"](128))
        stage = "restart"
        restart_case = directory / "restart"
        restart_case.mkdir()
        env = env_for(restart_case, restart_case / "pool")

        def restart_command(*args):
            return cli(binary, args, restart_case, env, timeout, helper)
        capacity = restart_command("init")
        restart_command("create", ROOT / "examples/hello.toybox")
        before = restart_command("start", "hello")
        after = restart_command("restart", "hello")
        template = {"name": "hello", "logs": "Hello, ToyBoxes!\n", "error": None}
        if (
            not isinstance(before, list) or len(before) != 1 or before != after
            or not isinstance(after[0], dict)
            or any(after[0].get(k) != v for k, v in template.items())
            or not idle(restart_command("stats"), capacity)
        ):
            raise BenchmarkError("restart did not produce a fresh, released run")
        restart_command("remove", "hello")
        if restart_command("list") != []:
            raise BenchmarkError("restart gate left a registration")
        return {"passed": True, "selective_stop": True, "restart_fuel": after[0]["fuel_used"]}
    except (BenchmarkError, ValueError, OSError, KeyError, TypeError, subprocess.TimeoutExpired):
        return {"passed": False, "failed_stage": stage}


def summarize(samples):
    summary = []
    for action, jobs in (("run", 1), *(("start", n) for n in COUNTS)):
        for build in ("baseline", "candidate"):
            rows = [r for r in samples if (r["action"], r["jobs"], r["build"]) == (action, jobs, build)]
            result = {
                "action": action, "jobs": jobs, "build": build,
                "samples": len(rows), "successful": sum(r["ok"] for r in rows),
            }
            if rows and all(r["ok"] for r in rows):
                times = sorted(r["command_wall_ms"] for r in rows)
                result.update(
                    median_wall_ms=round(statistics.median(times), 3),
                    p95_wall_ms=times[math.ceil(0.95 * len(times)) - 1],
                    median_child_cpu_us=statistics.median(r["child_cpu_us"] for r in rows),
                    median_peak_rss_kib=statistics.median(r["process_peak_rss_kib"] for r in rows),
                    max_peak_rss_kib=max(r["process_peak_rss_kib"] for r in rows),
                )
            summary.append(result)
    return summary


def run(options):
    builds = {name: regular(getattr(options, name)) for name in ("baseline", "candidate")}
    stamps = {
        name: {"sha256": sha256(path), "bytes": path.stat().st_size}
        for name, path in builds.items()
    }
    guest, suffix = fixture(options.guest)
    pack_bytes = None
    pack_identity = None
    if options.python_pack is not None:
        pack_bytes, pack_suffix = fixture(options.python_pack)
        if suffix != ".py" or pack_suffix != ".wasm" or not pack_bytes.startswith(b"\0asm\1\0\0\0"):
            raise BenchmarkError("--python-pack requires a Python script and a trusted core Wasm pack")
        pack_identity = {
            "bytes": len(pack_bytes), "sha256": hashlib.sha256(pack_bytes).hexdigest(),
        }
    samples = []
    all_succeeded = log_parity = fuel_parity = True
    with tempfile.TemporaryDirectory(prefix="toyboxes-bench-compare-") as tmp:
        directory = Path(tmp).resolve()
        helper = directory / "bench-rss"
        pack_path = None
        if pack_bytes is not None:
            pack_path = directory / "trusted-interpreter.wasm"
            pack_path.write_bytes(pack_bytes)
        cc = shlex.split(os.environ.get("CC", "cc"))
        if not cc:
            raise BenchmarkError("CC is empty")
        rc, _, _ = invoke(
            [*cc, "-std=c11", "-Os", HERE / "bench-rss.c", "-o", helper],
            directory, dict(os.environ), options.timeout,
        )
        if rc != 0:
            raise BenchmarkError("could not build Linux RSS/CPU launcher")
        for repeat in range(options.rounds):
            for i, (action, count) in enumerate((("run", 1), *(("start", n) for n in COUNTS))):
                pair = {}
                order = tuple(builds) if (repeat + i) % 2 == 0 else tuple(reversed(builds))
                for name in order:
                    where = directory / f"{repeat}-{action}-{count}-{name}"
                    row = trial(builds[name], helper, where, options, guest, suffix, action, count, pack_path)
                    samples.append({**row, "round": repeat + 1, "build": name, "order": len(pair) + 1})
                    pair[name] = row
                a, b = pair["baseline"], pair["candidate"]
                passed = a["ok"] and b["ok"]
                all_succeeded &= passed
                if passed:
                    log_parity &= all(
                        (ar["log_sha256"], ar["log_bytes"]) == (br["log_sha256"], br["log_bytes"])
                        for ar, br in zip(a["reports"], b["reports"])
                    )
                    fuel_parity &= [g["fuel"] for g in a["reports"]] == [g["fuel"] for g in b["reports"]]

        checks = {
            name: lifecycle(path, helper, directory / f"check-{name}", options.timeout)
            for name, path in builds.items()
        }
    if any(sha256(path) != stamps[name]["sha256"] for name, path in builds.items()):
        raise BenchmarkError("binary changed while benchmarking")
    return {
        "schema_version": 1,
        "platform": {"os": platform.system(), "architecture": platform.machine()},
        "builds": stamps,
        "identical_binaries": stamps["baseline"]["sha256"] == stamps["candidate"]["sha256"],
        "guest": {"format": suffix[1:], "bytes": len(guest), "sha256": hashlib.sha256(guest).hexdigest()},
        "explicit_python_pack": pack_identity,
        "address_space_limit_mib_per_child": 128,
        "limits_per_box": {
            "memory_bytes": options.memory_mib * MIB, "storage_bytes": options.storage_kib * KIB,
            "millicores": options.cpu_millicores, "fuel": options.fuel,
        },
        "separate_lifecycle_checks": checks,
        "all_trials_succeeded": all_succeeded,
        "same_successful_logs": all_succeeded and log_parity,
        "same_successful_fuel": all_succeeded and fuel_parity,
        "same_successful_logs_and_fuel": all_succeeded and log_parity and fuel_parity,
        "lifecycle_gate_passed": checks["baseline"] == checks["candidate"] and checks["baseline"]["passed"],
        "summary": summarize(samples),
        "samples_in_launch_order": samples,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--guest", type=Path, default=ROOT / "examples/python/main.py")
    parser.add_argument("--python-pack", type=Path, help="explicit trusted local Python Wasm pack; test-only control")
    parser.add_argument("--require-parity", action="store_true",
                        help="write measurements but exit nonzero on workload, parity, or lifecycle failure")
    parser.add_argument("--output", required=True, type=Path, help="new JSON output; never overwritten")
    parser.add_argument("--rounds", type=int, default=7)
    parser.add_argument("--memory-mib", type=int, default=10)
    parser.add_argument("--storage-kib", type=int, default=32)
    parser.add_argument("--cpu-millicores", type=int, default=250)
    parser.add_argument("--fuel", type=int, default=100_000_000)
    parser.add_argument("--timeout", type=int, default=20)
    opts = parser.parse_args()
    if sys.platform != "linux":
        parser.error("requires Linux wait4 and RLIMIT_AS")
    if not (
        1 <= opts.rounds <= 25 and 1 <= opts.memory_mib <= 16 and 0 <= opts.storage_kib <= 1024
        and 1 <= opts.cpu_millicores <= 1000 and 1 <= opts.fuel <= (1 << 63) - 1
        and 5 <= opts.timeout <= 120
    ):
        parser.error("invalid rounds, memory, storage, CPU, fuel or command timeout")
    try:
        if opts.output.exists():
            raise BenchmarkError("use a fresh output path")
        result = run(opts)
        with opts.output.open("x", encoding="utf-8", newline="\n") as dest:
            json.dump(result, dest, indent=2)
            dest.write("\n")
        if opts.require_parity and not (result["same_successful_logs_and_fuel"] and result["lifecycle_gate_passed"]):
            sys.exit("comparison recorded but did not pass the parity gate")
    except (BenchmarkError, OSError, ValueError) as error:
        sys.exit(f"comparison failed: {error}")


if __name__ == "__main__":
    main()
