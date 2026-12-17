use crate::{Error, Result, Runtime, config, engine, language};
use std::path::Path;

/// Eagerly prepare an ordinary Wasm module from a trusted local `.toybox`
/// manifest without instantiating or executing it.
///
/// The operator must control the manifest, its entry and their parent
/// directories, as for a normal run. This uses the ordinary file and Wasm
/// preparation limits. It does not select a Python interpreter, open a pool,
/// or predict admission, host memory consumption or successful execution.
pub fn check_wasm_manifest(path: &Path) -> Result<()> {
    let spec = config::load(path).map_err(|error| {
        Error::new(
            error.code,
            "manifest settings or entry metadata check failed",
        )
    })?;
    if spec.runtime != Runtime::Wasm {
        return Err(Error::new(
            "E_CONFIG",
            "check-wasm requires an ordinary Wasm manifest",
        ));
    }
    let wasm = language::read_wasm_entry(&spec).map_err(|error| {
        let message = if error.code == "E_SIZE" {
            "Wasm entry exceeds the file size limit"
        } else {
            "could not read the bounded Wasm entry"
        };
        Error::new(error.code, message)
    })?;
    engine::check_wasm_preparation(&spec, &wasm).map_err(|error| {
        // Parser and OS messages can contain operator or module text.
        let message = match error.code.as_str() {
            "E_IMPORT" => "Wasm import is not allowed or does not match the ToyBoxes ABI",
            "E_ENTRY" => "Wasm exports do not match the ToyBoxes entry ABI",
            "E_MEMORY" => "Wasm memory or table declaration exceeds a preparation limit",
            _ => "Wasm module did not pass preparation checks",
        };
        Error::new(error.code, message)
    })
}
