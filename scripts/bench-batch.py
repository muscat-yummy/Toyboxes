"""Measure fresh CLI-managed batches on Linux with a 128 MiB address-space cap."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
MIB = 1 << 20
KIB = 1 << 10
CAP_MIB = 128
JOBS = (1, 2, 4)


class BenchmarkError(Exception):
    pass


def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(128 * KIB), b""):
            h.update(block)
    return h.hexdigest()


def invoke(args, directory, env, timeout):
    """Use a private process group: the RSS launcher forks the CLI."""
    with subprocess.Popen(
        args, cwd=directory, env=env, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, start_new_session=True,
    ) as proc:
        try:
            out, err = proc.communicate(timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as error:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.communicate()
            if isinstance(error, KeyboardInterrupt):
                raise
            raise BenchmarkError(f"command exceeded {timeout}s") from error
        return proc.returncode, out, err


def envelope(output, action):
    try:
        response = json.loads(output)
    except (UnicodeError, ValueError) as error:
        raise BenchmarkError(f"{action} did not return a CLI JSON response") from error
    if not isinstance(response, dict) or type(response.get("ok")) is not bool:
        raise BenchmarkError(f"{action} did not return a CLI JSON envelope")
    return response


def failure_label(response):
    error = response.get("error")
    code = error.get("code") if isinstance(error, dict) else None
    return repr(code) if isinstance(code, str) else "unknown error"


def cli(binary, args, directory, env, timeout, helper=None):
    action = args[0]
    argv = [binary, *args, "--json"]
    rc, out, _ = invoke([helper, *argv] if helper else argv, directory, env, timeout)
    response = envelope(out, action)
    if rc != 0 or response["ok"] is not True:
        raise BenchmarkError(f"{action} exited {rc}: {failure_label(response)}")
    return response.get("data")


def core_string(millicores):
    return f"{millicores // 1000}.{millicores % 1000:03d}core"


def register(binary, directory, env, options, count, guest_name, helper=None):
    memory = options.memory_mib * MIB
    storage = options.storage_kib * KIB
    cpu = options.cpu_millicores
    result = cli(
        binary,
        ["init", "--memory", f"{count * memory}B", "--storage", f"{count * storage}B",
         "--cpu", core_string(count * cpu)],
        directory, env, options.timeout, helper,
    )
    expected = {"memory": count * memory, "storage": count * storage, "cpu": count * cpu}
    if result != expected:
        raise BenchmarkError(f"init did not reserve the requested pool dimensions for {count} jobs")

    names = [f"batch_{i + 1}" for i in range(count)]
    for name in names:
        manifest = directory / f"{name}.toybox"
        manifest.write_text(
            f'name = "{name}"\nentry = "{guest_name}"\nmemory = "{memory}B"\n'
            f'storage = "{storage}B"\ncpu = "{core_string(cpu)}"\nfuel = {options.fuel}\n'
            'filesystem = "private"\nnetwork = "deny"\n',
            encoding="utf-8",
        )
        cli(binary, ["create", manifest.name], directory, env, options.timeout, helper)
    return names, expected


def returns_to_idle(stats, expected):
    return (
        isinstance(stats, dict) and stats.get("capacity") == expected
        and stats.get("running") == 0
        and stats.get("used") == {"memory": 0, "storage": 0, "cpu": 0}
    )


def run_batch(binary, helper, directory, env, options, guest_name, count):
    names, capacity = register(binary, directory, env, options, count, guest_name)
    start = time.perf_counter_ns()
    rc, out, err = invoke(
        [helper, binary, "start", *names, "--json"], directory, env, options.timeout,
    )
    elapsed = (time.perf_counter_ns() - start) / 1e6
    # Verify reclamation even if a guest reported a failure.
    stats = cli(binary, ["stats"], directory, env, options.timeout)
    if not returns_to_idle(stats, capacity):
        raise BenchmarkError(f"pool did not return to idle after running {count} jobs")
    response = envelope(out, "start")
    if rc != 0 or response["ok"] is not True:
        raise BenchmarkError(f"{count}-job batch exited {rc}: {failure_label(response)}")
    reports = response.get("data")
    if not isinstance(reports, list) or len(reports) != count:
        raise BenchmarkError(f"expected {count} successful job reports")

    fuel_by_name = {}
    for report in reports:
        if not isinstance(report, dict):
            raise BenchmarkError("invalid completed job report")
        name, fuel = report.get("name"), report.get("fuel_used")
        if (
            not isinstance(name, str) or name not in names or name in fuel_by_name
            or "error" not in report or report["error"] is not None
            or type(fuel) is not int or not 0 <= fuel <= options.fuel
        ):
            raise BenchmarkError("expected one successful, metered report per registered job")
        fuel_by_name[name] = fuel

    rss = re.findall(rb"^maxrss_kib=(\d+)$", err, re.MULTILINE)
    if len(rss) != 1 or int(rss[0]) < 1:
        raise BenchmarkError("RSS helper did not report a positive Linux wait4 maximum RSS")
    return {
        "jobs": count,
        "elapsed_ms": round(elapsed, 3),
        "process_peak_rss_kib": int(rss[0]),
        "fuel_per_report": [fuel_by_name[name] for name in names],
        "total_fuel": sum(fuel_by_name.values()),
        "pool_released": True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=ROOT / "target" / "release" / "toyboxes")
    parser.add_argument("--guest", type=Path, default=ROOT / "examples" / "python" / "main.py")
    parser.add_argument("--rss-helper", type=Path, help="bench-rss built from this tree (default: build with CC)")
    parser.add_argument("--memory-mib", type=int, default=32, help="logical memory envelope per box")
    parser.add_argument("--storage-kib", type=int, default=32, help="private payload quota per box")
    parser.add_argument("--cpu-millicores", type=int, default=250, help="nominal scheduler share per box")
    parser.add_argument("--fuel", type=int, default=100_000_000, help="lifetime fuel budget per box")
    parser.add_argument("--timeout", type=int, default=30, help="limit in seconds for each child command")
    opts = parser.parse_args()
    if sys.platform != "linux":
        parser.error("the batch benchmark requires Linux")
    if not (
        1 <= opts.memory_mib <= 1024 and 0 <= opts.storage_kib <= 1024 * 1024
        and 1 <= opts.cpu_millicores <= 1000 and 1 <= opts.fuel <= (1 << 64) - 1
        and opts.timeout > 0
    ):
        parser.error("invalid memory, storage, CPU, fuel, or timeout configuration")

    try:
        binary = opts.binary.resolve(strict=True)
        guest = opts.guest.resolve(strict=True)
        limit = {".py": MIB, ".wasm": 2 * MIB}.get(guest.suffix)
        if limit is None or not guest.is_file():
            raise BenchmarkError("guest must be a regular .wasm or .py file")
        if not binary.is_file():
            raise BenchmarkError("CLI binary must be a regular file")
        with guest.open("rb") as stream:
            guest_bytes = stream.read(limit + 1)
        if len(guest_bytes) > limit:
            raise BenchmarkError(f"guest exceeds its {limit}-byte input limit")

        env = dict(os.environ)
        env.pop("TOYBOXES_PYTHON", None)
        build_id = sha256(binary)
        guest_name = "guest" + guest.suffix
        with tempfile.TemporaryDirectory(prefix="toyboxes-bench-batch-") as scratch:
            directory = Path(scratch)
            if opts.rss_helper is None:
                helper = directory / "bench-rss"
                cc = shlex.split(env.get("CC", "cc"))
                if not cc:
                    raise BenchmarkError("CC does not name a C compiler")
                rc, _, err = invoke(
                    [*cc, "-std=c11", "-Os", ROOT / "scripts" / "bench-rss.c", "-o", helper],
                    directory, env, opts.timeout,
                )
                if rc != 0:
                    raise BenchmarkError(f"building bench-rss failed: {err[:1024]!r}")
            else:
                helper = opts.rss_helper.resolve(strict=True)
                if not helper.is_file():
                    raise BenchmarkError("RSS helper must be a regular file")

            rows = []
            for count in JOBS:
                trial = directory / str(count)
                trial.mkdir()
                (trial / guest_name).write_bytes(guest_bytes)
                trial_env = dict(env, TOYBOXES_HOME=str(trial / "pool"))
                rows.append(run_batch(binary, helper, trial, trial_env, opts, guest_name, count))
        print(json.dumps({
            "system": f"{platform.system()} {platform.machine()}",
            "binary_bytes": binary.stat().st_size,
            "binary_sha256": build_id,
            "guest": guest.name,
            "guest_sha256": hashlib.sha256(guest_bytes).hexdigest(),
            "address_space_limit_mib": CAP_MIB,
            "memory_mib_per_box": opts.memory_mib,
            "storage_kib_per_box": opts.storage_kib,
            "cpu_millicores_per_box": opts.cpu_millicores,
            "fuel_budget_per_box": opts.fuel,
            "batches": rows,
        }, indent=2))
    except (BenchmarkError, OSError, ValueError) as error:
        sys.exit(f"benchmark failed: {error}")


if __name__ == "__main__":
    main()
