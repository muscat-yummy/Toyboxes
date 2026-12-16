"""Bounded public-API observations for the first-party CSV research harness."""
import csv
import json


def reader_observation(lines, lengths=False, **options):
    reader = csv.reader(iter(lines), **options)
    records = []
    try:
        for row in reader:
            values = [len(cell) for cell in row] if lengths else row
            strings_only = True
            for cell in row:
                if type(cell) is not str:
                    strings_only = False
            records.append([values, reader.line_num, type(row) is list, strings_only])
    except csv.Error:
        return ["csv.Error", reader.line_num, records]
    return ["ok", reader.line_num, records]


def dict_observation(lines, fieldnames=None, restkey="extra", restval="missing", **options):
    try:
        reader = csv.DictReader(
            iter(lines), fieldnames=fieldnames, restkey=restkey, restval=restval, **options
        )
        names = reader.fieldnames
        names_type = "other"
        if type(names) is list:
            names_type = "list"
        elif type(names) is tuple:
            names_type = "tuple"
        rows = []
        for row in reader:
            rows.append([row, reader.line_num, type(row) is dict])
        return ["ok", list(names), names_type, reader.line_num, rows]
    except csv.Error:
        return ["csv.Error"]


records = {
    "semicolon_utf8_quotes": reader_observation(
        ["北口;温度;注記\r\n", '"山;東";31;"Fan ""on"""\r\n'],
        delimiter=";", strict=True,
    ),
    "strict_multiline_crlf": reader_observation(
        ['"first\r\n', 'second";x\r\n', ";\r\n", "\r\n", "tail;end"],
        delimiter=";", strict=True,
    ),
    "strict_closure": reader_observation(['"finished"unexpected;y'], delimiter=";", strict=True),
    "lenient_closure": reader_observation(['"finished"unexpected;y'], delimiter=";", strict=False),
    "strict_eof": reader_observation(['"open\r\n', 'ended'], strict=True),
    "lenient_eof": reader_observation(['"open\r\n', 'ended'], strict=False),
    "duplicates_missing_extra": dict_observation(
        ["key|key|note\r\n", "first|last|text\r\n", "",
         "alone\r\n", "A|B|C|D|E\r\n"],
        delimiter="|", strict=True,
    ),
    "restkey_collision": dict_observation(
        ["extra|value", "original|kept|tail"], restkey="extra", delimiter="|",
    ),
    "missing_with_typed_restval": dict_observation(
        ["a|b|c", "only"], restkey=None, restval=42, delimiter="|",
    ),
    "supplied_tuple_header": dict_observation(["1|2"], fieldnames=("x", "y"), delimiter="|"),
}

lazy_header = csv.DictReader(["a;b", "", "left;right"], delimiter=";")
before_names = lazy_header.line_num
names = lazy_header.fieldnames
after_names = lazy_header.line_num
first_row = next(lazy_header)
records["lazy_header_and_blank_skip"] = [
    before_names, names, after_names, first_row, lazy_header.line_num, type(first_row) is dict,
]

# Stay comfortably below runtime output bounds: report lengths, types and
# line numbers at allocation boundaries rather than printing large fields.
records["plain_field_exact"] = reader_observation(["x" * 4096 + ",tail"], lengths=True)
records["plain_field_plus_one"] = reader_observation(["x" * 4097 + ",tail"], lengths=True)
records["quoted_field_exact"] = reader_observation(['"' + "x" * 4096 + '",tail'], lengths=True)
records["quoted_field_plus_one"] = reader_observation(['"' + "x" * 4097 + '",tail'], lengths=True)
records["utf8_field_exact"] = reader_observation(["北" * 4096 + ",tail"], lengths=True)
records["utf8_field_plus_one"] = reader_observation(["北" * 4097 + ",tail"], lengths=True)

for name, tail in [("exact", 4091), ("plus_one", 4092)]:
    line = ",".join(["a" * 4096, "b" * 4096, "c" * 4096, "d" * tail]) + "\r\n"
    expected = 16384 if name == "exact" else 16385
    assert len(line) == expected
    records["plain_record_" + name] = reader_observation([line], lengths=True)

for name, tail in [("exact", 4083), ("plus_one", 4084)]:
    first = '"' + "a" * 2048 + "\r\n"
    second = "a" * 2046 + '",' + ",".join(
        ['"' + s + '"' for s in ["b" * 4096, "c" * 4096, "d" * tail]]
    ) + "\r\n"
    expected = 16384 if name == "exact" else 16385
    assert len(first) + len(second) == expected
    records["quoted_record_" + name] = reader_observation([first, second], lengths=True, strict=True)

for name, columns in [("exact", 128), ("plus_one", 129)]:
    records["plain_columns_" + name] = reader_observation([",".join(["v"] * columns)], lengths=True)
    records["quoted_columns_" + name] = reader_observation([",".join(['"v"'] * columns)], lengths=True)
    # Empty-cell rows hit the short-path threshold at the 128-column boundary.
    records["dense_ascii_columns_" + name] = reader_observation(
        ["," * (columns - 1) + "\r\n"], lengths=True,
    )
    records["dense_alt_columns_" + name] = reader_observation(
        [";" * (columns - 1) + "\r\n"], lengths=True, delimiter=";",
    )
    # A one-cell row exercises supplied names; repeated names make the
    # observation compact without weakening the header allocation boundary.
    records["supplied_columns_" + name] = dict_observation(["v"], fieldnames=["key"] * columns)

print(json.dumps(records))
