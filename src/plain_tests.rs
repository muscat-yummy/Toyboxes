//! Byte-level reference for the existing terminal formatting contract.
use super::plain;
use std::io::{self, Write};

fn reference(text: &str) -> Vec<u8> {
    let mut out = String::new();
    for c in text.chars() {
        if c.is_control() && c != '\n' && c != '\t' {
            out.extend(c.escape_default());
        } else {
            out.push(c);
        }
    }
    if !text.is_empty() && !text.ends_with('\n') {
        out.push('\n');
    }
    out.into_bytes()
}

#[test]
fn literal_escapes_and_line_endings_keep_their_exact_bytes() {
    for (text, expected) in [
        ("", ""),
        ("\n", "\n"),
        ("\t", "\t\n"),
        ("\r\n", "\\r\n"),
        ("two\n\n", "two\n\n"),
        ("naïve\t北口🚉", "naïve\t北口🚉\n"),
        (r#"a \ b "#, "a \\ b \n"),
        ("\u{85}駐\u{7f}\r\t林\n", "\\u{85}駐\\u{7f}\\r\t林\n"),
        ("北\n雪\u{2028}西\r", "北\n雪\u{2028}西\\r\n"),
    ] {
        let mut out = Vec::new();
        plain(&mut out, text).unwrap();
        assert_eq!(out, expected.as_bytes(), "{text:?}");
        assert_eq!(reference(text), expected.as_bytes(), "{text:?}");
    }
}

struct Partial {
    window: usize,
    limit: usize,
    wrote: Vec<u8>,
}

impl Write for Partial {
    fn write(&mut self, data: &[u8]) -> io::Result<usize> {
        let remaining = self.limit - self.wrote.len();
        if remaining == 0 && !data.is_empty() {
            return Err(io::ErrorKind::BrokenPipe.into());
        }
        let count = data.len().min(remaining).min(self.window);
        self.wrote.extend_from_slice(&data[..count]);
        Ok(count)
    }

    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}

#[test]
fn long_utf8_and_many_small_spans_match_legacy_with_short_writes() {
    let long = "A🚉\t北口 final\n".repeat(257);
    let text = format!("\u{85}{long}{}\r", "north\r\u{7f}南".repeat(33));
    let expected = reference(&text);
    for window in [1, 2, 7, 79] {
        let mut out = Partial {
            window,
            limit: expected.len(),
            wrote: Vec::new(),
        };
        plain(&mut out, &text).unwrap();
        assert_eq!(out.wrote, expected, "short write length {window}");
    }
}

#[test]
fn writer_errors_stop_at_the_exact_legacy_byte_prefix() {
    let text = "前🚉\r\u{85}tail";
    let expected = reference(text);
    // Exhaust precisely before and inside ordinary UTF-8, an escaped control,
    // the trailing safe span and the synthetic final LF.
    for limit in 0..expected.len() {
        let mut out = Partial {
            window: 3,
            limit,
            wrote: Vec::new(),
        };
        assert_eq!(
            plain(&mut out, text).unwrap_err().kind(),
            io::ErrorKind::BrokenPipe
        );
        assert_eq!(out.wrote, expected[..limit], "byte limit {limit}");
    }
}
