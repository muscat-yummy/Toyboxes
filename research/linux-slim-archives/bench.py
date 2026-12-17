#!/usr/bin/env python3
"""Fixed native GNU versus musl Slim archives: one paired comparison."""
import argparse
import fcntl
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import selectors
import signal
import subprocess
import tempfile
from time import monotonic, monotonic_ns


ROOT = Path(__file__).resolve().parents[2]
PREREG = "e166fecdc9353f9d958940f8d91cf30eaffd0cce1b5f2a9d7aea8a0cb055f34f"
GNU = "7855a55254794e5824594424a417f1a7a2d5d5c256358d44e77f230691c0a8d3"
MUSL = "8d501898f5fb3ce6b707c66a6d424d78b88f2db707e127d53623a152aebc63d7"
HELPER = "68cc981969b6f733b52f22981d9227718f9ecfe1beea0f4aaa8dd33ca7d0e03e"
HELLO = "a62bd9bea6a738f741876f9ef579574e5d63cdcc82ae638a84e4b494e9e0eba5"
MANIFEST = "b704703a1558a951cf6cee8d2f7cc362d21ab684afc7cf8cb7ae0b52554dda1b"
HELLO_REPORT = {"name": "hello", "fuel_used": 70, "logs": "Hello, ToyBoxes!\n", "error": None}
CAP = {"memory": 32 << 20, "storage": 0, "cpu": 4000}
JOB = {"memory": 8 << 20, "storage": 0, "cpu": 1000}

USAGE = re.compile(rb"maxrss_kib=(\d{1,20})\nchild_cpu_us=(\d{1,20})\n")
def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(data):
    return sha256(data).hexdigest()


def read(path, limit, pin=None):
    need(path.is_file() and not path.is_symlink(), "nonregular input")
    with path.open("rb") as f:
        data = f.read(limit + 1)
    need(0 < len(data) <= limit and (pin is None or digest(data) == pin), "input differs")
    return data


def write(path, data):
    with path.open("xb") as f:
        f.write(data)


def journal(f, row):
    f.write(json.dumps(row, sort_keys=True, allow_nan=False) + "\n")
    f.flush()
    os.fsync(f.fileno())


OUT_CAP = 16384
TIMEOUT = 30

def capture(argv, cwd, env):
    bufs = [bytearray(), bytearray()]
    seen = [0, 0]
    state = "normal"
    code = None
    start = monotonic_ns()
    try:
        proc = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, start_new_session=True,
                                env=env)
    except OSError:
        state = "launch_error"
    else:
        deadline = monotonic() + TIMEOUT
        try:
            with selectors.DefaultSelector() as selector:
                for i, f in enumerate((proc.stdout, proc.stderr)):
                    selector.register(f, selectors.EVENT_READ, i)
                while selector.get_map() and state == "normal":
                    events = selector.select(max(0, deadline - monotonic()))
                    if not events or monotonic() >= deadline:
                        state = "timeout"
                        break
                    for key, _ in events:
                        i = key.data
                        b = os.read(key.fd, 4096)
                        if not b:
                            selector.unregister(key.fileobj)
                            continue
                        seen[i] += len(b)
                        bufs[i].extend(b[:max(0, OUT_CAP - len(bufs[i]))])
                        if seen[i] > OUT_CAP:
                            state = "output_cap"
                            break
            if state == "normal":
                try:
                    code = proc.wait(timeout=max(0, deadline - monotonic()))
                except subprocess.TimeoutExpired:
                    state = "timeout"
        except OSError:
            state = "capture_error"
        except KeyboardInterrupt:
            state = "interrupted"
        finally:
            if code is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                code = proc.wait()
            proc.stdout.close()
            proc.stderr.close()
    return state, code, monotonic_ns() - start, tuple(map(bytes, bufs)), seen



def order_bounds(series, q=.5):
    k = math.ceil(q * len(series)) - 1
    x = [sorted(v[i] for v in series)[k] for i in (0, 1)]
    return [v if math.isfinite(v) else None for v in x]


def measured(v):
    return (0, math.inf) if v is None else (v, v)


def effect(low, high):
    if low is None or high is None:
        ll, lu = measured(low)
        hl, hu = measured(high)
        return (ll-hu, lu-hl), (-math.inf, 1)
    return (low-high,) * 2, ((low-high)/low,) * 2


NAMES = ("diffusion-17", "diffusion-29", "diffusion-43", "diffusion-61")
WASM = "db4d93522512d3a697bf11b52d61bf94d22368c2c7340ab34123f44efc88b144"


def env(home):
    return {"PATH": "", "HOME": str(home.parent), "TOYBOXES_HOME": str(home), "LC_ALL": "C.UTF-8"}


def expected_reports(data, case):
    if case == "hello":
        return {"hello": HELLO_REPORT}
    return {n: {"name": n, "logs": data[n], "fuel_used": 20_552_179, "error": None} for n in NAMES}


def verify_finished(home, before, reports):
    after = json.loads(read(home / "pool.json", 1 << 20))
    want = [dict(r, state="succeeded", fuel_used=reports[r["spec"]["name"]]["fuel_used"], error=None)
            for r in before["rows"]]
    need(after == dict(before, rows=want), "catalog_state")
    expected = {"pool.json", "pool.lock"}
    for n, r in reports.items():
        prefix = "box-" + n.encode().hex()
        need(read(home / (prefix+".log"), 65536) == r["logs"].encode(), "catalog_log")
        expected.update((prefix+".log", prefix+".lease"))
    need({p.name for p in home.iterdir()} == expected, "host_state")
    for n in expected - {"pool.json"}:
        path = home / n
        need(path.is_file() and not path.is_symlink(), "host_state")
        if n == "pool.lock" or n.endswith(".lease"):
            with path.open("rb+") as f:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)


def sample(j, scope, helper, exe, directory, case, catalog, reports):
    home = directory / "pool"
    if case == "diffusion":
        home.mkdir(mode=0o700)
        write(home / "pool.json", catalog)
        write(home / "pool.lock", b"")
        args = ["start", *NAMES]
    else:
        args = ["run", "hello.toybox"]
    prior = {p.name: digest(p.read_bytes()) for p in directory.iterdir() if p.is_file()}
    journal(j, {"kind": "attempt", **scope})
    state, code, elapsed, (out, err), counts = capture([helper, exe, *args, "--json"],
                                                      directory, env(home))
    hit = USAGE.fullmatch(err)
    rss, cpu = (int(hit[1]) or None, int(hit[2]) or None) if hit else (None, None)
    outcome = state if state != "normal" else ("exit_error" if code != 0 else "ok")
    canonical = None
    observed_fuel = None
    error_code = None
    try:
        event = json.loads(out)
        if type(event) is dict:
            error = event.get("error")
            if type(error) is dict:
                code_value = error.get("code")
                if isinstance(code_value, str) and code_value in {
                    "E_USAGE", "E_IO", "E_CONFIG", "E_POOL", "E_BUSY", "E_STATE",
                    "E_MODULE", "E_ENGINE", "E_TRAP", "E_FUEL", "E_MEMORY", "E_ENTRY",
                    "E_IMPORT", "E_STOPPED", "E_INTERRUPTED", "E_QUANTUM", "E_SIZE",
                    "E_DENIED", "E_QUOTA", "E_PATH", "E_NOT_FOUND", "E_INSTANTIATE",
                }:
                    error_code = code_value
            observed = event.get("data")
            if type(observed) is list:
                observed_fuel = {r["name"]: r["fuel_used"] for r in observed[:8]
                                 if type(r) is dict and isinstance(r.get("name"), str)
                                 and r["name"] in reports and type(r.get("fuel_used")) is int
                                 and 0 <= r["fuel_used"] <= 100_000_000}
    except (ValueError, TypeError, RecursionError):
        event = None
    if outcome == "ok":
        if err and not hit:
            outcome = "unexpected_stderr"
        else:
            try:
                need(type(event) is dict and event.keys() == {"ok", "data"} and event["ok"] is True
                     and type(event["data"]) is list, "cli_envelope")
                observed = event["data"]
                need(len(observed) == len(reports)
                     and {r["name"]: r for r in observed} == reports, "report_oracle")
                canonical = digest(json.dumps(reports, sort_keys=True, separators=(",", ":")).encode())
                if case == "diffusion":
                    verify_finished(home, json.loads(catalog), reports)
                else:
                    need(not home.exists() and not home.is_symlink(), "host_state")
                need({p.name: digest(p.read_bytes()) for p in directory.iterdir() if p.is_file()} == prior
                     and {p.name for p in directory.iterdir()} ==
                     (prior.keys() | ({"pool"} if case == "diffusion" else set())), "host_state")
            except ValueError as failure:
                outcome = str(failure) if str(failure) in {"catalog_state", "catalog_log", "host_state",
                    "cli_envelope", "report_oracle"} else "invalid_result"
            except (KeyError, TypeError, OSError, AttributeError, RecursionError):
                outcome = "invalid_result"
    row = {"kind": "result", **scope, "status": code, "classification": outcome,
           "wall_ns": elapsed, "rss_kib": rss, "cpu_us": cpu, "canonical_report_sha256": canonical, "fuel_observed": observed_fuel, "error_code_observed": error_code,
           "usage": "valid" if hit and rss and cpu else ("zero" if hit else ("missing" if not err else "invalid")),
           "stdout": {"observed_bytes": counts[0], "captured_bytes": len(out), "sha256": digest(out)},
           "stderr": {"observed_bytes": counts[1], "captured_bytes": len(err), "sha256": digest(err)}}
    journal(j, row)
    need(elapsed > 0, "invalid wall clock")
    need(outcome == "ok", "invalid attempt; read its durable receipt")
    return row


ARMS = ("gnu", "musl")
CASES = ("diffusion", "hello")
PROVENANCE = "71992e48fc2cc020e870658f18383fd143dec293b6d745f8e287a5118d9cee97"
ORACLE = "00388ef06d91443f2ab23779ae4ea266476137f7599de2028f1523fa88dad0b5"


def p95_guard(arms, metric, limit, fraction):
    # Unknowns can make musl's upper bound infinite. Using the minimum
    # possible GNU baseline gives the worst version of both thresholds.
    low = arms["gnu"][metric]["p95"][0]
    high = arms["musl"][metric]["p95"][1]
    return high is not None and low is not None and (
        high - low <= limit or high - low <= fraction * low
    )


def gate(rows, case):
    need(len(rows) == 31, "wrong pair count")
    metrics = ("wall_ns", "cpu_us", "rss_kib")
    arms = {
        arm: {metric: {name: order_bounds([measured(r[arm][metric]) for r in rows], q)
                       for name, q in (("p50", .5), ("p95", .95))}
              for metric in metrics}
        for arm in ARMS
    }
    paired = {}
    for metric in metrics:
        bounds = [effect(r["gnu"][metric], r["musl"][metric]) for r in rows]
        paired[metric] = {"saving": order_bounds([b[0] for b in bounds]),
                          "fraction": order_bounds([b[1] for b in bounds]),
                          "known_musl_lower": sum(b[0][0] == b[0][1] and b[0][0] > 0
                                                  for b in bounds)}
    if case == "diffusion":
        rss = paired["rss_kib"]
        a, b = rss["saving"][0], rss["fraction"][0]
        checks = {
            "rss_saving": a is not None and b is not None and a >= 256 and b >= .08,
            "rss_wins": rss["known_musl_lower"] >= 23,
            "cpu_p95": p95_guard(arms, "cpu_us", 5000, .10),
            "wall_p95": p95_guard(arms, "wall_ns", 8_000_000, .10),
        }
    else:
        checks = {"wall_p95": p95_guard(arms, "wall_ns", 1_000_000, .25)}
    return {"pass": all(checks.values()), "checks": checks, "arms": arms, "paired": paired,
            "unknown": {a: {k: sum(r[a][k] is None for r in rows) for k in metrics} for a in ARMS}}


def verify_tmpfs(path):
    # Reject a mismatched mount rather than silently timing a different backing store.
    best = (-1, "")
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        left, right = line.split(" - ", 1)
        mount = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), left.split()[4])
        if path.is_relative_to(mount) and len(mount) >= best[0]:
            best = (len(mount), right.split()[0])
    need(best[1] == "tmpfs", "scratch must be trusted tmpfs")


def compare(a):
    bins = {"gnu": a.gnu.resolve(), "musl": a.musl.resolve()}
    helper = a.helper.resolve()
    pins = {"gnu": GNU, "musl": MUSL}
    for arm, path in bins.items():
        read(path, 32 << 20, pins[arm])
    read(helper, 1 << 20, HELPER)
    qa_bytes = read(a.qa, 1 << 20, a.qa_sha256)
    qa = json.loads(qa_bytes)
    need(qa["prereg_sha256"] == PREREG and qa["elf_sha256"] == pins
         and qa["oracle_sha256"] == ORACLE and qa["wasm_sha256"] == WASM
         and qa["untimed"] is True and qa["external_per_child_as_mib"] == 128
         and set(qa["arms"]) == set(ARMS), "independent QA source mismatch")
    seeds = a.seeds.resolve()
    meta = json.loads(read(seeds / "seed.json", 16384, a.seed_sha256))
    need(meta["oracle_sha256"] == ORACLE and meta["wasm_sha256"] == WASM, "seed was not reviewed")
    need(set(meta["manifest_sha256"]) == {name+".toybox" for name in NAMES}, "wrong seed manifests")
    cat = read(seeds / "pool/pool.json", 1 << 20, meta["catalog_sha256"])
    seed = json.loads(cat)
    need(len(cat) == meta["catalog_bytes"] and seed["capacity"] == CAP
         and [r["spec"]["name"] for r in seed["rows"]] == list(NAMES)
         and all(r["state"] == "created" and r["fuel_used"] == 0 and r["error"] is None
                 and r["transient"] is False and r["spec"]["limits"] == JOB
                 and r["spec"]["entry"] == str(seeds / "fixtures/diffusion.wasm")
                 for r in seed["rows"]), "wrong idle seed")
    source = seeds / "fixtures"
    data = json.loads(read(source / "expected.json", 16384, ORACLE))
    need(set(data) == set(NAMES), "wrong oracle")
    expected = {case: expected_reports(data, case) for case in CASES}
    need(qa["seed_catalog_sha256"] == meta["catalog_sha256"]
         and qa["seed_catalog_bytes"] == len(cat)
         and qa["manifest_sha256"] == meta["manifest_sha256"], "QA seed mismatch")
    for arm in ARMS:
        aqa = qa["arms"][arm]
        need(aqa["hello_home_absent"] is True and aqa["all_leases_released"] is True
             and aqa["hello_fuel"] == 70 and aqa["diffusion_fuel_each"] == 20_552_179
             and aqa["reports"] == expected["diffusion"]
             and all(re.fullmatch(r"[0-9a-f]{64}", aqa[k]) for k in
                     ("hello_stdout_sha256", "diffusion_stdout_sha256")), "QA not verified")
    provenance = json.loads(read(Path(__file__).with_name("provenance.json"), 32768, PROVENANCE))
    need(all(provenance["arms"][arm]["elf_sha256"] == pins[arm] for arm in ARMS), "provenance changed")

    def immutable():
        read(seeds / "pool/pool.json", 1 << 20, meta["catalog_sha256"])
        read(source / "diffusion.wasm", 16384, WASM)
        read(source / "expected.json", 16384, ORACLE)
        for name, pin in meta["manifest_sha256"].items():
            read(source / name, 32768, pin)

    immutable()
    short = {"hello.toybox": read(ROOT / "examples/hello.toybox", 32768, MANIFEST),
             "hello.wasm": read(ROOT / "examples/hello.wasm", 16384, HELLO)}
    scratch = a.scratch.resolve()
    verify_tmpfs(scratch)
    verify_tmpfs(seeds)
    dest = a.output_dir.resolve()
    dest.mkdir(mode=0o700)
    rows = {case: [] for case in CASES}
    with (dest / "attempts.jsonl").open("x", encoding="utf-8") as j:
        journal(j, {"kind": "setup", "prereg_sha256": PREREG, "driver_sha256": digest(Path(__file__).read_bytes()),
                    "seed_sha256": a.seed_sha256, "qa_sha256": a.qa_sha256, "provenance_sha256": PROVENANCE,
                    "elf": pins, "helper_sha256": HELPER, "oracle_sha256": ORACLE, "wasm_sha256": WASM,
                    "per_child_as_mib": 128, "diffusion_fuel_each": 20_552_179, "hello_fuel": 70})
        with tempfile.TemporaryDirectory(prefix="toy-linux-slim-archives-", dir=scratch) as td:
            root = Path(td)
            for i in range(31):
                for slot, case in enumerate(CASES[::1 if i % 2 == 0 else -1]):
                    order = ARMS[::1 if (i + CASES.index(case)) % 2 == 0 else -1]
                    pair = {"pair": i+1, "order": order, "case_order": slot}
                    for arm in order:
                        home = root / f"{case}-{i}-{arm}"
                        home.mkdir(mode=0o700)
                        if case == "hello":
                            for name, b in short.items():
                                write(home / name, b)
                        pair[arm] = sample(j, {"pair": i+1, "case": case, "case_order": slot, "arm": arm},
                                           helper, bins[arm], home, case, cat, expected[case])
                        immutable()
                    rows[case].append(pair)
    immutable()
    for arm, path in bins.items():
        read(path, 32 << 20, pins[arm])
    read(helper, 1 << 20, HELPER)
    gates = {case: gate(values, case) for case, values in rows.items()}
    with (dest / "summary.json").open("x", encoding="utf-8") as f:
        journal(f, {"pass": all(v["pass"] for v in gates.values()), "gates": gates, "pairs": rows})
    print(json.dumps(gates, sort_keys=True, allow_nan=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("gnu", "musl", "helper", "seeds", "qa", "output-dir", "scratch"):
        parser.add_argument("--" + arg, type=Path, required=True)
    for arg in ("seed-sha256", "qa-sha256"):
        parser.add_argument("--" + arg, required=True)
    a = parser.parse_args()
    need(os.geteuid() != 0 and os.uname().sysname == "Linux" and os.uname().machine == "x86_64",
         "nonroot x86-64 Linux required")
    read(Path(__file__).with_name("prereg.md"), 16384, PREREG)
    compare(a)


if __name__ == "__main__":
    main()
