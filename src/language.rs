//! Select a Wasm guest, never a process on the host.
use crate::isolation::{module_cap, source_cap};
use crate::{Error, Result, Runtime, Spec, read_capped};
use std::{env, path::PathBuf};

pub(crate) fn load(spec: &Spec) -> Result<(Vec<u8>, Vec<u8>)> {
    let cap = module_cap(spec);
    match spec.runtime {
        Runtime::Wasm => Ok((read_capped(&spec.entry, cap)?, Vec::new())),
        Runtime::Python => {
            let source = read_capped(&spec.entry, source_cap(spec))?;
            if source.contains(&0) || std::str::from_utf8(&source).is_err() {
                return Err(Error::new(
                    "E_SOURCE",
                    "Python source must be UTF-8 without NUL bytes",
                ));
            }
            Ok((python_guest(cap)?, source))
        }
    }
}

fn python_guest(cap: usize) -> Result<Vec<u8>> {
    // Operator configuration, not the guest's env table. An explicit but
    // unusable override must fail, even when there is a built-in interpreter.
    if let Some(path) = env::var_os("TOYBOXES_PYTHON") {
        let path = PathBuf::from(path);
        if !path.is_absolute() {
            return Err(Error::new(
                "E_PYTHON_RUNTIME",
                "TOYBOXES_PYTHON must be an absolute path to a Wasm guest",
            ));
        }
        return read_capped(&path, cap).map_err(|err| match err.code.as_str() {
            "E_IO" => Error::new(
                "E_PYTHON_RUNTIME",
                "cannot read the configured Python guest",
            ),
            _ => err,
        });
    }
    #[cfg(feature = "embedded-python")]
    {
        const GUEST: &[u8] = include_bytes!("../runtimes/python/pocketpy.wasm");
        if GUEST.len() > cap {
            return Err(Error::new(
                "E_SIZE",
                "Python guest exceeds the module budget",
            ));
        }
        let mut wasm = Vec::new();
        wasm.try_reserve_exact(GUEST.len())
            .map_err(|_| Error::new("E_MEMORY", "Python guest allocation failed"))?;
        wasm.extend_from_slice(GUEST);
        Ok(wasm)
    }
    #[cfg(not(feature = "embedded-python"))]
    Err(Error::new(
        "E_PYTHON_RUNTIME",
        "no embedded Python guest; provide TOYBOXES_PYTHON or build with embedded-python",
    ))
}
