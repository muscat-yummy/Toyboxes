"""Summarize six big-endian freezer readings from private input."""
import toyboxes

data = toyboxes.read("input")
if data is None or len(data) != 12:
    raise ValueError("invalid freezer readings")

samples = len(data) // 2
warm = 0
low = 251
high = -501
total = 0
for i in range(0, len(data), 2):
    value = 256 * data[i] + data[i + 1]
    if value >= 32768:
        value -= 65536
    if not -500 <= value <= 250:
        raise ValueError("invalid freezer readings")
    if value > -180:
        warm += 1
    low = min(low, value)
    high = max(high, value)
    total += value

print('{"samples":%d,"warm_samples":%d,"min_tenths":%d,"max_tenths":%d,"sum_tenths":%d}'
      % (samples, warm, low, high, total))
