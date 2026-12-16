#!/usr/bin/env python3
"""Measure finite PocketPy CSV fixtures in a pinned Linux CLI and Wasm guest."""
import argparse
import csv
from dataclasses import dataclass, replace
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import runpy
import stat
import statistics
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
BATCH = runpy.run_path(str(ROOT / "scripts/bench-batch.py"))
invoke = BATCH["invoke"]
envelope = BATCH["envelope"]
sha256 = BATCH["sha256"]
BenchmarkError = BATCH["BenchmarkError"]

CLI_SHA = "7bf4bf1a2d97aaff6c7f007412fd5f4c08926ee4d6a8ea1b160cf4d1832e4b86"
GUEST_SHA = "f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c"
BASE_INLINE_SHA = "44f8b78a3ff3b7209071962236980f423efc414d070b99360f981eb4892f270f"
REBUILT_CSV_SHA = "546ad3c38c7d0fef303ffc5daacc896edc4a67f87bd2cecac7420721c213df74"
REBUILT_CSV = ROOT / "tests/fixtures/pocketpy_csv_fast_first.py"
REPORT = ROOT / "examples/python"
REPORT_SHA = "b0ea8022b71ed85d1c6751a995b5a4d89bb4037f07d4e52148945a9fb50d7ac1"
MANIFEST_SHA = "c5bb2267565546ac09d1a48d1ae2a705ff968a61fff158e35ffcdc668412258f"
WASM = ROOT / "runtimes/python/pocketpy.wasm"
DEFAULT_FUEL = 100_000_000
DIAGNOSTIC_FUEL = 300_000_000
SOURCE_CAP = 64 * 1024
GUEST_CAP = 1 << 20
WASM_CAP = 2 << 20
TIMEOUT = 30
HEADER = ("site", "temp_c", "note")
SHIPPED_REPORT = "West, shed: 27 C\n北口: 33 C\nGreenhouse: 29 C\n"
MIXED_LINES = (
    "site,temp_c,note\r\n",
    '"West, shed",27,"Fan ""on"""\r\n',
    '北口,33,"Hot\r\n',
    'check tomorrow"\r\n',
    "Greenhouse,29,Normal\r\n",
    '"中央🚉",-5,"最後"\r\n',
    '"padded ""note""",7," value with spaces "\r\n',
)
MIXED_DECODED = (
    ("West, shed", "27", 'Fan "on"'),
    ("北口", "33", "Hot\r\ncheck tomorrow"),
    ("Greenhouse", "29", "Normal"),
    ("中央🚉", "-5", "最後"),
    ('padded "note"', "7", " value with spaces "),
)
CHECKSUM_BODY = """
count = 0
total = 0
check = 0
for row in rows:
    count += 1
    temperature = int(row[TEMPERATURE])
    total += temperature
    check += count * (11 * temperature + len(row[SITE]) + 5 * len(row[NOTE]))
print("count=" + str(count) + ";sum=" + str(total) + ";checksum=" + str(check))
"""
SUM_ONLY_BODY = """
count = 0
total = 0
for row in rows:
    count += 1
    total += int(row[TEMPERATURE])
print("count=" + str(count) + ";sum=" + str(total))
"""
MIXED_BODY = """
for row in rows:
    escaped = row[NOTE].replace("\\r", "<CR>").replace("\\n", "<LF>")
    print(row[SITE] + "|" + row[TEMPERATURE] + "|" + escaped)
"""


@dataclass(frozen=True)
class Case:
    name: str
    lane: str
    source: bytes
    expected: str
    memory_mib: int
    physical_lines: int | None = None
    shipped_manifest: bytes | None = None


def ensure(condition, message):
    if not condition:
        raise BenchmarkError(message)


def pinned_file(path, expected, *, limit=32 << 20):
    actual = path.resolve(strict=True)
    ensure(actual.is_file() and 0 < actual.stat().st_size <= limit, "invalid pinned input")
    ensure(sha256(actual) == expected, f"unexpected digest for {path.name}")
    return actual


def inline_bytes(path):
    ensure(stat.S_ISREG(path.lstat().st_mode), "inline CSV must be a regular file")
    with path.open("rb") as stream:
        source = stream.read(SOURCE_CAP + 1)
    ensure(0 < len(source) <= SOURCE_CAP and b"\0" not in source, "invalid inline CSV size/encoding")
    return source.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")


def hashed_bytes(data):
    return hashlib.sha256(data).hexdigest()


def checked_wasm(path, expected_sha, csv_path, csv_sha):
    # This is a developer harness for trusted artifacts, not an admission
    # path. Read once and stage the verified bytes rather than reopening the
    # path supplied for a comparison on every measured invocation.
    before = path.lstat()
    ensure(stat.S_ISREG(before.st_mode) and 0 < before.st_size <= WASM_CAP,
           "Wasm must be a regular, non-symlink file within the 2 MiB input cap")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        ensure(stat.S_ISREG(opened.st_mode) and os.path.samestat(before, opened),
               "Wasm file changed before read")
        blob = stream.read(WASM_CAP + 1)
    ensure(len(blob) == before.st_size and len(blob) <= WASM_CAP, "unexpected Wasm file size")
    ensure(hashed_bytes(blob) == expected_sha, "unexpected Wasm digest")
    ensure(blob.startswith(b"\0asm\x01\0\0\0"), "expected a core Wasm v1 module")

    source = pinned_file(csv_path, csv_sha, limit=SOURCE_CAP).read_bytes()
    ensure(hashed_bytes(source) == csv_sha and blob.count(source) == 1,
           "Wasm does not contain the exact reviewed CSV source once")
    return blob


def fixtures():
    known = tuple((f"station-{i:03d}", str((i * 13) % 71 - 15), f"reading-{i:03d}")
                  for i in range(1, 101))
    plain = (",".join(HEADER) + "\r\n",
             *(",".join(record) + "\r\n" for record in known))
    # Known logical records are the oracle, not the implementation under test.
    # Separately check both host stdlib readers map the physical lines to them.
    for lines, expected in ((plain, known), (MIXED_LINES, MIXED_DECODED)):
        ensure(tuple(map(tuple, csv.reader(lines))) == (HEADER, *expected), "invalid reader oracle")
        dictionaries = csv.DictReader(lines)
        ensure(tuple(tuple(row[key] for key in HEADER) for row in dictionaries) == expected,
               "invalid DictReader oracle")
    expected_plain = "count=100;sum={};checksum={}\n".format(
        sum(int(value) for _, value, _ in known),
        sum(i * (11 * int(value) + len(site) + 5 * len(note))
            for i, (site, value, note) in enumerate(known, 1)),
    )
    expected_mixed = "".join(f"{site}|{temp}|{note.replace(chr(13), '<CR>').replace(chr(10), '<LF>')}\n"
                             for site, temp, note in MIXED_DECODED)
    return plain, expected_plain, MIXED_LINES, expected_mixed


def make_probe(lane, prefix, name, lines, body, expected, memory, *, dict_reader):
    # JSON's static strings here are also Python string literal syntax.
    # This preserves immutable raw UTF-8 physical-line data in guest source.
    items = json.dumps(lines, ensure_ascii=False, indent=2)
    method = "DictReader" if dict_reader else "reader"
    method = f"csv.{method}" if lane == "imported" else method
    row_body = f"lines = {items}\nrows = {method}(lines)\n"
    if not dict_reader:
        row_body += "next(rows)\n"
    names = tuple(map(repr, HEADER)) if dict_reader else ("0", "1", "2")
    for target, value in zip(("SITE", "TEMPERATURE", "NOTE"), names, strict=True):
        body = body.replace(f"[{target}]", f"[{value}]")
    return Case(name, lane, prefix + row_body.encode("utf-8") + body.encode("utf-8"),
                expected, memory, len(lines))


def cases(inline_candidate, *, sum_only=False):
    plain, expected_plain, mixed, expected_mixed = fixtures()
    if inline_candidate is None:
        report = pinned_file(REPORT / "csv_report.py", REPORT_SHA, limit=SOURCE_CAP).read_bytes()
        manifest = pinned_file(REPORT / "csv-report.toybox", MANIFEST_SHA, limit=SOURCE_CAP).read_bytes()
        result = [
            Case("print-only", "control", b'print("csv profile ok")\n', "csv profile ok\n", 9),
            Case("import-csv", "imported", b'import csv\nprint("csv profile ok")\n', "csv profile ok\n", 9),
            Case("shipped-report", "imported", report, SHIPPED_REPORT, 9, None, manifest),
        ]
        prefixes = {"imported": b"import csv\n"}
    else:
        result = []
        baseline = pinned_file(ROOT / "runtimes/python/csv.py", BASE_INLINE_SHA, limit=SOURCE_CAP)
        prefixes = {
            "inline-baseline": inline_bytes(baseline) + b"\n\n",
            "inline-candidate": inline_candidate + b"\n\n",
        }
        for lane, prefix in prefixes.items():
            result.append(Case("source-only", lane, prefix + b'print("csv profile ok")\n',
                               "csv profile ok\n", 9))
    if sum_only:
        # Same physical input and independently computed count/sum, but
        # less report-side work. Do not fold this into the checksum profile.
        expected_sum = expected_plain.split(";checksum=", 1)[0] + "\n"
        return [
            make_probe(lane, prefix, "plain-100-sum-reader", plain, SUM_ONLY_BODY,
                       expected_sum, 10, dict_reader=False)
            for lane, prefix in prefixes.items()
        ]
    for name, lines, body, expected, memory in (
        ("plain-100", plain, CHECKSUM_BODY, expected_plain, 10),
        ("mixed", mixed, MIXED_BODY, expected_mixed, 9),
    ):
        for dict_reader in (False, True):
            suffix = "dictreader" if dict_reader else "reader"
            for lane, prefix in prefixes.items():
                result.append(make_probe(lane, prefix, f"{name}-{suffix}", lines, body, expected,
                                         memory, dict_reader=dict_reader))
    return result


def metric(stderr, name, *, positive=False):
    xs = re.findall(rb"^" + name + rb"=(\d+)$", stderr, re.MULTILINE)
    ensure(len(xs) == 1 and (not positive or int(xs[0]) > 0), "invalid wait4 metric")
    return int(xs[0])


def invoke_case(binary, helper, directory, wasm, case, fuel_phase):
    directory.mkdir(mode=0o700)
    pool = directory / "pool"
    empty = directory / "empty-path"
    empty.mkdir()
    manifest = directory / "profile.toybox"
    if case.shipped_manifest:
        manifest.write_bytes(case.shipped_manifest)
        source = directory / "csv_report.py"
        report_name = "csv-report"
    else:
        manifest.write_bytes(
            (f'name = "profile"\nentry = "profile.py"\nruntime = "python"\n'
             f'memory = "{case.memory_mib}MiB"\nstorage = "0B"\n'
             'filesystem = "none"\nnetwork = "deny"\n').encode("ascii")
        )
        source = directory / "profile.py"
        report_name = "profile"
    ensure(len(case.source) <= GUEST_CAP, "combined guest source exceeds limit")
    source.write_bytes(case.source)
    arg = [helper, binary, "run", manifest, "--cpu", "1core", "--json"]
    budget = DEFAULT_FUEL
    if fuel_phase == "diagnostic":
        budget = DIAGNOSTIC_FUEL
        arg += ["--fuel", str(budget)]
    env = {
        "HOME": str(directory), "PATH": str(empty), "TMPDIR": str(directory),
        "TOYBOXES_HOME": str(pool), "TOYBOXES_PYTHON": str(wasm), "LC_ALL": "C",
    }
    start = time.perf_counter_ns()
    rc, out, stderr = invoke(arg, directory, env, TIMEOUT)
    elapsed = (time.perf_counter_ns() - start) / 1e6
    result = envelope(out, "run")
    reports = result.get("data")
    ensure(isinstance(reports, list) and len(reports) == 1 and isinstance(reports[0], dict),
           "missing metered report")
    row = reports[0]
    logs, used = row.get("logs"), row.get("fuel_used")
    err = row.get("error")
    code = err.get("code") if isinstance(err, dict) else None
    ensure(row.get("name") == report_name and isinstance(logs, str)
           and type(used) is int and 0 < used <= budget, "invalid metered report")
    ensure(result.get("error") == err, "envelope and metered error disagree")
    if result["ok"]:
        ensure(rc == 0 and err is None and logs == case.expected, "semantic output mismatch")
        outcome = "ok"
    else:
        ensure(rc == 1 and code == "E_FUEL", f"unexpected guest outcome {str(code)[:32]}")
        outcome = "E_FUEL"
    ensure(not pool.exists(), "stateless invocation unexpectedly created a pool")
    ensure(all(re.fullmatch(rb"(maxrss_kib|child_cpu_us)=\d+", line)
               for line in stderr.splitlines()), "unexpected helper or CLI stderr")
    return {
        "outcome": outcome, "fuel_used": used,
        "log_sha256": hashed_bytes(logs.encode("utf-8")),
        "output_matches": outcome == "ok", "elapsed_ms": round(elapsed, 3),
        "child_cpu_us": metric(stderr, b"child_cpu_us"),
        "process_peak_rss_kib": metric(stderr, b"maxrss_kib", positive=True),
    }


def stable_fields(row):
    return tuple(row[k] for k in ("outcome", "fuel_used", "log_sha256", "output_matches"))


def describe(case):
    return {
        "case": case.name, "lane": case.lane, "memory_mib": case.memory_mib,
        "source_sha256": hashed_bytes(case.source), "source_bytes": len(case.source),
        "expected_log_sha256": hashed_bytes(case.expected.encode("utf-8")),
        "physical_lines": case.physical_lines,
    }


def summarize(samples):
    if not samples:
        return None
    sums = {"samples": len(samples), **{key: samples[0][key]
            for key in ("outcome", "fuel_used", "log_sha256", "output_matches")}}
    for key in ("elapsed_ms", "child_cpu_us", "process_peak_rss_kib"):
        xs = sorted(s[key] for s in samples)
        sums[key] = {
            "median": round(statistics.median(xs), 3), "p95": xs[math.ceil(0.95 * len(xs)) - 1],
        }
    return sums


def run(opts):
    ensure(platform.system() == "Linux" and platform.machine() == "x86_64",
           "requires Linux x86-64 and the pinned GNU CLI")
    binary = pinned_file(opts.binary, CLI_SHA)
    wasm = checked_wasm(WASM, GUEST_SHA, ROOT / "runtimes/python/csv.py", BASE_INLINE_SHA)
    rebuilt = None
    if opts.guest_candidate is not None:
        ensure(opts.guest_candidate_sha256 != GUEST_SHA, "expected a distinct rebuilt Wasm")
        rebuilt = checked_wasm(opts.guest_candidate, opts.guest_candidate_sha256,
                               REBUILT_CSV, REBUILT_CSV_SHA)
    helper = opts.rss_helper.resolve(strict=True)
    ensure(helper.is_file(), "best-effort measurement requires reviewed bench-rss helper")
    candidate = inline_bytes(opts.inline_candidate) if opts.inline_candidate else None
    helper_sha = sha256(helper)
    metadata = {
        "schema_version": 1, "platform": f"Linux-{platform.machine()}",
        "host": {"kernel_release": platform.release(), "oracle_python": platform.python_version()},
        "cli": {"sha256": CLI_SHA, "bytes": binary.stat().st_size},
        "guest": {"sha256": GUEST_SHA, "bytes": len(wasm), "selection": "explicit",
                  "csv_source_sha256": BASE_INLINE_SHA},
        "guest_candidate": (
            {"sha256": opts.guest_candidate_sha256, "bytes": len(rebuilt),
             "selection": "explicit", "csv_source_sha256": REBUILT_CSV_SHA}
            if rebuilt is not None else None
        ),
        "rss_helper_sha256": helper_sha,
        "measurement_script_sha256": sha256(Path(__file__).resolve()),
        "address_space_cap_mib": 128, "cpu_millicores": 1000, "storage_bytes": 0,
        "phases": {"default": DEFAULT_FUEL, "diagnostic": DIAGNOSTIC_FUEL},
        "inline_baseline_sha256": BASE_INLINE_SHA if opts.inline_candidate else None,
        "inline_candidate_sha256": hashed_bytes(candidate) if candidate is not None else None,
        "timing_scope": "Linux helper launch through CLI exit; setup excluded; serial rotated order",
    }
    plan, log = [], []
    count = 0
    with tempfile.TemporaryDirectory(prefix="toyboxes-pocketpy-csv-") as tmp:
        scratch = Path(tmp)
        original = scratch / "pocketpy-baseline.wasm"
        original.write_bytes(wasm)
        alternatives = None
        if rebuilt is not None:
            other = scratch / "pocketpy-candidate.wasm"
            other.write_bytes(rebuilt)
            alternatives = (other, opts.guest_candidate_sha256)

        def guest_for(case):
            if alternatives is not None and case.lane == "guest-candidate":
                return alternatives
            return original, GUEST_SHA

        def preflight(case, phase):
            nonlocal count
            guest, guest_sha = guest_for(case)
            try:
                result = invoke_case(binary, helper, scratch / str(count), guest, case, phase)
            except BenchmarkError as error:
                raise BenchmarkError(f"{case.lane}/{case.name}/{phase}: {error}") from error
            count += 1
            row = {**describe(case), "phase": phase, "guest_sha256": guest_sha,
                   "preflight": result, "samples": []}
            log.append(row)
            print(f"{case.lane}/{case.name}/{phase}: {result['outcome']} "
                  f"{result['fuel_used']:,} fuel", flush=True)
            return case, row

        groups = {}
        for case in cases(candidate, sum_only=opts.sum_only):
            group = groups.setdefault(case.name, [])
            if rebuilt is None:
                group.append(case)
            else:
                # A changed guest must not change any workload bytes.
                group += [replace(case, lane=lane) for lane in ("guest-baseline", "guest-candidate")]
        for group in groups.values():
            same_case = [preflight(case, "default") for case in group]
            plan.append(same_case)
            if any(row["preflight"]["outcome"] == "E_FUEL" for _, row in same_case):
                # Compare identical diagnostic caps even if only one
                # implementation exhausts the default budget.
                plan.append([preflight(case, "diagnostic") for case in group])
        for turn in range(opts.rounds):
            rotation = turn % len(plan)
            ordered = plan[rotation:] + plan[:rotation]
            if turn % 2:
                ordered = list(reversed(ordered))
            # Keep paired lanes adjacent; alternate their order.
            for case, row in (item for group in ordered for item in
                              (reversed(group) if turn % 2 else group)):
                guest, _ = guest_for(case)
                try:
                    result = invoke_case(binary, helper, scratch / str(count), guest, case, row["phase"])
                    ensure(stable_fields(result) == stable_fields(row["preflight"]),
                           "fuel, terminal outcome or output changed between trials")
                except BenchmarkError as error:
                    raise BenchmarkError(f"{case.lane}/{case.name}/{row['phase']}: {error}") from error
                count += 1
                row["samples"].append(result)
    ensure(sha256(binary) == CLI_SHA and sha256(helper) == helper_sha,
           "CLI or wait4 helper changed during measurement")
    for row in log:
        row["summary"] = summarize(row["samples"])
    return {**metadata, "rounds": opts.rounds, "profiles": log}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True, help="trusted exact GNU CLI build")
    parser.add_argument("--rss-helper", type=Path, required=True,
                        help="trusted executable built from scripts/bench-rss.c")
    parser.add_argument("--output", type=Path, required=True, help="new JSON report (never overwritten)")
    parser.add_argument("--rounds", type=int, default=9, help="0 for one preflight run of each phase")
    compare = parser.add_mutually_exclusive_group()
    compare.add_argument("--inline-candidate", type=Path,
                         help="compare a reviewed first-party csv.py against the pinned inline baseline")
    compare.add_argument("--guest-candidate", type=Path,
                         help="compare the sealed Wasm rebuild using identical import csv scripts")
    parser.add_argument("--guest-candidate-sha256",
                        help="full lowercase SHA-256 of the sealed --guest-candidate")
    parser.add_argument("--sum-only", action="store_true",
                        help="measure only the separate 100-row count/sum reader control")
    opts = parser.parse_args()
    if not 0 <= opts.rounds <= 31:
        parser.error("rounds must be in 0..31")
    if bool(opts.guest_candidate) != bool(opts.guest_candidate_sha256) or (
        opts.guest_candidate_sha256 is not None
        and not re.fullmatch(r"[0-9a-f]{64}", opts.guest_candidate_sha256)
    ):
        parser.error("--guest-candidate requires its full lowercase --guest-candidate-sha256")
    try:
        if opts.output.exists() or opts.output.is_symlink():
            raise BenchmarkError("output already exists")
        report = run(opts)
        with opts.output.open("x", encoding="ascii", newline="\n") as stream:
            stream.write(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=True) + "\n")
    except (BenchmarkError, OSError, ValueError) as error:
        parser.exit(1, f"bench-pocketpy-csv: {error}\n")


if __name__ == "__main__":
    main()
