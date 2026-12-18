"""Convert six little-endian i16 freezer readings to big-endian."""
import toyboxes

data = toyboxes.read("input")
if data is None or len(data) != 12:
    raise ValueError("invalid freezer readings")

out = []
for i in range(0, 12, 2):
    low = data[i]
    high = data[i + 1]
    value = low + 256 * high
    if value >= 32768:
        value -= 65536
    if not -500 <= value <= 250:
        raise ValueError("invalid freezer readings")
    out.append(high)
    out.append(low)

if toyboxes.write("output", bytes(out)) != 12:
    raise ValueError("incomplete freezer output")
