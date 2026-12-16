#!/usr/bin/env python3
"""Independent functional gate for two trusted fixed-fixture research runners.

Only reviewed fixture IDs are given to the runners. Result and trap equality
is asserted, but fuel units are never treated as equivalent. Timing fields are
ignored; nothing here selects an engine for ToyBoxes.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import stat
import subprocess
import sys
import tempfile

MASK32 = (1 << 32) - 1
MASK64 = (1 << 64) - 1
MULTIPLIER = 1099511628211
PRLIMIT = Path("/usr/bin/prlimit")
LIMIT = 128 << 20
TIMEOUT = 10
FULL = 20_000_000
ENGINE_VERSION = {"dlr": "0.2.0", "wasmi": "2.0.6"}
FIXTURES = {
    "calibrate": (121, "67425d03f40998f2435c14c2e38de56674b05278fb1a5db8019b9648be98b66a"),
    "rolling-checksum": (108, "8915a12bbb533b920717080b0a4d3577354b0193dd8786403494443adea4bde4"),
    "state-window": (174, "c569acccd1c41f88a7d1eca5318fc337f4c5b6d5f73eea6b95cb3b69d43a9507"),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def pinned(path, size_limit, expected):
    path = path.absolute()
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= size_limit,
            "expected bounded regular file")
    with path.open("rb") as stream:
        raw = stream.read(size_limit + 1)
    require(len(raw) == info.st_size and digest(raw) == expected, "pinned digest or size mismatch")
    return path, raw


def calibrate(x, adjustment):
    numerator = 37 * x + 11 * adjustment
    scaled = abs(numerator) // 16
    scaled = -scaled if numerator < 0 else scaled
    return min(100_000, max(-100_000, scaled))


def rolling(seed, count):
    state = seed & MASK32
    for idx in range(count):
        state ^= (idx + 0x9E3779B9) & MASK32
        state = ((state << 5) | (state >> 27)) & MASK32
        state = (state * 0x85EBCA6B + 0xC2B2AE35) & MASK32
    return state if state < 1 << 31 else state - (1 << 32)


def window(delta, count, mode):
    state = (7, 2, 1)
    result = []
    for _ in range(count):
        if mode == "fresh":
            state = (7, 2, 1)
        newest, older, _oldest = state
        current = (newest + (2 * delta + 1)) & 0xFFFF
        state = (current, newest, older)
        result.append(17 * current + 5 * newest + older)
    return result


def returned(values):
    acc = 0
    for value in values:
        acc = (acc * MULTIPLIER + (value & MASK32)) & MASK64
    return {"kind": "returned", "first": values[0], "last": values[-1], "checksum": str(acc)}


def strict_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "ambiguous JSON key")
        result[key] = value
    return result


def run(binary, root, args):
    env = {"HOME": str(root), "TMPDIR": str(root), "PATH": str(root / "empty-path"),
           "LC_ALL": "C", "TOYBOXES_HOME": str(root / "absent-pool")}
    cmd = [str(PRLIMIT), f"--as={LIMIT}:{LIMIT}", "--", str(binary), *map(str, args)]
    subprocess_result = subprocess.run(cmd, cwd=root, env=env, capture_output=True, timeout=TIMEOUT)
    require({p.name for p in root.iterdir()} == {"empty-path"}, "runner created an unexpected file")
    return subprocess_result


def invoke(binary, root, name, fixture, pair, *, mode="warm", runs=1, budget=FULL, slice_=FULL):
    result = run(binary, root, [
        fixture, "--fuel", budget, "--slice", slice_, "--runs", runs,
        "--mode", mode, "--", *pair,
    ])
    require(result.returncode == 0 and not result.stderr,
            f"{name}/{fixture}: unexpected runner exit {result.returncode}: {result.stderr[:256]!r}")
    doc = json.loads(result.stdout, object_pairs_hook=strict_object)
    require(doc["schema_version"] == 1 and doc["engine"] == name
            and doc["engine_version"] == ENGINE_VERSION[name] and doc["fixture"] == fixture
            and doc["fixture_bytes"] == FIXTURES[fixture][0] and doc["mode"] == mode and doc["args"] == list(pair) and doc["runs_requested"] == runs
            and doc["fuel_budget_per_run"] == budget and doc["slice_fuel"] == slice_,
            f"{name}/{fixture}: result input metadata differs")
    require(doc["fuel_unit"] == f"{name}_cost_unit", "unexpected fuel unit")
    require(type(doc["runs_completed"]) is int and 0 <= doc["runs_completed"] <= runs
            and type(doc["suspensions"]) is int and doc["suspensions"] >= 0,
            "invalid completed/suspension count")
    used = doc["fuel_used"]
    if name == "dlr" and doc["outcome"]["kind"] == "trap":
        require(used is None, "DLR trap supplied unverified fuel use")
    else:
        attempted = min(runs, doc["runs_completed"] + 1)
        require(type(used) is int and 0 <= used <= attempted * budget, "ran beyond reported budget")
    return {key: doc[key] for key in ("runs_completed", "fuel_unit", "fuel_used", "suspensions", "outcome")}


def semantic(binary, root, engine):
    outputs = {}

    def check(case, fixture, pair, values=None, error=None, mode="warm", runs=1,
              budget=FULL, slice_=FULL):
        observed = invoke(binary, root, engine, fixture, pair, mode=mode, runs=runs,
                          budget=budget, slice_=slice_)
        expected = returned(values) if values is not None else error
        require(observed["outcome"] == expected,
                f"{engine}/{case}: expected {expected}, observed {observed['outcome']}")
        require(observed["runs_completed"] == (runs if values is not None else 0),
                f"{engine}/{case}: wrong completed calls")
        outputs[case] = observed

    for idx, pair in enumerate(((200, -31), (-23, -3), (0, 0), (1_000_000, 1_000_000),
                                (-1_000_000, -1_000_000))):
        check(f"calibrate-{idx}", "calibrate", pair, values=[calibrate(*pair)])
    for idx, pair in enumerate(((-1, 0), (7, 1), (12_345, 7), (2026, 200_000))):
        check(f"rolling-{idx}", "rolling-checksum", pair, values=[rolling(*pair)])
    unreachable = {"kind": "trap", "code": "unreachable"}
    check("ordinary-calibrate-domain-trap", "calibrate", (1_000_001, 0), error=unreachable)
    check("ordinary-count-domain-trap", "rolling-checksum", (10, -1), error=unreachable)

    # Full and sliced executions of the same finite workload. An exhausted
    # batch must never report a completed later call or reuse its context in
    # another invocation. Same-Store post-trap continuation is not a CLI API.
    args = (0x12345678, 1024)
    correct = [rolling(*args)]
    check("full-allowance", "rolling-checksum", args, values=correct)
    check("many-small-slices", "rolling-checksum", args, values=correct, slice_=127)
    require(outputs["full-allowance"]["suspensions"] == 0
            and outputs["many-small-slices"]["suspensions"] > 1,
            f"{engine}: proof did not exercise several resumptions")
    check("fuel-exhausted-no-later-call", "rolling-checksum", args,
          error={"kind": "fuel_exhausted"}, runs=3, budget=31, slice_=7)
    check("fresh-after-exhaustion", "rolling-checksum", args, values=correct, mode="fresh")
    # The allowed planning ceiling is not itself the number of resumes:
    # quick calibration uses only a few tiny grants even at the ceiling.
    check("exact-planned-resume-ceiling", "calibrate", (7, 9), values=[calibrate(7, 9)],
          budget=262_144, slice_=1)
    require(outputs["exact-planned-resume-ceiling"]["suspensions"] > 1,
            f"{engine}: one-unit slicing did not suspend")

    check("state-fresh-one", "state-window", (3, 0), values=window(3, 1, "fresh"), mode="fresh")
    check("state-warm-two", "state-window", (3, 0), values=window(3, 2, "warm"), runs=2)
    check("state-fresh-two-stores", "state-window", (3, 0), values=window(3, 2, "fresh"),
          mode="fresh", runs=2)
    check("state-wrap", "state-window", (-1000, 0), values=window(-1000, 2, "warm"), runs=2)
    check("null-table-slot", "state-window", (3, 1),
          error={"kind": "trap", "code": "indirect_null"}, runs=2)
    check("state-fresh-after-null", "state-window", (3, 0),
          values=window(3, 1, "fresh"), mode="fresh")
    return outputs


def denied(binary, root, engine):
    cases = {
        "unknown-fixture": ["not-reviewed", "--", 1, 2],
        "filename-instead-of-id": ["calibrate.wasm", "--", 1, 2],
        "missing-parameter": ["calibrate", "--", 1],
        "extra-parameter": ["calibrate", "--", 1, 2, 3],
        "not-an-i32": ["calibrate", "--", 2_147_483_648, 0],
        "not-a-budget": ["calibrate", "--fuel", "one", "--", 1, 2],
        "unknown-option": ["calibrate", "--unknown", 1, "--", 1, 2],
        "zero-runs": ["calibrate", "--runs", 0, "--", 1, 2],
        "slice-over-fuel": ["calibrate", "--fuel", 5, "--slice", 6, "--", 1, 2],
        "over-resume-ceiling": ["calibrate", "--fuel", 262_145, "--slice", 1, "--", 1, 2],
        "over-aggregate-fuel": ["calibrate", "--fuel", FULL, "--runs", 17, "--", 1, 2],
    }
    statuses = {}
    for name, args in cases.items():
        actual = run(binary, root, args)
        require(actual.returncode != 0 and not actual.stdout and actual.stderr,
                f"{engine}/{name}: invalid invocation returned a guest result")
        statuses[name] = {"rejected": True, "guest_result": False}
    return statuses


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dlr", type=Path, required=True, help="trusted exact research runner")
    parser.add_argument("--dlr-sha256", required=True)
    parser.add_argument("--wasmi", type=Path, required=True, help="trusted exact research runner")
    parser.add_argument("--wasmi-sha256", required=True)
    parser.add_argument("--fixtures", type=Path, required=True, help="directory of three pinned Wasm fixtures")
    args = parser.parse_args()
    try:
        require(platform.system() == "Linux" and platform.machine().lower() in {"x86_64", "amd64"}
                and PRLIMIT.is_file() and os.geteuid() != 0,
                "checks require unprivileged Linux x86-64")
        blobs = {name: pinned(args.fixtures / f"{name}.wasm", size, sha)[1]
                 for name, (size, sha) in FIXTURES.items()}
        require(all(len(blobs[name]) == size and blobs[name][:8] == b"\x00asm\x01\x00\x00\x00"
                    for name, (size, _) in FIXTURES.items()), "wrong core fixture identity")
        binary_specs = {"dlr": (args.dlr, args.dlr_sha256), "wasmi": (args.wasmi, args.wasmi_sha256)}
        runners = {}
        for engine, (path, sha) in binary_specs.items():
            chosen, encoded = pinned(path, 64 << 20, sha)
            require(all(blob in encoded for blob in blobs.values()), f"{engine}: expected embedded bytes not found")
            runners[engine] = chosen
        reports = {}
        for engine, binary in runners.items():
            with tempfile.TemporaryDirectory(prefix="toyboxes-inplace-conformance-") as directory:
                root = Path(directory).resolve()
                (root / "empty-path").mkdir()
                reports[engine] = {"semantic": semantic(binary, root, engine),
                                   "rejected": denied(binary, root, engine)}
        a, b = reports["dlr"]["semantic"], reports["wasmi"]["semantic"]
        require(a.keys() == b.keys() and all(a[name]["outcome"] == b[name]["outcome"] for name in a),
                "engines disagree on typed terminal outcome")
        require(a["calibrate-0"]["fuel_unit"] != b["calibrate-0"]["fuel_unit"],
                "distinct fuel units must be named")
        for binary, sha in binary_specs.values():
            pinned(binary, 64 << 20, sha)
        print(json.dumps({
            "runners_sha256": {name: item[1] for name, item in binary_specs.items()},
            "fixture_sha256": {name: item[1] for name, item in FIXTURES.items()},
            "per_process_address_space_mib": LIMIT >> 20, "checks": reports,
        }))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
        sys.exit(f"In-place interpreter conformance failed: {error}")


if __name__ == "__main__":
    main()
