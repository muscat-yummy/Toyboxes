#!/usr/bin/env python3
"""Stock CPU reservation diagnostics; do not run an observation before its gate."""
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
PREREG = "7466d8b1ad5474f238f7de88fffe958eb873204d06c05478cdad88dbe1f14795"
STOCK = "fa904723d8013a45dfed47b0e9ac2ebd078f5b150ba12ee5eba0e770caf0f9d5"
HELPER = "68cc981969b6f733b52f22981d9227718f9ecfe1beea0f4aaa8dd33ca7d0e03e"
PYTHON = "f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c"
TEST = "engine::pacing_probe::stock_pacing_sample"
MARK = b"TOYBOXES_PACING "
CASES = {
    "report": ("python/report.toybox", "6709e1d946ed0c1ee87b11cb352e6525889573d60221b7c0826defba76ba61d9",
               "python/main.py", "177b846fb6a638be19fbdc4e85c9b28ccbdc133c3714f7bef627d0e98a706fa5",
               "Above 34 : [37]\n", 15560953, 32 << 20),
    "hello": ("hello.toybox", "b704703a1558a951cf6cee8d2f7cc362d21ab684afc7cf8cb7ae0b52554dda1b",
              "hello.wasm", "a62bd9bea6a738f741876f9ef579574e5d63cdcc82ae638a84e4b494e9e0eba5",
              "Hello, ToyBoxes!\n", 70, 8 << 20),
}
CAP = {"memory": 64 << 20, "storage": 64 << 10, "cpu": 1000}
ZERO = dict.fromkeys(CAP, 0)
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


def environment(home, payload, case):
    result = {"PATH": "", "HOME": str(home.parent), "TOYBOXES_HOME": str(home), "LC_ALL": "C.UTF-8"}
    if case == "report":
        result["TOYBOXES_PYTHON"] = str(payload)
    return result


def oracle(case):
    c = CASES[case]
    return [{"name": case, "fuel_used": c[5], "logs": c[4], "error": None}]


def seeded_manifest(case, cpu):
    c = CASES[case]
    raw = read(ROOT / "examples" / c[0], 32768, c[1])
    if case == "hello":
        return raw.replace(b'cpu = "0.125core"\n', (b'cpu = "0.25core"\n' if cpu == 250 else b'cpu = "1core"\n'), 1)
    if cpu == 250:
        return raw
    return raw.replace(b"[env]\n", b'cpu = "1core"\n\n[env]\n', 1)


def plain_command(a, home, payload, case, *args):
    p = subprocess.run([a.helper, a.stock, *args, "--json"], cwd=home.parent,
                       env=environment(home, payload, case), stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=20)
    need(p.returncode == 0 and USAGE.fullmatch(p.stderr), "seed CLI status differs")
    data = json.loads(p.stdout)
    need(data.keys() == {"ok", "data"} and data["ok"] is True, "seed CLI envelope differs")
    return data["data"]


def seed(a):
    d = a.output_dir.resolve()
    d.mkdir(mode=0o700)
    payload = d / "f203.wasm"
    write(payload, read(ROOT / "runtimes/python/pocketpy.wasm", 1 << 20, PYTHON))
    seal = {}
    for case, c in CASES.items():
        for cpu in (250, 1000):
            tag = f"{case}-{cpu}"
            files = d / tag
            files.mkdir(mode=0o700)
            entry = files / Path(c[2]).name
            write(entry, read(ROOT / "examples" / c[2], 32768, c[3]))
            manifest = files / f"{case}.toybox"
            b = seeded_manifest(case, cpu)
            write(manifest, b)
            home = files / "pool"
            need(plain_command(a, home, payload, case, "init", "--memory", "64MiB",
                               "--storage", "64KiB", "--cpu", "1core") == CAP, "pool cap mismatch")
            need(plain_command(a, home, payload, case, "create", manifest) ==
                 {"name": case, "action": "created"}, "registration failed")
            need(plain_command(a, home, payload, case, "stats") ==
                 {"capacity": CAP, "used": ZERO, "running": 0}, "seed not idle")
            raw = read(home / "pool.json", 1 << 20)
            parsed = json.loads(raw)
            row = parsed["rows"][0]
            need(len(parsed["rows"]) == 1 and row["state"] == "created" and row["fuel_used"] == 0
                 and row["error"] is None and row["transient"] is False and parsed["capacity"] == CAP
                 and row["spec"]["entry"] == str(entry) and row["spec"]["name"] == case
                 and row["spec"]["limits"] == {"memory": c[6], "storage": 32 << 10, "cpu": cpu}
                 and {p.name for p in home.iterdir()} == {"pool.json", "pool.lock"}, "wrong cold row")
            seal[tag] = {"catalog_sha256": digest(raw), "catalog_bytes": len(raw),
                         "manifest_sha256": digest(b), "entry_sha256": c[3]}
    with (d / "seeds.json").open("x", encoding="utf-8") as f:
        journal(f, seal)
    print(json.dumps(seal, sort_keys=True))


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



def clone(seeds, case, cpu, dest, seal):
    tag = f"{case}-{cpu}"
    base = seeds / tag
    c = CASES[case]
    r = seal[tag]
    raw = read(base / "pool/pool.json", 1 << 20, r["catalog_sha256"])
    need(len(raw) == r["catalog_bytes"], "wrong catalog byte length")
    read(base / f"{case}.toybox", 32768, r["manifest_sha256"])
    read(base / Path(c[2]).name, 32768, c[3])
    dest.mkdir(mode=0o700)
    write(dest / "pool.json", raw)
    write(dest / "pool.lock", b"")
    return json.loads(raw)


def persisted(home, before, case):
    # Check before any recovery-capable CLI read. Keep every other field byte-
    # equivalent at the decoded JSON level, including its original entry/limits.
    r = oracle(case)[0]
    after = json.loads(read(home / "pool.json", 1 << 20))
    expect = dict(before, rows=[dict(before["rows"][0], state="succeeded",
                                    fuel_used=r["fuel_used"], error=None)])
    need(after == expect, "raw_persisted_catalog")
    prefix = "box-" + case.encode().hex()
    need(read(home / (prefix + ".log"), 65536) == r["logs"].encode(), "raw_persisted_log")
    lease = home / (prefix + ".lease")
    need({p.name for p in home.iterdir()} == {"pool.json", "pool.lock", prefix + ".lease", prefix + ".log"}
         and lease.is_file() and not lease.is_symlink(), "unexpected_private_state")
    for path in (lease, home / "pool.lock"):
        with path.open("rb+") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)


def sample(a, log, scope, channel, home, payload, before):
    case, cpu = scope["case"], scope["cpu_m"]
    e = environment(home, payload, case)
    if channel == "probe":
        e.update(TOYBOXES_PACING_HOME=str(home), TOYBOXES_PACING_CASE=case,
                 TOYBOXES_PACING_CPU=str(cpu))
        argv = [a.helper, a.probe, "--exact", TEST, "--nocapture", "--test-threads=1", "--ignored"]
    else:
        argv = [a.helper, a.stock, "start", case, "--json"]
    journal(log, {"kind": "attempt", **scope})
    state, code, wall, (out, err), lengths = capture(argv, home.parent, e)
    match = USAGE.fullmatch(err)
    rss, cpus = (int(match[1]) or None, int(match[2]) or None) if match else (None, None)
    verdict = state if state != "normal" else ("exit_error" if code != 0 else "ok")
    probe = None
    if verdict == "ok":
        if not match and err:
            verdict = "unexpected_stderr"
        else:
            try:
                if channel == "probe":
                    prefix = b"test " + TEST.encode("ascii") + b" ... " + MARK
                    rows = [line[len(mark):] for line in out.splitlines()
                            for mark in (MARK, prefix) if line.startswith(mark)]
                    need(len(rows) == 1 and b"1 passed; 0 failed" in out, "probe_marker")
                    r = json.loads(rows[0])
                    fields = ("turns", "yields", "sleeps", "turn_ns", "sleep_ns")
                    need(r.keys() == {"case", "cpu_m", "reports", "released", *fields}
                         and r["case"] == case and r["cpu_m"] == cpu and r["released"] is True
                         and r["reports"] == oracle(case)
                         and all(type(r[k]) is int and r[k] >= 0 for k in fields)
                         and r["turns"] == r["yields"] + 1, "probe_semantics")
                    if case == "hello":
                        need(r["turns"] == 1 and r["sleeps"] == r["sleep_ns"] == 0, "probe_hello")
                    probe = {k: r[k] for k in fields}
                else:
                    expected = {"ok": True, "data": oracle(case)}
                    need(json.loads(out) == expected, "cli_semantics")
                    canonical = (json.dumps(expected, separators=(",", ":")) + "\n").encode()
                    need(out == canonical, "cli_bytes")
                persisted(home, before, case)
            except ValueError as failure:
                text = str(failure)
                verdict = text if text in {"probe_marker", "probe_semantics", "probe_hello", "cli_semantics",
                    "cli_bytes", "raw_persisted_catalog", "raw_persisted_log", "unexpected_private_state"} else "invalid_result"
            except (TypeError, OSError, KeyError, AttributeError, RecursionError):
                verdict = "invalid_result"
    row = {"kind": "result", **scope, "status": code, "classification": verdict, "wall_ns": wall,
           "cpu_us": cpus, "rss_kib": rss, "probe": probe,
           "usage": "valid" if match and rss and cpus else ("zero" if match else ("missing" if not err else "invalid")),
           "stdout": {"observed_bytes": lengths[0], "captured_bytes": len(out), "sha256": digest(out)},
           "stderr": {"observed_bytes": lengths[1], "captured_bytes": len(err), "sha256": digest(err)}}
    journal(log, row)
    need(verdict == "ok", "invalid observation; see attempt journal")
    return row


def probe_gate(rows):
    need(len(rows) == 5, "wrong attribution pair count")
    low, high = ([r[a]["probe"] for r in rows] for a in ("250", "1000"))
    need(all(x["sleep_ns"] > 0 for x in low), "unproved stock sleep observation")
    savings = [a["sleep_ns"] - b["sleep_ns"] for a, b in zip(low, high)]
    pct = [d/a["sleep_ns"] for d, a in zip(savings, low)]
    hits = sum(d >= 20_000_000 and p >= .5 for d, p in zip(savings, pct))
    fewer = sum(a["turns"] > b["turns"] and a["yields"] > b["yields"] for a, b in zip(low, high))
    return {"pass": median(savings) >= 20_000_000 and median(pct) >= .5 and hits >= 4 and fewer == 5,
            "sleep_median_saving_ns": median(savings), "sleep_median_saving_fraction": median(pct),
            "sleep_joint_pairs": hits, "fewer_turns_and_yields_pairs": fewer}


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


def cli_gate(rows, primary):
    need(len(rows) == 21, "wrong comparison pair count")
    arm = {t: {k: {q: order_bounds([measured(row[t][k]) for row in rows], v)
                     for q,v in (("p50", .5), ("p95", .95))}
               for k in ("wall_ns", "cpu_us", "rss_kib")} for t in ("250", "1000")}
    stats = {}
    for key in ("wall_ns", "cpu_us", "rss_kib"):
        diffs = [effect(r["250"][key], r["1000"][key]) for r in rows]
        stats[key] = {"saving": order_bounds([d[0] for d in diffs]),
                      "fraction": order_bounds([d[1] for d in diffs])}
    def no_regression(key, maximum, ratio):
        lo = stats[key]["saving"][0]
        f = stats[key]["fraction"][0]
        return not ((lo is None or lo < -maximum) and (f is None or f < -ratio))
    faster = sum(r["1000"]["wall_ns"] < r["250"]["wall_ns"] for r in rows)
    rss = stats["rss_kib"]["saving"][0]
    tail_low = arm["250"]["wall_ns"]["p95"][0]
    tail_high = arm["1000"]["wall_ns"]["p95"][0]
    tail = tail_high - tail_low
    checks = {"rss": rss is not None and rss >= -512}
    if primary:
        checks.update(wall=stats["wall_ns"]["saving"][0] >= 20_000_000
                           and stats["wall_ns"]["fraction"][0] >= .25 and faster >= 17,
                      wall_p95=tail <= 0, cpu=no_regression("cpu_us", 1000, .10))
    else:
        checks.update(wall=no_regression("wall_ns", 500_000, .10),
                      wall_p95=not (tail > 1_000_000 and tail/tail_low > .15),
                      cpu=no_regression("cpu_us", 500, .10))
    return {"pass": all(checks.values()), "checks": checks, "arms": arm, "paired": stats,
            "faster_pairs": faster,
            "unknown": {a: {k: sum(row[a][k] is None for row in rows)
                         for k in ("cpu_us", "rss_kib")} for a in arm}}


def series(a, channel):
    a.seeds = a.seeds.resolve()
    payload = a.seeds / "f203.wasm"
    read(payload, 1 << 20, PYTHON)
    seal = json.loads(read(a.seeds / "seeds.json", 16384, a.seed_sha256))
    if channel == "probe":
        a.probe = a.probe.resolve()
        read(a.probe, 32 << 20, a.probe_sha256)
    else:
        receipt = json.loads(read(a.attribution, 1 << 20, a.attribution_sha256))
        need(receipt["gate"]["pass"] is True and receipt["seed_sha256"] == a.seed_sha256
             and receipt["prereg_sha256"] == PREREG, "unproved stock attribution")
    dest = a.output_dir.resolve()
    dest.mkdir(mode=0o700)
    probe = channel == "probe"
    pairs = {"report": []} if probe else {c: [] for c in CASES}
    with (dest / "attempts.jsonl").open("x", encoding="utf-8") as log:
        journal(log, {"kind": "setup", "driver_sha256": digest(Path(__file__).read_bytes()),
                      "seed_sha256": a.seed_sha256, "per_child_as_mib": 128, "prereg_sha256": PREREG,
                      "mode": channel, "stock_sha256": STOCK, "helper_sha256": HELPER,
                      "probe_sha256": a.probe_sha256 if probe else None})
        with tempfile.TemporaryDirectory(prefix="toy-pacing-") as td:
            root = Path(td)
            for i in range(5 if probe else 21):
                cases = tuple(pairs)[::1 if i % 2 == 0 else -1]
                for slot, case in enumerate(cases):
                    order = (250, 1000)[::1 if (i + tuple(pairs).index(case)) % 2 == 0 else -1]
                    pair = {"pair": i+1, "order": order, "case_order": slot}
                    for cpu in order:
                        home = root / f"{case}-{i}-{cpu}"
                        before = clone(a.seeds, case, cpu, home, seal)
                        pair[str(cpu)] = sample(a, log, {"case": case, "pair": i+1, "cpu_m": cpu,
                                                        "case_order": slot}, channel, home, payload, before)
                    pairs[case].append(pair)
    read(payload, 1 << 20, PYTHON)
    for tag, r in seal.items():
        case = tag.split("-")[0]
        read(a.seeds / tag / "pool/pool.json", 1 << 20, r["catalog_sha256"])
        read(a.seeds / tag / Path(CASES[case][2]).name, 32768, r["entry_sha256"])
        read(a.seeds / tag / (case+".toybox"), 32768, r["manifest_sha256"])
    gate = probe_gate(pairs["report"]) if probe else {c: cli_gate(v, c == "report") for c, v in pairs.items()}
    summary = {"gate": gate, "pairs": pairs, "per_child_as_mib": 128,
               "prereg_sha256": PREREG, "seed_sha256": a.seed_sha256}
    with (dest / "summary.json").open("x", encoding="utf-8") as f:
        journal(f, summary)
    print(json.dumps(gate, sort_keys=True, allow_nan=False))

def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="mode", required=True)
    for mode in ("seed", "probe", "cli"):
        s = sub.add_parser(mode)
        for flag in ("stock", "helper", "output-dir"):
            s.add_argument("--"+flag, required=True, type=Path)
        if mode != "seed":
            s.add_argument("--seeds", required=True, type=Path)
            s.add_argument("--seed-sha256", required=True)
            extra = "probe" if mode == "probe" else "attribution"
            s.add_argument("--"+extra, required=True, type=Path)
            s.add_argument("--"+extra+"-sha256", required=True)
    a = p.parse_args()
    need(os.geteuid() != 0, "nonroot required")
    read(Path(__file__).with_name("prereg.md"), 16384, PREREG)
    a.stock, a.helper = a.stock.resolve(), a.helper.resolve()
    read(a.stock, 32 << 20, STOCK)
    read(a.helper, 1 << 20, HELPER)
    if a.mode == "seed":
        seed(a)
    else:
        series(a, a.mode)



if __name__ == "__main__":
    main()
