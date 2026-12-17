#!/usr/bin/env python3
"""Frozen opt-level s vs 3: exact stock seeds and one paired comparison."""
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
from statistics import median
import subprocess
import tempfile
from time import monotonic, monotonic_ns


ROOT = Path(__file__).resolve().parents[2]
PREREG = "521f548f558519b390ba227e7574f5ef403deed3148922d3fdcfc3d99bafdc65"
STOCK = "fa904723d8013a45dfed47b0e9ac2ebd078f5b150ba12ee5eba0e770caf0f9d5"
CAND = "38fe1986e9cfef376bb5e6f63c2bf84fca16d961362520242a92cb99090c2e31"
HELPER = "68cc981969b6f733b52f22981d9227718f9ecfe1beea0f4aaa8dd33ca7d0e03e"
HELLO = "a62bd9bea6a738f741876f9ef579574e5d63cdcc82ae638a84e4b494e9e0eba5"
MANIFEST = "b704703a1558a951cf6cee8d2f7cc362d21ab684afc7cf8cb7ae0b52554dda1b"
HELLO_REPORT = {"name": "hello", "fuel_used": 70, "logs": "Hello, ToyBoxes!\n", "error": None}
CAP = {"memory": 32 << 20, "storage": 0, "cpu": 4000}
JOB = {"memory": 8 << 20, "storage": 0, "cpu": 1000}
ENV_CAP = re.compile(r"[a-z][a-z0-9-]{0,29}")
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


def seed(a):
    import tomllib
    raw = read(a.fixture / "expected.json", 16384, a.oracle_sha256)
    oracle = json.loads(raw)
    need(set(oracle) == set(NAMES), "oracle names differ")
    d = a.output_dir.resolve()
    d.mkdir(mode=0o700)
    home = d / "pool"
    fixture = d / "fixtures"
    fixture.mkdir(mode=0o700)
    write(fixture / "diffusion.wasm", read(a.fixture / "diffusion.wasm", 16384, WASM))
    write(fixture / "expected.json", raw)

    def call(*args):
        state, code, _, (out, err), _ = capture([a.helper, a.baseline, *args, "--json"], d, env(home))
        need(state == "normal" and code == 0 and USAGE.fullmatch(err), "seed CLI failed")
        result = json.loads(out)
        need(result.keys() == {"ok", "data"} and result["ok"] is True, "seed envelope")
        return result["data"]

    need(call("init", "--memory", "32MiB", "--storage", "0B", "--cpu", "4core") == CAP, "pool differs")
    files = {}
    for name in NAMES:
        fn = fixture / f"{name}.toybox"
        data = read(a.fixture / fn.name, 32768)
        spec = tomllib.loads(data.decode())
        need(spec == {"name": name, "entry": "diffusion.wasm", "runtime": "wasm", "memory": "8MiB",
                      "storage": "0B", "cpu": "1core", "filesystem": "none", "network": "deny",
                      "restart": "never", "env": {"SEED": name.split("-")[1]}}, "wrong reviewed manifest")
        write(fn, data)
        files[fn.name] = digest(data)
        need(call("create", fn) == {"action": "created", "name": name}, "unexpected registration")
    need(call("stats") == {"capacity": CAP, "used": dict.fromkeys(CAP, 0), "running": 0}, "seed not idle")
    cat = read(home / "pool.json", 1 << 20)
    parsed = json.loads(cat)
    need({p.name for p in home.iterdir()} == {"pool.json", "pool.lock"} and parsed["capacity"] == CAP
         and [r["spec"]["name"] for r in parsed["rows"]] == list(NAMES)
         and all(r["state"] == "created" and r["fuel_used"] == 0 and r["error"] is None
                 and r["spec"]["limits"] == JOB for r in parsed["rows"]), "unexpected cold catalog")
    meta = {"catalog_sha256": digest(cat), "catalog_bytes": len(cat),
            "manifest_sha256": files, "oracle_sha256": a.oracle_sha256, "wasm_sha256": WASM}
    with (d / "seed.json").open("x", encoding="utf-8") as f:
        journal(f, meta)
    print(json.dumps(meta, sort_keys=True))


def expected_reports(data, case, fuel):
    if case == "hello":
        return {"hello": HELLO_REPORT}
    return {n: {"name": n, "logs": data[n], "fuel_used": fuel, "error": None} for n in NAMES}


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
    if outcome == "ok":
        if err and not hit:
            outcome = "unexpected_stderr"
        else:
            try:
                event = json.loads(out)
                need(event.keys() == {"ok", "data"} and event["ok"] is True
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
           "wall_ns": elapsed, "rss_kib": rss, "cpu_us": cpu, "canonical_report_sha256": canonical,
           "usage": "valid" if hit and rss and cpu else ("zero" if hit else ("missing" if not err else "invalid")),
           "stdout": {"observed_bytes": counts[0], "captured_bytes": len(out), "sha256": digest(out)},
           "stderr": {"observed_bytes": counts[1], "captured_bytes": len(err), "sha256": digest(err)}}
    journal(j, row)
    need(outcome == "ok", "invalid attempt; read its durable receipt")
    return row


def gate(rows, primary):
    need(len(rows) == 31, "wrong pair count")
    arms = {arm: {k: {q: order_bounds([measured(r[arm][k]) for r in rows], n)
                      for q,n in (("p50", .5), ("p95", .95))}
                  for k in ("wall_ns", "cpu_us", "rss_kib")} for arm in ("s", "3")}
    paired = {}
    for k in ("wall_ns", "cpu_us", "rss_kib"):
        v = [effect(r["s"][k], r["3"][k]) for r in rows]
        paired[k] = {"saving": order_bounds([x[0] for x in v]), "fraction": order_bounds([x[1] for x in v])}

    def lower(k, t):
        return paired[k][t][0]

    def guard(k, absolute, relative):
        x, y = lower(k, "saving"), lower(k, "fraction")
        return not ((x is None or x < -absolute) and (y is None or y < -relative))

    w0, w1 = (arms[t]["wall_ns"]["p95"][0] for t in ("s", "3"))
    r0 = arms["s"]["rss_kib"]["p95"][0]
    r1 = arms["3"]["rss_kib"]["p95"][1]
    rss = lower("rss_kib", "saving")
    faster = sum(r["s"]["cpu_us"] is not None and r["3"]["cpu_us"] is not None
                 and r["s"]["cpu_us"] > r["3"]["cpu_us"] for r in rows)
    tail_abs, tail_pct = (5_000_000, .08) if primary else (1_000_000, .15)
    checks = {"wall_p95": not (w1 - w0 > tail_abs and (w1-w0)/w0 > tail_pct),
              "wall_median": guard("wall_ns", 2_000_000 if primary else 250_000, .05 if primary else .10),
              "rss_p95": r1 is not None and r1-r0 <= 1024,
              "rss_median": rss is not None and rss >= -512}
    if primary:
        c, f = lower("cpu_us", "saving"), lower("cpu_us", "fraction")
        checks.update(cpu=c is not None and f is not None and c >= 2000 and f >= .10, cpu_wins=faster >= 23)
    else:
        checks["cpu_median"] = guard("cpu_us", 250, .10)
    return {"pass": all(checks.values()), "checks": checks, "arms": arms, "paired": paired,
            "cpu_faster_pairs": faster,
            "unknown": {t: {k: sum(r[t][k] is None for r in rows) for k in ("cpu_us", "rss_kib")}
                        for t in arms}}


def compare(a):
    a.candidate = a.candidate.resolve()
    read(a.candidate, 32 << 20, CAND)
    need(0 < a.fuel <= 100_000_000, "exact calibration fuel required")
    seeds = a.seeds.resolve()
    meta = json.loads(read(seeds / "seed.json", 16384, a.seed_sha256))
    cat = read(seeds / "pool/pool.json", 1 << 20, meta["catalog_sha256"])
    data = json.loads(read(seeds / "fixtures/expected.json", 16384, meta["oracle_sha256"]))
    expected = {c: expected_reports(data, c, a.fuel) for c in ("diffusion", "hello")}
    def immutable():
        read(seeds / "pool/pool.json", 1 << 20, meta["catalog_sha256"])
        read(seeds / "fixtures/diffusion.wasm", 16384, WASM)
        read(seeds / "fixtures/expected.json", 16384, meta["oracle_sha256"])
        for n,h in meta["manifest_sha256"].items():
            read(seeds / "fixtures" / n, 32768, h)
    immutable()
    short = {"hello.toybox": read(ROOT / "examples/hello.toybox", 32768, MANIFEST),
             "hello.wasm": read(ROOT / "examples/hello.wasm", 16384, HELLO)}
    dest = a.output_dir.resolve()
    dest.mkdir(mode=0o700)
    rows = {c: [] for c in expected}
    with (dest / "attempts.jsonl").open("x", encoding="utf-8") as j:
        journal(j, {"kind": "setup", "prereg_sha256": PREREG, "driver_sha256": digest(Path(__file__).read_bytes()),
                    "seed_sha256": a.seed_sha256, "stock": STOCK, "candidate": CAND, "helper": HELPER,
                    "per_child_as_mib": 128, "fuel": a.fuel})
        with tempfile.TemporaryDirectory(prefix="toy-native-o3-") as td:
            root = Path(td)
            for i in range(31):
                for slot, case in enumerate(tuple(expected)[::1 if i % 2 == 0 else -1]):
                    order = ("s", "3")[::1 if (i + tuple(expected).index(case)) % 2 == 0 else -1]
                    pair = {"pair": i+1, "order": order, "case_order": slot}
                    for t in order:
                        home = root / f"{case}-{i}-{t}"
                        home.mkdir(mode=0o700)
                        if case == "hello":
                            for n,b in short.items():
                                write(home / n, b)
                        pair[t] = sample(j, {"pair": i+1, "case": case, "case_order": slot, "arm": t},
                                         a.helper, a.baseline if t == "s" else a.candidate,
                                         home, case, cat, expected[case])
                    rows[case].append(pair)
    immutable()
    for n,path,pin in (("s", a.baseline, STOCK), ("3", a.candidate, CAND), ("helper", a.helper, HELPER)):
        read(path, 32 << 20, pin)
    gates = {c: gate(v, c == "diffusion") for c,v in rows.items()}
    with (dest / "summary.json").open("x", encoding="utf-8") as f:
        journal(f, {"pass": all(v["pass"] for v in gates.values()), "gates": gates, "pairs": rows})
    print(json.dumps(gates, sort_keys=True, allow_nan=False))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="mode", required=True)
    s = sub.add_parser("seed")
    for flag in ("baseline", "helper", "fixture", "output-dir"):
        s.add_argument("--"+flag, type=Path, required=True)
    s.add_argument("--oracle-sha256", required=True)
    c = sub.add_parser("compare")
    for flag in ("baseline", "candidate", "helper", "seeds", "output-dir"):
        c.add_argument("--"+flag, type=Path, required=True)
    c.add_argument("--seed-sha256", required=True)
    c.add_argument("--fuel", type=int, required=True)
    a = p.parse_args()
    need(os.geteuid() != 0, "nonroot required")
    read(Path(__file__).with_name("prereg.md"), 16384, PREREG)
    a.baseline, a.helper = a.baseline.resolve(), a.helper.resolve()
    read(a.baseline, 32 << 20, STOCK)
    read(a.helper, 1 << 20, HELPER)
    (seed if a.mode == "seed" else compare)(a)


if __name__ == "__main__":
    main()
