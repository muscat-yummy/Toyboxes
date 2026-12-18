//! Host-side reader for a trusted stationary local NTFS directory tree.
use crate::{Error, Result};
use std::fs;
use std::os::windows::fs::MetadataExt;
use std::path::Path;
use winsafe::{BY_HANDLE_FILE_INFORMATION, HFILE, co};

const DIRECTORY: u32 = 0x10;
const OFFLINE_REPARSE_OR_RECALL: u32 = 0x1000 | 0x400 | 0x40000 | 0x400000;
const MAX_PATH_UTF16: usize = 259;
const MAX_COMPONENT_UTF16: usize = 255;

fn unreadable() -> Error {
    Error::new("E_IO", "input must be a readable, unchanged regular file")
}

fn invalid_path() -> Error {
    Error::new(
        "E_CONFIG",
        "Windows input requires an ordinary absolute drive path",
    )
}

fn oversized() -> Error {
    Error::new("E_SIZE", "input exceeds private file byte limit")
}

fn reserved_component(component: &str) -> bool {
    let stem = component
        .split('.')
        .next()
        .unwrap_or("")
        .trim_end_matches(' ');
    let stem = stem.to_ascii_uppercase();
    matches!(
        stem.as_str(),
        "CON" | "PRN" | "AUX" | "NUL" | "CONIN$" | "CONOUT$"
    ) || ["COM", "LPT"].into_iter().any(|prefix| {
        stem.strip_prefix(prefix).is_some_and(|suffix| {
            matches!(
                suffix,
                "0" | "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "9" | "¹" | "²" | "³"
            )
        })
    })
}

fn ordinary_path(path: &Path) -> Result<(&str, &str)> {
    let full = path.to_str().ok_or_else(invalid_path)?;
    let bytes = full.as_bytes();
    if bytes.len() <= 3
        || !bytes[0].is_ascii_alphabetic()
        || bytes[1] != b':'
        || bytes[2] != b'\\'
        || full.encode_utf16().count() > MAX_PATH_UTF16
    {
        return Err(invalid_path());
    }
    for name in full[3..].split('\\') {
        if name.is_empty()
            || name.starts_with(' ')
            || name.ends_with(['.', ' '])
            || name.encode_utf16().count() > MAX_COMPONENT_UTF16
            || name.chars().any(|c| {
                c.is_control() || matches!(c, '/' | ':' | '<' | '>' | '"' | '|' | '?' | '*')
            })
            || reserved_component(name)
        {
            return Err(invalid_path());
        }
    }
    Ok((full, &full[..3]))
}

fn stamp(info: &BY_HANDLE_FILE_INFORMATION) -> (u32, u32, u64, u64, u64, u64) {
    (
        info.dwFileAttributes.raw(),
        info.dwVolumeSerialNumber,
        info.nFileIndex(),
        info.nFileSize(),
        info.ftCreationTime.into(),
        info.ftLastWriteTime.into(),
    )
}

pub(in crate::managed) fn read(path: &Path, cap: u64) -> Result<Vec<u8>> {
    let (full, root) = ordinary_path(path)?;
    if winsafe::GetDriveType(Some(root)) != co::DRIVE::FIXED
        || !winsafe::GetVolumePathName(root)
            .map_err(|_| unreadable())?
            .eq_ignore_ascii_case(root)
    {
        return Err(unreadable());
    }
    let mut serial = 0;
    let mut filesystem = String::new();
    winsafe::GetVolumeInformation(
        Some(root),
        None,
        Some(&mut serial),
        None,
        None,
        Some(&mut filesystem),
    )
    .map_err(|_| unreadable())?;
    if !filesystem.eq_ignore_ascii_case("NTFS") {
        return Err(unreadable());
    }

    // Inspect each prefix before visiting any later path component. This is
    // not a defense against concurrent replacement in an untrusted tree.
    for end in std::iter::once(3).chain(full[3..].match_indices('\\').map(|(index, _)| index + 3)) {
        let meta = fs::symlink_metadata(&full[..end]).map_err(|_| unreadable())?;
        if !meta.is_dir() || meta.file_attributes() & OFFLINE_REPARSE_OR_RECALL != 0 {
            return Err(unreadable());
        }
    }
    let named = fs::symlink_metadata(full).map_err(|_| unreadable())?;
    if !named.is_file() || named.file_attributes() & OFFLINE_REPARSE_OR_RECALL != 0 {
        return Err(unreadable());
    }
    let (file, _) = HFILE::CreateFile(
        full,
        co::GENERIC::READ,
        Some(co::FILE_SHARE::READ),
        None,
        co::DISPOSITION::OPEN_EXISTING,
        co::FILE_ATTRIBUTE::NORMAL,
        Some(co::FILE_FLAG::OPEN_REPARSE_POINT | co::FILE_FLAG::OPEN_NO_RECALL),
        None,
        None,
    )
    .map_err(|_| unreadable())?;
    if file.GetFileType().map_err(|_| unreadable())? != co::FILE_TYPE::DISK {
        return Err(unreadable());
    }
    let opened = file
        .GetFileInformationByHandle()
        .map_err(|_| unreadable())?;
    if opened.dwFileAttributes.raw() & (DIRECTORY | OFFLINE_REPARSE_OR_RECALL) != 0
        || opened.dwVolumeSerialNumber != serial
        || opened.nFileSize() != named.len()
        || u64::from(opened.ftLastWriteTime) != named.last_write_time()
    {
        return Err(unreadable());
    }
    if opened.nFileSize() > cap || opened.nFileSize() > crate::isolation::TRANSFER_CAP as u64 {
        return Err(oversized());
    }
    let len = usize::try_from(opened.nFileSize()).map_err(|_| oversized())?;
    let mut bytes = Vec::new();
    bytes
        .try_reserve_exact(len)
        .map_err(|_| Error::new("E_MEMORY", "unable to reserve private input buffer"))?;
    bytes.resize(len, 0);
    let mut offset = 0;
    while offset < len {
        let n = file
            .ReadFile(&mut bytes[offset..])
            .map_err(|_| unreadable())? as usize;
        if n == 0 || n > len - offset {
            return Err(unreadable());
        }
        offset += n;
    }
    let observed = file
        .GetFileInformationByHandle()
        .map_err(|_| unreadable())?;
    if stamp(&opened) != stamp(&observed) {
        return Err(unreadable());
    }
    Ok(bytes)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ordinary_drive_path_grammar() {
        for value in [r"C:\logs\january report.txt", r"d:\資料\東京 01.csv"] {
            let (checked, root) = ordinary_path(Path::new(value)).unwrap();
            assert_eq!(checked, value);
            assert_eq!(root, &value[..3]);
        }

        // Pure validation only: none of these strings is opened or resolved.
        for value in [
            r"C:relative.txt",
            r"\rooted.txt",
            r"\\server\share\file.txt",
            r"\\?\C:\file.txt",
            r"\\.\NUL",
            r"C:/mixed.txt",
            r"C:\data\\file.txt",
            r"C:\data\..\file.txt",
            r"C:\data\.\file.txt",
            r"C:\data\",
            r"C:\data\file.txt:stream",
            r"C:\data\report?.txt",
            r"C:\data\ CON.txt",
            r"C:\data\report. ",
            r"C:\data\report.",
            r"C:\data\CoN.txt",
            r"C:\data\LPT².log",
            r"C:\data\COM¹ .txt",
            "C:\\data\\report\t.txt",
        ] {
            assert_eq!(
                ordinary_path(Path::new(value)).unwrap_err().code,
                "E_CONFIG",
                "{value:?}"
            );
        }

        let at_bound = format!("C:\\{}\\{}", "a".repeat(252), "文".repeat(3));
        assert!(ordinary_path(Path::new(&at_bound)).is_ok());
        assert_eq!(
            ordinary_path(Path::new(&(at_bound + "文")))
                .unwrap_err()
                .code,
            "E_CONFIG"
        );
        let long_component = format!("C:\\{}", "文".repeat(256));
        assert_eq!(
            ordinary_path(Path::new(&long_component)).unwrap_err().code,
            "E_CONFIG"
        );
    }
}
