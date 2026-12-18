"""Compare two ordered freezer logs selected by the operator."""
import toyboxes


def readings(name):
    data = toyboxes.read(name)
    if data is None or len(data) != 12:
        raise ValueError("invalid freezer readings")
    values = []
    for i in range(0, 12, 2):
        value = data[i] + 256 * data[i + 1]
        if value >= 32768:
            value -= 65536
        if not -500 <= value <= 250:
            raise ValueError("invalid freezer readings")
        values.append(value)
    return values


before = readings("input")
after = readings("input2")
changed = 0
crossed_warm = 0
sum_delta = 0
max_abs_delta = 0
for i in range(len(before)):
    old = before[i]
    new = after[i]
    delta = new - old
    if delta:
        changed += 1
    if old <= -180 < new:
        crossed_warm += 1
    sum_delta += delta
    max_abs_delta = max(max_abs_delta, abs(delta))

print('{"samples":%d,"changed":%d,"crossed_warm":%d,"sum_delta_tenths":%d,"max_abs_delta_tenths":%d}'
      % (len(before), changed, crossed_warm, sum_delta, max_abs_delta))
