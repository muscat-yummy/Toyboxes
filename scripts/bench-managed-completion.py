"""Pair fresh managed completions on one pinned fixture and a fresh Linux pool."""
import argparse
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import runpy
import shlex
import shutil
import statistics
import sys
import tempfile
import time
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
shared = runpy.run_path(str(HERE / "bench-batch.py"))
compare = runpy.run_path(str(HERE / "bench-compare.py"))
BASE = "9c2ab30371a35d066c3d8f4791ff84e50df40ae8ceef1c1f1fb63f4ca9334b48"
GUEST = "a62bd9bea6a738f741876f9ef579574e5d63cdcc82ae638a84e4b494e9e0eba5"
HELLO = b"Hello, ToyBoxes!\n"
CASES = {"small1": (1, 0), "small4": (4, 0), "small8": (8, 0), "dense8": (8, 56)}
FUEL = 100_000
OBSERVED_FUEL = 70
DORMANT_KEYS = 4
VALUE_BYTES = 3000
MAX_CATALOG = 6 << 20
Error = shared["BenchmarkError"]
cli, invoke, sha256 = (shared[name] for name in ("cli", "invoke", "sha256"))


def need(condition, message):
    if not condition:
        raise Error(message)


def read_catalog(pool):
    with (pool / "pool.json").open("rb") as handle:
        data = handle.read(MAX_CATALOG + 1)
    need(0 < len(data) <= MAX_CATALOG, "unexpected catalog size")
    record = json.loads(data)
    need(isinstance(record, dict) and isinstance(record.get("rows"), list), "unexpected catalog shape")
    return record, len(data)


def prepare(sample, base, helper, guest, jobs, inactive, timeout):
    sample.mkdir()
    pool = sample / "pool"
    env = compare["env_for"](sample, pool)
    (sample / "input.wasm").write_bytes(guest)
    opts = SimpleNamespace(memory_mib=8, storage_kib=0, cpu_millicores=250, fuel=FUEL, timeout=timeout)
    names, capacity = shared["register"](base, sample, env, opts, jobs, "input.wasm", helper)
    cold = set()
    for idx in range(1, inactive + 1):
        name = f"inactive_{idx:02d}"
        cold.add(name)
        manifest = sample / "inactive.toybox"
        fields = [
            f'name = "{name}"', 'entry = "input.wasm"', 'memory = "8MiB"',
            'storage = "0B"', 'cpu = "0.25core"', f'fuel = {FUEL}',
            'filesystem = "private"', 'network = "deny"', "[env]",
            *[f'FIXTURE_{i} = "{chr(65+i) * VALUE_BYTES}"' for i in range(DORMANT_KEYS)],
        ]
        manifest.write_text("\n".join(fields) + "\n", encoding="utf-8")
        cli(base, ["create", manifest.name], sample, env, timeout, helper)
    before, catalog_bytes = read_catalog(pool)
    need(len(before["rows"]) == jobs + inactive, "bad catalog seed size")
    need(shared["returns_to_idle"](cli(base, ["stats"], sample, env, timeout, helper), capacity),
         "seed is not idle")
    expected = copy.deepcopy(before)
    seen_cold = set()
    for row in expected["rows"]:
        spec = row["spec"]
        name = spec["name"]
        need(row["state"] == "created" and row["error"] is None and not row["transient"],
             "seed is not newly registered")
        if name in names:
            row.update(state="succeeded", fuel_used=OBSERVED_FUEL)
        else:
            need(name in cold, "unexpected inactive registration")
            need(spec["env"] == {f"FIXTURE_{i}": chr(65+i) * VALUE_BYTES for i in range(DORMANT_KEYS)},
                 "unexpected inactive environment")
            seen_cold.add(name)
    need(seen_cold == cold, "missing inactive registration")
    return pool, names, capacity, expected, catalog_bytes


def sample(binary, helper, path, template, timeout):
    pool, names, capacity, expected, _ = template
    new_pool = path / "pool"
    env = compare["env_for"](path, new_pool)
    # Distinct inodes, same filesystem and initial catalog bytes. A seed
    # always has zero active jobs and no operand/module caches to share.
    shutil.copytree(pool, new_pool)
    t0 = time.perf_counter_ns()
    rc, stdout, stderr = invoke(
        [helper, binary, "start", *names, "--json"], path, env, timeout,
    )
    wall_ns = time.perf_counter_ns() - t0
    data = shared["envelope"](stdout, "start")
    need(rc == 0 and data["ok"], "foreground start did not succeed")
    reports = compare["describe"](data, names, FUEL)
    need(all(row == {
        "fuel": OBSERVED_FUEL, "log_sha256": hashlib.sha256(HELLO).hexdigest(),
        "log_bytes": len(HELLO),
    } for row in reports), "unexpected report output or fuel")
    stats = cli(binary, ["stats"], path, env, timeout, helper)
    need(shared["returns_to_idle"](stats, capacity), "reservations remain after completion")
    actual, _ = read_catalog(new_pool)
    need(actual == expected, "durable state changed beyond expected completions")
    for name in names:
        log = new_pool / f"box-{name.encode('ascii').hex()}.log"
        with log.open("rb") as handle:
            need(handle.read(len(HELLO) + 1) == HELLO, "incorrect persisted guest log")
    need(not list(new_pool.glob("*.pending")), "left a pending file after successful completion")
    rss = compare["number"](stderr, b"maxrss_kib")
    cpu = compare["number"](stderr, b"child_cpu_us")
    need(rss is not None and rss > 0 and cpu is not None, "no wait4 measurements")
    need(all(re.fullmatch(rb"(maxrss_kib|child_cpu_us)=\d+", line) for line in stderr.splitlines()),
         "unexpected diagnostics")
    return {"command_wall_ns": wall_ns, "peak_rss_kib": rss, "child_cpu_us": cpu}


def distribution(values):
    ordered = sorted(values)
    return {
        "min": ordered[0], "median": statistics.median(ordered),
        "p95_nearest_rank": ordered[math.ceil(len(ordered) * 0.95) - 1], "max": ordered[-1],
    }


def benchmark(args):
    paths = {k: compare["regular"](getattr(args, k)) for k in ("baseline", "candidate")}
    builds = {k: {"sha256": sha256(p), "bytes": p.stat().st_size} for k, p in paths.items()}
    need(builds["baseline"]["sha256"] == BASE, "baseline does not match the pinned release")
    guest = (ROOT / "examples/hello.wasm").read_bytes()
    need(hashlib.sha256(guest).hexdigest() == GUEST, "hello fixture digest mismatch")
    cases = dict.fromkeys(args.case or CASES)
    rows, profiles = [], {}
    with tempfile.TemporaryDirectory(prefix="toyboxes-completion-") as tmp:
        work = Path(tmp).resolve()
        helper = work / "bench-rss"
        cc = shlex.split(os.environ.get("CC", "cc"))
        need(bool(cc), "CC must name a build-time compiler")
        rc, _, _ = invoke([*cc, "-std=c11", "-Os", HERE / "bench-rss.c", "-o", helper],
                          work, dict(os.environ), args.timeout)
        need(rc == 0, "failed to build the existing wait4 launcher")
        lifecycle = {
            name: compare["lifecycle"](path, helper, work / f"lifecycle-{name}", args.timeout)
            for name, path in paths.items()
        }
        need(lifecycle["baseline"] == lifecycle["candidate"] and lifecycle["baseline"]["passed"],
             "separate stop/restart gate did not pass both builds")
        templates = {}
        for case in cases:
            jobs, inactive = CASES[case]
            templates[case] = prepare(work / case, paths["baseline"], helper, guest, jobs, inactive, args.timeout)
            profiles[case] = {
                "scheduled": jobs, "inactive": inactive, "catalog_rows": jobs + inactive,
                "seed_catalog_bytes": templates[case][4],
            }
        for n in range(args.rounds):
            for index, case in enumerate(cases):
                order = tuple(paths) if (n + index) % 2 == 0 else tuple(reversed(paths))
                for launch, key in enumerate(order, 1):
                    with tempfile.TemporaryDirectory(prefix="trial-", dir=work) as trial:
                        row = sample(paths[key], helper, Path(trial), templates[case], args.timeout)
                    rows.append({"case": case, "pair": n+1, "launch": launch, "build": key, **row})
    need(all(sha256(p) == builds[k]["sha256"] for k, p in paths.items()), "binary changed during run")
    summary = {case: {build: {
        measure: distribution([r[measure] for r in rows if r["case"] == case and r["build"] == build])
        for measure in ("command_wall_ns", "child_cpu_us", "peak_rss_kib")
    } for build in paths} for case in cases}
    return {
        "schema_version": 1,
        "platform": {"system": platform.system(), "architecture": platform.machine()},
        "builds": builds,
        "pairs_per_case": args.rounds,
        "smoke_only": args.rounds < 21 or builds["baseline"]["sha256"] == builds["candidate"]["sha256"],
        "configuration": profiles,
        "separate_lifecycle_checks": lifecycle,
        "rlimit_as_mib_per_child": shared["CAP_MIB"],
        "logical_memory_mib_per_scheduled_box": 8,
        "inactive_env_keys": DORMANT_KEYS,
        "inactive_value_bytes": VALUE_BYTES,
        "guest_sha256": GUEST,
        "guest_log_sha256": hashlib.sha256(HELLO).hexdigest(),
        "guest_fuel_used": OBSERVED_FUEL,
        "all_outcomes_persisted_and_idle": True,
        "summary": summary,
        "samples_in_launch_order": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="new JSON file")
    parser.add_argument("--rounds", type=int, default=21)
    parser.add_argument("--case", choices=tuple(CASES), action="append")
    parser.add_argument("--timeout", type=int, default=20)
    args = parser.parse_args()
    if sys.platform != "linux" or not (1 <= args.rounds <= 100 and 1 <= args.timeout <= 120):
        parser.error("requires Linux and bounded rounds/timeout")
    try:
        need(not args.output.exists(), "choose a fresh output path")
        result = benchmark(args)
        with args.output.open("x", encoding="utf-8", newline="\n") as out:
            json.dump(result, out, indent=2)
            out.write("\n")
    except (OSError, ValueError, KeyError, TypeError, Error) as error:
        sys.exit(f"completion benchmark failed: {error}")


if __name__ == "__main__":
    main()
