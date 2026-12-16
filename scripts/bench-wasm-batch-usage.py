#!/usr/bin/env python3
"""Compare two normal foreground ToyBoxes workflows on one fixed mixed batch.

Both arms run the same eight jobs through the same pinned stock CLI. This
measures complete elapsed command paths, including process startup, the
per-child address-space setup and exit, not engine stages or CPU/RSS.
"""
# SPDX-License-Identifier: MIT

import argparse
from fractions import Fraction
from hashlib import sha256
import json
from math import ceil
import os
from pathlib import Path
import platform
import resource
from shutil import copytree
import stat
from statistics import median
import subprocess
import tempfile
from time import monotonic_ns

ROOT = Path(__file__).resolve().parents[1]
PREREG_SHA = "1a301dcb0c49a1cfdfb0e41d2d08a0a574ecfe22c9689e55b987e3822b444987"
RUNTIME_REVISION = "08d7479e7906ebfe9cffbd76e66e4942b88de1ec"
PINS = {
    "binary": (1_949_384, "3a66f9a46e4c94d0ffb39d9d701ea8f133ac8641b27e8e1b4a0d3e093e4c3a34"),
    "receipt": (276, "23fdc1bc97843caf42b86b9cd3ee9c26afbfc4168d99ff86a4acaa5d22a1b042"),
    "station": (33_218, "973e1ce37026ae372f97b85d60b995560db685a86189279e0fe102ffab39b5ab"),
}
STATION_LOG = (
    '{"count":16128,"sum_tenths":537685,"min_tenths":-78,"max_tenths":165,'
    '"bins":[5661,4067,3737,2663],"weighted_tenths":4427045701}\n'
)
STATION_LOG_SHA = "9a2bbc501a1ef5a31cd7a593efaf47541ae3900bfb443c496e672ccfa557e5ae"
POLL_LIMIT_BYTES = 32 << 10
CATALOG_LIMIT_BYTES = 6 << 20
ADDRESS_SPACE_MIB = 128
TIMEOUT = 15  # per command, not a measured-workflow budget
PAIRS = 21
CAPACITY = {"cpu": 2000, "memory": 64 << 20, "storage": 16 << 10}
IDLE = {"capacity": CAPACITY, "used": {"cpu": 0, "memory": 0, "storage": 0}, "running": 0}
NAMES = tuple(f"{kind}-{i}" for i in range(4) for kind in ("receipt", "station"))
EXPECTED = {
    name: {
        "name": name,
        "fuel_used": 327 if name.startswith("receipt") else 828_332,
        "logs": f"batch-{42 + int(name[-1]):03d}" if name.startswith("receipt") else STATION_LOG,
        "error": None,
    }
    for name in NAMES
}


def need(value, message):
    if not value:
        raise ValueError(message)


def pinned(path, kind):
    length, digest = PINS[kind]
    need(stat.S_ISREG(path.lstat().st_mode), f"{kind} must be a reviewed regular file")
    with path.open("rb") as stream:
        payload = stream.read(length + 1)
    need(len(payload) == length and sha256(payload).hexdigest() == digest,
         f"{kind} length or SHA-256 differs from the reviewed pin")
    return payload


def stage(path, payload, mode=0o600):
    with path.open("xb") as stream:
        stream.write(payload)
    path.chmod(mode)


def child_cap():
    # The harness has one thread. Set the identical cap before each exec;
    # do not run a second launcher executable whose RSS might be mistaken
    # for the group footprint.
    size = ADDRESS_SPACE_MIB << 20
    resource.setrlimit(resource.RLIMIT_AS, (size, size))


def environment(root, pool):
    return {
        "HOME": str(root), "PATH": "", "TMPDIR": str(root),
        "LC_ALL": "C", "TOYBOXES_HOME": str(pool),
    }


def launch(args, cwd, env):
    return subprocess.run(
        args, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
        capture_output=True, preexec_fn=child_cap, timeout=TIMEOUT,
    )


def response(result, context):
    need(result.returncode == 0 and not result.stderr and len(result.stdout) <= POLL_LIMIT_BYTES,
         f"{context}: unexpected CLI exit or output size")
    decoded = json.loads(result.stdout)
    need(isinstance(decoded, dict) and decoded.keys() == {"ok", "data"} and decoded["ok"] is True,
         f"{context}: expected one successful JSON envelope")
    return decoded["data"]


def call(binary, cwd, env, *args):
    return response(launch([binary, *args, "--json"], cwd, env), args[0])


def read_catalog(home):
    path = home / "pool.json"
    with path.open("rb") as stream:
        payload = stream.read(CATALOG_LIMIT_BYTES + 1)
    need(0 < len(payload) <= CATALOG_LIMIT_BYTES, "unexpected catalog size")
    parsed = json.loads(payload)
    need(isinstance(parsed, dict) and parsed.get("capacity") == CAPACITY
         and isinstance(parsed.get("rows"), list) and len(parsed["rows"]) == len(NAMES),
         "unexpected catalog or configured limits")
    by_name = {row["spec"]["name"]: row for row in parsed["rows"]}
    need(by_name.keys() == set(NAMES), "unexpected catalog names")
    return payload, by_name


def seed(binary, root, receipt, station):
    assets = root / "fixtures"
    assets.mkdir(mode=0o700)
    stage(assets / "receipt.wasm", receipt, 0o400)
    stage(assets / "station.wasm", station, 0o400)
    home = root / "seed"
    env = environment(root, home)
    need(call(binary, assets, env, "init", "--memory", "64MiB", "--storage", "16KiB",
              "--cpu", "2core") == CAPACITY, "seed pool capacity differs")
    for name in NAMES:
        kind = name.split("-")[0]
        private = kind == "receipt"
        manifest = (
            f'name = "{name}"\nentry = "{kind}.wasm"\nruntime = "wasm"\n'
            'memory = "8MiB"\ncpu = "0.25core"\n'
            f'storage = "{"4KiB" if private else "0B"}"\n'
            f'filesystem = "{"private" if private else "none"}"\n'
            'network = "deny"\nrestart = "never"\n'
        )
        if private:
            manifest += f'\n[env]\nBATCH = "batch-{42 + int(name[-1]):03d}"\n'
        path = assets / (name + ".toybox")
        stage(path, manifest.encode("ascii"), 0o400)
        call(binary, assets, env, "create", path)

    need(call(binary, assets, env, "stats") == IDLE, "seed was not idle")
    need({p.name for p in home.iterdir()} == {"pool.json", "pool.lock"},
         "seed has unexpected files or a pending operation")
    initial, rows = read_catalog(home)
    for name, row in rows.items():
        need(row["state"] == "created" and not row["transient"]
             and row["fuel_used"] == 0 and row["error"] is None, "seed job was not inactive")
        expected_limits = {"memory": 8 << 20, "cpu": 250,
                           "storage": (4 << 10) if name.startswith("receipt") else 0}
        private = name.startswith("receipt")
        spec = row["spec"]
        need(spec["limits"] == expected_limits and spec["runtime"] == "wasm"
             and spec["fuel"] == 100_000_000 and spec["filesystem"] is private
             and spec["env"] == ({"BATCH": EXPECTED[name]["logs"]} if private else {}),
             "seed runtime, job limits, filesystem or explicit inputs differ")
    return assets, home, initial, rows


def prep_arm(root, source_home, initial, label):
    directory = root / label
    directory.mkdir(mode=0o700)
    home = directory / "pool"
    copytree(source_home, home)
    need((home / "pool.json").read_bytes() == initial, "arm did not start with the exact seed")
    need((home / "pool.lock").stat().st_ino != (source_home / "pool.lock").stat().st_ino,
         "arm unexpectedly shares the seed lock")
    return home, environment(directory, home)


def elapsed_commands(commands, assets, env):
    begin = monotonic_ns()
    results = [launch(argv, assets, env) for argv in commands]
    elapsed = monotonic_ns() - begin
    need(elapsed > 0, "invalid monotonic elapsed time")
    return elapsed, results


def validate_arm(binary, assets, home, env, initial_rows, result, mode):
    expected_output = EXPECTED.copy()
    expected_counts = (1,) * len(NAMES) if mode == "sequential" else (len(NAMES),)
    need(len(result) == len(expected_counts), "wrong number of completed commands")
    for index, (expected_count, cli_result) in enumerate(zip(expected_counts, result, strict=True)):
        reports = response(cli_result, mode)
        need(isinstance(reports, list) and len(reports) == expected_count,
             "unexpected number of foreground job reports")
        for row in reports:
            if mode == "sequential":
                need(isinstance(row, dict) and row.get("name") == NAMES[index],
                     "one-job invocation did not return its requested name")
            need(isinstance(row, dict) and row == expected_output.pop(row.get("name"), None),
                 "foreground report differs in name, output, fuel or terminal status")
    need(not expected_output, "one or more guest results are missing")

    # Check before any normal catalog command, which is permitted to recover
    # interrupted leases. Recovery must not mask an unsettled timed run.
    _, final_rows = read_catalog(home)
    need(not list(home.glob("*.pending")) and not list(home.glob("*.stop")),
         "timed work left pending or stopping state")
    for name, row in final_rows.items():
        need(row["spec"] == initial_rows[name]["spec"] and not row["transient"]
             and row["state"] == "succeeded" and row["error"] is None
             and row["fuel_used"] == EXPECTED[name]["fuel_used"],
             "catalog did not retain exact limits and successful terminal reports")
    need(call(binary, assets, env, "stats") == IDLE, "active reservations remain")
    for name in NAMES:
        need(call(binary, assets, env, "logs", name) == EXPECTED[name]["logs"],
             "persisted log differs from the expected successful output")


def quantiles(values):
    values = sorted(values)
    return {
        "min": values[0], "p50": median(values),
        "p95_nearest_rank": values[ceil(len(values) * 0.95) - 1], "max": values[-1],
    }


def summarize(pairs):
    sequence = [r["sequential_ns"] for r in pairs]
    batch = [r["batch_ns"] for r in pairs]
    paired = [a - b for a, b in zip(sequence, batch, strict=True)]
    fractions = [Fraction(delta, a) for a, delta in zip(sequence, paired, strict=True)]
    lower = sum(delta > 0 for delta in paired)
    absolute = median(paired)
    relative = median(fractions)
    return {
        "sequential_ns": quantiles(sequence),
        "batch_ns": quantiles(batch),
        "paired_saved_ns": quantiles(paired),
        "paired_saved_percent": quantiles([float(100 * ratio) for ratio in fractions]),
        "batch_faster_pairs": lower,
        "gate": {
            "threshold_median_saved_ns": 10_000_000,
            "threshold_median_saved_percent": 20,
            "threshold_batch_faster_pairs": 17,
            "passes": (len(pairs) == PAIRS and absolute >= 10_000_000
                       and relative >= Fraction(1, 5) and lower >= 17),
        },
    }


def measure(binary_bytes, receipt, station):
    samples = []
    with tempfile.TemporaryDirectory(prefix="toyboxes-batch-usage-", dir="/tmp") as tmp:
        root = Path(tmp)
        binary = root / "toyboxes"
        stage(binary, binary_bytes, 0o700)
        need(os.access(binary, os.X_OK), "private scratch does not allow the pinned CLI to execute")
        assets, source_home, initial, initial_rows = seed(binary, root, receipt, station)
        commands = {
            "sequential": [[binary, "start", name, "--json"] for name in NAMES],
            "batch": [[binary, "start", *NAMES, "--json"]],
        }
        for index in range(PAIRS):
            trial = root / f"pair-{index + 1:02d}"
            trial.mkdir(mode=0o700)
            order = ("sequential", "batch") if index % 2 == 0 else ("batch", "sequential")
            arms = {mode: prep_arm(trial, source_home, initial, mode) for mode in order}
            measured = {}
            try:
                # These measured arms are adjacent; verification and state
                # preparation are off-clock and do not split the pair.
                for mode in order:
                    measured[mode] = elapsed_commands(commands[mode], assets, arms[mode][1])
                for mode in order:
                    validate_arm(binary, assets, *arms[mode], initial_rows, measured[mode][1], mode)
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                raise ValueError(f"pair {index + 1} rejected: {error}") from error
            samples.append({"pair": index + 1, "order": list(order),
                            **{f"{mode}_ns": measured[mode][0] for mode in order}})
        need((source_home / "pool.json").read_bytes() == initial
             and pinned(binary, "binary") == binary_bytes
             and pinned(assets / "receipt.wasm", "receipt") == receipt
             and pinned(assets / "station.wasm", "station") == station,
             "CLI, seed or shared fixture bytes changed during measurement")
        sha_seed = sha256(initial).hexdigest()
    return samples, sha_seed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True, help="exact reviewed stock Slim CLI")
    parser.add_argument("--station-wasm", type=Path, required=True, help="exact reviewed station fixture")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--output", type=Path, help="new JSON file for the full 21 paired timings")
    action.add_argument("--check-inputs", action="store_true", help="verify pins without running ToyBoxes")
    opts = parser.parse_args()
    try:
        need(platform.system() == "Linux" and platform.machine() == "x86_64" and os.geteuid() != 0,
             "requires the matching nonroot Linux x86-64 host")
        need(sha256(STATION_LOG.encode("ascii")).hexdigest() == STATION_LOG_SHA,
             "station oracle differs")
        binary_bytes = pinned(opts.binary, "binary")
        receipt = pinned(ROOT / "examples" / "receipt.wasm", "receipt")
        station = pinned(opts.station_wasm, "station")
        input_pins = {name: {"bytes": info[0], "sha256": info[1]} for name, info in PINS.items()}
        if opts.check_inputs:
            print(json.dumps(input_pins, sort_keys=True))
            return
        need(not opts.output.exists() and not opts.output.is_symlink() and opts.output.parent.is_dir(),
             "report output must be a new file in an existing directory")
        pairs, seed_hash = measure(binary_bytes, receipt, station)
        result = {
            "schema_version": 1,
            "runtime_revision": RUNTIME_REVISION,
            "preregistration_sha256": PREREG_SHA,
            "host": {"system": platform.system(), "machine": platform.machine(),
                     "kernel": platform.release()},
            "scope": "one stock CLI; mixed8 sequential vs batch; end-to-end monotonic wall only",
            "inputs": input_pins,
            "cloned_seed_catalog_sha256": seed_hash,
            "pool_capacity": CAPACITY,
            "limits": {"address_space_mib_per_child": ADDRESS_SPACE_MIB,
                       "logical_guest_memory_mib": 8, "cpu_millicores_per_guest": 250,
                       "fuel_budget_per_guest": 100_000_000,
                       "receipt_storage_bytes": 4096, "station_storage_bytes": 0},
            "expected_per_job": [EXPECTED[name] for name in NAMES],
            "all_reports_and_ledgers_verified": True,
            "samples": pairs,
            "summary": summarize(pairs),
        }
        with opts.output.open("x", encoding="ascii", newline="\n") as out:
            out.write(json.dumps(result, sort_keys=True, indent=2, ensure_ascii=True) + "\n")
        print(json.dumps(result["summary"], sort_keys=True))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"batch-usage: {error}\n")


if __name__ == "__main__":
    main()
