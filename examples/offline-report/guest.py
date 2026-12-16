"""Summarize an explicitly supplied station CSV; no files or network."""
# SPDX-License-Identifier: MIT

import csv
import toyboxes


def temperature(text):
    digits = text[1:] if text.startswith("-") else text
    if not 1 <= len(digits) <= 3:
        raise ValueError("temperature must contain one to three ASCII decimal digits")
    for char in digits:
        if char < "0" or char > "9":
            raise ValueError("temperature must contain one to three ASCII decimal digits")
    value = int(text)
    if not -100 <= value <= 100:
        raise ValueError("temperature must be between -100 and 100")
    return value


text = toyboxes.env("CSV_TEXT")
if text is None:
    raise ValueError("CSV_TEXT is required")
rows = csv.reader(text.splitlines(True), strict=True)
if next(rows, None) != ["station", "temperature"]:
    raise ValueError("expected the header station,temperature")

count = 0
total = 0
low = 101
high = -101
for row in rows:
    if count == 32:
        raise ValueError("expected no more than 32 readings")
    if len(row) != 2:
        raise ValueError("expected two fields in every reading")
    station = row[0]
    if len(station) > 64 or not station.strip(" \t\r\n"):
        raise ValueError("station must contain 1 to 64 characters and not be blank")
    value = temperature(row[1])
    total += value
    if value < low:
        low = value
    if value > high:
        high = value
    count += 1
if count == 0:
    raise ValueError("expected at least one reading")

# Only validated, bounded integers are interpolated. Emit exactly one line.
print('{"count":' + str(count) + ',"sum":' + str(total)
      + ',"min":' + str(low) + ',"max":' + str(high) + '}')
