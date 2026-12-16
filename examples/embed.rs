//! Run from the repository root with: cargo run --locked --example embed
use std::path::Path;
use toyboxes::{Limits, Result, Session, config};

fn main() -> Result<()> {
    let spec = config::load(Path::new("examples/hello.toybox"))?;
    let session = Session::new(Limits::pool_default())?;
    let reports = session.run(&[spec], |_, _| false)?;
    for report in reports {
        if let Some(error) = report.error {
            return Err(error);
        }
        // Do not print arbitrary guest text directly to a terminal.
        println!(
            "{}: {} bytes logged, {} fuel used",
            report.name,
            report.logs.len(),
            report.fuel_used
        );
    }
    Ok(())
}
