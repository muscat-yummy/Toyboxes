//! Metered, interpreted WebAssembly with explicit capability imports.
#![forbid(unsafe_code)]

mod api;
mod checks;
pub mod config;
mod engine;
pub mod isolation;
mod language;
mod managed;
#[cfg(feature = "connected-io")]
pub mod net;
mod preflight;
mod session;

pub use api::*;
pub use checks::check_wasm_manifest;
pub use managed::Managed;
#[cfg(feature = "connected-io")]
pub use session::ConnectedJob;
pub use session::Session;
