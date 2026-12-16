//! Metered, interpreted WebAssembly with explicit capability imports.
#![forbid(unsafe_code)]

mod api;
pub mod config;
mod engine;
pub mod isolation;
mod language;
mod managed;
mod preflight;
mod session;

pub use api::*;
pub use managed::Managed;
pub use session::Session;
