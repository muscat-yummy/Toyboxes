//! Allowlisted projection of a checked manifest, with no guest or pool access.
use serde::Serialize;
use std::io::{self, Write};
use toyboxes::{Limits, Runtime, Spec};

#[derive(Serialize)]
pub(crate) struct ManifestDetails {
    schema_version: u8,
    scope: &'static str,
    runtime_verified: bool,
    runtime: Runtime,
    limits: Limits,
    fuel: u64,
    filesystem: &'static str,
    network: &'static str,
    restart: &'static str,
    env_key_count: usize,
}

impl ManifestDetails {
    pub(crate) fn from_spec(spec: Spec) -> Self {
        // The existing loader checks the manifest, entry metadata and effective
        // Spec once. Project only the intended fields, not names, paths, or env.
        Self {
            schema_version: 1,
            scope: "manifest_and_entry_metadata",
            runtime_verified: false,
            runtime: spec.runtime,
            limits: spec.limits,
            fuel: spec.fuel,
            filesystem: if spec.filesystem { "private" } else { "none" },
            network: "deny",
            restart: "never",
            env_key_count: spec.env.len(),
        }
    }

    pub(crate) fn print(&self, out: &mut impl Write) -> io::Result<()> {
        writeln!(out, "Configuration valid; guest not loaded")?;
        let runtime = match self.runtime {
            Runtime::Wasm => "wasm",
            Runtime::Python => "python",
        };
        writeln!(out, "Runtime: {runtime}")?;
        writeln!(
            out,
            "Logical limits: {} B memory, {} B storage, {} millicores.",
            self.limits.memory, self.limits.storage, self.limits.cpu,
        )?;
        writeln!(out, "Fuel: {}", self.fuel)?;
        writeln!(out, "Filesystem: {}", self.filesystem)?;
        writeln!(out, "Network: {}", self.network)?;
        writeln!(out, "Restart: {}", self.restart)?;
        writeln!(out, "Environment keys: {}", self.env_key_count)?;
        writeln!(
            out,
            "Scope: manifest and entry metadata only; runtime not verified."
        )
    }
}
