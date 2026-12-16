#!/usr/bin/env python3
"""Local parallel-owner lifecycle check with reviewed finite guest inputs.

The child processes use /usr/bin/prlimit and an empty PATH. This is an observed
local Linux behavior check, not a provider test or a memory/latency guarantee.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import platform
import signal
import subprocess
import tempfile
import threading
import time

PRLIMIT = Path("/usr/bin/prlimit")
CAP_BYTES = 128 << 20
GUEST_BYTES = 8 << 20
FUEL_BUDGET = 200_000_000
TIMEOUT = 5
FIXTURE = Path(__file__).resolve().parents[1] / "examples" / "hosting" / "counter.wasm"
FIXTURE_SHA = "647e9a5a647a5d4a3fd39a09eeeea06f210012780819f58f881f2af3d8ce1730"
MANIFEST = f"""entry = "counter.wasm"
memory = "8MiB"
cpu = "0.001core"
storage = "0B"
fuel = {FUEL_BUDGET}
filesystem = "none"
network = "deny"
"""


def need(condition, message):
    if not condition:
        raise RuntimeError(message)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def charge(count):
    return {"cpu": count, "memory": count * GUEST_BYTES, "storage": 0}


def result(code, stdout, stderr, expected=None):
    need(not stderr, "unexpected CLI stderr")
    doc = json.loads(stdout)
    error = doc.get("error")
    if expected is None:
        need(code == 0 and doc["ok"] is True and error is None, "unsuccessful CLI call")
    else:
        need(code == 1 and doc["ok"] is False and error and error["code"] == expected,
             f"expected {expected}, got {error}")
    return doc.get("data")


class Pool:
    def __init__(self, binary, root, slots):
        self.root = root
        self.slots = slots
        self.capacity = charge(slots)
        if slots == 2:
            self.capacity["cpu"] += 2  # memory is the first binding limit
        else:
            self.capacity["memory"] += 2 * GUEST_BYTES  # CPU is first
        self.binary = binary
        self.case = root / "case"
        self.case.mkdir()
        self.env = {
            "HOME": str(root), "TMPDIR": str(root), "PATH": "", "LC_ALL": "C",
            "TOYBOXES_HOME": str(root / "pool"),
        }
        self.children = []
        self.children_lock = threading.Lock()
        self.maximum_observed = 0

    def argv(self, *args):
        return [str(PRLIMIT), f"--as={CAP_BYTES}:{CAP_BYTES}", "--", str(self.binary),
                *args, "--json"]

    def cli(self, *args, expected=None):
        run = subprocess.run(
            self.argv(*args), cwd=self.case, env=self.env, capture_output=True, timeout=TIMEOUT,
        )
        return result(run.returncode, run.stdout, run.stderr, expected)

    def owner(self, name):
        child = subprocess.Popen(
            self.argv("start", name), cwd=self.case, env=self.env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        with self.children_lock:
            self.children.append(child)
        return child

    def launch_together(self, names):
        gate = threading.Barrier(len(names), timeout=TIMEOUT)

        def gated(name):
            gate.wait()
            return self.owner(name)

        with ThreadPoolExecutor(max_workers=len(names)) as executor:
            futures = {name: executor.submit(gated, name) for name in names}
        return {name: future.result() for name, future in futures.items()}

    def rows(self):
        records = self.cli("list")
        rows = {row["name"]: row for row in records}
        need(len(rows) == len(records), "duplicate listed registration")
        count = sum(row["state"] in {"running", "stopping"} for row in rows.values())
        need(count <= self.slots, "active registrations exceed capacity")
        self.maximum_observed = max(count, self.maximum_observed)
        return rows

    def stats(self, count=None):
        stats = self.cli("stats")
        actual = stats["running"]
        need(0 <= actual <= self.slots and stats["capacity"] == self.capacity
             and stats["used"] == charge(actual), "inconsistent pool reservation")
        self.maximum_observed = max(actual, self.maximum_observed)
        if count is not None:
            need(actual == count, f"expected {count} active reservations, got {actual}")
        return actual

    def wait_full(self, owners):
        stop = time.monotonic() + TIMEOUT
        while time.monotonic() < stop:
            rows = self.rows()
            running = {name for name, row in rows.items() if row["state"] == "running"}
            if len(running) == self.slots:
                need(running <= owners.keys(), "unknown owner active")
                for name in running:
                    self.check_live_cap(owners[name])
                self.stats(self.slots)
                return running
            self.stats()
            time.sleep(0.005)
        raise RuntimeError("did not observe a full pool in time")

    def check_live_cap(self, child):
        need(child.poll() is None, "expected owner to be active")
        proc = Path("/proc") / str(child.pid)
        need((proc / "exe").resolve(strict=True) == self.binary, "unexpected foreground executable")
        lines = (proc / "limits").read_text().splitlines()
        parsed = [line.split()[-3:] for line in lines if line.startswith("Max address space ")]
        need(parsed == [[str(CAP_BYTES), str(CAP_BYTES), "bytes"]],
             "foreground owner does not have the expected address-space limit")

    def wait_exit(self, child, expected):
        out, err = child.communicate(timeout=TIMEOUT)
        return result(child.returncode, out, err, expected)

    def stop(self, name, child):
        self.cli("stop", name)
        report = self.wait_exit(child, "E_STOPPED")
        need(report and len(report) == 1, "wrong cancelled report count")
        item = report[0]
        need(item["name"] == name and item["error"]["code"] == "E_STOPPED"
             and 0 <= item["fuel_used"] <= FUEL_BUDGET and item["logs"] == "",
             "unexpected cancelled report")
        row = self.rows()[name]
        need(row["state"] == "stopped" and row["error"]["code"] == "E_STOPPED"
             and row["fuel_used"] == item["fuel_used"], "incorrect persisted stopped row")

    def interrupt(self, child):
        need(child.poll() is None, "owner exited before the interruption test")
        child.kill()
        out, err = child.communicate(timeout=TIMEOUT)
        need(child.returncode == -signal.SIGKILL and not out and not err,
             "wrong abrupt-owner termination")

    def clean_up(self):
        for child in self.children:
            if child.poll() is None:
                child.kill()  # Only subprocesses created by this test are touched.
        for child in self.children:
            child.communicate(timeout=TIMEOUT)

    def check(self, fixture):
        (self.case / "counter.wasm").write_bytes(fixture)
        names = [f"job-{n:02}" for n in range(self.slots + 2)]
        self.cli("init", "--memory", f'{self.capacity["memory"] >> 20}MiB',
                 "--cpu", f'0.{self.capacity["cpu"]:03d}core', "--storage", "0B")
        for name in names:
            (self.case / f"{name}.toybox").write_text(MANIFEST, encoding="utf-8")
            self.cli("create", f"{name}.toybox")
        self.stats(0)

        contenders = self.launch_together(names)
        active = self.wait_full(contenders)
        winners = sorted(active)
        losers = sorted(contenders.keys() - active)
        need(len(losers) == 2, "wrong count of rejected contenders")
        for name in losers:
            need(self.wait_exit(contenders[name], "E_POOL") is None,
                 "rejected contender has a guest result")
            need(self.rows()[name]["state"] == "created", "failed admission changed registration")
        active_owners = {name: contenders[name] for name in active}
        first = winners[0]
        need(self.cli("start", first, expected="E_BUSY") is None,
             "duplicate owner unexpectedly returned a guest result")
        self.stats(self.slots)

        # Stop one owner and refill only its vacancy. Its siblings remain live.
        self.stop(first, active_owners.pop(first))
        self.stats(self.slots - 1)
        for child in active_owners.values():
            self.check_live_cap(child)
        refill = losers[0]
        active_owners[refill] = self.owner(refill)
        need(self.wait_full(active_owners) == active_owners.keys(), "vacancy did not refill")

        # Recover a different independent owner while at least one peer still runs.
        victim = winners[1]
        self.interrupt(active_owners.pop(victim))
        row = self.rows()[victim]
        need(row["state"] == "interrupted" and row["error"]["code"] == "E_INTERRUPTED",
             "wrong abandoned lease recovery")
        self.stats(self.slots - 1)
        for child in active_owners.values():
            self.check_live_cap(child)
        active_owners[victim] = self.owner(victim)
        need(self.wait_full(active_owners) == active_owners.keys(), "recovered lease did not refill")

        for remaining, name in zip(range(self.slots - 1, -1, -1), sorted(active_owners)):
            self.stop(name, active_owners[name])
            self.stats(remaining)
        final = self.rows()
        need(set(final) == set(names), "registration disappeared")
        need(final[losers[1]]["state"] == "created", "untouched contender changed state")
        need(all(final[name]["state"] == "stopped" for name in names if name != losers[1]),
             "bad final terminal states")
        self.stats(0)
        return {
            "slots": self.slots,
            "capacity": self.capacity,
            "winners": winners,
            "pool_rejections": losers,
            "peak_observed_slots": self.maximum_observed,
            "selective_stop": first,
            "readmitted_after_stop": refill,
            "interrupted_then_readmitted": victim,
            "final_reservations": 0,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--rounds-per-capacity", type=int, default=13)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    need(platform.system() == "Linux" and PRLIMIT.is_file() and os.geteuid() != 0,
         "requires Linux, /usr/bin/prlimit and an unprivileged user")
    need(1 <= args.rounds_per_capacity <= 30, "round count outside 1..30")
    binary = args.binary.resolve(strict=True)
    output = args.output.resolve()
    need(not output.exists() and output.parent.is_dir(), "output must be a fresh file")
    need(sha256(binary) == args.sha256, "binary hash differs from expected")
    fixture = FIXTURE.read_bytes()
    need(hashlib.sha256(fixture).hexdigest() == FIXTURE_SHA, "known counter fixture differs")
    observations = []
    for n in range(1, args.rounds_per_capacity + 1):
        for slots in (2, 4) if n % 2 else (4, 2):
            with tempfile.TemporaryDirectory(prefix="parallel-owner-", dir=output.parent) as fresh:
                pool = Pool(binary, Path(fresh), slots)
                try:
                    observations.append({"round": n, **pool.check(fixture)})
                finally:
                    pool.clean_up()
    need(sha256(binary) == args.sha256, "binary changed during verification")
    with output.open("x", encoding="utf-8") as out:
        json.dump({
            "schema_version": 1,
            "host": {"system": platform.system(), "architecture": platform.machine(),
                     "kernel": platform.release(), "unprivileged": True},
            "per_child_address_space_bytes": CAP_BYTES,
            "binary_sha256": args.sha256,
            "guest_sha256": FIXTURE_SHA,
            "rounds_per_capacity": args.rounds_per_capacity,
            "observations": observations,
        }, out, indent=2)
        out.write("\n")
    print(f"{len(observations)} local parallel-owner rounds passed")


def cancelled(signum, _frame):
    raise SystemExit(128 + signum)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, cancelled)
    main()
