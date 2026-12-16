#!/usr/bin/env python3
"""Link only the checked-in ToyBoxes temperature-report proof, without rebuilding its guest.

This deliberately does not implement Python imports, install modules, or
accept user code or data. The output embeds three exact, reviewed sources.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import sys

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ("research", "python-module-freeze")
INPUTS = {
    "toy_station_scale.py": (
        285, "622ca04ef214012835a4eee1267bede428ca9c6d0c77967c8cebb3899763a5f4",
    ),
    "toy_station_summary.py": (
        536, "6311ef534a5b0a3ffd2bccff4004d6718690fe97b5ffbdf211d6e5abe987edc9",
    ),
    "report.py": (
        258, "00a18aff666d912cd85b1ff30a8d5d7606ade80de7f4de524c8aaba65beb6fdb",
    ),
}
SCALE_IMPORT = "from toy_station_scale import fahrenheit_tenths\n"
SUMMARY_IMPORT = "from toy_station_summary import summarize\n"
MAX_OUTPUT = 4096


def need(condition, message):
    if not condition:
        raise ValueError(message)


def fixture_root():
    result = ROOT
    for component in FIXTURES:
        result = result / component
        need(stat.S_ISDIR(result.lstat().st_mode) and result.resolve() == result,
             "reviewed source directory must be a real non-linked directory")
    return result


def read_exact(directory, name):
    size, digest = INPUTS[name]
    path = directory / name
    before = path.lstat()
    need(stat.S_ISREG(before.st_mode) and before.st_size == size,
         f"{name}: expected an exact regular fixture")
    # Use no-follow when the host exposes it; also check identity of the opened file.
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        need(stat.S_ISREG(opened.st_mode) and os.path.samestat(before, opened),
             f"{name}: input changed before reading")
        data = stream.read(size + 1)
    need(len(data) == size and hashlib.sha256(data).hexdigest() == digest,
         f"{name}: source bytes must match the reviewed SHA-256")
    need(data.endswith(b"\n") and b"\0" not in data and b"\r" not in data,
         f"{name}: expect NUL-free UTF-8 with LF line endings")
    return data.decode("utf-8")


def strip_exact_line(source, expected):
    lines = source.splitlines(keepends=True)
    need(lines.count(expected) == 1, "expected one exact reviewed import line")
    return "".join(line for line in lines if line != expected)


def bundle():
    folder = fixture_root()
    scale = read_exact(folder, "toy_station_scale.py")
    summary = strip_exact_line(read_exact(folder, "toy_station_summary.py"), SCALE_IMPORT)
    report = strip_exact_line(read_exact(folder, "report.py"), SUMMARY_IMPORT)
    # These exec strings are pinned source, not file names, host inputs or guest data.
    # Separate dictionaries keep the two modules' globals apart. Wire one function
    # into each consumer by name; this is not a general-purpose import mechanism.
    data = (
        "# Generated from three pinned ToyBoxes proof fixtures. Do not edit.\n"
        '_scale_globals = {"__name__": "toy_station_scale"}\n'
        f"exec({json.dumps(scale, ensure_ascii=False)}, _scale_globals)\n"
        '_summary_globals = {"__name__": "toy_station_summary",\n'
        '                    "fahrenheit_tenths": _scale_globals["fahrenheit_tenths"]}\n'
        f"exec({json.dumps(summary, ensure_ascii=False)}, _summary_globals)\n"
        'summarize = _summary_globals["summarize"]\n\n'
        + report
    ).encode("utf-8")
    need(0 < len(data) <= MAX_OUTPUT and b"\0" not in data, "invalid generated source")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new .py path; never overwritten")
    args = parser.parse_args()
    try:
        need(args.output.suffix == ".py", "output must end in .py")
        result = bundle()
        with args.output.open("xb") as stream:
            stream.write(result)
    except (OSError, ValueError) as error:
        sys.exit(f"Linking the ToyBoxes example failed: {error}")
    print(f"{len(result)} bytes, SHA-256 {hashlib.sha256(result).hexdigest()}")


if __name__ == "__main__":
    main()
