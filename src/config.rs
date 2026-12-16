//! Strict TOML manifests for ToyBoxes. Configs and entry paths are host inputs.
//! A guest never receives access to the host directory containing its module.

use crate::{DEFAULT_FUEL, Error, Limits, Result, Runtime, Spec};
use serde::Deserialize;
use std::collections::BTreeMap;
use std::fs;
use std::path::{Component, Path, PathBuf};

const MAX_CONFIG: usize = 32 * 1024;

fn invalid(message: &str) -> Error {
    Error::new("E_CONFIG", message)
}

fn natural(text: &str) -> Option<u64> {
    if (text.len() > 1 && text.starts_with('0')) || !text.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    text.parse().ok()
}

/// Convert a nonnegative integral byte size such as "64MiB" without rounding.
pub fn parse_bytes(text: &str) -> Result<u64> {
    for (unit, scale) in [("GiB", 1 << 30), ("MiB", 1 << 20), ("KiB", 1024), ("B", 1)] {
        if let Some(digits) = text.strip_suffix(unit) {
            return natural(digits)
                .and_then(|n| n.checked_mul(scale))
                .ok_or_else(|| invalid("expected a whole number of bytes in range (e.g. 64MiB)"));
        }
    }
    Err(invalid(
        "size needs a B, KiB, MiB or GiB suffix (e.g. 64MiB)",
    ))
}

/// Convert a decimal core share to millicores, rejecting excess precision.
pub fn parse_cpu(text: &str) -> Result<u32> {
    let bad =
        || invalid("cpu needs a positive core share with up to 3 decimal places (e.g. 0.5core)");
    let amount = text.strip_suffix("core").ok_or_else(bad)?;
    let (whole, fraction) = match amount.split_once('.') {
        Some((w, f)) if (1..=3).contains(&f.len()) && f.bytes().all(|b| b.is_ascii_digit()) => (
            w,
            f.parse::<u32>().map_err(|_| bad())? * 10u32.pow(3 - f.len() as u32),
        ),
        Some(_) => return Err(bad()),
        None => (amount, 0),
    };
    natural(whole)
        .and_then(|n| u32::try_from(n).ok())
        .and_then(|n| n.checked_mul(1000))
        .and_then(|n| n.checked_add(fraction))
        .filter(|&n| n != 0)
        .ok_or_else(bad)
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Manifest {
    name: Option<String>,
    entry: String,
    runtime: Option<String>,
    memory: Option<String>,
    storage: Option<String>,
    cpu: Option<String>,
    fuel: Option<u64>,
    #[serde(default)]
    env: BTreeMap<String, String>,
    filesystem: Option<String>,
    network: Option<String>,
    restart: Option<String>,
}

fn absolute(path: &Path) -> Result<PathBuf> {
    std::path::absolute(path)
        .map_err(|_| Error::new("E_IO", "cannot resolve the working directory"))
}

fn entry_path(dir: &Path, relative: &str) -> Result<PathBuf> {
    if relative.contains([':', '\\'])
        || relative.chars().any(char::is_control)
        || !(relative.ends_with(".wasm") || relative.ends_with(".py"))
    {
        return Err(invalid(
            "entry must be a relative .wasm or .py path with forward slashes",
        ));
    }
    let mut path = dir.to_owned();
    for component in Path::new(relative).components() {
        match component {
            Component::CurDir => continue,
            Component::Normal(name) => path.push(name),
            _ => return Err(invalid("entry must stay inside the manifest directory")),
        }
        let meta = fs::symlink_metadata(&path)
            .map_err(|_| Error::new("E_IO", "cannot inspect entry relative to manifest"))?;
        if meta.is_symlink() {
            return Err(invalid("entry must not traverse symlinks"));
        }
    }
    if !path.is_file() {
        return Err(invalid("entry must be a regular file"));
    }
    Ok(path)
}

fn runtime(entry: &Path, requested: Option<&str>) -> Result<Runtime> {
    match (entry.extension().and_then(|s| s.to_str()), requested) {
        (Some("wasm"), None | Some("wasm")) => Ok(Runtime::Wasm),
        (Some("py"), None | Some("python")) => Ok(Runtime::Python),
        _ => Err(invalid(
            "expected a .wasm or .py entry with matching runtime",
        )),
    }
}

/// Make a default one-shot spec for an explicit guest file, never a host command.
pub fn direct(path: &Path) -> Result<Spec> {
    Ok(Spec {
        name: "run".into(),
        entry: absolute(path)?,
        runtime: runtime(path, None)?,
        limits: Limits::default(),
        fuel: DEFAULT_FUEL,
        env: BTreeMap::new(),
        filesystem: true,
    })
}

/// Load a .toybox file from a trusted host directory and validate the resulting spec.
pub fn load(path: &Path) -> Result<Spec> {
    if path.extension().and_then(|s| s.to_str()) != Some("toybox") {
        return Err(invalid("expected a .toybox file"));
    }
    let path = absolute(path)?;
    let input = String::from_utf8(crate::read_capped(&path, MAX_CONFIG)?)
        .map_err(|_| invalid("manifest must be UTF-8"))?;
    // Parser diagnostics can echo entire lines (including environment values).
    let manifest: Manifest = toml::from_str(&input).map_err(|err| {
        let offset = err.span().map_or(0, |span| span.start);
        let line = 1 + input.bytes().take(offset).filter(|&b| b == b'\n').count();
        Error::new(
            "E_CONFIG",
            format!("invalid .toybox near line {line}; check syntax, keys and types"),
        )
    })?;
    if manifest.network.as_deref().is_some_and(|v| v != "deny") {
        return Err(invalid(
            "network must be \"deny\"; no network backend is enabled",
        ));
    }
    if manifest.restart.as_deref().is_some_and(|v| v != "never") {
        return Err(invalid(
            "restart must be \"never\"; use explicit restart instead",
        ));
    }
    let filesystem = match manifest.filesystem.as_deref() {
        Some("private") | None => true,
        Some("none") => false,
        _ => return Err(invalid("filesystem must be \"private\" or \"none\"")),
    };
    let entry = entry_path(
        path.parent()
            .ok_or_else(|| invalid("invalid config path"))?,
        &manifest.entry,
    )?;
    let mut limits = Limits::default();
    if let Some(text) = manifest.memory {
        limits.memory = parse_bytes(&text)?;
    }
    if let Some(text) = manifest.storage {
        limits.storage = parse_bytes(&text)?;
    }
    if let Some(text) = manifest.cpu {
        limits.cpu = parse_cpu(&text)?;
    }

    let spec = Spec {
        name: manifest
            .name
            .or_else(|| path.file_stem()?.to_str().map(str::to_owned))
            .ok_or_else(|| invalid("set a valid sandbox name"))?,
        runtime: runtime(&entry, manifest.runtime.as_deref())?,
        entry,
        limits,
        fuel: manifest.fuel.unwrap_or(DEFAULT_FUEL),
        env: manifest.env,
        filesystem,
    };
    spec.validate()?;
    Ok(spec)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exact_units() {
        assert_eq!(parse_bytes("64MiB").unwrap(), 64 << 20);
        assert_eq!(parse_bytes("1B").unwrap(), 1);
        for s in [
            "MiB",
            "64MB",
            "1.5GiB",
            "-1B",
            "+2B",
            "1",
            "18446744073709551615GiB",
        ] {
            assert!(parse_bytes(s).is_err(), "{s}");
        }
        assert_eq!(parse_cpu("0.001core").unwrap(), 1);
        assert_eq!(parse_cpu("0.25core").unwrap(), 250);
        assert_eq!(parse_cpu("1core").unwrap(), 1000);
        for s in [
            "0core",
            ".5core",
            "1.core",
            "0.0001core",
            "-1core",
            "NaNcore",
            "1e2core",
            "10000000core",
        ] {
            assert!(parse_cpu(s).is_err(), "{s}");
        }
    }
}
