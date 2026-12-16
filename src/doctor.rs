//! Path-free operator diagnostics. This command never runs a guest.
use serde::Serialize;
use std::env;
use std::ffi::OsStr;
use std::io::{self, Write};
use std::path::Path;
use toyboxes::Managed;

#[derive(Serialize)]
pub(crate) struct Diagnosis {
    schema_version: u8,
    version: &'static str,
    wasm: Wasm,
    python: Python,
    pool: Pool,
}

#[derive(Serialize)]
struct Wasm {
    mode: &'static str,
}

#[derive(Clone, Copy, Serialize)]
#[serde(rename_all = "snake_case")]
enum Override {
    Unset,
    Empty,
    Relative,
    AbsoluteUnverified,
}

#[derive(Serialize)]
#[serde(rename_all = "snake_case")]
enum Selection {
    Embedded,
    Unavailable,
    OverrideUnverified,
    OverrideInvalid,
}

#[derive(Serialize)]
struct Python {
    embedded: bool,
    override_state: Override,
    selected: Selection,
}

#[derive(Serialize)]
#[serde(rename_all = "snake_case")]
enum HomeSource {
    Default,
    Override,
    EmptyOverride,
}

#[derive(Serialize)]
struct Pool {
    home_source: HomeSource,
    status: &'static str,
}

fn describe_python(value: Option<&OsStr>) -> Python {
    let embedded = cfg!(feature = "embedded-python");
    // For a user-supplied path only check its lexical form. Do not perform
    // filesystem I/O or validate/load an override as part of a diagnostic.
    let override_state = match value {
        None => Override::Unset,
        Some(value) if value.is_empty() => Override::Empty,
        Some(value) if Path::new(value).is_absolute() => Override::AbsoluteUnverified,
        Some(_) => Override::Relative,
    };
    let selected = match override_state {
        Override::Unset if embedded => Selection::Embedded,
        Override::Unset => Selection::Unavailable,
        Override::AbsoluteUnverified => Selection::OverrideUnverified,
        Override::Empty | Override::Relative => Selection::OverrideInvalid,
    };
    Python {
        embedded,
        override_state,
        selected,
    }
}

fn describe_pool(value: Option<&OsStr>) -> Pool {
    let (home_source, path) = match value {
        None => (HomeSource::Default, Path::new(".toyboxes")),
        Some(path) if !path.is_empty() => (HomeSource::Override, Path::new(path)),
        Some(_) => {
            return Pool {
                home_source: HomeSource::EmptyOverride,
                status: "not_checked",
            };
        }
    };
    Pool {
        home_source,
        status: Managed::new(path.to_owned()).doctor_pool_status(),
    }
}

impl Diagnosis {
    pub(crate) fn collect() -> Self {
        let python_override = env::var_os("TOYBOXES_PYTHON");
        let pool_override = env::var_os("TOYBOXES_HOME");
        Self {
            schema_version: 1,
            version: env!("CARGO_PKG_VERSION"),
            wasm: Wasm { mode: "builtin" },
            python: describe_python(python_override.as_deref()),
            pool: describe_pool(pool_override.as_deref()),
        }
    }

    pub(crate) fn print(&self, out: &mut impl Write) -> io::Result<()> {
        writeln!(out, "ToyBoxes {}", self.version)?;
        writeln!(out, "Wasm: built-in interpreter.")?;
        let python = match (self.python.override_state, self.python.embedded) {
            (Override::Unset, true) => "Embedded PocketPy selected.",
            (Override::Unset, false) => {
                "Not configured. Set TOYBOXES_PYTHON to a trusted absolute Wasm guest."
            }
            (Override::Empty, _) => {
                "TOYBOXES_PYTHON is empty. Unset it or use a trusted absolute Wasm guest."
            }
            (Override::Relative, _) => {
                "TOYBOXES_PYTHON is not absolute. Unset it or use a trusted absolute Wasm guest."
            }
            (Override::AbsoluteUnverified, _) => {
                "Explicit TOYBOXES_PYTHON override selected; its file was not checked."
            }
        };
        writeln!(out, "Python: {python}")?;
        match self.pool.status {
            "not_checked" => writeln!(
                out,
                "Pool: TOYBOXES_HOME is empty. Unset it or choose a private local directory."
            )?,
            "absent" => writeln!(
                out,
                "Pool: not initialized. Use toyboxes init in a new or empty private directory."
            )?,
            "present_unverified" => {
                writeln!(
                    out,
                    "Pool: catalog is present; its contents were not checked."
                )?;
                writeln!(
                    out,
                    "For configured limits and reservations, use toyboxes stats (may recover interrupted state)."
                )?;
            }
            _ => writeln!(
                out,
                "Pool: cannot verify catalog metadata. Check the local pool setting before managed commands."
            )?,
        }
        writeln!(
            out,
            "No guest ran. This does not check runtime files, catalog contents, or host limits."
        )
    }
}
