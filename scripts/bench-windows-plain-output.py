#!/usr/bin/env python3
"""Compare reviewed Windows PE artifacts using redirected-pipe wall time only."""
import argparse
import hashlib
import itertools
import json
import os
from pathlib import Path
import runpy
import re
import statistics
import subprocess
import tempfile
import threading
import time

ARMS = ("baseline", "candidate")
CASES = ("station_human", "hello_human", "station_json")
PREREG = "a93012801ead29d32b6555a62581d5f03495eecd4d4b8b50a7f45d81d475902b"
ROUNDS = 31
TIMEOUT = 5
CAP = 65536
HELLO = (107, "a62bd9bea6a738f741876f9ef579574e5d63cdcc82ae638a84e4b494e9e0eba5")
STATION = (46757, "c59c27432142a3d7818ffc826ca9f39bb76687ad0c0bc9043f2945d6eccbe074")
TSV = (46653, "db3a861fc124a8387ae2de69c1b88434a041247571ee05d341c25ea61cb1188c")
JSON_STATION = (53792, "ea5029d0ebbdebb0312107a6e39dd1a11cf445d53e1eb3068b2e08b46bd1ebad")


class Rejected(Exception):
    pass


def need(test, reason):
    if not test:
        raise Rejected(reason)


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def seal(blob):
    return {"bytes": len(blob), "sha256": digest(blob)}


def read(path, cap):
    need(path.is_file() and not path.is_symlink(), "input_not_regular")
    with path.open("rb") as f:
        b = f.read(cap + 1)
    need(len(b) <= cap, "input_too_large")
    return b


def pin(path, pair):
    n, h = pair
    need(type(n) is int and 0 < n <= 32 * 1024**2 and isinstance(h, str)
         and re.fullmatch(r"[a-f0-9]{64}", h), "invalid_pin")
    b = read(path, n)
    need(seal(b) == {"bytes": n, "sha256": h}, "input_pin_mismatch")
    return b


def durable(f, item):
    f.write(json.dumps(item, sort_keys=True, separators=(",", ":")) + "\n")
    f.flush()
    os.fsync(f.fileno())


def capture(argv, cwd, env):
    # Dedicated readers drain both binary pipes concurrently. Store only a
    # bounded prefix; abort our own single child on overflow.
    buffers = [bytearray(), bytearray()]
    overflow = threading.Event()
    reader_error = threading.Event()
    start = time.perf_counter_ns()
    try:
        child = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=False)
    except OSError:
        return None, b"", b"", None, "spawn_failed"

    def drain(pipe, target):
        try:
            with pipe:
                while block := pipe.read1(8192):
                    room = CAP - len(target)
                    target.extend(block[:room])
                    if len(block) > room:
                        overflow.set()
                        child.kill()
                        return
        except OSError:
            if not overflow.is_set():
                reader_error.set()

    readers = [threading.Thread(target=drain, args=(fd, b), daemon=True)
               for fd, b in zip((child.stdout, child.stderr), buffers)]
    for thread in readers:
        thread.start()
    deadline = start + TIMEOUT * 1_000_000_000
    reason = None
    try:
        child.wait(timeout=max(0, (deadline - time.perf_counter_ns()) / 1e9))
        for thread in readers:
            thread.join(timeout=max(0, (deadline - time.perf_counter_ns()) / 1e9))
        if any(thread.is_alive() for thread in readers):
            reason = "capture_timeout"
    except subprocess.TimeoutExpired:
        child.kill()
        reason = "child_timeout"
        try:
            child.wait(timeout=1)
        except subprocess.TimeoutExpired:
            reason = "child_timeout_unreaped"
    if reason:
        for thread in readers:
            thread.join(timeout=.1)
    elapsed = time.perf_counter_ns() - start
    reason = reason or ("output_cap" if overflow.is_set() else
                        "pipe_failure" if reader_error.is_set() else None)
    return child.returncode, bytes(buffers[0]), bytes(buffers[1]), elapsed, reason


def check_output(case, out, tsv):
    if case == "station_human":
        return out == tsv
    if case == "hello_human":
        return out == b"Hello, ToyBoxes!\n"
    if case == "station_json" and (len(out), digest(out)) != JSON_STATION:
        return False
    hello = case == "hello_json"
    expected = {"ok": True, "data": [{"name": "run",
                "fuel_used": 70 if hello else 2987,
                "logs": "Hello, ToyBoxes!\n" if hello else tsv.decode("utf-8"),
                "error": None}]}
    return out == (json.dumps(expected, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def p95(samples):
    return sorted(samples)[(95 * len(samples) + 99) // 100 - 1]


def summarize(rows):
    output = {}
    for case, pairs in rows.items():
        need(len(pairs) == ROUNDS, "incomplete_case")
        a, b = ([p[k] for p in pairs] for k in ARMS)
        diff = [x - y for x, y in zip(a, b)]
        d = statistics.median(diff)
        ratio = statistics.median((x - y) / x for x, y in zip(a, b))
        pa, pb = p95(a), p95(b)
        wins = sum(x > 0 for x in diff)
        if case == "station_human":
            passed = d >= 500000 and ratio >= .15 and wins >= 23 and pb <= pa
        else:
            passed = not (-d > 300000 and -ratio > .10) and not (pb - pa > 1000000 and pb / pa > 1.15)
        output[case] = dict(baseline_median_ns=statistics.median(a), candidate_median_ns=statistics.median(b),
                            baseline_p95_ns=pa, candidate_p95_ns=pb, paired_median_saved_ns=d,
                            paired_median_fraction_saved=ratio, wins=wins, passed=passed)
    return {"conclusion": "pass" if all(c["passed"] for c in output.values()) else "no_go",
            "cases": output}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for flag in ("build-dir", "station", "station-log", "hello", "receipt", "summary"):
        p.add_argument("--" + flag, type=Path, required=True)
    a = p.parse_args()
    native = runpy.run_path(str(Path(__file__).with_name("check-windows-detached-pack-review.py")))
    need(native["native_windows_x64"](), "need_native_windows_amd64")
    need(a.build_dir.is_dir() and not a.build_dir.is_symlink()
         and not getattr(a.build_dir.lstat(), "st_file_attributes", 0) & 0x400,
         "build_root_not_private_directory")
    a.build_dir = a.build_dir.resolve()
    need(not a.summary.exists() and a.receipt.resolve() != a.summary.resolve(), "output_exists_or_alias")
    prereg = Path(__file__).resolve().parents[1] / "research/windows-plain-output/prereg.md"
    need(digest(read(prereg, 65536)) == PREREG, "preregistration_pin_mismatch")
    build = read(a.build_dir / "build.json", 256 * 1024)
    meta = json.loads(build)
    binaries = {}
    for arm in ARMS:
        item = meta["binaries"][arm]
        binaries[arm] = pin(a.build_dir / arm / "toyboxes.exe", (item["bytes"], item["sha256"]))
    need(binaries[ARMS[0]] != binaries[ARMS[1]], "identical_executables")
    tsv = pin(a.station_log, TSV)
    modules = {"station-log.wasm": pin(a.station, STATION), "hello.wasm": pin(a.hello, HELLO)}
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
    need("SystemRoot" in env, "missing_systemroot")
    env["PATH"] = ""
    rows = {k: [] for k in CASES}
    old = {}
    with a.receipt.open("x", encoding="utf-8", newline="\n") as journal:
        durable(journal, dict(event="setup", rounds=ROUNDS, build_sha256=digest(build),
                              prereg_sha256=PREREG, driver_sha256=digest(Path(__file__).read_bytes()), bins={k: seal(v) for k, v in binaries.items()}))
        with tempfile.TemporaryDirectory(prefix="toy-windows-plain-", dir=a.build_dir) as scratch:
            root = Path(scratch).resolve()
            need(root.parent == a.build_dir, "scratch_left_build_root")
            for arm, binary in binaries.items():
                (root / arm).mkdir()
                (root / arm / "toyboxes.exe").write_bytes(binary)

            sequence = itertools.count()

            def one(case, arm, phase, index, slot):
                pid = next(sequence)
                cwd = root / str(pid)
                cwd.mkdir()
                name = "hello.wasm" if case.startswith("hello") else "station-log.wasm"
                (cwd / name).write_bytes(modules[name])
                home = cwd / "absent-home"
                argv = [str(root / arm / "toyboxes.exe"), "run", str(cwd / name),
                        "--memory", "8MiB", "--storage", "0B", "--cpu", "1core"]
                if case.endswith("_json"):
                    argv.append("--json")
                key = dict(phase=phase, index=index, slot=slot, case=case, arm=arm, attempt=pid)
                durable(journal, dict(event="attempt", **key))
                try:
                    code, out, err, elapsed, failure = capture(argv, cwd, {**env, "TOYBOXES_HOME": str(home)})
                except (OSError, RuntimeError, subprocess.SubprocessError, KeyboardInterrupt):
                    durable(journal, dict(event="result", **key, returncode=None, wall_ns=None,
                                          stdout=None, stderr=None, failure="capture_interrupted"))
                    raise Rejected("capture_interrupted") from None
                failure = failure or ("exit_status" if code != 0 else "stderr" if err else
                                      "semantic_oracle" if not check_output(case, out, tsv) else
                                      "timer" if not elapsed or elapsed <= 0 else None)
                if not failure:
                    try:
                        if ({p.name for p in cwd.iterdir()} != {name}
                                or read(cwd / name, len(modules[name])) != modules[name]):
                            failure = "scratch_changed"
                    except (OSError, Rejected):
                        failure = "scratch_changed"
                if not failure and old.setdefault(case, digest(out)) != digest(out):
                    failure = "arm_output_mismatch"
                durable(journal, dict(event="result", **key, returncode=code, wall_ns=elapsed,
                                      stdout=seal(out), stderr=seal(err), failure=failure))
                need(not failure, failure)
                return elapsed

            for slot, case in enumerate((*CASES, "hello_json")):
                for arm in ARMS:
                    one(case, arm, "preflight", 0, slot)
            for i in range(ROUNDS):
                for slot, case in enumerate(CASES[i % 3:] + CASES[:i % 3]):
                    order = ARMS[::-1] if i % 2 else ARMS
                    rows[case].append({arm: one(case, arm, "paired", i, slot) for arm in order})
            for arm, binary in binaries.items():
                need(read(root / arm / "toyboxes.exe", len(binary)) == binary, "staged_binary_changed")
        result = summarize(rows)
        durable(journal, {"event": "complete", **result})
    with a.summary.open("x", encoding="utf-8", newline="\n") as f:
        durable(f, result)


if __name__ == "__main__":
    try:
        main()
    except Rejected as exc:
        raise SystemExit(str(exc)) from None
    except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError):
        raise SystemExit("input_or_capture_failure") from None
