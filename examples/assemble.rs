//! Compile an operator-supplied WAT source to a new .wasm fixture.
//! This is a developer tool, not the sandbox.
use std::{env, fs::File, io::Write};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args = env::args_os().skip(1).collect::<Vec<_>>();
    let [source, destination] = args.as_slice() else {
        return Err("usage: cargo run --example assemble -- INPUT.wat OUT.wasm".into());
    };
    let bytes = wat::parse_file(source)?;
    File::create_new(destination)?.write_all(&bytes)?;
    Ok(())
}
