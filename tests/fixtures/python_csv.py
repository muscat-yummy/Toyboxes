"""Same-source CPython and ToyBoxes fixture: declared subset only."""
import csv
import json

readings = [
    "name,note,value\r\n",
    '"North, east","Fan ""on""",28\r\n',
    '北口,"first\r\n',
    'second",31\r\n',
    "\r\n",
    "West,,25",
]
r = csv.reader(iter(readings), strict=True)
rows = list(r)
assert r.line_num == 6
assert rows == [
    ["name", "note", "value"],
    ["North, east", 'Fan "on"', "28"],
    ["北口", "first\r\nsecond", "31"],
    [],
    ["West", "", "25"],
]

dict_rows = csv.DictReader(["a;b", "1;2;3", "", "4"], delimiter=";",
                           restkey="extra", restval="missing")
assert dict_rows.fieldnames == ["a", "b"]
mapped = list(dict_rows)
assert mapped == [{"a": "1", "b": "2", "extra": ["3"]},
                  {"a": "4", "b": "missing"}]
assert list(csv.DictReader(["1,2"], fieldnames=["x", "y"])) == [{"x": "1", "y": "2"}]
assert list(csv.reader([])) == []
assert list(csv.DictReader([])) == []
assert list(csv.reader([",,", 'a,""', 'x,has"quote,y'])) == [
    ["", "", ""], ["a", ""], ["x", 'has"quote', "y"],
]
assert list(csv.reader(['"open', ' ended'])) == [["open ended"]]

strict_rejected = 0
for line in ['"no closing quote', '"finished"unexpected', 'a\nb']:
    try:
        list(csv.reader([line], strict=True))
    except csv.Error:
        strict_rejected += 1
assert strict_rejected == 3
print(json.dumps({"rows": rows, "mapped": mapped, "strict_rejected": strict_rejected}))
