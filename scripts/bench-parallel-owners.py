"""Compare 1/2/4/8 CLI owners serving the same eight jobs in one Linux pool."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import runpy
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
shared = runpy.run_path(str(HERE / "bench-batch.py"))
compare = runpy.run_path(str(HERE / "bench-compare.py"))
Error = shared["BenchmarkError"]
PIN = "554b07fb5e9b1e7a0c26ee19ae5de00220c6fdd026e7d4b301d235c30679b4a3"
GUEST = "177b846fb6a638be19fbdc4e85c9b28ccbdc133c3714f7bef627d0e98a706fa5"
PRLIMIT = ("/usr/bin/prlimit", "--as=134217728", "--")
FUEL = 15_615_749
OUTPUT = b"Above 30 : [33, 37]\n"
NAMES = tuple(f"job_{i}" for i in range(1, 9))
DORMANT = tuple(f"dormant_{i}" for i in range(1, 9))
CAPACITY = {"memory": 80 << 20, "storage": 256 << 10, "cpu": 2000}
MAX_CATALOG = 6 << 20


def need(condition, message):
    if not condition:
        raise Error(message)


def control(exe, env, cwd, timeout, *args):
    rc, out, stderr = shared["invoke"]([*PRLIMIT, exe, *args, "--json"], cwd, env, timeout)
    result = shared["envelope"](out, args[0])
    need(rc == 0 and result["ok"] and not stderr, f"{args[0]} did not complete successfully")
    return result["data"]


def catalog(pool):
    with (pool / "pool.json").open("rb") as handle:
        data = handle.read(MAX_CATALOG + 1)
    need(0 < len(data) <= MAX_CATALOG, "unexpected state size in fixture pool")
    return json.loads(data)


def register(exe, root, guest, timeout):
    root.mkdir()
    pool = root / "pool"
    env = compare["env_for"](root, pool)
    (root / "fixture.py").write_bytes(guest)
    capacity = control(exe, env, root, timeout, "init", "--memory", "80MiB",
                       "--storage", "256KiB", "--cpu", "2core")
    need(capacity == CAPACITY, "did not create the expected shared pool")
    manifest = root / "fixture.toybox"
    for name in (*NAMES, *DORMANT):
        document = (
            f'name = "{name}"\nentry = "fixture.py"\nruntime = "python"\n'
            'memory = "10MiB"\nstorage = "32KiB"\ncpu = "0.25core"\nfuel = 100000000\n'
            'filesystem = "private"\nnetwork = "deny"\n'
        )
        if name in DORMANT:
            document += f'[env]\nCONTROL = "{name}"\n'
        manifest.write_text(document, encoding="utf-8")
        control(exe, env, root, timeout, "create", manifest.name)

    before = catalog(pool)
    need(len(before["rows"]) == 16, "missing active or dormant seed rows")
    need(shared["returns_to_idle"](control(exe, env, root, timeout, "stats"), CAPACITY),
         "template not idle")
    expected = copy.deepcopy(before)
    for row in expected["rows"]:
        name = row["spec"]["name"]
        need(row["state"] == "created" and row["fuel_used"] == 0 and not row["transient"],
             "unexpected seed state")
        if name in NAMES:
            need(row["spec"]["env"] == {}, "active jobs must not inherit LIMIT")
            row.update(state="succeeded", fuel_used=FUEL)
        else:
            need(name in DORMANT and row["spec"]["env"] == {"CONTROL": name}, "bad dormant sentinel")
    return pool, expected


def running(pool):
    state = catalog(pool)
    active = {row["spec"]["name"]: row["spec"]["limits"] for row in state["rows"] if row["state"] == "running"}
    actual = {field: sum(r[field] for r in active.values()) for field in CAPACITY}
    return set(active) == set(NAMES) and actual == CAPACITY


def alive(pid):
    # Don't reap here. A terminated owner keeps its PID until we finish
    # examining /proc and collect the child's report.
    event = os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
    return event is None or event.si_pid == 0


def observed_exit(pid, t0):
    os.waitid(os.P_PID, pid, os.WEXITED | os.WNOWAIT)
    return time.perf_counter_ns() - t0


def totals(pid):
    found = {}
    with Path(f"/proc/{pid}/smaps_rollup").open("rb") as stream:
        for line in stream:
            parts = line.split()
            if len(parts) == 3 and parts[0] in (b"Rss:", b"Pss:") and parts[2] == b"kB":
                found[parts[0]] = int(parts[1])
                if len(found) == 2:
                    return found[b"Rss:"], found[b"Pss:"]
    raise ValueError("missing RSS or PSS totals")


def owners_trial(executable, count, directory, template, timeout, poll_ns):
    seed, expected = template
    pool = directory / "pool"
    shutil.copytree(seed, pool)
    env = compare["env_for"](directory, pool)
    width = len(NAMES) // count
    groups = [NAMES[offset:offset+width] for offset in range(0, len(NAMES), width)]
    procs, exits, starts, samples = [], [], [], []
    dropped = {"missing": 0, "partial": 0, "permission": 0}
    witness = None
    cannot_read = False
    started = time.perf_counter_ns()
    deadline = started + timeout * 1_000_000_000
    with ThreadPoolExecutor(max_workers=count) as monitor:
        try:
            for names in groups:
                starts.append(time.perf_counter_ns() - started)
                proc = subprocess.Popen(
                    [*PRLIMIT, executable, "start", *names, "--json"], cwd=directory, env=env,
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                )
                procs.append(proc)
                exits.append(monitor.submit(observed_exit, proc.pid, started))
            next_poll = time.perf_counter_ns()
            while not all(f.done() for f in exits):
                now = time.perf_counter_ns()
                need(now < deadline, "foreground owner timed out")
                if now < next_poll:
                    time.sleep((next_poll - now) / 1e9)
                    continue
                next_poll = now + poll_ns
                if not all(alive(p.pid) for p in procs):
                    continue
                observed_start = time.perf_counter_ns() - started
                if not running(pool):
                    continue
                if not all(alive(p.pid) for p in procs):
                    continue
                if witness is None:
                    witness = {"start_ns": observed_start, "end_ns": time.perf_counter_ns() - started}
                if cannot_read or len(samples) >= 256:
                    continue
                sample_start = time.perf_counter_ns() - started
                try:
                    values = [totals(p.pid) for p in procs]
                except PermissionError:
                    dropped["permission"] += 1
                    cannot_read = True
                    continue
                except (OSError, ValueError):
                    key = "missing" if all(alive(p.pid) for p in procs) else "partial"
                    dropped[key] += 1
                    continue
                sample_end = time.perf_counter_ns() - started
                if not running(pool) or not all(alive(p.pid) for p in procs):
                    dropped["partial"] += 1
                    continue
                samples.append({
                    "start_ns": sample_start, "end_ns": sample_end, "live_owners": count,
                    "sum_rss_kib": sum(v[0] for v in values), "sum_pss_kib": sum(v[1] for v in values),
                })

            ends = [future.result() for future in exits]
            need(witness is not None, "did not observe all eight jobs running concurrently")
            for proc, names in zip(procs, groups):
                out, stderr = proc.communicate(timeout=2)
                data = shared["envelope"](out, "start")
                need(proc.returncode == 0 and data["ok"] and not stderr, "foreground owner did not finish cleanly")
                report = compare["describe"](data, names, 100_000_000)
                need(all(row == {
                    "fuel": FUEL, "log_sha256": hashlib.sha256(OUTPUT).hexdigest(),
                    "log_bytes": len(OUTPUT),
                } for row in report), "unexpected per-job output or fuel")
        finally:
            # Only owned children. No PID is released while still sampling.
            for proc in procs:
                if proc.returncode is None:
                    if alive(proc.pid):
                        try:
                            os.kill(proc.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                    proc.communicate(timeout=3)

    need(shared["returns_to_idle"](control(executable, env, directory, timeout, "stats"), CAPACITY),
         "shared reservations remain after completion")
    need(catalog(pool) == expected, "unexpected persistent state or dormant spec change")
    for name in NAMES:
        with (pool / f"box-{name.encode('ascii').hex()}.log").open("rb") as handle:
            need(handle.read(len(OUTPUT) + 1) == OUTPUT, "incorrect stored guest log")
    return {
        "owners": count, "jobs_per_owner": width, "total_wall_ns": max(ends),
        "owner_launch_offsets_ns": starts, "owner_exit_offsets_ns": ends,
        "all_eight_running_observation": witness,
        "complete_memory_samples": len(samples), "discarded_memory_samples": dropped,
        "memory_timing": samples,
        "max_observed_sum_pss_kib": max((row["sum_pss_kib"] for row in samples), default=None),
        "max_observed_sum_rss_kib": max((row["sum_rss_kib"] for row in samples), default=None),
    }


def distribution(values):
    sorted_values = sorted(values)
    return {
        "min": sorted_values[0], "median": statistics.median(sorted_values),
        "p95_nearest_rank": sorted_values[math.ceil(len(sorted_values)*0.95)-1], "max": sorted_values[-1],
    }


def run(args):
    exe = compare["regular"](args.binary)
    digest = shared["sha256"](exe)
    need(digest == PIN, "verified shared-pool CLI hash mismatch")
    fixture = (HERE.parent / "examples/python/main.py").read_bytes()
    need(hashlib.sha256(fixture).hexdigest() == GUEST, "verified Python fixture hash mismatch")
    rows = []
    with tempfile.TemporaryDirectory(prefix="toyboxes-owner-pressure-") as tmp:
        work = Path(tmp).resolve()
        template = register(exe, work / "seed", fixture, args.timeout)
        cases = (1, 2, 4, 8)
        for n in range(args.rounds):
            rotate = n % len(cases)
            order = cases[rotate:] + cases[:rotate]
            if (n // len(cases)) % 2:
                order = tuple(reversed(order))
            for launch, owners in enumerate(order, 1):
                with tempfile.TemporaryDirectory(prefix="trial-", dir=work) as trial:
                    row = owners_trial(exe, owners, Path(trial), template, args.timeout, args.poll_ms * 1_000_000)
                rows.append({"round": n+1, "launch": launch, **row})
    need(shared["sha256"](exe) == PIN, "binary changed during observation")
    summary = {}
    for count in cases:
        group = [row for row in rows if row["owners"] == count]
        sampled = [row for row in group if row["complete_memory_samples"]]
        summary[str(count)] = {
            "trials": len(group),
            "trials_with_complete_memory_samples": len(sampled),
            "complete_memory_samples_by_trial": [row["complete_memory_samples"] for row in group],
            "total_wall_ns": distribution([row["total_wall_ns"] for row in group]),
            **{key: distribution([row[key] for row in group]) if len(sampled) == len(group) else None
               for key in ("max_observed_sum_pss_kib", "max_observed_sum_rss_kib")},
        }
    return {
        "schema_version": 1, "platform": {"system": platform.system(), "architecture": platform.machine()},
        "binary_sha256": digest, "binary_bytes": exe.stat().st_size, "guest_sha256": GUEST,
        "guest_stdout_sha256": hashlib.sha256(OUTPUT).hexdigest(), "fuel_per_guest": FUEL,
        "shared_pool_capacity": CAPACITY, "active_registrations": 8, "dormant_registrations": 8,
        "rlimit_as_mib_per_owned_process": 128,
        "sampling_period_ms": args.poll_ms, "measurement_is_nonatomic": True, "attempts_per_topology": args.rounds,
        "smoke_only": args.rounds < 15,
        "all_outputs_persisted_and_shared_pool_released": True,
        "summary": summary, "trials_in_launch_order": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=16)
    parser.add_argument("--poll-ms", type=int, default=20)
    parser.add_argument("--timeout", type=int, default=20)
    options = parser.parse_args()
    if sys.platform != "linux" or os.geteuid() == 0 or not (
        1 <= options.rounds <= 60 and 5 <= options.poll_ms <= 100 and 1 <= options.timeout <= 120
    ):
        parser.error("requires unprivileged Linux, bounded rounds, polling and timeout")
    try:
        need(not options.output.exists(), "choose a fresh output path")
        result = run(options)
        with options.output.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(result, stream, indent=2)
            stream.write("\n")
    except (Error, OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        sys.exit(f"parallel-owner benchmark failed: {error}")


if __name__ == "__main__":
    main()
