"""Summarize a finite input snapshot, without reading standard input."""

import toyboxes


class LineInput:
    """Read LF or CRLF lines from one bounded manifest value."""

    def __init__(self, text):
        if text is None:
            text = ""
        if "\r" in text:
            text = text.replace("\r\n", "\n")
            if "\r" in text:
                raise ValueError("INPUT_TEXT contains a bare CR")
        lines = text.count("\n")
        if text and not text.endswith("\n"):
            lines += 1
        if lines > 32:
            raise ValueError("INPUT_TEXT must have at most 32 lines")
        self.text = text
        self.length = len(text)
        self.offset = 0

    def read_line(self):
        """Return a line without its terminator, or None at EOF."""
        start = self.offset
        if start == self.length:
            return None
        end = self.text.find("\n", start)
        if end == -1:
            self.offset = self.length
            return self.text[start:]
        self.offset = end + 1
        return self.text[start:end]


def main():
    reader = LineInput(toyboxes.env("INPUT_TEXT"))
    lines = 0
    blank_lines = 0
    characters = 0
    max_line_characters = 0
    while True:
        line = reader.read_line()
        if line is None:
            break
        length = len(line)
        lines += 1
        characters += length
        if length == 0:
            blank_lines += 1
        if length > max_line_characters:
            max_line_characters = length

    print(
        '{"lines":', lines,
        ',"blank_lines":', blank_lines,
        ',"characters":', characters,
        ',"max_line_characters":', max_line_characters, '}',
        sep="",
    )


main()
