//! A bounded, unbuffered read from already-open stdin for explicit one-shot input.
use crate::{Error, Result};

#[cfg(any(
    all(
        target_os = "linux",
        target_arch = "x86_64",
        target_pointer_width = "64"
    ),
    all(
        target_os = "macos",
        target_arch = "aarch64",
        target_pointer_width = "64"
    )
))]
mod unix {
    use super::*;
    use std::fs::File;
    use std::io::{self, IsTerminal, Read};
    use std::os::fd::AsFd;
    use std::os::unix::fs::FileTypeExt;

    fn unreadable() -> Error {
        Error::new("E_IO", "could not read stdin as a regular file or pipe")
    }

    fn terminal() -> Error {
        Error::new("E_USAGE", "stdin input requires redirected standard input")
    }

    pub(super) fn check() -> Result<()> {
        if io::stdin().is_terminal() {
            return Err(terminal());
        }
        Ok(())
    }

    fn read_once(file: &mut File, buf: &mut [u8]) -> Result<usize> {
        loop {
            match file.read(buf) {
                Ok(n) => return Ok(n),
                Err(error) if error.kind() == io::ErrorKind::Interrupted => {}
                Err(_) => return Err(unreadable()),
            }
        }
    }

    pub(super) fn read(cap: usize) -> Result<Vec<u8>> {
        // Clone the descriptor only; this neither opens a path nor uses
        // StdinLock's buffered reader, which can prefetch beyond the cap.
        let fd = io::stdin()
            .as_fd()
            .try_clone_to_owned()
            .map_err(|_| unreadable())?;
        let mut file = File::from(fd);
        if file.is_terminal() {
            return Err(terminal());
        }
        let kind = file.metadata().map_err(|_| unreadable())?.file_type();
        if !kind.is_file() && !kind.is_fifo() {
            return Err(unreadable());
        }
        let mut bytes = Vec::new();
        bytes
            .try_reserve_exact(cap)
            .map_err(|_| Error::new("E_MEMORY", "unable to reserve private input buffer"))?;
        bytes.resize(cap, 0);
        let mut used = 0;
        while used < cap {
            let n = read_once(&mut file, &mut bytes[used..])?;
            if n == 0 {
                bytes.truncate(used);
                return Ok(bytes);
            }
            used += n;
        }
        if read_once(&mut file, &mut [0_u8; 1])? != 0 {
            return Err(Error::new(
                "E_SIZE",
                "stdin input exceeds private file byte limit",
            ));
        }
        Ok(bytes)
    }
}

#[cfg(any(
    all(
        target_os = "linux",
        target_arch = "x86_64",
        target_pointer_width = "64"
    ),
    all(
        target_os = "macos",
        target_arch = "aarch64",
        target_pointer_width = "64"
    )
))]
pub(super) fn check() -> Result<()> {
    unix::check()
}

#[cfg(any(
    all(
        target_os = "linux",
        target_arch = "x86_64",
        target_pointer_width = "64"
    ),
    all(
        target_os = "macos",
        target_arch = "aarch64",
        target_pointer_width = "64"
    )
))]
pub(super) fn read(cap: usize) -> Result<Vec<u8>> {
    unix::read(cap)
}

#[cfg(not(any(
    all(
        target_os = "linux",
        target_arch = "x86_64",
        target_pointer_width = "64"
    ),
    all(
        target_os = "macos",
        target_arch = "aarch64",
        target_pointer_width = "64"
    )
)))]
mod unsupported {
    use super::*;

    fn error() -> Error {
        Error::new(
            "E_CONFIG",
            "stdin input is supported only on Linux x86-64 and macOS arm64",
        )
    }

    pub(in crate::managed) fn check() -> Result<()> {
        Err(error())
    }

    pub(in crate::managed) fn read(_: usize) -> Result<Vec<u8>> {
        Err(error())
    }
}

#[cfg(not(any(
    all(
        target_os = "linux",
        target_arch = "x86_64",
        target_pointer_width = "64"
    ),
    all(
        target_os = "macos",
        target_arch = "aarch64",
        target_pointer_width = "64"
    )
)))]
pub(super) use unsupported::{check, read};
