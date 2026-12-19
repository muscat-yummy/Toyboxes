//! Publish a captured private file into a trusted, stationary local directory.
use std::path::Path;
use toyboxes::{Error, Result};

pub(super) const SUPPORTED: bool = cfg!(all(
    target_os = "linux",
    target_arch = "x86_64",
    target_pointer_width = "64",
    target_env = "gnu"
));
const PREFIX: &str = ".toyboxes-output-";

pub(super) fn valid_path(path: &str) -> bool {
    path.strip_prefix('/').is_some_and(|rest| {
        !path.chars().any(char::is_control)
            && rest
                .split('/')
                .all(|part| !part.is_empty() && !matches!(part, "." | ".."))
            && rest.rsplit('/').next().is_some_and(|leaf| {
                leaf.as_bytes()
                    .first()
                    .is_some_and(u8::is_ascii_alphanumeric)
            })
    })
}

fn occupied() -> Error {
    Error::new("E_EXISTS", "private output destination already exists")
}

pub(super) fn unsupported() -> Error {
    Error::new(
        "E_CONFIG",
        "output file is supported only on GNU/Linux x86-64",
    )
}

fn io_error() -> Error {
    Error::new("E_IO", "cannot publish private output file")
}

pub(super) fn precheck(path: &Path, home: &Path) -> Result<()> {
    if !SUPPORTED {
        return Err(unsupported());
    }

    use std::{fs, io};
    match fs::symlink_metadata(path) {
        Ok(_) => return Err(occupied()),
        Err(error) if error.kind() == io::ErrorKind::NotFound => {}
        Err(_) => return Err(io_error()),
    }
    let parent = path.parent().ok_or_else(io_error)?;
    let parent_meta = fs::symlink_metadata(parent).map_err(|_| io_error())?;
    if !parent_meta.is_dir() {
        return Err(io_error());
    }
    let home_parent = home
        .parent()
        .filter(|parent| !parent.as_os_str().is_empty())
        .unwrap_or_else(|| Path::new("."));
    if home.file_name().is_some_and(|home| {
        home.as_encoded_bytes().starts_with(PREFIX.as_bytes())
            || path
                .file_name()
                .is_some_and(|output| home.eq_ignore_ascii_case(output))
    }) && same_parent(&parent_meta, home_parent)
    {
        return Err(Error::new(
            "E_STATE",
            "private output destination cannot be the managed home",
        ));
    }
    Ok(())
}

#[cfg(unix)]
fn same_parent(parent: &std::fs::Metadata, home_parent: &Path) -> bool {
    use std::os::unix::fs::MetadataExt;
    std::fs::metadata(home_parent)
        .is_ok_and(|home| home.is_dir() && parent.dev() == home.dev() && parent.ino() == home.ino())
}

#[cfg(not(unix))]
fn same_parent(_: &std::fs::Metadata, _: &Path) -> bool {
    false
}

#[cfg(unix)]
pub(super) fn publish(path: &Path, bytes: &[u8]) -> Result<()> {
    if !SUPPORTED {
        return Err(unsupported());
    }

    use std::fs::{self, OpenOptions};
    use std::io::{self, Write};
    use std::os::unix::fs::OpenOptionsExt;

    let parent = path.parent().ok_or_else(io_error)?;
    for index in 0..32 {
        let staging = parent.join(format!("{PREFIX}{}-{index}", std::process::id()));
        let mut file = match OpenOptions::new()
            .create_new(true)
            .write(true)
            .mode(0o600)
            .open(&staging)
        {
            Ok(file) => file,
            Err(error) if error.kind() == io::ErrorKind::AlreadyExists => continue,
            Err(_) => return Err(io_error()),
        };

        let written = file.write_all(bytes).and_then(|()| file.sync_all());
        drop(file);
        let published =
            written
                .map_err(|_| io_error())
                .and_then(|()| match fs::hard_link(&staging, path) {
                    Ok(()) => Ok(()),
                    Err(error) if error.kind() == io::ErrorKind::AlreadyExists => Err(occupied()),
                    Err(_) => Err(io_error()),
                });
        let cleaned = fs::remove_file(&staging);
        if published.is_ok() && cleaned.is_err() {
            return Err(Error::new(
                "E_IO",
                "private output was committed but staging cleanup failed",
            ));
        }
        return published;
    }
    Err(io_error())
}

#[cfg(not(unix))]
pub(super) fn publish(_: &Path, _: &[u8]) -> Result<()> {
    Err(unsupported())
}

#[cfg(all(
    test,
    target_os = "linux",
    target_arch = "x86_64",
    target_pointer_width = "64",
    target_env = "gnu"
))]
mod tests {
    use super::*;
    use std::{fs, path::PathBuf};

    struct Scratch(PathBuf);

    impl Drop for Scratch {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn precheck_refuses_a_staging_name_as_managed_home() {
        let dir = std::env::temp_dir().join(format!(
            "toyboxes-output-staging-home-{}",
            std::process::id()
        ));
        fs::create_dir(&dir).unwrap();
        let scratch = Scratch(dir);
        let path = scratch.0.join("report.bin");
        let home = scratch.0.join(format!("{PREFIX}{}-0", std::process::id()));
        assert_eq!(precheck(&path, &home).unwrap_err().code, "E_STATE");
        assert_eq!(fs::read_dir(&scratch.0).unwrap().count(), 0);
    }

    #[test]
    fn publication_does_not_replace_a_later_destination() {
        let dir = std::env::temp_dir().join(format!(
            "toyboxes-output-publication-{}",
            std::process::id()
        ));
        fs::create_dir(&dir).unwrap();
        let scratch = Scratch(dir);
        let path = scratch.0.join("report.bin");
        precheck(&path, &scratch.0.join("absent-home")).unwrap();
        fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&path)
            .unwrap();
        fs::write(&path, b"other file").unwrap();
        assert_eq!(
            publish(&path, b"guest output").unwrap_err().code,
            "E_EXISTS"
        );
        assert_eq!(fs::read(&path).unwrap(), b"other file");
        assert_eq!(fs::read_dir(&scratch.0).unwrap().count(), 1);
    }
}
