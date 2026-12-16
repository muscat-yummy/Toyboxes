"""Read small delimited-text reports from an iterable of physical text lines.

This is a deliberately small, original implementation of a public API
subset. It does not load files, manage dialects, or write CSV.
"""
# SPDX-License-Identifier: MIT

_MAX_FIELD = 4096
_MAX_RECORD = 16384
_MAX_COLUMNS = 128
_START, _PLAIN, _QUOTED, _CLOSE, _END = (0, 1, 2, 3, 4)


class Error(Exception):
    """Invalid CSV input, or a limit exceeded."""


def reader(csvfile, dialect="excel", **options):
    """Iterate lists of strings. Supported options: delimiter and strict."""
    if dialect != "excel":
        raise TypeError("ToyBoxes csv supports only the excel dialect")
    delimiter = options.pop("delimiter", ",")
    strict = options.pop("strict", False)
    if options:
        raise TypeError("ToyBoxes csv supports only delimiter and strict")
    if not isinstance(delimiter, str) or len(delimiter) != 1:
        raise TypeError("delimiter must be one character")
    if not 32 <= ord(delimiter) <= 126 or delimiter == '"':
        raise TypeError("delimiter must be one printable ASCII character other than a quote")
    if not isinstance(strict, bool):
        raise TypeError("strict must be a boolean")
    return _Reader(csvfile, delimiter, strict)


class _Reader:
    def __init__(self, lines, delimiter, strict):
        self._lines = iter(lines)
        self._delimiter = delimiter
        self._strict = strict
        self.line_num = 0

    def __iter__(self):
        return self

    def __next__(self):
        line = next(self._lines)
        self.line_num += 1
        if not isinstance(line, str):
            raise Error("CSV input must yield str, not bytes")
        size = len(line)
        if size > _MAX_RECORD:
            raise Error("record exceeds ToyBoxes CSV size limit")
        if '"' in line:
            return self._quoted_record(line, size)

        plain = line.rstrip("\r\n")
        if not plain:
            return []
        if "\r" in plain or "\n" in plain:
            raise Error("newline in unquoted field; pass one physical line at a time")
        # Stripping an exact str can only shorten it. A line with fewer
        # characters than the column cap cannot split into too many fields.
        if type(line) is str and size < _MAX_COLUMNS:
            return plain.split(self._delimiter)
        return self._unquoted_columns(plain)

    def _quoted_record(self, line, size):
        mode = _START
        row = []
        chars = []
        field_len = 0
        while True:
            # Scan each span between quotes once. Only unquoted spans
            # need per-character delimiter and newline checks.
            for i, part in enumerate(line.split('"')):
                if i:
                    if mode == _END:
                        raise Error("newline in unquoted field; pass one physical line at a time")
                    if mode == _QUOTED:
                        mode = _CLOSE
                    elif mode == _START:
                        mode = _QUOTED
                    else:
                        # A quote in an unquoted field is literal. A quote
                        # immediately after _CLOSE is a doubled quote.
                        if mode == _CLOSE:
                            mode = _QUOTED
                        field_len += 1
                        if field_len > _MAX_FIELD:
                            raise Error("field exceeds ToyBoxes CSV size limit")
                        chars.append('"')

                if mode == _QUOTED:
                    field_len += len(part)
                    if field_len > _MAX_FIELD:
                        raise Error("field exceeds ToyBoxes CSV size limit")
                    if part:
                        chars.append(part)
                    continue

                for char in part:
                    if mode == _END:
                        if char not in "\r\n":
                            raise Error("newline in unquoted field; pass one physical line at a time")
                        continue
                    if char == self._delimiter:
                        _push_field(row, chars)
                        chars = []
                        field_len = 0
                        mode = _START
                        continue
                    if char in "\r\n":
                        if row or mode != _START:
                            _push_field(row, chars)
                        mode = _END
                        continue
                    if mode == _CLOSE and self._strict:
                        raise Error("expected delimiter after closing quote")
                    mode = _PLAIN
                    field_len += 1
                    if field_len > _MAX_FIELD:
                        raise Error("field exceeds ToyBoxes CSV size limit")
                    chars.append(char)

            if mode != _QUOTED:
                if mode != _END and (row or mode != _START):
                    _push_field(row, chars)
                return row

            try:
                line = next(self._lines)
            except StopIteration:
                if self._strict:
                    raise Error("unexpected end of quoted field")
                _push_field(row, chars)
                return row

            self.line_num += 1
            if not isinstance(line, str):
                raise Error("CSV input must yield str, not bytes")
            size += len(line)
            if size > _MAX_RECORD:
                raise Error("record exceeds ToyBoxes CSV size limit")

    def _unquoted_columns(self, plain):
        # Fewer characters than the column cap proves the split fits.
        if type(plain) is str and len(plain) < _MAX_COLUMNS:
            return plain.split(self._delimiter)
        if plain.count(self._delimiter) >= _MAX_COLUMNS:
            raise Error("record exceeds ToyBoxes CSV column limit")
        result = plain.split(self._delimiter)
        for value in result:
            if len(value) > _MAX_FIELD:
                raise Error("field exceeds ToyBoxes CSV size limit")
        return result


def _push_field(row, chars):
    if len(row) == _MAX_COLUMNS:
        raise Error("record exceeds ToyBoxes CSV column limit")
    row.append("".join(chars))


class DictReader:
    """Read dictionaries using the first record as headers unless supplied."""

    def __init__(self, f, fieldnames=None, restkey=None, restval=None,
                 dialect="excel", **options):
        self.reader = reader(f, dialect, **options)
        self._fieldnames = None
        if fieldnames is not None:
            self._fieldnames = []
            for name in fieldnames:
                if len(self._fieldnames) == _MAX_COLUMNS:
                    raise Error("too many CSV column names")
                self._fieldnames.append(name)
        self.restkey = restkey
        self.restval = restval
        self.line_num = 0

    @property
    def fieldnames(self):
        if self._fieldnames is None:
            self._fieldnames = next(self.reader, None)
            self.line_num = self.reader.line_num
        return self._fieldnames

    def __iter__(self):
        return self

    def __next__(self):
        keys = self.fieldnames
        row = next(self.reader)
        while not row:
            row = next(self.reader)
        self.line_num = self.reader.line_num
        result = {}
        i = 0
        row_len = len(row)
        for key in keys:
            result[key] = row[i] if i < row_len else self.restval
            i += 1
        if row_len > len(keys):
            result[self.restkey] = row[len(keys):]
        return result
