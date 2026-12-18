"""Group one small, explicitly supplied whole-yen spending CSV."""
import csv
import toyboxes

CATEGORIES = ("food", "travel", "office")


def invalid():
    raise ValueError("invalid spending CSV")


def validate_utf8(data):
    # PocketPy 2.2.1 bytes.decode() does not validate UTF-8.
    i = 0
    n = len(data)
    while i < n:
        first = data[i]
        i += 1
        if first < 128:
            if first == 13:
                if i == n or data[i] != 10:
                    invalid()
            elif first < 32 and first != 10:
                invalid()
            continue
        lo = 128
        hi = 191
        if 194 <= first <= 223:
            count = 1
        elif 224 <= first <= 239:
            count = 2
            if first == 224:
                lo = 160
            elif first == 237:
                hi = 159
        elif 240 <= first <= 244:
            count = 3
            if first == 240:
                lo = 144
            elif first == 244:
                hi = 143
        else:
            invalid()
        if i + count > n or not lo <= data[i] <= hi:
            invalid()
        i += 1
        for _ in range(count - 1):
            if not 128 <= data[i] <= 191:
                invalid()
            i += 1


def amount_yen(text):
    if not 1 <= len(text) <= 6:
        invalid()
    for digit in text:
        if digit < "0" or digit > "9":
            invalid()
    value = int(text)
    if not 1 <= value <= 999999:
        invalid()
    return value


data = toyboxes.read("input")
if data is None or not 1 <= len(data) <= 1024:
    invalid()
validate_utf8(data)
# Split only on physical LF (including CRLF); preserve terminators for csv.
lines = data.decode().split("\n")
for i in range(len(lines) - 1):
    lines[i] += "\n"
if lines[-1] == "":
    lines.pop()
if not 2 <= len(lines) <= 13:
    invalid()
rows = csv.reader(lines, strict=True)
if next(rows, None) != ["category", "amount_yen", "memo"]:
    invalid()

totals = [0, 0, 0]
entries = [0, 0, 0]
count = 0
for row in rows:
    if len(row) != 3:
        invalid()
    if row[0] == "food":
        i = 0
    elif row[0] == "travel":
        i = 1
    elif row[0] == "office":
        i = 2
    else:
        invalid()
    totals[i] += amount_yen(row[1])
    entries[i] += 1
    count += 1
# Quoted multiline records are outside this small spreadsheet dialect.
if count != len(lines) - 1:
    invalid()

report = "category,total_yen,entries\n"
for i in range(3):
    report += "%s,%d,%d\n" % (CATEGORIES[i], totals[i], entries[i])
encoded = report.encode()
if toyboxes.write("output", encoded) != len(encoded):
    raise RuntimeError("could not write spending summary")
