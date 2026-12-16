//! Local UDP capability, passed by a trusted host to one guest.
//! Run: cargo run --offline --locked --features connected-io --example connected
//! The ordinary CLI has no endpoint grant and rejects network imports.

use std::error::Error;
use std::fs::{self, DirBuilder, OpenOptions};
use std::io::{self, Write};
use std::net::{Ipv4Addr, UdpSocket};
use std::path::PathBuf;
use std::time::{Duration, SystemTime, UNIX_EPOCH};
use toyboxes::net::{Budget, Endpoint};
use toyboxes::{ConnectedJob, Limits, Session};

const MESSAGE: &[u8] = b"toyboxes\n";
const GUEST: &str = r#"(module
  (import "toyboxes" "net_send" (func $send (param i32 i32) (result i32)))
  (memory (export "memory") 1 1)
  (data (i32.const 0) "toyboxes\0a")
  (func (export "_start")
    (if (i32.ne (call $send (i32.const 0) (i32.const 9)) (i32.const 9))
      (then unreachable))))"#;

// The host controls its temporary directory. Do not use a temp directory
// whose parent permits others to replace this example's newly created child.
struct Scratch(PathBuf);

impl Scratch {
    fn new() -> Result<Self, Box<dyn Error>> {
        let parent = std::path::absolute(std::env::temp_dir())?;
        let nonce = SystemTime::now().duration_since(UNIX_EPOCH)?.as_nanos();
        let builder = DirBuilder::new();
        #[cfg(unix)]
        let builder = {
            use std::os::unix::fs::DirBuilderExt;
            let mut builder = builder;
            builder.mode(0o700);
            builder
        };
        for attempt in 0..10 {
            let path = parent.join(format!(
                "toyboxes-connected-{}-{nonce}-{attempt}",
                std::process::id()
            ));
            match builder.create(&path) {
                Ok(()) => return Ok(Self(path)),
                Err(e) if e.kind() == io::ErrorKind::AlreadyExists => continue,
                Err(e) => return Err(e.into()),
            }
        }
        Err(io::Error::new(
            io::ErrorKind::AlreadyExists,
            "cannot create private scratch directory",
        )
        .into())
    }

    fn guest(&self) -> PathBuf {
        self.0.join("send.wasm")
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = fs::remove_file(self.guest());
        let _ = fs::remove_dir(&self.0);
    }
}

fn main() -> Result<(), Box<dyn Error>> {
    let scratch = Scratch::new()?;
    let path = scratch.guest();
    OpenOptions::new()
        .create_new(true)
        .write(true)
        .open(&path)?
        .write_all(&wat::parse_str(GUEST)?)?;

    // Both addresses are selected by the trusted host on the local machine.
    // The guest receives no address selector, bind operation or external access.
    let receive = UdpSocket::bind((Ipv4Addr::LOCALHOST, 0))?;
    let send = UdpSocket::bind((Ipv4Addr::LOCALHOST, 0))?;
    receive.connect(send.local_addr()?)?;
    send.connect(receive.local_addr()?)?;
    receive.set_read_timeout(Some(Duration::from_secs(2)))?;

    let budget = Budget {
        send_bytes: MESSAGE.len() as u32,
        recv_bytes: 0,
        calls: 1,
    };
    let endpoint = Endpoint::udp(send, budget)?;
    let session = Session::new(Limits::pool_default())?;
    let job = ConnectedJob::new("local_send".into(), path, endpoint);
    for report in session.run_connected(vec![job], |_, _| false)? {
        if let Some(error) = report.error {
            return Err(error.into());
        }
    }

    let mut buffer = [0; 1201];
    let size = receive.recv(&mut buffer)?;
    if &buffer[..size] != MESSAGE {
        return Err(
            io::Error::new(io::ErrorKind::InvalidData, "unexpected loopback message").into(),
        );
    }
    println!("Loopback peer received {size} bytes from the guest");
    Ok(())
}
