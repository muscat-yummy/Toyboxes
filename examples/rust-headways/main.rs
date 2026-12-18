//! Summarize strictly increasing, same-day HH:MM departures from private input.
#![no_std]

use core::fmt::{self, Write};

const MAX_INPUT: usize = 448;
const MAX_ENTRIES: u32 = 64;
const OUTPUT_CAP: usize = 96;

#[link(wasm_import_module = "toyboxes")]
unsafe extern "C" {
    fn read(path: *const u8, path_len: i32, dest: *mut u8, cap: i32) -> i32;
    fn log(data: *const u8, len: i32) -> i32;
}

#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    core::arch::wasm32::unreachable()
}

fn minute(line: &[u8]) -> Option<u32> {
    let &[h1, h2, b':', m1, m2] = line else {
        return None;
    };
    if ![h1, h2, m1, m2].iter().all(u8::is_ascii_digit) {
        return None;
    }
    let hour = u32::from(h1 - b'0') * 10 + u32::from(h2 - b'0');
    let minute = u32::from(m1 - b'0') * 10 + u32::from(m2 - b'0');
    (hour < 24 && minute < 60).then_some(hour * 60 + minute)
}

struct Summary {
    entries: u32,
    min: u32,
    max: u32,
    over: u32,
}

fn summarize(input: &[u8]) -> Option<Summary> {
    let mut out = Summary {
        entries: 0,
        min: u32::MAX,
        max: 0,
        over: 0,
    };
    let mut previous = None::<u32>;
    for segment in input.split_inclusive(|&b| b == b'\n') {
        let line = match segment.strip_suffix(b"\n") {
            Some(line) => line.strip_suffix(b"\r").unwrap_or(line),
            None => segment,
        };
        let current = minute(line)?;
        out.entries += 1;
        if out.entries > MAX_ENTRIES {
            return None;
        }
        if let Some(previous) = previous {
            let gap = current.checked_sub(previous).filter(|&n| n != 0)?;
            out.min = out.min.min(gap);
            out.max = out.max.max(gap);
            out.over += u32::from(gap > 20);
        }
        previous = Some(current);
    }
    (out.entries >= 2).then_some(out)
}

struct Output {
    bytes: [u8; OUTPUT_CAP],
    len: usize,
}

impl Write for Output {
    fn write_str(&mut self, text: &str) -> fmt::Result {
        let end = self.len.checked_add(text.len()).ok_or(fmt::Error)?;
        self.bytes
            .get_mut(self.len..end)
            .ok_or(fmt::Error)?
            .copy_from_slice(text.as_bytes());
        self.len = end;
        Ok(())
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn _start() {
    let mut input = [0; MAX_INPUT];
    // Both fixed buffers are live in linear memory for the synchronous read.
    let n = unsafe { read(b"input".as_ptr(), 5, input.as_mut_ptr(), MAX_INPUT as i32) };
    let Some(data) = usize::try_from(n).ok().and_then(|n| input.get(..n)) else {
        core::arch::wasm32::unreachable()
    };
    let Some(summary) = summarize(data) else {
        core::arch::wasm32::unreachable()
    };
    let mut output = Output {
        bytes: [0; OUTPUT_CAP],
        len: 0,
    };
    if writeln!(
        output,
        "entries={} min_headway_minutes={} max_headway_minutes={} gaps_over_20={}",
        summary.entries, summary.min, summary.max, summary.over
    )
    .is_err()
    {
        core::arch::wasm32::unreachable()
    }
    let len = output.len as i32;
    // Pass only the initialized prefix to the synchronous log import.
    if unsafe { log(output.bytes.as_ptr(), len) } != len {
        core::arch::wasm32::unreachable()
    }
}
