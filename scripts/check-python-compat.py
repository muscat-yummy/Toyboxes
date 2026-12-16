#!/usr/bin/env python3
"""Compare the declared Python subset against local CPython, with no network."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/python/csv_report.py"
MANIFEST = ROOT / "examples/python/csv-report.toybox"
FIXTURE = ROOT / "tests/fixtures/python_csv.py"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True, help="ToyBoxes default executable")
    args = parser.parse_args()
    if sys.implementation.name != "cpython":
        raise SystemExit("Run this differential check with CPython")
    binary = args.binary.resolve()
    with TemporaryDirectory(prefix="toyboxes-python-parity-") as temp:
        env = dict(os.environ, TOYBOXES_HOME=str(Path(temp) / "uninitialized"))
        env.pop("TOYBOXES_PYTHON", None)
        tasks = [
            (EXAMPLE, MANIFEST, [], False),
            (FIXTURE, FIXTURE, ["--memory", "10MiB", "--fuel", "300000000"], True),
        ]
        for source, entry, flags, parse in tasks:
            # -I ignores Python path overrides, site user customizations and
            # source-directory imports: the reference is CPython's own csv.
            reference = subprocess.run(
                [sys.executable, "-I", "-X", "utf8", str(source)],
                check=True, capture_output=True, text=True, encoding="utf-8", timeout=15,
            ).stdout
            guest = subprocess.run(
                [str(binary), "run", str(entry), "--cpu", "1core", *flags, "--json"],
                check=True, capture_output=True, text=True, encoding="utf-8", env=env, timeout=15,
            )
            report = json.loads(guest.stdout)["data"][0]
            actual = report["logs"]
            equivalent = (json.loads(actual) == json.loads(reference) if parse
                          else actual == reference)
            if not equivalent:
                raise SystemExit(f"{source.name}: different output from CPython\n"
                                 f"ToyBoxes: {actual!r}\nCPython:  {reference!r}")
            print(f"{source.name}: matches CPython {sys.version.split()[0]} ({report['fuel_used']} fuel)")


if __name__ == "__main__":
    main()
