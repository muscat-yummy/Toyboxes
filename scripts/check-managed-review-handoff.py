#!/usr/bin/env python3
"""Check one disposable managed home with two exact reviewed Linux static builds.

Both binaries are 0.1.0-alpha.1. This scope is not a general migration,
provider, performance, older-release or aggregate host-memory guarantee.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import signal
import stat
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
PRLIMIT = Path("/usr/bin/prlimit")
AS_LIMIT = 128 << 20
VERSION = "0.1.0-alpha.1"
BINARIES = {
    "old": (2_042_240, "6c004cc885e786f172d270ab3c1895d8886a0f9d3b794d1fd6928828de7f04c4"),
    "current": (2_044_768, "308a47500175d80c560a504b5259fbbd4b6d15e8765eccc4a8560ce0de56a405"),
}
GUESTS = {
    "hello": ("examples/hello.wasm", 107, "a62bd9bea6a738f741876f9ef579574e5d63cdcc82ae638a84e4b494e9e0eba5"),
    "counter": ("examples/hosting/counter.wasm", 162, "647e9a5a647a5d4a3fd39a09eeeea06f210012780819f58f881f2af3d8ce1730"),
}
SPECS = {"old-greeting": "hello", "west": "counter", "east": "counter"}
RUN_LIMITS = {"memory": 8 << 20, "storage": 1 << 10, "cpu": 40}
CAPACITY = {key: 2 * value for key, value in RUN_LIMITS.items()}
HELLO_LOG = "Hello, ToyBoxes!\n"
COUNTER_LOG = "counted\n"
HELLO_FUEL = 70
COUNTER_FUEL = 72_000_072
CONTROL_TIMEOUT = 5
RESTART_TIMEOUT = 30


def need(statement, reason):
    if not statement:
        raise ValueError(reason)


def pinned_bytes(path, size, digest):
    need(stat.S_ISREG(path.lstat().st_mode), "expected a regular reviewed file")
    with path.open("rb") as stream:
        data = stream.read(size + 1)
    need(len(data) == size and hashlib.sha256(data).hexdigest() == digest,
         "reviewed file size or SHA-256 did not match")
    return data


def stage(path, data, executable=False):
    with path.open("xb") as stream:
        stream.write(data)
    path.chmod(0o700 if executable else 0o600)


def code(error):
    if error is None:
        return None
    need(isinstance(error, dict) and isinstance(error.get("code"), str),
         "missing structured error code")
    return error["code"]


def expect_status(row, state, error=None, fuel=0):
    need((row["state"], code(row["error"]), row["fuel_used"]) == (state, error, fuel),
         f"unexpected state, error or fuel for {row['name']}")


def expect_report(data, name, fuel, log, error=None):
    need(isinstance(data, list) and len(data) == 1, f"{name}: expected one report")
    report = data[0]
    need(set(report) == {"name", "fuel_used", "logs", "error"}
         and (report["name"], report["fuel_used"], report["logs"], code(report["error"]))
         == (name, fuel, log, error), f"{name}: unexpected report values")


class Trial:
    def __init__(self, directory, binaries):
        self.directory = directory
        self.binaries = binaries
        self.children = {}
        empty = directory / "empty-path"
        empty.mkdir(mode=0o700)
        self.env = {
            "PATH": str(empty), "HOME": str(directory), "TMPDIR": str(directory),
            "LC_ALL": "C", "TOYBOXES_HOME": str(directory / "pool"),
        }

    def launch(self, which, *args):
        child = subprocess.Popen(
            [str(PRLIMIT), f"--as={AS_LIMIT}:{AS_LIMIT}", "--",
             str(self.binaries[which]), *args, "--json"],
            cwd=self.directory, env=self.env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        self.children[child] = f"{which} {args[0]}"
        return child

    def finish(self, child, error=None, timeout=CONTROL_TIMEOUT):
        label = self.children[child]
        out, err = child.communicate(timeout=timeout)
        del self.children[child]
        need(not err and 0 < len(out) <= 32_768, f"{label}: unexpected native output")
        response = json.loads(out)
        need(child.returncode == (0 if error is None else 1)
             and response.get("ok") is (error is None)
             and code(response.get("error")) == error, f"{label}: unexpected exit or error code")
        return response.get("data")

    def command(self, which, *args, error=None, timeout=CONTROL_TIMEOUT):
        return self.finish(self.launch(which, *args), error, timeout)

    def close(self):
        # Only child handles created in this trial; never inspect or signal other PIDs.
        for child in self.children:
            if child.poll() is None:
                child.kill()
        for child in self.children:
            child.communicate(timeout=CONTROL_TIMEOUT)
        self.children.clear()

    def terminate_owned_owner(self, child):
        need(child in self.children and child.poll() is None,
             "test owner exited before controlled termination")
        child.kill()
        out, err = child.communicate(timeout=CONTROL_TIMEOUT)
        del self.children[child]
        need(child.returncode == -signal.SIGKILL and not out and not err,
             "owned child did not terminate without reporting")

    def stats(self, which, running):
        info = self.command(which, "stats")
        need(info == {"capacity": CAPACITY, "running": running,
                      "used": {key: running * value for key, value in RUN_LIMITS.items()}},
             f"{which}: unexpected pool capacity or usage ({running} expected active)")

    def wait_active(self, which, running, *owners):
        deadline = time.monotonic() + CONTROL_TIMEOUT
        while time.monotonic() < deadline:
            need(all(owner.poll() is None for owner in owners), "an owned counter exited early")
            info = self.command(which, "stats")
            if info["running"] == running:
                return
            time.sleep(0.01)
        raise ValueError(f"expected {running} active owners before timeout")

    def snapshot(self, running, *, anchored=True, first="old"):
        snapshots = []
        for which in (first, "current" if first == "old" else "old"):
            self.stats(which, running)
            rows = self.command(which, "list")
            records = {row["name"]: row for row in rows}
            need(len(rows) == len(records) == len(SPECS) and records.keys() == SPECS.keys(),
                 "catalog lost or duplicated a registration")
            need(sum(row["state"] == "running" for row in rows) == running,
                 f"{which}: running records do not match reservations")
            for name, row in records.items():
                need(row["limits"] == RUN_LIMITS and row["runtime"] == "wasm"
                     and row["entry"] == str(self.directory / (SPECS[name] + ".wasm")),
                     "registered path, runtime or limits changed")
            logs = {name: self.command(which, "logs", name) for name in records}
            if anchored:
                expect_status(records["old-greeting"], "succeeded", fuel=HELLO_FUEL)
                need(logs["old-greeting"] == HELLO_LOG, "old greeting log did not survive")
            self.stats(which, running)
            snapshots.append((records, logs))
        need(snapshots[0] == snapshots[1], "exact builds disagree on stable catalog or logs")
        return snapshots[0]


def manifest(name, guest):
    return f'''name = "{name}"
entry = "{guest}.wasm"
runtime = "wasm"
memory = "8MiB"
storage = "1KiB"
cpu = "0.04core"
fuel = 200000000
filesystem = "none"
network = "deny"
restart = "never"
'''.encode("ascii")


def check_round(trial, guests, flipped):
    call = trial.command
    directory = trial.directory
    need(all(call(which, "--version") == VERSION for which in BINARIES),
         "unexpected displayed version")
    for name, guest in SPECS.items():
        stage(directory / (name + ".toybox"), manifest(name, guest))
    for name, contents in guests.items():
        stage(directory / (name + ".wasm"), contents)

    need(call("old", "init", "--memory", "16MiB", "--storage", "2KiB",
              "--cpu", "0.08core") == CAPACITY, "old CLI did not initialize the expected pool")
    for name in SPECS:
        need(call("old", "create", name + ".toybox") == {"action": "created", "name": name},
             "old CLI did not register the manifest")
    rows, logs = trial.snapshot(0, anchored=False)
    for name, row in rows.items():
        expect_status(row, "created")
        need(logs[name] == "", "registration unexpectedly produced a log")
    expect_report(call("old", "start", "old-greeting"), "old-greeting", HELLO_FUEL, HELLO_LOG)
    trial.snapshot(0)

    order = [("old", "current", "west"), ("current", "old", "east")]
    if flipped:
        order.reverse()
    owners = {name: trial.launch(owner, "start", name) for owner, _, name in order}
    trial.wait_active("current", 2, *owners.values())
    original = trial.snapshot(2)
    for _, observer, name in order:
        expect_status(original[0][name], "running")
        need(original[1][name] == "", "running counter unexpectedly had a normal log")
        need(call(observer, "start", name, error="E_BUSY") is None,
             "duplicate admission unexpectedly executed work")
    need(trial.snapshot(2) == original, "duplicate requests changed the stable ledger")

    for index, (_, observer, name) in enumerate(order):
        need(call(observer, "stop", name) == {"action": "stop requested", "name": name},
             "cross-version stop was not acknowledged")
        report = trial.finish(owners[name], error="E_STOPPED")
        fuel = report[0]["fuel_used"]
        need(type(fuel) is int and 0 <= fuel < COUNTER_FUEL, "unexpected stop fuel")
        expect_report(report, name, fuel, "", "E_STOPPED")
        rows, logs = trial.snapshot(1 - index)
        expect_status(rows[name], "stopped", "E_STOPPED", fuel)
        need(logs[name] == "", "stopped counter should not reach its report")
        if index == 0:
            peer = order[1][2]
            need(owners[peer].poll() is None, "stop selected both owners")
            expect_status(rows[peer], "running")

    owner, observer, name = order[0]
    interrupted_owner = trial.launch(owner, "start", name)
    trial.wait_active(observer, 1, interrupted_owner)
    rows, _ = trial.snapshot(1, first=observer)
    expect_status(rows[name], "running")
    trial.terminate_owned_owner(interrupted_owner)
    # The opposite binary observes/reclaims first, using its ordinary CLI.
    rows, logs = trial.snapshot(0, first=observer)
    expect_status(rows[name], "interrupted", "E_INTERRUPTED")
    need(logs[name] == "", "abruptly ended counter produced a normal log")
    stopped_peer = order[1][2]
    peer_before = rows[stopped_peer]
    need(peer_before["state"] == "stopped", "interruption altered an inactive peer")
    expect_report(call(observer, "restart", name, timeout=RESTART_TIMEOUT),
                  name, COUNTER_FUEL, COUNTER_LOG)
    rows, logs = trial.snapshot(0, first=owner)
    expect_status(rows[name], "succeeded", fuel=COUNTER_FUEL)
    need(logs[name] == COUNTER_LOG and rows[stopped_peer] == peer_before
         and logs[stopped_peer] == "", "restart altered a peer or did not persist its own result")
    return {
        "overlap": {"running": 2, "duplicate_refusals": ["E_BUSY", "E_BUSY"]},
        "selective_stops": [
            {"owner": owner, "requested_by": observer, "name": name,
             "error": "E_STOPPED", "remaining": 1 - index}
            for index, (owner, observer, name) in enumerate(order)
        ],
        "interruption": {"owner": owner, "observed_by": observer, "name": name,
                         "error": "E_INTERRUPTED", "remaining": 0},
        "explicit_restart": {"binary": observer, "name": name, "fuel_used": COUNTER_FUEL,
                             "log": COUNTER_LOG, "remaining": 0},
        "old_greeting": {"fuel_used": HELLO_FUEL, "log": HELLO_LOG, "preserved": True},
        "final_registration_counts": {name: 1 for name in SPECS},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old", type=Path, required=True, help="exact prior static ELF")
    parser.add_argument("--current", type=Path, required=True, help="exact reviewed current static ELF")
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    try:
        need(platform.system() == "Linux" and platform.machine().lower() in {"x86_64", "amd64"}
             and os.geteuid() != 0 and PRLIMIT.is_file(),
             "expected unprivileged x86-64 Linux and /usr/bin/prlimit")
        need(1 <= args.rounds <= 6, "round count outside 1..6")
        guests = {name: pinned_bytes(ROOT / path, size, digest)
                  for name, (path, size, digest) in GUESTS.items()}
        originals = {which: getattr(args, which).absolute() for which in BINARIES}
        with tempfile.TemporaryDirectory(prefix="toyboxes-managed-review-") as private:
            root = Path(private).resolve()
            binaries = {}
            for which, (size, digest) in BINARIES.items():
                binaries[which] = root / f"toyboxes-{which}"
                stage(binaries[which], pinned_bytes(originals[which], size, digest), executable=True)
            evidence = []
            for index in range(args.rounds):
                directory = root / f"round-{index + 1}"
                directory.mkdir(mode=0o700)
                trial = Trial(directory, binaries)
                try:
                    evidence.append(check_round(trial, guests, flipped=bool(index % 2)))
                finally:
                    trial.close()
            for which, identity in BINARIES.items():
                pinned_bytes(originals[which], *identity)
                pinned_bytes(binaries[which], *identity)
        print(json.dumps({
            "schema_version": 1, "version": VERSION,
            "per_process_address_space_mib": AS_LIMIT >> 20,
            "binaries": {label: {"bytes": size, "sha256": digest}
                         for label, (size, digest) in BINARIES.items()},
            "guests": {name: {"bytes": size, "sha256": digest}
                       for name, (_, size, digest) in GUESTS.items()},
            "capacity": CAPACITY,
            "rounds": evidence,
        }, indent=2))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, IndexError) as error:
        sys.exit(f"Managed review handoff failed: {error}")


if __name__ == "__main__":
    main()
