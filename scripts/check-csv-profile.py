#!/usr/bin/env python3
"""Research-only semantic gates for the exact PocketPy CSV implementation.

The CPython subprocess runs only the two checked-in public-API fixtures.
An optional reviewed first-party candidate runs inline only in ToyBoxes.
This measures conformance, not time, and does not rebuild the guest.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = ROOT / "runtimes/python/csv.py"
GUEST = ROOT / "runtimes/python/pocketpy.wasm"
FIXTURES = tuple(ROOT / "tests/fixtures" / name for name in
                 ("python_csv.py", "python_csv_profile.py"))
KNOWN_BINARIES = {
    "1c7112d7f90e031430de84eac2793d376faf34df3912fc93efa92997bbce1951": "archived-gnu-slim",
    "7bf4bf1a2d97aaff6c7f007412fd5f4c08926ee4d6a8ea1b160cf4d1832e4b86": "gnu-pool-diagnostics",
}
GUEST_SHA = "f2035cbd670cee38d5d9e85f3606c45ca972acb35233bd6ae90dc67c5a46ff1c"
ORIGINAL_SHA = "44f8b78a3ff3b7209071962236980f423efc414d070b99360f981eb4892f270f"
SOURCE_LIMIT = 64 << 10
FUEL = 600_000_000
MEMORY_MIB = 12
TIMEOUT = 20
TOY_LIMITS = {
    "plain_field_plus_one",
    "quoted_field_plus_one",
    "utf8_field_plus_one",
    "plain_record_plus_one",
    "quoted_record_plus_one",
    "plain_columns_plus_one",
    "quoted_columns_plus_one",
    "dense_ascii_columns_plus_one",
    "dense_alt_columns_plus_one",
    "supplied_columns_plus_one",
}
# Code in both fixtures calls the public reader/DictReader/Error interface.
# A fresh object projects that same interface for an inline first-party module.
INLINE = """
class _CsvProfilePublicAPI:
    pass

csv = _CsvProfilePublicAPI()
csv.reader = reader
csv.DictReader = DictReader
csv.Error = Error

"""


def require(value, message):
    if not value:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def text(path):
    require(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= SOURCE_LIMIT,
            "expected a small regular Python source file")
    with path.open("rb") as fh:
        blob = fh.read(SOURCE_LIMIT + 1)
    require(len(blob) <= SOURCE_LIMIT, "source changed during bounded read")
    return blob.decode("utf-8")


def inline(impl, fixture):
    body = text(fixture)
    require(body.count("import csv\n") == 1, "fixture CSV import changed")
    return impl.rstrip() + "\n" + INLINE + body.replace("import csv\n", "", 1)


def run(argv, cwd, env):
    out = subprocess.run(
        list(map(str, argv)), cwd=cwd, env=env, capture_output=True,
        encoding="utf-8", timeout=TIMEOUT,
    )
    require(out.returncode == 0 and not out.stderr,
            f"checked process failed (exit {out.returncode}): {out.stderr[:256]!r} {out.stdout[:2048]!r}")
    return out.stdout


def observations(output):
    lines = output.splitlines()
    require(len(lines) == len(FIXTURES), "unexpected fixture output line count")
    base, corners = map(json.loads, lines)
    require(isinstance(base, dict) and isinstance(corners, dict), "unexpected fixture result type")
    return {"shared": base, "boundaries": corners}


def programs(dir_path, name, implementation=None):
    # Run the existing declared-subset fixture without changing its assertions.
    if implementation is None:
        data = "\n\n".join(text(fixture) for fixture in FIXTURES)
    else:
        # Both fixtures share one inline module initialization just as both
        # normal imports share the interpreter's built-in csv module.
        data = inline(implementation, FIXTURES[0])
        data += "\n\n" + text(FIXTURES[1]).replace("import csv\n", "", 1)
    source = dir_path / name
    source.write_text(data, encoding="utf-8")
    return source


def native(source, cwd, environment):
    return observations(run([sys.executable, "-I", "-X", "utf8", source], cwd, environment))


def embedded(binary, source, cwd, environment):
    env = dict(environment, TOYBOXES_PYTHON=str(GUEST))
    try:
        outcome = json.loads(run(
            [binary, "run", source, "--json", "--cpu", "1core",
             "--memory", f"{MEMORY_MIB}MiB", "--fuel", str(FUEL)], cwd, env,
        ))
    except ValueError as error:
        raise ValueError(f"{source.name}: {error}") from error
    require(outcome.get("ok") is True and len(outcome["data"]) == 1,
            f"unexpected CLI result: {outcome!r}")
    report = outcome["data"][0]
    require(report["error"] is None and 0 < report["fuel_used"] <= FUEL, "unexpected guest report")
    return observations(report["logs"]), report["fuel_used"]


def check_reference(reference, builtin):
    require(reference["shared"] == builtin["shared"], "existing declared CSV fixture diverged")
    native_rows = reference["boundaries"]
    guest_rows = builtin["boundaries"]
    require(native_rows.keys() == guest_rows.keys(), "native and builtin case sets differ")
    require(TOY_LIMITS <= guest_rows.keys(), "a quota comparison is missing")
    for name, native_row in native_rows.items():
        actual = guest_rows[name]
        if name in TOY_LIMITS:
            line = 2 if name == "quoted_record_plus_one" else 1
            expected = ["csv.Error"] if name == "supplied_columns_plus_one" else ["csv.Error", line, []]
            require(native_row[0] == "ok" and actual == expected, f"quota outcome differs in {name}")
        elif name == "supplied_tuple_header":
            # A deliberate observation of the pre-existing API difference:
            # ToyBoxes copies supplied names into its own bounded list.
            require(native_row[2] == "tuple" and actual == [*native_row[:2], "list", *native_row[3:]],
                    "supplied tuple behavior differs from the frozen reference")
        else:
            if name.endswith("_exact"):
                require(native_row[0] == "ok", f"reference did not accept quota edge {name}")
            require(actual == native_row, f"public API differs from the reference in {name}: "
                    f"{actual!r} != {native_row!r}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True,
                        help="one of the two exact reviewed GNU x86-64 executables")
    parser.add_argument("--candidate-csv", type=Path, help="reviewed first-party inline Python source")
    args = parser.parse_args()
    try:
        binary = args.binary.resolve(strict=True)
        require(sys.implementation.name == "cpython", "use stock CPython for the host reference")
        require(binary.is_file() and 0 < binary.stat().st_size <= 4 << 20,
                "unexpected native GNU executable")
        binary_sha = digest(binary)
        require(binary_sha in KNOWN_BINARIES, "unexpected native GNU executable digest")
        require(GUEST.is_file() and GUEST.stat().st_size == 370_569 and digest(GUEST) == GUEST_SHA,
                "unexpected interpreter payload")
        require(digest(ORIGINAL) == ORIGINAL_SHA, "unexpected first-party baseline source")
        source_text = text(ORIGINAL)
        candidate_path = args.candidate_csv.absolute() if args.candidate_csv is not None else None
        candidate = text(candidate_path) if candidate_path is not None else None
        with tempfile.TemporaryDirectory(prefix="toyboxes-csv-conformance-") as dir_name:
            cwd = Path(dir_name).resolve()
            empty_path = cwd / "empty-path"
            empty_path.mkdir()
            env = {"HOME": str(cwd), "PATH": str(empty_path), "LC_ALL": "C",
                   "TMPDIR": str(cwd), "TOYBOXES_HOME": str(cwd / "absent-pool")}
            normal = programs(cwd, "builtin.py")
            reference = native(normal, cwd, env)
            builtin, builtin_fuel = embedded(binary, normal, cwd, env)
            check_reference(reference, builtin)
            inline_path = programs(cwd, "inline-reference.py", source_text)
            original_result, original_fuel = embedded(binary, inline_path, cwd, env)
            require(original_result == builtin, "inline first-party source disagrees with built-in CSV")
            selected_fuel = None
            if candidate is not None:
                selected = programs(cwd, "inline-candidate.py", candidate)
                candidate_result, selected_fuel = embedded(binary, selected, cwd, env)
                for section, cases in original_result.items():
                    require(candidate_result[section].keys() == cases.keys(),
                            f"candidate case keys differ in {section}")
                    for name, expected in cases.items():
                        require(candidate_result[section][name] == expected,
                                f"candidate semantic mismatch in {section}/{name}")
            require(not (cwd / "absent-pool").exists(), "stateless run created a pool")
        print(json.dumps({
            "binary_sha256": binary_sha, "binary": KNOWN_BINARIES[binary_sha],
            "guest_sha256": GUEST_SHA, "baseline_source_sha256": ORIGINAL_SHA,
            "oracle": f"CPython {sys.version.split()[0]}",
            "cases": len(builtin["boundaries"]),
            "matched_reference": 1 + len(builtin["boundaries"]) - len(TOY_LIMITS) - 1,
            "known_quota_differences": sorted(TOY_LIMITS),
            "known_api_difference": "supplied_tuple_header: CPython tuple, ToyBoxes list",
            "builtin_fuel": builtin_fuel, "inline_original_fuel": original_fuel,
            "inline_candidate_fuel": selected_fuel,
            "inline_candidate_source_sha256": (hashlib.sha256(candidate.encode("utf-8")).hexdigest()
                                               if candidate is not None else None),
        }))
    except (OSError, subprocess.SubprocessError, KeyError, IndexError, TypeError, ValueError) as exc:
        sys.exit(f"CSV semantic gate failed: {exc}")


if __name__ == "__main__":
    main()
