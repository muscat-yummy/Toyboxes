"""Compare trusted ToyBoxes CLIs on an offline Python/Wasm corpus; Python 3.11+."""
import argparse
from dataclasses import dataclass
from hashlib import file_digest, sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

ROOT = Path(__file__).resolve().parents[1]
MIB = 1 << 20
ZERO = {"memory": 0, "cpu": 0, "storage": 0}
SENTINEL = "synthetic operator value"
REPORT_TIMEOUT = 20
LIVE_TIMEOUT = 5

# Distinct operator-selected Python sources, environments and local Stores.
PRIVATE = """\
import toyboxes
label = toyboxes.env("LABEL")
assert toyboxes.env("HOST_ONLY_TEST") is None
assert toyboxes.read("one.txt") is None
assert toyboxes.write("one.txt", label.encode()) == len(label)
assert toyboxes.read("one.txt").decode() == label
print(MARKER + ":" + label)
"""

FILES = """\
import toyboxes
try:
    toyboxes.write("one.txt", b"four")
    print(toyboxes.read("one.txt").decode())
except RuntimeError:
    print("quota-or-denial")
"""

ALLOCATE = """\
parts = []
for i in range(6):
    parts.append(("test" + str(i)) * 150000)
total = 0
for value in parts:
    total += len(value)
print(total)
"""

COUNT = """\
total = 0
for i in range(2000000):
    total += i
print(total)
"""


class CheckError(Exception):
    pass


def need(condition, reason):
    if not condition:
        raise CheckError(reason)


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


@dataclass(frozen=True)
class Job:
    name: str
    source: str | bytes
    want_logs: str
    want_error: str | None = None
    memory: int = 16 * MIB
    storage: int = 32768
    millicores: int = 1000
    fuel: int = 100_000_000
    files: bool = True
    label: str = ""


def private(i):
    return Job(
        f"box_{i}", f'MARKER = "source_{i}"\n' + PRIVATE, f"source_{i}:label_{i}\n",
        label=f"label_{i}",
    )


def cpu(milli):
    return f"{milli // 1000}.{milli % 1000:03}core"


def json_body(out, err, action):
    need(not err, f"{action} printed unexpected stderr: {err[:256]!r}")
    try:
        answer = json.loads(out)
    except (UnicodeError, ValueError) as error:
        raise CheckError(f"{action} did not return JSON") from error
    need(isinstance(answer, dict) and type(answer.get("ok")) is bool,
         f"{action} did not return a JSON envelope")
    return answer


def code(report):
    value = report.get("error")
    if value is None:
        return None
    need(isinstance(value, dict) and isinstance(value.get("code"), str), "invalid error")
    return value["code"]


class Lab:
    def __init__(self, binary, directory, jobs, override=None):
        directory.mkdir()
        self.binary = binary
        self.directory = directory
        self.jobs = list(jobs)
        self.by_name = {job.name: job for job in jobs}
        self.capacity = {
            "memory": sum(j.memory for j in jobs),
            "storage": sum(j.storage for j in jobs),
            "cpu": sum(j.millicores for j in jobs),
        }
        self.empty = directory / "empty-path"
        self.empty.mkdir()
        self.env = {
            "PATH": str(self.empty),
            "HOME": str(directory),
            "TOYBOXES_HOME": str(directory / "pool"),
            "HOST_ONLY_TEST": SENTINEL,
            "LC_ALL": "C",
        }
        if override is not None:
            self.env["TOYBOXES_PYTHON"] = str(override)
        self.sources = {}
        actual = self.ok(
            "init", "--memory", f"{self.capacity['memory']}B",
            "--storage", f"{self.capacity['storage']}B", "--cpu", cpu(self.capacity["cpu"]),
        )
        need(actual == self.capacity, "init returned different capacity")
        for job in jobs:
            is_wasm = isinstance(job.source, bytes)
            entry = directory / (job.name + (".wasm" if is_wasm else ".py"))
            entry.write_bytes(job.source if is_wasm else job.source.encode("utf-8"))
            self.sources[job.name] = entry
            config = directory / f"{job.name}.toybox"
            config.write_text(
                f'name = "{job.name}"\nentry = "{entry.name}"\n'
                f'memory = "{job.memory}B"\nstorage = "{job.storage}B"\n'
                f'cpu = "{cpu(job.millicores)}"\nfuel = {job.fuel}\n'
                f'filesystem = "{"private" if job.files else "none"}"\n'
                'network = "deny"\nrestart = "never"\n'
                f'[env]\nLABEL = {json.dumps(job.label)}\n',
                encoding="utf-8",
            )
            self.ok("create", config.name)

    def command(self, *args):
        return [str(self.binary), *args, "--json"]

    def call(self, *args):
        result = subprocess.run(
            self.command(*args), cwd=self.directory, env=self.env, capture_output=True,
            timeout=REPORT_TIMEOUT,
        )
        return result.returncode, json_body(result.stdout, result.stderr, args[0])

    def ok(self, *args):
        rc, answer = self.call(*args)
        need(rc == 0 and answer["ok"] is True, f"{args[0]} failed: {answer!r}")
        return answer.get("data")

    def idle(self):
        stats = self.ok("stats")
        need(stats == {"capacity": self.capacity, "used": ZERO, "running": 0},
             f"pool did not release all reservations: {stats!r}")

    def reports(self, rc, answer, *, stopped=False):
        expect_fail = stopped or any(job.want_error is not None for job in self.jobs)
        need(rc == int(expect_fail) and answer["ok"] is (not expect_fail),
             f"wrong start disposition: {answer!r}")
        expected_top = {"E_STOPPED"} if stopped else {j.want_error for j in self.jobs} - {None}
        need(code(answer) in (expected_top or {None}), f"wrong start error: {answer!r}")
        reports = answer.get("data")
        need(isinstance(reports, list) and len(reports) == len(self.jobs),
             f"wrong report count: {answer!r}")
        by_name = {}
        for report in reports:
            need(isinstance(report, dict) and isinstance(report.get("name"), str)
                 and "error" in report, "invalid report")
            name = report["name"]
            need(name in self.by_name and name not in by_name, f"duplicate/unknown report: {name}")
            job = self.by_name[name]
            want_error = "E_STOPPED" if stopped else job.want_error
            need(code(report) == want_error and report.get("logs") == job.want_logs,
                 f"wrong outcome for {name}: {report!r}")
            fuel = report.get("fuel_used")
            need(type(fuel) is int and 0 <= fuel <= job.fuel, f"bad fuel for {name}: {fuel!r}")
            # Asynchronous CLI cancellation is observable only at boundaries.
            # Require stop outcome/logs and an in-budget value, not equal fuel.
            by_name[name] = {
                "code": want_error, "logs": report["logs"], "fuel": None if stopped else fuel,
            }
        rows = {row["name"]: row["state"] for row in self.ok("list")}
        expected_state = {
            name: "stopped" if stopped else "failed" if item["code"] else "succeeded"
            for name, item in by_name.items()
        }
        need(rows == expected_state, f"wrong persisted states: {rows!r}")
        for name, report in by_name.items():
            need(self.ok("logs", name) == report["logs"], f"wrong persisted log for {name}")
        self.idle()
        return by_name

    def batch(self):
        return self.reports(*self.call("start", *self.by_name))

    def refused_load(self, error):
        rc, answer = self.call("start", *self.by_name)
        need(rc == 1 and answer["ok"] is False and code(answer) == error and "data" not in answer,
             f"unexpected load outcome: {answer!r}")
        rows = {row["name"]: (row["state"], row["fuel_used"]) for row in self.ok("list")}
        need(rows == {name: ("failed", 0) for name in self.by_name},
             f"failed admission ran a guest: {rows!r}")
        need(all(self.ok("logs", name) == "" for name in self.by_name),
             "failed admission wrote guest logs")
        self.idle()
        return error

    def selective_stop(self):
        with subprocess.Popen(
            self.command("start", *self.by_name), cwd=self.directory, env=self.env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        ) as owner:
            def active(count):
                deadline = time.monotonic() + LIVE_TIMEOUT
                while time.monotonic() < deadline:
                    stats = self.ok("stats")
                    if stats["running"] == count:
                        want = {"memory": count * 16 * MIB, "storage": count * 32768, "cpu": count}
                        need(stats["capacity"] == self.capacity and stats["used"] == want,
                             "incorrect live reservations")
                        return
                    if owner.poll() is not None:
                        break
                    time.sleep(0.02)
                raise CheckError(f"expected {count} live guests")
            try:
                active(2)
                self.ok("stop", "west")
                active(1)
                states = {row["name"]: row["state"] for row in self.ok("list")}
                need(states == {"west": "stopped", "east": "running"}, "peer stopped or ran out")
                self.ok("stop", "east")
                out, err = owner.communicate(timeout=LIVE_TIMEOUT)
                return self.reports(owner.returncode, json_body(out, err, "stop"), stopped=True)
            finally:
                if owner.poll() is None:
                    owner.kill()
                    owner.wait(timeout=LIVE_TIMEOUT)


def run_corpus(binary, scratch, guest):
    scratch.mkdir()
    outcomes = {}
    for count in (1, 2, 4, 8):
        tag = f"private-{count}"
        outcomes[tag] = Lab(binary, scratch / tag, [private(i) for i in range(count)]).batch()

    wasm = Job("wasm", (ROOT / "examples" / "hello.wasm").read_bytes(), "Hello, ToyBoxes!\n")
    outcomes["mixed"] = Lab(binary, scratch / "mixed", [private(0), wasm, private(1)]).batch()

    high_memory = Job("high", ALLOCATE, "4500000\n", memory=28 * MIB, fuel=500_000_000)
    low_memory = Job("low", ALLOCATE, "", "E_TRAP", memory=9 * MIB, storage=0,
                     fuel=500_000_000, files=False)
    full_fuel = Job("full", "print('ready')\n", "ready\n")
    low_fuel = Job("short", "print('ready')\n", "", "E_FUEL", fuel=10)
    limits = [high_memory, low_memory, full_fuel, low_fuel]
    outcomes["mixed-limits"] = Lab(binary, scratch / "mixed-limits", limits).batch()
    outcomes["reverse-limits"] = Lab(binary, scratch / "reverse-limits", limits[::-1]).batch()

    files = [
        Job("private", FILES, "four\n", storage=4),
        Job("small", FILES, "quota-or-denial\n", storage=3),
        # Sufficient storage ensures a denial isn't merely an exhausted quota.
        Job("absent", FILES, "quota-or-denial\n", storage=4, files=False),
    ]
    outcomes["files"] = Lab(binary, scratch / "files", files).batch()

    jobs = [private(1), private(2)]
    lab = Lab(binary, scratch / "file-lost", jobs)
    entry = lab.sources["box_2"]
    held = entry.rename(entry.with_suffix(".saved"))
    outcomes["missing-source"] = lab.refused_load("E_IO")
    held.rename(entry)
    outcomes["retry-source"] = lab.batch()
    outcomes["explicit-override"] = Lab(binary, scratch / "explicit", jobs, guest).batch()
    outcomes["missing-override"] = Lab(
        binary, scratch / "missing-override", jobs, scratch / "absent-guest.wasm",
    ).refused_load("E_PYTHON_RUNTIME")

    stops = [Job(name, COUNT, "", millicores=1, fuel=500_000_000) for name in ("west", "east")]
    outcomes["selective-stop"] = Lab(binary, scratch / "selective-stop", stops).selective_stop()
    return outcomes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True, type=Path, help="trusted exact current release binary")
    parser.add_argument("--candidate", required=True, type=Path, help="trusted candidate release binary")
    parser.add_argument("--guest", type=Path, default=ROOT / "runtimes" / "python" / "pocketpy.wasm",
                        help="the exact embedded guest bytes for the explicit override control")
    opts = parser.parse_args()
    baseline = opts.baseline.resolve(strict=True)
    candidate = opts.candidate.resolve(strict=True)
    guest = opts.guest.resolve(strict=True)
    ids = {
        "baseline": digest(baseline), "candidate": digest(candidate),
        "override_guest": digest(guest), "corpus_script": digest(Path(__file__)),
        "wasm_fixture": digest(ROOT / "examples" / "hello.wasm"),
    }
    with TemporaryDirectory(prefix="toyboxes-compare-") as temp:
        root = Path(temp)
        expected = run_corpus(baseline, root / "baseline", guest)
        actual = run_corpus(candidate, root / "candidate", guest)
        for name, outcome in expected.items():
            need(actual.get(name) == outcome,
                 f"baseline and candidate disagree on {name}: {outcome!r} vs {actual.get(name)!r}")
    print(json.dumps(
        {"sha256": ids, "same_binary_control": ids["baseline"] == ids["candidate"],
         "cases": len(expected),
         "reports_digest": sha256(json.dumps(expected, sort_keys=True).encode()).hexdigest(),
         "outcomes": expected},
        indent=2, sort_keys=True,
    ))


if __name__ == "__main__":
    try:
        main()
    except (OSError, CheckError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        sys.exit(f"Batch equivalence failed: {error}")
