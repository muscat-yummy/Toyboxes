#!/usr/bin/env python3
"""Generate the fixed, synthetic station report WAT with no dependencies."""
# SPDX-License-Identifier: MIT

import argparse
from hashlib import sha256
import json
from pathlib import Path
from struct import Struct

TEMPLATE = Path(__file__).with_name("station-report-template.wat")
HOUR = (-30, -34, -37, -40, -42, -37, -24, 0, 26, 50, 73, 88,
        103, 111, 108, 100, 82, 63, 45, 24, 13, 2, -9, -20)
DAY = (-9, 2, 4, 11, 7, -5, -12)
STATION = (-18, -6, 0, 4, 9, 15, 23, 37)
CORPUS_SHA = "e1a28ed256ed9aad53b0e713c6652559a00fc8e40e1e9574e15a1f626fb22fb5"
LOG_SHA = "9a2bbc501a1ef5a31cd7a593efaf47541ae3900bfb443c496e672ccfa557e5ae"
EXPECTED_LOG = (
    b'{"count":16128,"sum_tenths":537685,"min_tenths":-78,"max_tenths":165,'
    b'"bins":[5661,4067,3737,2663],"weighted_tenths":4427045701}\n'
)
LABELS = (
    (b'{"count":', "$count"),
    (b',"sum_tenths":', "$sum"),
    (b',"min_tenths":', "$minimum"),
    (b',"max_tenths":', "$maximum"),
    (b',"bins":[', "$b0"),
    (b',', "$b1"),
    (b',', "$b2"),
    (b',', "$b3"),
    (b'],"weighted_tenths":', "$weighted"),
    (b'}\n', None),
)


def readings():
    # A synthetic week of five-minute samples, ordered by day, then
    # station, then time. Every packed value is visited once by the guest.
    word = Struct("<h")
    packed = b"".join(
        word.pack(HOUR[slot // 12] + day_offset + station_offset
                  + (17 * slot + 7 * station + 3 * day) % 13 - 6)
        for day, day_offset in enumerate(DAY)
        for station, station_offset in enumerate(STATION)
        for slot in range(288)
    )
    if len(packed) != 32256 or sha256(packed).hexdigest() != CORPUS_SHA:
        raise ValueError("Fixed reading digest differs")
    return packed


def wat_strings(data):
    return "\n".join(
        '    "' + "".join(f"\\{byte:02x}" for byte in data[i:i + 48]) + '"'
        for i in range(0, len(data), 48)
    )


def report_format(count):
    table = bytearray()
    code = []
    for label, value in LABELS:
        offset = 32768 + len(table)
        table.extend(label)
        code.extend(("local.get $out", f"i32.const {offset}",
                     f"i32.const {len(label)}", "call $append_literal", "local.set $out"))
        if value is not None:
            code.extend(("local.get $out", f"local.get {value}"))
            if value != "$weighted":
                code.append("i64.extend_i32_s")
            code.extend(("call $append_decimal", "local.set $out"))
    # Bound decimal formatting for every i16 input at this record count:
    # five nonnegative counts, two signed extrema, a sum and a weighted sum.
    bound = (5 * len(str(count)) + 2 * len(str(-32768))
             + len(str(-32768 * count))
             + len(str(-32768 * count * (count + 1) // 2)))
    if len(table) + bound > 256 or 32768 + len(table) > 49152:
        raise ValueError("Report text exceeds its bounded layout")
    return bytes(table), "\n".join("    " + line for line in code)


def render():
    data = readings()
    table, code = report_format(len(data) // 2)
    if len(data) > 32768 or len(EXPECTED_LOG) != 128 or (
        sha256(EXPECTED_LOG).hexdigest() != LOG_SHA
    ):
        raise ValueError("Report oracle or memory layout differs")
    replacements = {
        "    ;; @STATION_READINGS@": wat_strings(data),
        "    ;; @STATION_LABELS@": wat_strings(table),
        "    ;; @STATION_EMIT@": code,
        "@READING_BYTES@": str(len(data)),
    }
    wat = TEMPLATE.read_text(encoding="ascii")
    for marker, value in replacements.items():
        if wat.count(marker) != 1:
            raise ValueError("Unexpected WAT template marker")
        wat = wat.replace(marker, value, 1)
    return wat.encode("ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="new populated WAT file")
    args = parser.parse_args()
    try:
        output = render()
        with args.out.open("xb") as stream:
            stream.write(output)
    except (OSError, ValueError) as error:
        parser.exit(1, f"station fixture: {error}\n")
    print(json.dumps({
        "wat_sha256": sha256(output).hexdigest(),
        "readings": 16128,
        "data_sha256": CORPUS_SHA,
        "expected_log_sha256": LOG_SHA,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
