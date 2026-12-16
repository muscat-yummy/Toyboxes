#!/usr/bin/env python3
"""Measure fixed benign Wasm fixtures in separate interpreter runners."""
import argparse
from dataclasses import dataclass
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
import tomllib

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TINY = HERE.parent / "tinywasm"
SHARED = runpy.run_path(str(ROOT / "scripts/bench-batch.py"))
invoke = SHARED["invoke"]
BenchmarkError = SHARED["BenchmarkError"]
M32, M64 = (1 << 32) - 1, (1 << 64) - 1
ENGINES = {
    "dlr": ("dlr-wasm-interpreter-checked", "0.2.0", "dlr_cost_unit"),
    "wasmi": ("wasmi", "2.0.6", "wasmi_cost_unit"),
    "tinywasm": ("tinywasm", "0.11.0", "tinywasm_requested_cooperative_units"),
}
# Independent, authored WAT and raw Wasm sealed by the fixture reviewer.
FIXTURES = {
    "calibrate": (
        121, "67425d03f40998f2435c14c2e38de56674b05278fb1a5db8019b9648be98b66a",
        "da2d438e4735e711836400f6337845207e1c251675358c921665196dc9a50d20",
    ),
    "rolling-checksum": (
        108, "8915a12bbb533b920717080b0a4d3577354b0193dd8786403494443adea4bde4",
        "6affdc4a147e9638def842a54b6822bd28bcf7e00b61caa146bd86af8a8af5b4",
    ),
    "state-window": (
        174, "c569acccd1c41f88a7d1eca5318fc337f4c5b6d5f73eea6b95cb3b69d43a9507",
        "7de66d12066444369ecb423a13ea9cf655845d9d1d73e9b8263bd1d8b4ea7d2d",
    ),
}
STAGES = ("prepare", "instantiate_total", "execute_total")
TIMEOUT = 30


@dataclass(frozen=True)
class Case:
    name: str
    fixture: str
    args: tuple[int, int]
    mode: str
    runs: int
    fuel: int
    slice: int
    expected: dict
    pause: str = "none"


def need(condition, message):
    if not condition:
        raise BenchmarkError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def limited(path, cap):
    info = path.lstat()
    need(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= cap,
         f"expected a bounded regular file: {path.name}")
    with path.open("rb") as stream:
        data = stream.read(cap + 1)
    need(len(data) == info.st_size and len(data) <= cap, f"file changed while reading: {path.name}")
    return data


def load_fixtures(directory):
    result = {}
    for name, (size, wasm_sha, wat_sha) in FIXTURES.items():
        raw = limited(directory / f"{name}.wasm", 16 * 1024)
        wat = limited(HERE / "fixtures" / f"{name}.wat", 16 * 1024)
        need(len(raw) == size and sha(raw) == wasm_sha and sha(wat) == wat_sha
             and raw.startswith(b"\0asm\x01\0\0\0"), f"unreviewed fixture: {name}")
        result[name] = raw
    return result


def locked_crates(path, pinned):
    data = limited(path, 128 * 1024)
    config = tomllib.loads(data.decode("utf-8"))
    sources = {}
    for key, (crate, version) in pinned.items():
        matches = [p for p in config["package"] if p["name"] == crate and p["version"] == version]
        need(len(matches) == 1, f"missing locked {crate} {version}")
        package, = matches
        need(package.get("source") == "registry+https://github.com/rust-lang/crates.io-index"
             and re.fullmatch(r"[0-9a-f]{64}", package.get("checksum", "")),
             f"missing registry source identity: {crate}")
        sources[key] = {k: package[k] for k in ("name", "version", "source", "checksum")}
    return {"sha256": sha(data), "crates": sources}


def lock_record(path, candidate="dlr", tiny_lock=None):
    if candidate == "tinywasm":
        need(tiny_lock is not None, "need the independent TinyWasm Cargo lock")
        version = ENGINES["tinywasm"][1]
        return {
            "reference": locked_crates(path, {"wasmi": ENGINES["wasmi"][:2]}),
            "candidate": locked_crates(tiny_lock, {
                "tinywasm": ("tinywasm", version),
                "tinywasm_parser": ("tinywasm-parser", version),
                "tinywasm_types": ("tinywasm-types", version),
                "wasmparser": ("wasmparser", "0.259.0"),
            }),
        }
    return locked_crates(path, {
        "dlr": ENGINES["dlr"][:2], "wasmi": ENGINES["wasmi"][:2],
        "dlr_core": ("dlr-wasm-interpreter", ENGINES["dlr"][1]),
    })


def manifest_record(root, filenames):
    manifest = limited(root / "Cargo.toml", 64 * 1024)
    profile = tomllib.loads(manifest.decode("utf-8")).get("profile", {}).get("release", {})
    need(profile.get("strip") == "symbols", "expected the common stripped release profile")
    return {
        "manifest_sha256": sha(manifest), "declared_release_profile": profile,
        "files": {name: sha(limited(root / name, 128 * 1024)) for name in filenames},
    }


def source_record(candidate="dlr"):
    reference_files = ["build.rs", "src/lib.rs", "src/bin/wasmi.rs"]
    if candidate == "dlr":
        return manifest_record(HERE, [*reference_files, "src/bin/dlr.rs"])
    reference = manifest_record(HERE, reference_files)
    tiny_files = ["src/main.rs"]
    if (TINY / "build.rs").exists():
        tiny_files.append("build.rs")
    tiny = manifest_record(TINY, tiny_files)
    need(tiny["declared_release_profile"] == reference["declared_release_profile"],
         "independent candidate and reference release profiles differ")
    return {"reference_sources": reference, "candidate_sources": tiny}


def repeated(value, runs):
    return (value for _ in range(runs))


def window_state(runs):
    # Starting data A/B/C = 7/2/1; run(3,0) adds calibrated +7.
    a, b, c = 7, 2, 1
    for _ in range(runs):
        a, b, c = (a + 7) & 65535, a, b
        yield 17 * a + 5 * b + c


def signed32(value):
    return value if value < (1 << 31) else value - (1 << 32)


def rolling(seed, count):
    state = seed & M32
    for i in range(count):
        state ^= (i + 0x9e3779b9) & M32
        state = ((state << 5) | (state >> 27)) & M32
        state = (state * 0x85ebca6b + 0xc2b2ae35) & M32
    return signed32(state)


def outcome(values):
    fold, first, last = 0, None, None
    for number in values:
        if first is None:
            first = number
        last = number
        fold = (fold * 1099511628211 + (number & M32)) & M64
    need(first is not None, "internal empty oracle")
    return {"kind": "returned", "first": first, "last": last, "checksum": str(fold)}


def cases():
    read, adjust = 200, -31
    calibrate = (37 * read + 11 * adjust) // 16
    seed, count = 305419896, 50000
    checksum = rolling(seed, count)
    need(calibrate == 441 and checksum == 1115722717 and list(window_state(2)) == [275, 434],
         "generated oracle disagrees with independently verified fixture vectors")
    result = []
    for fixture, args, warm, fuel, values in (
        ("calibrate", (read, adjust), 4096, 4096, lambda n: repeated(calibrate, n)),
        ("rolling-checksum", (seed, count), 16, 20_000_000, lambda n: repeated(checksum, n)),
        ("state-window", (3, 0), 4096, 4096, window_state),
    ):
        for phase, mode, runs in (("cold", "fresh", 1), ("warm", "warm", warm)):
            result.append(Case(f"{fixture}-{phase}", fixture, args, mode, runs, fuel, fuel,
                               outcome(values(runs))))
    semantics = [
        Case("rolling-resume", "rolling-checksum", (seed, count), "fresh", 1,
             20_000_000, 4096, outcome([checksum]), "resume"),
        Case("rolling-exhaust", "rolling-checksum", (seed, count), "fresh", 1,
             64, 32, {"kind": "fuel_exhausted"}, "exhaust"),
        Case("state-window-null-entry", "state-window", (3, 1), "fresh", 1,
             4096, 4096, {"kind": "trap", "code": "indirect_null"}),
    ]
    return result, semantics


def exact_executable(path, expected, fixture_data=None):
    path = path.resolve(strict=True)
    data = limited(path, 64 << 20)
    need(data.startswith(b"\x7fELF\x02\x01\x01") and data[18:20] == b"\x3e\0"
         and sha(data) == expected, f"wrong pinned Linux x86-64 executable: {path.name}")
    if fixture_data is not None:
        need(all(blob in data for blob in fixture_data.values()),
             f"executable does not contain all reviewed fixed Wasm fixtures: {path.name}")
    return path, {"sha256": expected, "bytes": len(data)}


def parse_wait4(stderr):
    result = {}
    for line in stderr.splitlines():
        match = re.fullmatch(rb"(maxrss_kib|child_cpu_us)=(\d+)", line)
        need(match is not None, "unexpected wait4 helper stderr")
        key = match.group(1).decode("ascii")
        need(key not in result, "duplicate wait4 metric")
        result[key] = int(match.group(2))
    need(set(result) == {"maxrss_kib", "child_cpu_us"} and result["maxrss_kib"] > 0,
         "missing wait4 child timing/RSS")
    return {"peak_rss_kib": result["maxrss_kib"], "child_cpu_us": result["child_cpu_us"]}


def launch(engine, binary, helper, case, scratch, env, *, timed):
    _, engine_version, unit = ENGINES[engine]
    need(1 <= case.runs <= 4096 and 1 <= case.slice <= case.fuel <= 20_000_000
         and case.runs * case.fuel <= 320_000_000
         and case.runs * ((case.fuel + case.slice - 1) // case.slice) <= 262144,
         "case exceeds the fixed runner grant")
    cmd = [helper, binary, case.fixture, "--fuel", str(case.fuel), "--slice", str(case.slice),
           "--runs", str(case.runs), "--mode", case.mode, "--", *map(str, case.args)]
    start = time.perf_counter_ns()
    rc, stdout, stderr = invoke(cmd, scratch, env, TIMEOUT)
    wall = time.perf_counter_ns() - start
    where = f"{engine}/{case.name}"
    need(rc == 0 and 0 < len(stdout) <= 4096, f"{where}: runner failed")
    try:
        report = json.loads(stdout)
    except (UnicodeError, ValueError) as error:
        raise BenchmarkError(f"{where}: invalid runner JSON") from error
    need(isinstance(report, dict), f"{where}: invalid runner report")
    exact = {
        "schema_version": 1, "engine": engine, "engine_version": engine_version,
        "fixture": case.fixture, "fixture_bytes": FIXTURES[case.fixture][0],
        "mode": case.mode, "args": list(case.args), "runs_requested": case.runs,
        "runs_completed": case.runs if case.expected["kind"] == "returned" else 0,
        "fuel_unit": unit, "fuel_budget_per_run": case.fuel, "slice_fuel": case.slice,
        "outcome": case.expected,
    }
    need(all(report.get(k) == v for k, v in exact.items()),
         f"{where}: fixture, grant or independent terminal result disagrees")
    used = report.get("fuel_used")
    pauses = report.get("suspensions")
    if engine == "tinywasm":
        # Requested cooperative units count API grants, not consumption.
        # Only time finite completed workloads with one large request/call.
        need(timed and case.expected["kind"] == "returned" and case.slice == case.fuel,
             f"{where}: TinyWasm timing requires the successful single-grant profile")
        requested = report.get("requested_fuel")
        need("fuel_used" in report and used is None and type(requested) is int
             and requested == case.slice * case.runs,
             f"{where}: invalid requested cooperative fuel record")
    else:
        need("fuel_used" in report and (used is None or type(used) is int
                                        and 0 <= used <= case.fuel * case.runs),
             f"{where}: invalid engine-specific consumption")
    need(type(pauses) is int and 0 <= pauses <= 262144, f"{where}: invalid suspension count")
    if case.pause == "none":
        need(pauses == 0, f"{where}: throughput case unexpectedly suspended")
    if case.pause == "resume":
        need(pauses > 0, f"{where}: quantum case returned without demonstrating resume")
    timing = report.get("timing_ns")
    need(isinstance(timing, dict) and set(STAGES) <= timing.keys()
         and all(type(timing[stage]) is int and timing[stage] >= 0 for stage in STAGES)
         and sum(timing[stage] for stage in STAGES) <= wall,
         f"{where}: invalid stage timings")
    wait = parse_wait4(stderr)
    result = {"engine": engine, "outcome": report["outcome"], "runs_completed": report["runs_completed"],
              "fuel_used": used, "fuel_unit": unit, "suspensions": pauses}
    if engine == "tinywasm":
        result["requested_fuel"] = requested
    if timed:
        result.update({"command_wall_ns": wall, "timing_ns": {k: timing[k] for k in STAGES}, **wait})
    return result


def distribution(data):
    seq = sorted(data)
    return {"min": seq[0], "median": statistics.median(seq),
            "p95_nearest_rank": seq[math.ceil(0.95 * len(seq)) - 1], "max": seq[-1]}


def describe(case):
    return {"case": case.name, "fixture": case.fixture, "args": case.args, "mode": case.mode,
            "runs": case.runs, "fuel_budget_per_run": case.fuel, "slice_budget": case.slice,
            "expected": case.expected}


def summary(case, rows, engines=("dlr", "wasmi")):
    results = {}
    for engine in engines:
        _, _, unit = ENGINES[engine]
        launches = [r for r in rows if r["engine"] == engine]
        fields = {name: distribution([r[name] for r in launches])
                  for name in ("command_wall_ns", "child_cpu_us", "peak_rss_kib")}
        for stage in STAGES:
            values = [r["timing_ns"][stage] for r in launches]
            fields[f"{stage}_ns"] = distribution(values)
        if case.mode == "warm":
            fields["execute_wall_ns_per_call"] = distribution(
                [r["timing_ns"]["execute_total"] / case.runs for r in launches])
            fields["process_cpu_us_per_call_including_setup"] = distribution(
                [r["child_cpu_us"] / case.runs for r in launches])
        results[engine] = {**fields, "fuel_unit": unit,
                           "fuel_used_per_process": launches[0]["fuel_used"]}
        if engine == "tinywasm":
            results[engine]["requested_fuel_per_process"] = launches[0]["requested_fuel"]
    return {"samples_each": len(rows) // len(engines), **results}


def run(opts):
    need(platform.system() == "Linux" and platform.machine() == "x86_64", "requires Linux x86-64")
    candidate = "tinywasm" if getattr(opts, "tinywasm", None) is not None else "dlr"
    fixture_data = load_fixtures(opts.fixture_dir)
    provenance = lock_record(opts.lock, candidate, getattr(opts, "tinywasm_lock", None))
    sources = source_record(candidate)
    engines = (candidate, "wasmi")
    binaries, identities = {}, {}
    for engine in engines:
        binary, info = exact_executable(getattr(opts, engine), getattr(opts, f"{engine}_sha256"),
                                        fixture_data)
        binaries[engine], identities[engine] = binary, info
    need(binaries[candidate] != binaries["wasmi"] and identities[candidate] != identities["wasmi"],
         "comparison needs distinct runner binaries")
    helper, helper_identity = exact_executable(opts.rss_helper, opts.rss_helper_sha256)
    schedule, semantic_cases = cases()
    samples = {case.name: [] for case in schedule}
    fuel_seen, semantics = {}, []
    if candidate == "tinywasm":
        # Its request/slice and grow controls are checked separately. Neither
        # cooperative polling nor the grow case is a timing baseline.
        semantic_cases = []
    with tempfile.TemporaryDirectory(prefix="toyboxes-inplace-bench-") as temporary:
        scratch = Path(temporary)
        empty = scratch / "empty-path"
        empty.mkdir()
        env = {"HOME": str(scratch), "PATH": str(empty), "TMPDIR": str(scratch), "LC_ALL": "C"}
        for case in semantic_cases:
            checks = [launch(e, binaries[e], helper, case, scratch, env, timed=False) for e in engines]
            semantics.append({**describe(case), "observations_not_timed": checks})
        for i in range(opts.rounds):
            offset = i % len(schedule)
            order = schedule[offset:] + schedule[:offset]
            order = order if i % 2 == 0 else list(reversed(order))
            for case in order:
                pair_order = engines if i % 2 == 0 else tuple(reversed(engines))
                for index, engine in enumerate(pair_order, 1):
                    row = launch(engine, binaries[engine], helper, case, scratch, env, timed=True)
                    need(row["fuel_used"] == fuel_seen.setdefault((case.name, engine), row["fuel_used"]),
                         f"{engine}/{case.name}: own fuel changed between paired launches")
                    samples[case.name].append({"round": i + 1, "order_in_pair": index, **row})
    for engine, binary in binaries.items():
        need(sha(limited(binary, 64 << 20)) == identities[engine]["sha256"],
             "runner changed after verification")
    need(sha(limited(helper, 64 << 20)) == helper_identity["sha256"], "helper changed after verification")
    result = {
        "schema_version": 1, "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release()},
        "research_only": True, "runner_build": {"reported_rustc": opts.rustc_version,
                                                "cargo_lock": provenance, **sources},
        "runner_files": identities, "helper_file": helper_identity,
        "bench_driver_sha256": sha(limited(Path(__file__), 128 << 10)),
        "linux_address_space_limit_mib_per_child": SHARED["CAP_MIB"],
        "fixtures": {name: {"wasm_bytes": size, "wasm_sha256": wasm_sha, "wat_sha256": wat_sha}
                     for name, (size, wasm_sha, wat_sha) in FIXTURES.items()},
        "rounds": opts.rounds, "launch_order": "serial adjacent AB/BA pairs; rotate fixture/phase order",
        "timing_scope": {
            "cold": "one new child with one prepare, fresh store and invocation; OS caches not cleared",
            "warm": "one new child, one prepare/store, and repeated calls on the same instance",
            "cpu": "wait4 child CPU includes preparation, all calls and other process work",
            "rss": "Linux wait4 rusage maximum RSS of one child, not host or linear-memory size",
            "prepare": "runner preparation (parse, validation and any interpreter translation)",
            "fuel": "engine-specific units only, not comparable quantities or CPU time",
            "size": "actual separate executable file sizes; no inference about engine-only code size",
        },
        "untimed_semantics": semantics,
        "profiles": [{**describe(case), "summary": summary(case, samples[case.name], engines),
                      "samples": samples[case.name]} for case in schedule],
    }
    if candidate == "tinywasm":
        result["timing_scope"]["fuel"] = (
            "TinyWasm reports requested cooperative units only and may overshoot a poll boundary; "
            "fuel_used is null. Wasmi cost units cannot be compared with those requests. "
            "Neither is elapsed or physical CPU time."
        )
        result["untimed_semantics_note"] = (
            "Independent QA handles cooperative slice and memory-growth controls; "
            "only finite successful single-grant cases contribute timings here."
        )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    candidate = parser.add_mutually_exclusive_group(required=True)
    for name in ("dlr", "tinywasm"):
        candidate.add_argument(f"--{name}", type=Path, help="trusted exact Linux x86-64 candidate")
        parser.add_argument(f"--{name}-sha256")
    for name in ("wasmi", "rss-helper"):
        parser.add_argument(f"--{name}", type=Path, required=True, help="trusted exact Linux x86-64 executable")
        parser.add_argument(f"--{name}-sha256", required=True)
    parser.add_argument("--fixture-dir", type=Path, default=HERE / "fixtures",
                        help="directory containing the three reviewed assembled .wasm files")
    parser.add_argument("--lock", type=Path, default=HERE / "Cargo.lock",
                        help="locked runner crate dependency record")
    parser.add_argument("--tinywasm-lock", type=Path, default=TINY / "Cargo.lock",
                        help="separate TinyWasm dependency lock")
    parser.add_argument("--rustc-version", required=True, help="version reported for both release builds")
    parser.add_argument("--rounds", type=int, default=21, help="serial alternating pairs for each profile")
    parser.add_argument("--output", type=Path, required=True, help="new JSON file; never overwritten")
    opts = parser.parse_args()
    name = "tinywasm" if opts.tinywasm is not None else "dlr"
    unused_digest = opts.dlr_sha256 if name == "tinywasm" else opts.tinywasm_sha256
    if not (21 <= opts.rounds <= 61 and re.fullmatch(r"rustc [0-9A-Za-z(). +_\-]{1,120}", opts.rustc_version)
            and unused_digest is None and all(re.fullmatch(r"[0-9a-f]{64}", getattr(opts, f"{key}_sha256") or "")
                                              for key in (name, "wasmi", "rss_helper"))):
        parser.error("need 21–61 pairs, one rustc version, and lowercase SHA-256 for all selected executables")
    if name == "tinywasm" and not opts.rustc_version.startswith("rustc 1.100.1 "):
        parser.error("TinyWasm comparison expects the pinned Rust 1.100.1 release build")
    try:
        need(not opts.output.exists() and not opts.output.is_symlink(), "use a fresh output file")
        result = run(opts)
        with opts.output.open("x", encoding="ascii", newline="\n") as stream:
            stream.write(json.dumps(result, sort_keys=True, ensure_ascii=True, indent=2) + "\n")
    except (BenchmarkError, OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"bench-inplace: {error}\n")


if __name__ == "__main__":
    main()
