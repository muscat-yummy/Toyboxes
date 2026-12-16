#!/usr/bin/env python3
"""Generate a fixed synthetic station TSV export and matching Wasm fixture."""
# SPDX-License-Identifier: MIT

import argparse
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path


TEMPLATE = Path(__file__).with_name("station-log-template.wat")
START = datetime(2026, 6, 1)
STATIONS = (
    ("S01", "Ogawa", 0, 3),
    ("S02", "Kawakita", -7, 12),
    ("S03", "森下", -16, 16),
    ("S04", "Riverside", 3, 7),
    ("S05", "Hilltop", -21, 23),
    ("S06", "Mizunase", -9, 10),
)
HEADER = (
    "timestamp_utc/時刻", "station_id/地点ID", "station_name/観測所",
    "temperature_c/気温(°C)", "relative_humidity_pct/湿度(%)",
    "wind_mps/風速(m/s)", "rain_mm/降水量(mm)",
)
EXPECTED_BYTES = 46653
EXPECTED_ROWS = 1008


def tenths(value):
    whole, fraction = divmod(value, 10)
    return f"{whole}.{fraction}"


def station_report():
    """One week of hourly observations at six synthetic stations."""
    lines = ["\t".join(HEADER)]
    for slot in range(7 * 24):
        day, hour = divmod(slot, 24)
        stamp = (START + timedelta(hours=slot)).isoformat(timespec="minutes") + "Z"
        sunlight = 10 - abs(hour - 14)
        wet = (day in (1, 4) and 4 <= hour <= 8) or (day == 6 and 15 <= hour <= 17)
        for index, (station_id, name, elevation, exposure) in enumerate(STATIONS):
            # Tenths of a unit, except the integer humidity percentage.
            temperature = (
                136 + elevation + sunlight * 7 + (day - 3) * 5
                + (slot * 11 + index * 17) % 7 - 3 - (15 if wet else 0)
            )
            humidity = 76 - sunlight + (12 if wet else 0) + (index * 3 + slot * 3) % 11 - 5
            wind = 7 + exposure + (slot * 3 + index * 8) % 33 + (8 if wet else 0)
            rain = (4 + (day * 13 + hour * 17 + index * 7) % 36) if wet else 0
            fields = (
                stamp, station_id, name, tenths(temperature), str(humidity),
                tenths(wind), tenths(rain),
            )
            lines.append("\t".join(fields))
    report = ("\n".join(lines) + "\n").encode("utf-8")
    if len(lines) != EXPECTED_ROWS + 1 or len(report) != EXPECTED_BYTES:
        raise ValueError("unexpected report length or record count")
    if not (40 << 10) <= len(report) <= (58 << 10):
        raise ValueError("report is outside the fixture's byte bounds")
    return report


def wat_strings(data):
    # Escape each byte so the assembler never has to interpret Unicode.
    return "\n".join(
        '    "' + "".join(f"\\{byte:02x}" for byte in data[i:i + 64]) + '"'
        for i in range(0, len(data), 64)
    )


def render_wat(report):
    wat = TEMPLATE.read_text(encoding="ascii")
    marker = "    ;; @STATION_REPORT@"
    if wat.count(marker) != 1 or wat.count("@REPORT_BYTES@") != 2:
        raise ValueError("unexpected WAT template")
    return wat.replace(marker, wat_strings(report)).replace(
        "@REPORT_BYTES@", str(len(report)),
    ).encode("ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", required=True, type=Path,
                        help="new local directory for station-log.tsv and station-log.wat")
    args = parser.parse_args()
    try:
        report = station_report()
        wat = render_wat(report)
        args.out_dir.mkdir(mode=0o700)
        for name, data in (("station-log.tsv", report), ("station-log.wat", wat)):
            with (args.out_dir / name).open("xb") as stream:
                stream.write(data)
    except (OSError, ValueError) as error:
        parser.exit(1, f"station log: {error}\n")
    print(json.dumps({
        "rows": EXPECTED_ROWS,
        "log_bytes": len(report),
        "log_sha256": sha256(report).hexdigest(),
        "wat_bytes": len(wat),
        "wat_sha256": sha256(wat).hexdigest(),
    }, sort_keys=True))


if __name__ == "__main__":
    main()
