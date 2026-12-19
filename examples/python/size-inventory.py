"""Convert a small inventory of byte quantities to exact integer byte totals."""
import json
import toyboxes

INVALID = "invalid size inventory"
MULTIPLIERS = {"B": 1, "kB": 1000, "MB": 1000000, "KiB": 1024, "MiB": 1048576}

data = toyboxes.read("input")
if data is None or not 1 <= len(data) <= 512:
    raise ValueError(INVALID)
for byte in data:
    if not 32 <= byte <= 126 and byte != 10 and byte != 13:
        raise ValueError(INVALID)
text = data.decode()

text = text.replace("\r\n", "\n")
if text.endswith("\n"):
    text = text[:-1]
rows = text.split("\n")
if not 1 <= len(rows) <= 8:
    raise ValueError(INVALID)

converted = []
total = 0
for row in rows:
    fields = row.split(" ")
    if len(fields) != 2:
        raise ValueError(INVALID)
    number, unit = fields
    if not 1 <= len(number) <= 9 or unit not in MULTIPLIERS:
        raise ValueError(INVALID)
    n = 0
    for digit in number:
        if digit < "0" or digit > "9":
            raise ValueError(INVALID)
        n = n * 10 + ord(digit) - 48
    size = n * MULTIPLIERS[unit]
    converted.append(size)
    total += size

output = (json.dumps({"bytes_per_row": converted, "total_bytes": total}) + "\n").encode()
if toyboxes.write("output", output) != len(output):
    raise ValueError("could not write size inventory")
