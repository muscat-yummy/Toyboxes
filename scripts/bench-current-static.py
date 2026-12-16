"""Compare two sealed static Slim releases with the existing managed trial helpers."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import runpy
import statistics
import subprocess
import tempfile
import time
import zipfile

OLD = "6c004cc885e786f172d270ab3c1895d8886a0f9d3b794d1fd6928828de7f04c4"
OLD_ZIP = "4f47b188d798239df6e9e637f700d60d77f0b57fdd879829640550d3158d8a43"
PACKAGE = "ToyBoxes-0.1.0-alpha.1-x86_64-unknown-linux-musl-slim"
CURRENT = "308a47500175d80c560a504b5259fbbd4b6d15e8765eccc4a8560ce0de56a405"
CURRENT_TREE = "2a890857e6809648bc73121b61ee09adca44503f"
CURRENT_REMOTE = "b9566787e7917637cdf1dee2f3dd10147dcc1d87"
STATS = ("command_wall_ns", "child_cpu_us", "peak_rss_kib")
ROUNDS = 21
TIMEOUT = 20


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--old-executable", type=Path, required=True)
    p.add_argument("--old-archive", type=Path, required=True)
    p.add_argument("--current-executable", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    source = args.source.resolve(strict=True)
    script = source / "scripts" / "bench-managed-completion.py"
    bench = runpy.run_path(str(script))
    need, sha, invoke = (bench[name] for name in ("need", "sha256", "invoke"))
    shared, compare = bench["shared"], bench["compare"]
    binary = {
        "old": compare["regular"](args.old_executable),
        "current": compare["regular"](args.current_executable),
    }
    paths = {key: {"sha256": sha(path), "bytes": path.stat().st_size}
             for key, path in binary.items()}
    status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines())
    need(platform.system() == "Linux" and platform.machine() == "x86_64",
         "must run on Linux x86-64")
    need(os.geteuid() != 0 and int(status["CapEff"], 16) == 0 and int(status["NoNewPrivs"]) == 1,
         "benchmark must be unprivileged with no-new-privileges")
    need(paths["old"]["sha256"] == OLD and paths["old"]["bytes"] == 2_042_240, "wrong old executable")
    need(sha(args.old_archive) == OLD_ZIP, "wrong old archive")
    with zipfile.ZipFile(args.old_archive) as archive:
        ident = archive.getinfo(f"{PACKAGE}/bin/toyboxes")
        need(ident.file_size == paths["old"]["bytes"], "wrong member size")
        with archive.open(ident) as stream:
            need(hashlib.file_digest(stream, "sha256").hexdigest() == OLD, "old member digest mismatch")
    need(paths["current"]["sha256"] == CURRENT and paths["current"]["bytes"] == 2_044_768,
         "wrong current executable")
    need(not args.output.exists(), "choose a fresh output path")
    guest = (source / "examples" / "hello.wasm").read_bytes()
    need(hashlib.sha256(guest).hexdigest() == bench["GUEST"], "wrong guest")
    dirname = tempfile.gettempdir()
    filesystem = subprocess.check_output(
        ["/usr/bin/stat", "-f", "-c", "%T", dirname], text=True, timeout=5).strip()
    release = platform.freedesktop_os_release()
    env = dict(os.environ)
    for key in ("TOYBOXES_HOME", "TOYBOXES_PYTHON", "LD_PRELOAD"):
        env.pop(key, None)
    out = {
        "schema_version": 1,
        "old_archive_sha256": OLD_ZIP,
        "current_local_source": CURRENT_TREE,
        "current_remote_source": CURRENT_REMOTE,
        "builds": paths,
        "guest_sha256": bench["GUEST"],
        "guest_fuel_used": bench["OBSERVED_FUEL"],
        "guest_log_sha256": hashlib.sha256(bench["HELLO"]).hexdigest(),
        "host": {"system": release.get("PRETTY_NAME", platform.system()),
                 "architecture": platform.machine(), "kernel": platform.release(),
                 "euid": os.geteuid(), "cap_effective": int(status["CapEff"], 16),
                 "no_new_privs": int(status["NoNewPrivs"]), "seccomp": int(status["Seccomp"]),
                 "scratch_filesystem": filesystem},
        "limits": {"rlimit_as_mib_per_child": 128, "memory_mib_per_active_box": 8,
                   "storage_bytes_per_active_box": 0, "millicores_per_active_box": 250,
                   "lifetime_fuel_per_active_box": bench["FUEL"]},
        "pairs_per_case": ROUNDS,
        "all_reports_verified_and_idle": True,
        "methods": {"script_sha256": sha(Path(__file__)), "managed_helpers_sha256": sha(script)},
    }
    with tempfile.TemporaryDirectory(prefix="toyboxes-static-current-") as tmp:
        root = Path(tmp).resolve()
        helper = root / "bench-rss"
        rc, _, stderr = invoke(
            ["/usr/bin/cc", "-std=c11", "-Os", source / "scripts" / "bench-rss.c", "-o", helper],
            root, env, TIMEOUT)
        need(rc == 0, f"cannot build wait4 launcher: {stderr[:512]!r}")
        out["methods"]["wait4_helper_sha256"] = sha(helper)
        for label, path in binary.items():
            with tempfile.TemporaryDirectory(prefix=f"metadata-{label}-", dir=root) as trial:
                home = Path(trial)
                metadata = shared["cli"](path, ["--version"], home, compare["env_for"](home, home / "pool"),
                                         TIMEOUT, helper)
                need(metadata == "0.1.0-alpha.1" and not (home / "pool").exists(),
                     "unexpected version metadata or home side effect")
        out["cli_version_metadata"] = "0.1.0-alpha.1"
        templates, config = {}, {"direct": {"scheduled": 1, "inactive": 0, "catalog_rows": 0}}
        for case, (jobs, inactive) in bench["CASES"].items():
            template = bench["prepare"](root / f"seed-{case}", binary["old"], helper, guest,
                                        jobs, inactive, TIMEOUT)
            templates[case] = template
            config[case] = {"scheduled": jobs, "inactive": inactive, "catalog_rows": jobs + inactive,
                            "seed_catalog_bytes": template[4], "seed_catalog_sha256": sha(template[0] / "pool.json")}
        out["configuration"] = config

        def direct(path, exe):
            pool = path / "pool"
            trial_env = compare["env_for"](path, pool)
            fixture = path / "input.wasm"
            fixture.write_bytes(guest)
            start = time.perf_counter_ns()
            rc, stdout, stderr = invoke(
                [helper, exe, "run", "input.wasm", "--memory", "8MiB", "--storage", "0B",
                 "--cpu", "0.250core", "--fuel", str(bench["FUEL"]), "--json"], path, trial_env, TIMEOUT)
            wall = time.perf_counter_ns() - start
            result = shared["envelope"](stdout, "run")
            need(rc == 0 and result["ok"] is True and result.get("error") is None,
                 "direct run failed")
            reports = compare["describe"](result, ["run"], bench["FUEL"])
            need(reports == [{"fuel": bench["OBSERVED_FUEL"], "log_sha256": out["guest_log_sha256"],
                              "log_bytes": len(bench["HELLO"])}] and not pool.exists(),
                 "direct result changed or left pool files")
            rss = compare["number"](stderr, b"maxrss_kib")
            cpu = compare["number"](stderr, b"child_cpu_us")
            need(rss is not None and rss > 0 and cpu is not None and
                 all(re.fullmatch(rb"(maxrss_kib|child_cpu_us)=\d+", line) for line in stderr.splitlines()),
                 "invalid direct wait4 observations")
            return {"command_wall_ns": wall, "peak_rss_kib": rss, "child_cpu_us": cpu}

        cases = tuple(config)
        rows = []
        differences = {case: {key: [] for key in STATS} for case in cases}
        for n in range(ROUNDS):
            for idx in range(len(cases)):
                case = cases[(idx + n) % len(cases)]
                order = ("old", "current") if (n + cases.index(case)) % 2 == 0 else ("current", "old")
                pair = {}
                for launch, build in enumerate(order, 1):
                    with tempfile.TemporaryDirectory(prefix="trial-", dir=root) as work:
                        metrics = (direct(Path(work), binary[build]) if case == "direct" else
                                   bench["sample"](binary[build], helper, Path(work), templates[case], TIMEOUT))
                    pair[build] = metrics
                    rows.append({"case": case, "pair": n + 1, "launch": launch, "build": build, **metrics})
                for metric in STATS:
                    differences[case][metric].append(pair["current"][metric] - pair["old"][metric])
        for case, template in templates.items():
            need(sha(template[0] / "pool.json") == config[case]["seed_catalog_sha256"], "seed changed")
    need(all(paths[b]["sha256"] == sha(path) for b, path in binary.items()), "binary changed mid-run")
    need(len(rows) == 2 * ROUNDS * len(cases), "incomplete study")
    out["samples_in_launch_order"] = rows
    out["summary"] = {
        case: {
            b: {metric: bench["distribution"]([r[metric] for r in rows if r["case"] == case and r["build"] == b])
                for metric in STATS}
            for b in binary
        }
        for case in cases
    }
    out["paired_current_minus_old"] = {
        case: {metric: {
            "median": statistics.median(values),
            "current_lower": sum(n < 0 for n in values),
            "current_equal": sum(n == 0 for n in values),
            "current_higher": sum(n > 0 for n in values),
        } for metric, values in by_metric.items()}
        for case, by_metric in differences.items()
    }
    with args.output.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(out, handle, indent=2)
        handle.write("\n")


if __name__ == "__main__":
    main()

