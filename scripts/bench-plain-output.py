#!/usr/bin/env python3
"""Measure exact CLI plain output vs stock on three finite Linux workloads."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import runpy
import shutil
from statistics import median
import sys
import tempfile
from time import perf_counter_ns

HERE = Path(__file__).resolve().parent
core = runpy.run_path(str(HERE / "bench-batch.py"))
Error = core["BenchmarkError"]
ROUNDS, TIMEOUT = 41, 10
BASE_SOURCE = "04c1011081bc0a1dcd077896f5c360cd15cc5f05"
BASE_TREE = "ac50538776a2cac6be17bc53a49375deb7258d3d"
CANDIDATE_MAIN = "a9465ecc0181014acb3993f40630ab7966966471428d7359c110b55b6439088e"
PREREG = "573f92d6103e50922a2deb3af26f7778547590a6f633fde46745d00f93d89cee"
HELLO = (107, "a62bd9bea6a738f741876f9ef579574e5d63cdcc82ae638a84e4b494e9e0eba5")
STATION = (46757, "c59c27432142a3d7818ffc826ca9f39bb76687ad0c0bc9043f2945d6eccbe074")
STATION_LOG = (46653, "db3a861fc124a8387ae2de69c1b88434a041247571ee05d341c25ea61cb1188c")
STATION_FUEL = 2987
STATION_JSON = (53792, "ea5029d0ebbdebb0312107a6e39dd1a11cf445d53e1eb3068b2e08b46bd1ebad")
BUILD_RECEIPT = "c8caf930fe9cac93cd54cb7326c16b80a0e5f438804c864e418e9c66498a977f"
BINARIES = {
    "baseline": (1960832, "3d44aff2404bb76632c863b92919962648689b3e84709fb3e3430d9aa5571bec"),
    "candidate": (1960840, "fa904723d8013a45dfed47b0e9ac2ebd078f5b150ba12ee5eba0e770caf0f9d5"),
}
ARMS = ("baseline", "candidate")
CASES = ("station_human", "hello_human", "station_json")
TUNING = ("--memory", "8MiB", "--storage", "0B", "--cpu", "1core")
METRICS = ("wall_ns", "cpu_us", "rss_kib")


def require(ok, reason):
    if not ok:
        raise Error(reason)


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def pinned(path, sha, limit, exact=False):
    require(not path.is_symlink() and path.is_file(), "require a reviewed regular file")
    with path.open("rb") as stream:
        b = stream.read(limit + 1)
    require(0 < len(b) <= limit and (not exact or len(b) == limit) and digest(b) == sha,
            "reviewed input failed its digest or length check")
    return b


def receipt(stderr):
    counters = {b"child_cpu_us": None, b"maxrss_kib": None}
    seen = set()
    for line in stderr.splitlines():
        match = re.fullmatch(rb"(child_cpu_us|maxrss_kib)=([0-9]+)", line)
        require(match is not None and match[1] not in seen, "unexpected wait4 or CLI stderr")
        seen.add(match[1])
        counters[match[1]] = int(match[2]) or None
    return {"cpu_us": counters[b"child_cpu_us"], "rss_kib": counters[b"maxrss_kib"]}


def summary(values, unknown_lo, unknown_hi):
    def quantiles(substitute):
        data = sorted(v if v is not None else substitute for v in values)
        return {"min": data[0], "median": median(data),
                "p95": data[(95 * len(data) + 99) // 100 - 1], "max": data[-1]}

    def finite(value):
        return value if math.isfinite(value) else None

    lo, hi = quantiles(unknown_lo), quantiles(unknown_hi)
    return {"unknown": values.count(None),
            **{k: finite(lo[k]) if lo[k] == hi[k] else None for k in lo},
            "bounds": {k: [finite(lo[k]), finite(hi[k])] for k in lo}}


def summarize(rows):
    inf = float("inf")
    cases = {}
    for case, pairs in rows.items():
        arms = {arm: {k: summary([p[arm][k] for p in pairs], 0, inf)
                      for k in METRICS} for arm in ARMS}
        savings, savings_pct = {}, {}
        for k in ("wall_ns", "cpu_us"):
            saved, percent = [], []
            for p in pairs:
                a, b = p["baseline"][k], p["candidate"][k]
                saved.append(None if a is None or b is None else a - b)
                percent.append(None if a is None or b is None else 100 * (a - b) / a)
            savings[k], savings_pct[k] = summary(saved, -inf, inf), summary(percent, -inf, inf)

        joint = sum(all(p["baseline"][k] is not None and p["candidate"][k] is not None
                        and p["baseline"][k] > p["candidate"][k] for k in ("wall_ns", "cpu_us"))
                    for p in pairs)
        rss_baseline = arms["baseline"]["rss_kib"]["bounds"]["median"][0]
        rss_candidate = arms["candidate"]["rss_kib"]["bounds"]["median"][1]
        rss_upper = None if rss_candidate is None else rss_candidate - rss_baseline
        checks = {"rss_guard_resolved": rss_upper is not None and rss_upper <= 512}
        record = {**arms, "paired_savings": savings, "paired_savings_pct": savings_pct,
                  "pairs_proven_faster_in_wall_and_cpu": joint,
                  "rss_median_increase_upper_bound_kib": rss_upper, "checks": checks}
        if case == "station_human":
            for k, floor in (("wall_ns", 250_000), ("cpu_us", 200)):
                time = savings[k]["bounds"]["median"][0]
                pct = savings_pct[k]["bounds"]["median"][0]
                checks[k + "_improvement"] = time is not None and pct is not None and time >= floor and pct >= 10
            checks["joint_improvement"] = joint >= 28
        else:
            # Upper bound on regression = negative of the lower bound on savings.
            for k, floor in (("wall_ns", 150_000), ("cpu_us", 150)):
                time = savings[k]["bounds"]["median"][0]
                pct = savings_pct[k]["bounds"]["median"][0]
                checks[k + "_no_regression"] = ((time is not None and time >= -floor)
                                                 or (pct is not None and pct >= -5))
            a = arms["baseline"]["wall_ns"]["p95"]
            b = arms["candidate"]["wall_ns"]["p95"]
            checks["wall_p95_no_regression"] = not (b - a > 500_000 and 100 * (b - a) / a > 10)
        cases[case] = record
    return {"passes_gate": all(all(case["checks"].values()) for case in cases.values()), "cases": cases}


def build_golden(raw):
    # Rust serde_json uses UTF-8 for printable non-ASCII and these exact compact fields.
    outcome = {"ok": True, "data": [{"name": "run", "fuel_used": STATION_FUEL,
                                    "logs": raw.decode("utf-8"), "error": None}]}
    encoded = json.dumps(outcome, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
    require((len(encoded), digest(encoded)) == STATION_JSON, "structured output oracle did not match")
    return {"station_human": raw, "hello_human": b"Hello, ToyBoxes!\n", "station_json": encoded}


def sample(binary, helper, work, env, case, golden):
    guest = "hello.wasm" if case == "hello_human" else "station.wasm"
    args = [helper, binary, "run", guest, *TUNING]
    if case == "station_json":
        args.append("--json")
    begin = perf_counter_ns()
    rc, out, err = core["invoke"](args, work, env, TIMEOUT)
    wall = perf_counter_ns() - begin
    require(rc == 0 and out == golden, "CLI did not return its byte-exact outcome")
    require(wall > 0, "non-monotone wall sample")
    require(not os.path.lexists(env["TOYBOXES_HOME"]), "stateless launch created a managed home")
    return {"wall_ns": wall, **receipt(err)}


def run(opts):
    binaries = {arm: pinned(getattr(opts, arm), BINARIES[arm][1], BINARIES[arm][0], exact=True)
                for arm in ARMS}
    guests = {
        "hello.wasm": pinned(HERE.parent / "examples/hello.wasm", HELLO[1], HELLO[0], exact=True),
        "station.wasm": pinned(opts.station, STATION[1], STATION[0], exact=True),
    }
    raw = pinned(opts.station_log, STATION_LOG[1], STATION_LOG[0], exact=True)
    require(raw.endswith(b"\n"), "reviewed station fixture needs the final LF")
    goldens = build_golden(raw)
    rows = {k: [] for k in CASES}
    sources = {path: digest(path.read_bytes()) for path in (Path(__file__), HERE / "bench-rss.c", HERE / "bench-batch.py")}
    compiler = shutil.which("cc")
    require(compiler is not None, "existing source-only wait4 helper requires cc")
    with tempfile.TemporaryDirectory(prefix="toyboxes-output-", dir="/tmp") as directory:
        work = Path(directory)
        empty = work / "empty-path"
        empty.mkdir()
        staged = {work / name: payload for name, payload in guests.items()}
        paths = {}
        for arm, payload in binaries.items():
            (work / arm).mkdir()
            path = work / arm / "toyboxes"
            paths[arm] = path
            staged[path] = payload
        for path, payload in staged.items():
            path.write_bytes(payload)
            if path in paths.values():
                path.chmod(0o700)
        helper = work / "wait4"
        rc, _, _ = core["invoke"]([compiler, "-std=c11", "-Os", HERE / "bench-rss.c", "-o", helper],
                                 work, os.environ.copy(), TIMEOUT)
        require(rc == 0, "existing wait4 helper build failed")
        helper_sha = digest(helper.read_bytes())
        env = {"PATH": str(empty), "HOME": str(work), "TMPDIR": str(work), "LC_ALL": "C",
               "TOYBOXES_HOME": str(work / "unused")}
        tree = set(work.rglob("*"))
        for i in range(ROUNDS):
            shift = i % len(CASES)
            for slot, case in enumerate(CASES[shift:] + CASES[:shift], start=1):
                order = ARMS if (i + CASES.index(case)) % 2 == 0 else ARMS[::-1]
                pair = {"round": i + 1, "case_slot": slot, "order": order}
                for arm in order:
                    pair[arm] = sample(paths[arm], helper, work, env, case, goldens[case])
                rows[case].append(pair)
        require(set(work.rglob("*")) == tree and all(not path.is_symlink() and path.read_bytes() == payload
                                                     for path, payload in staged.items()),
                "owned benchmark directory or staged inputs changed")
        require(digest(helper.read_bytes()) == helper_sha, "wait4 helper changed")
    require(all(digest(path.read_bytes()) == sha for path, sha in sources.items()), "driver or helper source changed")
    return {"schema_version": 1, "platform": f"{platform.system()} {platform.machine()}",
            "baseline_source": BASE_SOURCE, "baseline_tree": BASE_TREE, "prereg_sha256": PREREG,
            "candidate_main_sha256": CANDIDATE_MAIN, "build_receipt_sha256": BUILD_RECEIPT,
            "driver_sources": {p.name: sha for p, sha in sources.items()},
            "per_child_as_mib": core["CAP_MIB"], "rounds_per_case": ROUNDS, "samples": 2 * ROUNDS * len(CASES),
            "wait4_helper_sha256": helper_sha, "driver_sha256": sources[Path(__file__)],
            "identities": {k: {"bytes": len(b), "sha256": digest(b)}
                           for k, b in {**binaries, **guests, "station-log.tsv": raw}.items()},
            "limits": {"memory_bytes": 8388608, "storage_bytes": 0, "cpu_millicores": 1000,
                       "fuel": 100000000, "fuel_source": "literal_default"},
            "outcomes": {k: {"stdout_bytes": len(b), "stdout_sha256": digest(b)} for k, b in goldens.items()},
            "station_json_verified_fuel": STATION_FUEL, "stateless_byte_exact": True,
            **summarize(rows), "raw": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("baseline", "candidate", "station", "station-log", "output"):
        parser.add_argument("--" + option, type=Path, required=True)
    args = parser.parse_args()
    if sys.platform != "linux" or platform.machine() != "x86_64" or os.geteuid() == 0 or os.path.lexists(args.output):
        parser.error("require nonroot Linux x86_64 and a new output file")
    try:
        result = run(args)
        with args.output.open("x", encoding="utf-8") as fp:
            json.dump(result, fp, indent=2, allow_nan=False)
            fp.write("\n")
        print(json.dumps({"passes_gate": result["passes_gate"], "samples": result["samples"]},
                         allow_nan=False))
    except (OSError, ValueError, TypeError, Error) as err:
        sys.exit(f"plain output benchmark failed: {err}")


if __name__ == "__main__":
    main()
