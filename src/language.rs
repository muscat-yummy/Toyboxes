//! Select a Wasm guest, never a process on the host.
use crate::isolation::{module_cap, source_cap};
use crate::{Error, Result, Runtime, Spec, read_capped};
use std::{env, path::PathBuf};

/// Only this exact immutable interpreter may use batch-local preparation.
/// Operator paths (including byte-identical overrides) never pick this variant.
#[cfg(feature = "embedded-python")]
pub(crate) const EMBEDDED_PYTHON_WASM: &[u8] = include_bytes!("../runtimes/python/pocketpy.wasm");

pub(crate) enum Loaded {
    Owned {
        wasm: Vec<u8>,
        source: Vec<u8>,
    },
    #[cfg(feature = "embedded-python")]
    EmbeddedPython {
        source: Vec<u8>,
    },
}

pub(crate) fn read_wasm_entry(spec: &Spec) -> Result<Vec<u8>> {
    read_capped(&spec.entry, module_cap(spec))
}

pub(crate) fn load(spec: &Spec) -> Result<Loaded> {
    match spec.runtime {
        Runtime::Wasm => Ok(Loaded::Owned {
            wasm: read_wasm_entry(spec)?,
            source: Vec::new(),
        }),
        Runtime::Python => {
            let source = read_capped(&spec.entry, source_cap(spec))?;
            if source.contains(&0) || std::str::from_utf8(&source).is_err() {
                return Err(Error::new(
                    "E_SOURCE",
                    "Python source must be UTF-8 without NUL bytes",
                ));
            }
            load_python(
                source,
                module_cap(spec),
                env::var_os("TOYBOXES_PYTHON").map(PathBuf::from),
            )
        }
    }
}

fn load_python(source: Vec<u8>, cap: usize, override_path: Option<PathBuf>) -> Result<Loaded> {
    // Even a byte-identical override has independent preparation. Explicit
    // but unusable overrides fail closed rather than choosing the embedded path.
    if let Some(path) = override_path {
        return Ok(Loaded::Owned {
            wasm: read_override(path, cap)?,
            source,
        });
    }
    #[cfg(feature = "embedded-python")]
    {
        if EMBEDDED_PYTHON_WASM.len() > cap {
            return Err(Error::new(
                "E_SIZE",
                "Python guest exceeds the module budget",
            ));
        }
        Ok(Loaded::EmbeddedPython { source })
    }
    #[cfg(not(feature = "embedded-python"))]
    Err(Error::new(
        "E_PYTHON_RUNTIME",
        "no embedded Python guest; provide TOYBOXES_PYTHON or build with embedded-python",
    ))
}

fn read_override(path: PathBuf, cap: usize) -> Result<Vec<u8>> {
    if !path.is_absolute() {
        return Err(Error::new(
            "E_PYTHON_RUNTIME",
            "TOYBOXES_PYTHON must be an absolute path to a Wasm guest",
        ));
    }
    read_capped(&path, cap).map_err(|err| match err.code.as_str() {
        "E_IO" => Error::new(
            "E_PYTHON_RUNTIME",
            "cannot read the configured Python guest",
        ),
        _ => err,
    })
}

#[cfg(all(test, feature = "embedded-python"))]
mod tests {
    use super::*;

    #[test]
    fn only_the_builtin_selector_earns_embedded_provenance() {
        let cap = 2 << 20;
        let pack = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("runtimes/python/pocketpy.wasm");
        match load_python(vec![b'a'], cap, Some(pack)).unwrap() {
            Loaded::Owned { wasm, source } => {
                assert_eq!(wasm, EMBEDDED_PYTHON_WASM);
                assert_eq!(source, b"a");
            }
            Loaded::EmbeddedPython { .. } => panic!("a file override cannot borrow the cache"),
        }
        assert!(matches!(
            load_python(Vec::new(), cap, None).unwrap(),
            Loaded::EmbeddedPython { .. }
        ));
        let rejection = load_python(Vec::new(), cap, Some(PathBuf::from("relative.wasm")))
            .err()
            .expect("never fall back after an explicit failure");
        assert_eq!(rejection.code, "E_PYTHON_RUNTIME");
    }
}
