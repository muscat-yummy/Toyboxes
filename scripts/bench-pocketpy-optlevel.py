#!/usr/bin/env python3
"""Compare the frozen PocketPy -Os guest with an exact same-source -O2 rebuild."""
import argparse
from dataclasses import dataclass
import hashlib
import io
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
import zipfile
import zlib

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SHARED = runpy.run_path(str(HERE / "bench-batch.py"))
BenchmarkError, invoke, envelope = (SHARED[name] for name in ("BenchmarkError", "invoke", "envelope"))
HOST_SHA = "7bf4bf1a2d97aaff6c7f007412fd5f4c08926ee4d6a8ea1b160cf4d1832e4b86"
OS_SHA = "f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c"
RECIPE_SHA = "c7a89d424a491782c2eece8b533024f2f04f1d6ba37622acbdc3e888b0705ed5"
CSV_SHA = "44f8b78a3ff3b7209071962236980f423efc414d070b99360f981eb4892f270f"
REPORTS = ROOT / "examples/python"
DEFAULT_FUEL = 100_000_000
ZIP_LEVEL = 9
TIMEOUT = 30
BOOT = b'print("PocketPy boot")\n'
MIX = (b"value = 17\nfor i in range(256):\n"
       b"    value = (value * 1664525 + 1013904223 + i) & 4294967295\n"
       b"print(value)\n")


@dataclass(frozen=True)
class Case:
    id: str
    manifest: bytes
    source: bytes
    expected: str


def need(condition, message):
    if not condition:
        raise BenchmarkError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_bytes(path, cap):
    info = path.lstat()
    need(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= cap,
         f"expected bounded regular input: {path.name}")
    with path.open("rb") as stream:
        data = stream.read(cap + 1)
    need(len(data) == info.st_size and len(data) <= cap, f"input changed during read: {path.name}")
    return data


def pinned(path, cap, digest):
    data = file_bytes(path, cap)
    need(sha(data) == digest, f"wrong reviewed digest: {path.name}")
    return data


def cases():
    n = 17
    for i in range(256):
        n = (n * 1664525 + 1013904223 + i) % (1 << 32)
    need(n == 3591194769, "unexpected independent loop result")
    rows = []
    for label, source, expected, memory in (
        ("boot", BOOT, "PocketPy boot\n", 9),
        ("integer-mix-256", MIX, f"{n}\n", 10),
    ):
        manifest = (f'name = "{label}"\nentry = "guest.py"\nruntime = "python"\n'
                    f'memory = "{memory}MiB"\nstorage = "0B"\n'
                    'filesystem = "none"\nnetwork = "deny"\n').encode("ascii")
        rows.append(Case(label, manifest, source, expected))
    rows[1:1] = [
        Case("shipped-json-report",
             pinned(REPORTS / "report.toybox", 65536, "6709e1d946ed0c1ee87b11cb352e6525889573d60221b7c0826defba76ba61d9"),
             pinned(REPORTS / "main.py", 1 << 20, "177b846fb6a638be19fbdc4e85c9b28ccbdc133c3714f7bef627d0e98a706fa5"),
             "Above 34 : [37]\n"),
        Case("shipped-csv-report",
             pinned(REPORTS / "csv-report.toybox", 65536, "c5bb2267565546ac09d1a48d1ae2a705ff968a61fff158e35ffcdc668412258f"),
             pinned(REPORTS / "csv_report.py", 1 << 20, "b0ea8022b71ed85d1c6751a995b5a4d89bb4037f07d4e52148945a9fb50d7ac1"),
             "West, shed: 27 C\n北口: 33 C\nGreenhouse: 29 C\n"),
    ]
    return rows


def manifest_fields(case):
    plan = tomllib.loads(case.manifest.decode("utf-8"))
    need("fuel" not in plan and plan["runtime"] == "python" and plan["network"] == "deny",
         "manifest must use literal default fuel and deny network")
    need(re.fullmatch(r"[A-Za-z0-9_-]+\.py", plan["entry"]), "unexpected sample entry path")
    return plan


def provenance(path, modules):
    raw = file_bytes(path, 65536)
    record = json.loads(raw)
    old = record["baseline"]
    new = record["candidate"]
    need(old["flag"] == "-Os" and old["sha256"] == OS_SHA and old["bytes"] == len(modules["os"])
         and old["recipe_sha256"] == RECIPE_SHA and old["matches_frozen"] is True,
         "build record did not reproduce the frozen recipe and guest")
    need(new["flag"] == "-O2" and new["sha256"] == sha(modules["o2"])
         and new["bytes"] == len(modules["o2"]) and new["byte_identical_builds"] >= 2
         and re.fullmatch(r"[0-9a-f]{64}", new["recipe_sha256"])
         and new["recipe_sha256"] != RECIPE_SHA,
         "candidate build record does not identify the repeated -O2 guest")
    return {"record_sha256": sha(raw), "baseline": old, "candidate": new}


def compressed(data):
    def encode():
        sink = io.BytesIO()
        info = zipfile.ZipInfo("pocketpy.wasm", (1980, 1, 1, 0, 0, 0))
        info.create_system = 3
        info.create_version = info.extract_version = 20
        info.external_attr = (stat.S_IFREG | 0o644) << 16
        with zipfile.ZipFile(sink, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=False) as out:
            out.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=ZIP_LEVEL)
        return sink.getvalue()

    blob = encode()
    need(blob == encode(), "single-member ZIP compression did not reproduce")
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        entry, = archive.infolist()
        need(entry.filename == "pocketpy.wasm" and entry.compress_type == zipfile.ZIP_DEFLATED
             and entry.file_size == len(data) and entry.CRC == zlib.crc32(data)
             and not archive.comment and not entry.extra and archive.read(entry) == data,
             "single-member compressed comparison mismatch")
        return {"raw_wasm_bytes": len(data), "wasm_sha256": sha(data),
                "crc32": f"{entry.CRC:08x}", "deflated_member_bytes": entry.compress_size,
                "single_member_zip_bytes": len(blob), "single_member_zip_sha256": sha(blob)}


def launch(host, helper, path, guest, case, plan):
    with tempfile.TemporaryDirectory(prefix="job-", dir=path) as directory:
        work = Path(directory)
        empty = work / "empty-path"
        empty.mkdir()
        pool = work / "existing-pool-is-not-required"
        manifest = work / "profile.toybox"
        manifest.write_bytes(case.manifest)
        (work / plan["entry"]).write_bytes(case.source)
        env = {
            "PATH": str(empty), "HOME": str(work), "TMPDIR": str(work), "LC_ALL": "C",
            "TOYBOXES_HOME": str(pool), "TOYBOXES_PYTHON": str(guest),
        }
        # Identical weights; do not pass --fuel or substitute a larger manifest.
        command = [helper, host, "run", manifest, "--cpu", "1core", "--json"]
        t0 = time.perf_counter_ns()
        rc, out, err = invoke(command, work, env, TIMEOUT)
        wall_ns = time.perf_counter_ns() - t0
        doc = envelope(out, "run")
        if rc != 0 or doc["ok"] is not True:
            error = doc.get("error")
            code = error.get("code") if isinstance(error, dict) else None
            code = code if isinstance(code, str) and re.fullmatch(r"E_[A-Z0-9_]{1,40}", code) else "unknown"
            raise BenchmarkError(f"did not complete at the normal default fuel: {code}")
        reports = doc.get("data")
        need(isinstance(reports, list) and len(reports) == 1 and isinstance(reports[0], dict),
             "expected exactly one successful report")
        report, = reports
        fuel = report.get("fuel_used")
        need(doc.get("error") is None and report.get("error") is None and report.get("name") == plan["name"]
             and report.get("logs") == case.expected and type(fuel) is int
             and 0 < fuel <= DEFAULT_FUEL and not pool.exists(),
             "unexpected output, fuel, or persistent pool")
        metrics = {}
        for line in err.splitlines():
            match = re.fullmatch(rb"(maxrss_kib|child_cpu_us)=(\d+)", line)
            need(match is not None, "unexpected wait4 stderr")
            key = match.group(1).decode("ascii")
            need(key not in metrics, "repeated wait4 metric")
            metrics[key] = int(match.group(2))
        need(set(metrics) == {"maxrss_kib", "child_cpu_us"} and metrics["maxrss_kib"] > 0,
             "missing wait4 measurements")
        return {"command_wall_ns": wall_ns, "child_cpu_us": metrics["child_cpu_us"],
                "peak_rss_kib": metrics["maxrss_kib"], "fuel_used": fuel,
                "output_sha256": sha(case.expected.encode("utf-8"))}


def distribution(samples):
    values = sorted(samples)
    return {"min": values[0], "median": statistics.median(values),
            "p95_nearest_rank": values[math.ceil(0.95 * len(values)) - 1], "max": values[-1]}


def summarize(rows):
    summary = {}
    for engine in ("os", "o2"):
        lanes = [r for r in rows if r["flag"] == engine]
        summary[engine] = {
            **{key: distribution([r[key] for r in lanes])
               for key in ("command_wall_ns", "child_cpu_us", "peak_rss_kib")},
            "fuel_used": lanes[0]["fuel_used"],
        }
    summary["o2_fuel_reduction_fraction"] = 1 - summary["o2"]["fuel_used"] / summary["os"]["fuel_used"]
    return summary


def gate(profiles, distribution_info):
    checks = {}
    for name in ("shipped-json-report", "shipped-csv-report"):
        row = profiles[name]["summary"]
        baseline, candidate = row["os"], row["o2"]
        checks[name] = {
            "fuel_reduction_at_least_15_pct": 100 * candidate["fuel_used"] <= 85 * baseline["fuel_used"],
            "median_wall_regression_above_10_pct":
                candidate["command_wall_ns"]["median"] > 1.10 * baseline["command_wall_ns"]["median"],
            "p95_wall_regression_above_10_pct":
                candidate["command_wall_ns"]["p95_nearest_rank"] > 1.10 * baseline["command_wall_ns"]["p95_nearest_rank"],
            "median_process_peak_rss_increase_above_512_kib":
                candidate["peak_rss_kib"]["median"] - baseline["peak_rss_kib"]["median"] > 512,
            "p95_process_peak_rss_increase_above_512_kib":
                candidate["peak_rss_kib"]["p95_nearest_rank"]
                - baseline["peak_rss_kib"]["p95_nearest_rank"] > 512,
        }
    by_case = list(checks.values())
    return {
        "report_cases": checks,
        "both_reports_fuel_gate_passed": all(x["fuel_reduction_at_least_15_pct"] for x in by_case),
        "compressed_member_growth_above_20_pct":
            100 * distribution_info["o2"]["deflated_member_bytes"]
            > 120 * distribution_info["os"]["deflated_member_bytes"],
        "scope": "observational screen only; separate approval needed, not runtime or pack adoption",
    }


def benchmark(opts):
    need(platform.system() == "Linux" and platform.machine() == "x86_64", "requires Linux x86-64")
    host, helper = (x.resolve(strict=True) for x in (opts.host, opts.rss_helper))
    host_data = pinned(host, 64 << 20, HOST_SHA)
    helper_data = pinned(helper, 64 << 20, opts.rss_helper_sha256)
    modules = {"os": pinned(opts.os, 2 << 20, OS_SHA), "o2": pinned(opts.o2, 2 << 20, opts.o2_sha256)}
    csv = pinned(ROOT / "runtimes/python/csv.py", 65536, CSV_SHA)
    need(modules["os"] != modules["o2"] and all(
        data.startswith(b"\0asm\x01\0\0\0") and data.count(csv) == 1 for data in modules.values()
    ), "expected distinct core Wasm files containing the same reviewed CSV source")
    build = provenance(opts.build_record, modules)
    fixed_cases = cases()
    inputs = {c.id: manifest_fields(c) for c in fixed_cases}
    measured = {c.id: [] for c in fixed_cases}
    by_identity = {}
    with tempfile.TemporaryDirectory(prefix="toyboxes-pocketpy-optlevel-") as tmp:
        work = Path(tmp)
        staged = {name: work / f"{name}.wasm" for name in modules}
        for name, data in modules.items():
            staged[name].write_bytes(data)
        for i in range(opts.rounds):
            offset = i % len(fixed_cases)
            order = fixed_cases[offset:] + fixed_cases[:offset]
            flags = ("os", "o2") if i % 2 == 0 else ("o2", "os")
            for case in order:
                for launch_order, flag in enumerate(flags, 1):
                    try:
                        row = launch(host, helper, work, staged[flag], case, inputs[case.id])
                        need(row["fuel_used"] == by_identity.setdefault((case.id, flag), row["fuel_used"]),
                             "fuel changed between the same guest and exact input")
                    except BenchmarkError as error:
                        raise BenchmarkError(f"{case.id}/{flag}, pair {i+1}: {error}") from error
                    measured[case.id].append({"pair": i+1, "launch_order": launch_order, "flag": flag, **row})
    need(sha(file_bytes(host, 64 << 20)) == HOST_SHA and sha(file_bytes(helper, 64 << 20)) == opts.rss_helper_sha256,
         "host or wait4 helper changed during timing")

    profiles = {}
    for case in fixed_cases:
        plan = inputs[case.id]
        rows = measured[case.id]
        profiles[case.id] = {
            "manifest_sha256": sha(case.manifest), "source_sha256": sha(case.source),
            "expected_log_sha256": sha(case.expected.encode("utf-8")),
            "memory": plan["memory"], "storage": plan["storage"],
            "filesystem": plan["filesystem"], "network": plan["network"],
            "configured_fixture_env": plan.get("env", {}),
            "summary": summarize(rows), "samples": rows,
        }
    sizes = {name: compressed(data) for name, data in modules.items()}
    return {
        "schema_version": 1, "research_only": True, "rounds": opts.rounds,
        "platform": {"os": "Linux", "architecture": "x86_64", "kernel": platform.release()},
        "host_cli": {"sha256": HOST_SHA, "bytes": len(host_data)},
        "wait4_helper": {"sha256": opts.rss_helper_sha256, "bytes": len(helper_data)},
        "measurement_driver_sha256": sha(file_bytes(Path(__file__), 128 << 10)),
        "build_provenance": build, "report_module_csv_source_sha256": CSV_SHA,
        "literal_default_fuel": DEFAULT_FUEL, "cpu_millicores_all_profiles": 1000,
        "linux_address_space_limit_mib_per_child": SHARED["CAP_MIB"],
        "observation_scope": {
            "wall": "fresh process invoke through exit, includes CLI, eager guest preparation and scheduler pacing",
            "cpu": "whole-child wait4 CPU, not execution-only time",
            "rss": "whole-child wait4 peak RSS; not provider, pool memory or linear memory",
            "order": "serial immediate AB/BA pairs; rotate profile order; no OS-cache flush",
            "fuel": "same literal ceiling, deterministic within each guest/program; not equal across opt flags",
        },
        "compression": {
            "format": "one pocketpy.wasm ZIP_DEFLATED regular member, 0644, fixed DOS time 1980-01-01 00:00:00",
            "deflate_level": ZIP_LEVEL, "python": platform.python_version(),
            "zlib_compile": zlib.ZLIB_VERSION, "zlib_runtime": zlib.ZLIB_RUNTIME_VERSION,
            "reproducibility": "two architecture-local serializations matched byte for byte",
            "scope": "only the guest, not a full release archive; Pack 1 uses ZIP_STORED and is unchanged",
            "artifacts": sizes,
            "o2_raw_delta_bytes": sizes["o2"]["raw_wasm_bytes"] - sizes["os"]["raw_wasm_bytes"],
            "o2_deflated_member_delta_bytes": sizes["o2"]["deflated_member_bytes"] - sizes["os"]["deflated_member_bytes"],
        },
        "profile_screen": gate(profiles, sizes),
        "profiles": profiles,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("host", "rss-helper", "os", "o2", "build-record", "output"):
        parser.add_argument(f"--{flag}", type=Path, required=True)
    parser.add_argument("--rss-helper-sha256", required=True)
    parser.add_argument("--o2-sha256", required=True)
    parser.add_argument("--rounds", type=int, default=21)
    opts = parser.parse_args()
    if not (21 <= opts.rounds <= 61 and all(re.fullmatch(r"[0-9a-f]{64}", value)
                                            for value in (opts.o2_sha256, opts.rss_helper_sha256))):
        parser.error("need 21–61 pairs and exact lowercase SHA-256 values")
    try:
        need(not opts.output.exists() and not opts.output.is_symlink(), "use a fresh output file")
        result = benchmark(opts)
        with opts.output.open("x", encoding="ascii", newline="\n") as out:
            out.write(json.dumps(result, ensure_ascii=True, indent=2, sort_keys=True) + "\n")
    except (BenchmarkError, OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"bench-pocketpy-optlevel: {error}\n")


if __name__ == "__main__":
    main()
