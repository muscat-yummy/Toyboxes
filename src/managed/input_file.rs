//! Host-only input for the explicit one-shot Python file option.
use crate::{Error, Result};
#[cfg(not(all(
    target_os = "windows",
    target_arch = "x86_64",
    target_pointer_width = "64",
    target_env = "msvc"
)))]
use std::path::Path;

pub(super) const SUPPORTED: bool = cfg!(any(
    all(
        target_os = "linux",
        target_arch = "x86_64",
        target_pointer_width = "64"
    ),
    all(
        target_os = "macos",
        target_arch = "aarch64",
        target_pointer_width = "64"
    ),
    all(
        target_os = "windows",
        target_arch = "x86_64",
        target_pointer_width = "64",
        target_env = "msvc"
    )
));

pub(super) fn unsupported() -> Error {
    Error::new(
        "E_CONFIG",
        "private input file is supported only on Linux x86-64, macOS arm64, and Windows x64 MSVC",
    )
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
pub(super) fn read(path: &Path, cap: u64) -> Result<Vec<u8>> {
    use std::fs::{self, Metadata, OpenOptions};
    use std::io::Read;
    use std::os::unix::fs::{MetadataExt, OpenOptionsExt};

    // Linux x86-64 UAPI: asm-generic/fcntl.h. Do not transfer these bits to
    // other OSes or architectures. Parents remain trusted local directories.
    #[cfg(target_os = "linux")]
    const O_NONBLOCK: i32 = 0o4000;
    #[cfg(target_os = "linux")]
    const O_NOFOLLOW: i32 = 0o400000;

    // Apple XNU xnu-11215.81.4 bsd/sys/fcntl.h, O_NONBLOCK / O_NOFOLLOW.
    #[cfg(target_os = "macos")]
    const O_NONBLOCK: i32 = 0x0000_0004;
    #[cfg(target_os = "macos")]
    const O_NOFOLLOW: i32 = 0x0000_0100;

    fn unreadable() -> Error {
        Error::new("E_IO", "input must be a readable, unchanged regular file")
    }

    // Best-effort change detection, not a snapshot of a concurrently edited file.
    fn stamp(m: &Metadata) -> (u64, u64, u64, i64, i64, i64, i64) {
        (
            m.dev(),
            m.ino(),
            m.len(),
            m.mtime(),
            m.mtime_nsec(),
            m.ctime(),
            m.ctime_nsec(),
        )
    }

    let named = fs::symlink_metadata(path).map_err(|_| unreadable())?;
    if !named.is_file() {
        return Err(unreadable());
    }
    let mut file = OpenOptions::new()
        .read(true)
        .custom_flags(O_NONBLOCK | O_NOFOLLOW)
        .open(path)
        .map_err(|_| unreadable())?;
    let opened = file.metadata().map_err(|_| unreadable())?;
    if !opened.is_file() || stamp(&named) != stamp(&opened) {
        return Err(unreadable());
    }
    if opened.len() > cap {
        return Err(Error::new(
            "E_SIZE",
            "input exceeds private file byte limit",
        ));
    }
    // The caller bounds cap by the existing 64 KiB transfer limit.
    let len = usize::try_from(opened.len())
        .map_err(|_| Error::new("E_SIZE", "input exceeds private file byte limit"))?;
    let mut bytes = Vec::new();
    bytes
        .try_reserve_exact(len)
        .map_err(|_| Error::new("E_MEMORY", "unable to reserve private input buffer"))?;
    bytes.resize(len, 0);
    file.read_exact(&mut bytes).map_err(|_| unreadable())?;
    let observed = file.metadata().map_err(|_| unreadable())?;
    if !observed.is_file() || stamp(&opened) != stamp(&observed) {
        return Err(unreadable());
    }
    Ok(bytes)
}

#[cfg(all(
    target_os = "windows",
    target_arch = "x86_64",
    target_pointer_width = "64",
    target_env = "msvc"
))]
#[path = "input_file_windows.rs"]
mod windows;

#[cfg(all(
    target_os = "windows",
    target_arch = "x86_64",
    target_pointer_width = "64",
    target_env = "msvc"
))]
pub(super) use windows::read;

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
    ),
    all(
        target_os = "windows",
        target_arch = "x86_64",
        target_pointer_width = "64",
        target_env = "msvc"
    )
)))]
pub(super) fn read(_: &Path, _: u64) -> Result<Vec<u8>> {
    Err(unsupported())
}
