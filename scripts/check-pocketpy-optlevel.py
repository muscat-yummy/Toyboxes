#!/usr/bin/env python3
"""Same-source PocketPy optlevel functional gate, not a timing experiment.

Only the structurally reviewed candidate and the exact original are run, both
as explicit absolute guest overrides. No runtime default is changed.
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

ROOT = Path(__file__).resolve().parents[1]
CLI_SHA = "7bf4bf1a2d97aaff6c7f007412fd5f4c08926ee4d6a8ea1b160cf4d1832e4b86"
BASE_SHA = "f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c"
BASE_SIZE = 370_569
CANDIDATE_SHA = "3b2c4d6946bfd4c211f0fca660b4b0fc27c191ea588c85ae410c5256dda0dfde"
CANDIDATE_SIZE = 407_168
BUILD_RECORD_SHA = "a5e88729228af1aba7454285aa6ab8a72ee993ed09919a513ef9581e8f5f444e"
ABI_RECORD_SHA = "c9920918449011851bc8772768060bff4a87fb0916cf240022ea9b15aca9960e"
CSV_SHA = "44f8b78a3ff3b7209071962236980f423efc414d070b99360f981eb4892f270f"
PRLIMIT = Path("/usr/bin/prlimit")
LIMIT = 128 << 20
DEFAULT_FUEL = 100_000_000
STOCK_SHIPPED = {
    "main.py": "177b846fb6a638be19fbdc4e85c9b28ccbdc133c3714f7bef627d0e98a706fa5",
    "report.toybox": "6709e1d946ed0c1ee87b11cb352e6525889573d60221b7c0826defba76ba61d9",
    "csv_report.py": "b0ea8022b71ed85d1c6751a995b5a4d89bb4037f07d4e52148945a9fb50d7ac1",
    "csv-report.toybox": "c5bb2267565546ac09d1a48d1ae2a705ff968a61fff158e35ffcdc668412258f",
}
SHARED_SHA = "8586689125a8657d1fdb9c57995251fa2bf5eb73e2f887523c7703b23027b934"
SHARED = {
    "rows": [["name", "note", "value"], ["North, east", 'Fan "on"', "28"],
             ["北口", "first\r\nsecond", "31"], [], ["West", "", "25"]],
    "mapped": [{"a": "1", "b": "2", "extra": ["3"]}, {"a": "4", "b": "missing"}],
    "strict_rejected": 3,
}
MATH = b"""value = 17
for i in range(256):
    value = (value * 1664525 + 1013904223 + i) & 4294967295
print(value)
"""


def need(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pinned(path, bound, expected):
    info = path.lstat()
    need(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= bound, "invalid pinned input file")
    with path.open("rb") as stream:
        data = stream.read(bound + 1)
    need(len(data) == info.st_size and sha(data) == expected, f"unexpected digest: {path.name}")
    return data


def stage(root, name, blob):
    path = root / name
    with path.open("xb") as handle:
        handle.write(blob)
    return path


def hundred_rows():
    # Same public report-only workload as the prior fixed-input experiment.
    lines = ["site,temp_c,note\r\n"]
    lines.extend(f"station-{i:03d},{(i * 13) % 71 - 15},reading-{i:03d}\r\n" for i in range(1, 101))
    source = (
        "import csv\nlines = " + json.dumps(lines, ensure_ascii=False, indent=2) +
        "\nrows = csv.reader(lines)\nnext(rows)\n" +
        '\ncount = 0\ntotal = 0\nfor row in rows:\n    count += 1\n    total += int(row[1])\n'
        'print("count=" + str(count) + ";sum=" + str(total))\n'
    ).encode("utf-8")
    need(sha(source) == "6c815d2f7e4f092e9c46d4a839b1a1c42d40d8e399819d28ea3fa24ec6d4a190",
         "reviewed 100-row workload changed")
    return source


def no_files_manifest(root, name, payload):
    entry = stage(root, f"{name}.py", payload)
    config = (
        f'name = "{name}"\nentry = "{entry.name}"\nruntime = "python"\n'
        'memory = "10MiB"\nstorage = "0B"\nfilesystem = "none"\nnetwork = "deny"\n'
    )
    return stage(root, f"{name}.toybox", config.encode("ascii"))


def invoke(binary, cwd, entry, guest, *, fuel=None, acceptable=(None,)):
    env = {
        "HOME": str(cwd), "PATH": str(cwd / "empty-path"), "LC_ALL": "C", "TMPDIR": str(cwd),
        "TOYBOXES_HOME": str(cwd / "absent-pool"), "TOYBOXES_PYTHON": str(guest),
        "LIMIT": "999", "HOST_ONLY": "not a guest variable",
    }
    args = [str(PRLIMIT), f"--as={LIMIT}:{LIMIT}", "--", str(binary), "run", str(entry), "--json"]
    if fuel is not None:
        args.extend(["--fuel", str(fuel)])
    result = subprocess.run(args, cwd=cwd, env=env, capture_output=True, timeout=15)
    need(not result.stderr, f"{entry.name}: unexpected raw stderr")
    val = json.loads(result.stdout)
    err = val.get("error")
    code = err.get("code") if err else None
    need(code in acceptable and result.returncode == (0 if code is None else 1)
         and val.get("ok") is (code is None), f"{entry.name}: unexpected terminal outcome: {val!r}")
    data = val.get("data")
    if code in ("E_PYTHON_RUNTIME", "E_SIZE", "E_SOURCE"):
        need(data is None, f"{entry.name}: pre-execution refusal reported a guest result")
        return {"code": code, "literal_default": fuel is None, "fuel": None, "logs": ""}
    need(isinstance(data, list) and len(data) == 1 and data[0]["error"] == err,
         f"{entry.name}: missing or conflicting guest report")
    report = data[0]
    cap = DEFAULT_FUEL if fuel is None else fuel
    need(type(report["fuel_used"]) is int and 0 <= report["fuel_used"] <= cap
         and (code is not None or report["fuel_used"] > 0) and isinstance(report["logs"], str),
         "invalid reported fuel or output")
    return {"code": code, "literal_default": fuel is None, "fuel": report["fuel_used"],
            "logs": report["logs"]}



def snapshot(root):
    state = {}
    for path in root.iterdir():
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            state[path.name] = "directory"
        else:
            need(stat.S_ISREG(info.st_mode) and info.st_size <= 4 << 20,
                 "unexpected host object during QA")
            with path.open("rb") as stream:
                data = stream.read((4 << 20) + 1)
            need(len(data) <= 4 << 20, "host object changed during QA")
            state[path.name] = sha(data)
    return state

def exercise(binary, root, guests):
    fixtures = ROOT / "examples/python"
    for name, expected in STOCK_SHIPPED.items():
        stage(root, name, pinned(fixtures / name, 64 << 10, expected))
    stage(root, "shared-csv.py", pinned(ROOT / "tests/fixtures/python_csv.py", 64 << 10, SHARED_SHA))
    stage(root, "boot.py", b'print("boot ok")\n')
    stage(root, "unicode-json.py",
          'import json\nimport toyboxes\nassert toyboxes.env("HOST_ONLY") is None\n'
          'print(json.dumps(["北口🚉", {"temp": -4}]))\n'.encode("utf-8"))
    stage(root, "malformed-source.py", b'print("not valid"\n')
    stage(root, "malformed-csv.py", b'import csv\nlist(csv.reader([\'"open\'], strict=True))\n')
    stage(root, "nul-input.py", b'print("not reached")\x00\n')
    stage(root, "invalid-utf8.py", b'# comment \xff\n')
    stage(root, "oversize.py", b" " * ((1 << 20) + 1))
    oversized_guest = stage(root, "oversize.wasm", b" " * ((2 << 20) + 1))
    for module in ("os", "socket", "asyncio"):
        stage(root, f"deny-{module}.py", f'import {module}\nprint("unexpected native module")\n'.encode())
    arithmetic = no_files_manifest(root, "arithmetic", MATH)
    report_100 = no_files_manifest(root, "sum-100", hundred_rows())
    (root / "empty-path").mkdir()
    before = snapshot(root)
    data = {}

    def paired(name, entry, expected=None, as_json=None, error=None, contains=None, fuel=None):
        rows = {lane: invoke(binary, root, entry, guest, fuel=fuel, acceptable=(error,))
                for lane, guest in guests.items()}
        a, b = rows["Os"], rows["O2"]
        if expected is not None:
            need(a["logs"] == b["logs"] == expected, f"{name}: output changed")
        elif as_json is not None:
            need(a["logs"] == b["logs"] and json.loads(a["logs"]) == as_json,
                 f"{name}: JSON/Unicode semantics changed")
        elif contains is not None:
            need(all(contains in row["logs"] and "unexpected native module\n" not in row["logs"]
                     for row in rows.values()), f"{name}: wrong public error category")
        data[name] = rows

    paired("no-csv-boot", root / "boot.py", expected="boot ok\n")
    paired("ordinary-main", root / "main.py", expected="Above 30 : [33, 37]\n")
    paired("shipped-report", root / "report.toybox", expected="Above 34 : [37]\n")
    paired("shipped-csv", root / "csv-report.toybox",
           expected="West, shed: 27 C\n北口: 33 C\nGreenhouse: 29 C\n")
    paired("historical-csv", root / "shared-csv.py", as_json=SHARED)
    paired("unicode-json", root / "unicode-json.py", as_json=["北口🚉", {"temp": -4}])
    paired("arithmetic", arithmetic, expected="3591194769\n")
    paired("low-fuel", root / "boot.py", expected="", error="E_FUEL", fuel=1)
    paired("malformed-python", root / "malformed-source.py", error="E_TRAP", contains="SyntaxError")
    paired("malformed-csv", root / "malformed-csv.py", error="E_TRAP", contains="unexpected end of quoted field")
    paired("nul-source", root / "nul-input.py", expected="", error="E_SOURCE")
    paired("non-utf8-source", root / "invalid-utf8.py", expected="", error="E_SOURCE")
    paired("source-over-size-cap", root / "oversize.py", expected="", error="E_SIZE")
    for module in ("os", "socket", "asyncio"):
        paired(f"import-{module}", root / f"deny-{module}.py", error="E_TRAP", contains="ImportError")

    two = {lane: invoke(binary, root, report_100, guest, acceptable=(None, "E_FUEL"))
           for lane, guest in guests.items()}
    need(two["Os"]["code"] == "E_FUEL", "historical 100-row default control changed")
    for row in two.values():
        expected = "" if row["code"] == "E_FUEL" else "count=100;sum=1954\n"
        need(row["logs"] == expected, "100-row default returned unexpected output")
    data["literal-default-100-rows"] = two

    boot = root / "boot.py"
    data["relative-pack"] = {
        lane: invoke(binary, root, boot, os.path.relpath(guest, root), acceptable=("E_PYTHON_RUNTIME",))
        for lane, guest in guests.items()
    }
    data["missing-absolute-pack"] = invoke(binary, root, boot, root / "missing.wasm",
                                           acceptable=("E_PYTHON_RUNTIME",))
    data["pack-over-size-cap"] = invoke(binary, root, boot, oversized_guest, acceptable=("E_SIZE",))
    after = snapshot(root)
    need(before == after and not (root / "absent-pool").exists(), "QA detected host state or input mutation")
    need(not list((root / "empty-path").iterdir()), "PATH directory was not empty")
    return data


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--binary", type=Path, required=True)
    ap.add_argument("--candidate", type=Path, required=True)
    ap.add_argument("--build-record", type=Path, required=True)
    ap.add_argument("--abi-record", type=Path, required=True)
    args = ap.parse_args()
    try:
        need(platform.system() == "Linux" and platform.machine().lower() in {"amd64", "x86_64"}
             and os.geteuid() != 0 and PRLIMIT.is_file(), "need unprivileged Linux x86-64")
        binary = args.binary.absolute()
        pinned(binary, 4 << 20, CLI_SHA)
        baseline = pinned(ROOT / "runtimes/python/pocketpy.wasm", 2 << 20, BASE_SHA)
        latest = pinned(args.candidate, 2 << 20, CANDIDATE_SHA)
        csv = pinned(ROOT / "runtimes/python/csv.py", 64 << 10, CSV_SHA)
        need(len(baseline) == BASE_SIZE and len(latest) == CANDIDATE_SIZE and baseline != latest
             and baseline[:8] == latest[:8] == b"\x00asm\x01\x00\x00\x00"
             and all(blob.count(csv + b"\x00") == 1 for blob in (baseline, latest)),
             "guest bytes are not the reviewed core interpreter")
        receipt = json.loads(pinned(args.build_record, 64 << 10, BUILD_RECORD_SHA))
        need(receipt["baseline"]["matches_frozen"] is True
             and receipt["baseline"]["sha256"] == BASE_SHA
             and receipt["baseline"]["bytes"] == BASE_SIZE
             and receipt["baseline"]["flag"] == "-Os"
             and receipt["candidate"]["sha256"] == CANDIDATE_SHA
             and receipt["candidate"]["bytes"] == CANDIDATE_SIZE
             and receipt["candidate"]["flag"] == "-O2"
             and receipt["candidate"]["byte_identical_builds"] == 2
             and receipt["verified_runtime_entries"] == 15,
             "rebuild receipt does not describe the approved same-source variants")
        for name, expected in receipt["recipe_inputs"].items():
            need(name in {"csv.py", "deny.c", "guest.c", "rebuild.py"}, "unexpected recipe input")
            pinned(ROOT / "runtimes/python" / name, 64 << 10, expected)
        abi = json.loads(pinned(args.abi_record, 64 << 10, ABI_RECORD_SHA))
        need(abi["structural_gate"] == "passed"
             and (abi["baseline"]["sha256"], abi["baseline"]["bytes"]) == (BASE_SHA, BASE_SIZE)
             and (abi["candidate"]["sha256"], abi["candidate"]["bytes"]) == (CANDIDATE_SHA, CANDIDATE_SIZE)
             and abi["shared"]["memory"]["initial_pages"] == 18
             and abi["shared"]["memory"]["page_bytes"] == 65536
             and abi["shared"]["table"]["declared_maximum_elements"] == 420
             and len(abi["shared"]["imports"]) == 5
             and all(i["namespace"] == "toyboxes" for i in abi["shared"]["imports"])
             and abi["shared"]["start_section"] is False
             and abi["shared"]["embedded_python_sources"]["csv_sha256"] == CSV_SHA,
             "structural receipt does not describe the reviewed ABI and inputs")
        with tempfile.TemporaryDirectory(prefix="toyboxes-optlevel-functional-") as fresh:
            root = Path(fresh).resolve()
            guests = {"Os": stage(root, "reviewed-os.wasm", baseline),
                      "O2": stage(root, "reviewed-o2.wasm", latest)}
            evidence = exercise(binary, root, guests)
        pinned(binary, 4 << 20, CLI_SHA)
        print(json.dumps({
            "host_sha256": CLI_SHA, "original_guest_sha256": BASE_SHA,
            "candidate_guest_sha256": CANDIDATE_SHA, "candidate_guest_bytes": CANDIDATE_SIZE,
            "build_record_sha256": BUILD_RECORD_SHA, "abi_record_sha256": ABI_RECORD_SHA,
            "per_process_address_space_mib": LIMIT >> 20, "cases": evidence,
        }, ensure_ascii=False))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, IndexError) as error:
        sys.exit(f"PocketPy optlevel functional gate failed: {error}")


if __name__ == "__main__":
    main()
