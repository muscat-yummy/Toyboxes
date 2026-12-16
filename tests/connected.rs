//! Contract checks using self-owned loopback peers; no external service or DNS.
use std::fs;
use std::path::PathBuf;
use std::process::Command;
use std::sync::atomic::{AtomicUsize, Ordering};
use toyboxes::{Limits, Session, config};

struct TestDir(PathBuf);

impl TestDir {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let path = std::env::temp_dir().join(format!(
            "toyboxes-connected-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir(&path).unwrap();
        Self(path)
    }

    fn guest(&self, body: &str) -> PathBuf {
        let wat = format!(
            r#"(module
              (import "toyboxes" "net_send" (func $send (param i32 i32) (result i32)))
              (import "toyboxes" "net_recv" (func $recv (param i32 i32) (result i32)))
              (memory (export "memory") 1)
              (data (i32.const 0) "east")
              (func $expect (param i32 i32)
                (if (i32.ne (local.get 0) (local.get 1)) (then unreachable)))
              (func (export "_start") {body}))"#
        );
        let path = self.0.join("fixture.wasm");
        fs::write(&path, wat::parse_str(wat).unwrap()).unwrap();
        path
    }
}

impl Drop for TestDir {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

#[test]
fn ordinary_session_and_cli_do_not_grant_connected_imports() {
    let dir = TestDir::new();
    let path = dir.guest("");
    let spec = config::direct(&path).unwrap();
    let session = Session::new(Limits::pool_default()).unwrap();
    assert_eq!(
        session.run(&[spec], |_, _| false).unwrap_err().code,
        "E_IMPORT"
    );

    let result = Command::new(env!("CARGO_BIN_EXE_toyboxes"))
        .args(["run", "fixture.wasm", "--json"])
        .env("TOYBOXES_HOME", dir.0.join("pool"))
        .current_dir(&dir.0)
        .output()
        .unwrap();
    assert!(!result.status.success(), "{result:?}");
    let data: serde_json::Value = serde_json::from_slice(&result.stdout).unwrap();
    assert_eq!(data["error"]["code"], "E_IMPORT");
}

#[test]
fn an_explicit_python_interpreter_cannot_enable_connected_imports() {
    let dir = TestDir::new();
    let guest = wat::parse_str(
        r#"(module
      (import "toyboxes" "source" (func (param i32 i32) (result i32)))
      (import "toyboxes" "net_recv" (func (param i32 i32) (result i32)))
      (memory (export "memory") 1)
      (func (export "_start")))"#,
    )
    .unwrap();
    let pack = dir.0.join("synthetic-pack.wasm");
    fs::write(&pack, guest).unwrap();
    fs::write(dir.0.join("sample.py"), "print('hello')").unwrap();
    let result = Command::new(env!("CARGO_BIN_EXE_toyboxes"))
        .args(["run", "sample.py", "--json"])
        .env("TOYBOXES_HOME", dir.0.join("pool"))
        .env("TOYBOXES_PYTHON", pack)
        .current_dir(&dir.0)
        .output()
        .unwrap();
    assert!(!result.status.success(), "{result:?}");
    let data: serde_json::Value = serde_json::from_slice(&result.stdout).unwrap();
    assert_eq!(data["error"]["code"], "E_IMPORT", "{data}");
    assert!(
        data.get("data").is_none(),
        "must not enter scheduler: {data}"
    );
}

#[cfg(feature = "connected-io")]
mod enabled {
    use super::*;
    use std::io::{Read, Write};
    use std::net::{Ipv4Addr, TcpListener, TcpStream, UdpSocket};
    use std::time::Duration;
    use toyboxes::ConnectedJob;
    use toyboxes::net::{Budget, Endpoint};

    const WAIT: Duration = Duration::from_secs(2);

    fn test_tcp_pair() -> (TcpStream, TcpStream) {
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let guest = TcpStream::connect_timeout(&listener.local_addr().unwrap(), WAIT).unwrap();
        let (peer, _) = listener.accept().unwrap();
        peer.set_read_timeout(Some(WAIT)).unwrap();
        peer.set_write_timeout(Some(WAIT)).unwrap();
        (guest, peer)
    }

    fn test_udp_pair() -> (UdpSocket, UdpSocket) {
        let guest = UdpSocket::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let peer = UdpSocket::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        guest.connect(peer.local_addr().unwrap()).unwrap();
        peer.connect(guest.local_addr().unwrap()).unwrap();
        peer.set_read_timeout(Some(WAIT)).unwrap();
        peer.set_write_timeout(Some(WAIT)).unwrap();
        (guest, peer)
    }

    fn ready_tcp(socket: &TcpStream, byte: u8) {
        // Confirm readiness without consuming the byte. Timeout keeps fixture
        // failure finite even on a platform with different queue timing.
        socket.set_read_timeout(Some(WAIT)).unwrap();
        let mut read = [0];
        assert_eq!(socket.peek(&mut read).unwrap(), 1);
        assert_eq!(read[0], byte);
        socket.set_read_timeout(None).unwrap();
    }

    fn idle(session: &Session) {
        let used = session.used();
        assert_eq!((used.memory, used.storage, used.cpu), (0, 0, 0));
    }

    #[test]
    fn connected_tcp_round_trips_and_uses_separate_byte_budgets() {
        let dir = TestDir::new();
        let path = dir.guest(
            // Reply 'w' is queued before guest execution; receiving one byte
            // avoids assuming preservation of TCP write boundaries.
            r#"
              (call $expect (call $recv (i32.const 8) (i32.const 1)) (i32.const 1))
              (call $expect (i32.load8_u (i32.const 8)) (i32.const 119))
              (call $expect (call $send (i32.const 0) (i32.const 1)) (i32.const 1))
              (call $expect (call $send (i32.const 0) (i32.const 1)) (i32.const -4))
              (call $expect (call $recv (i32.const 8) (i32.const 1)) (i32.const -4))
            "#,
        );
        let (stream, mut peer) = test_tcp_pair();
        peer.write_all(b"w").unwrap();
        ready_tcp(&stream, b'w');
        let endpoint = Endpoint::tcp(
            stream,
            Budget {
                send_bytes: 1,
                recv_bytes: 1,
                calls: 8,
            },
        )
        .unwrap();
        let session = Session::new(Limits::pool_default()).unwrap();
        let reports = session
            .run_connected(
                vec![ConnectedJob::new("tcp".into(), path, endpoint)],
                |_, _| false,
            )
            .unwrap();
        assert_eq!(reports.len(), 1);
        assert_eq!(reports[0].error, None);
        assert!(reports[0].fuel_used > 0);
        idle(&session);
        let mut received = Vec::new();
        peer.read_to_end(&mut received).unwrap();
        assert_eq!(received, b"e");
    }

    #[cfg(not(windows))]
    #[test]
    fn connected_udp_preserves_one_datagram_and_checks_payload_bound() {
        let dir = TestDir::new();
        let path = dir.guest(
            r#"
              (call $expect (call $recv (i32.const 8) (i32.const 1200)) (i32.const 3))
              (call $expect (i32.load8_u (i32.const 8)) (i32.const 115))
              (call $expect (call $send (i32.const 0) (i32.const 1201)) (i32.const -1))
              (call $expect (call $send (i32.const 0) (i32.const 4)) (i32.const 4))
              (call $expect (call $recv (i32.const 32) (i32.const 1200)) (i32.const -6))
            "#,
        );
        let (socket, peer) = test_udp_pair();
        assert_eq!(peer.send(b"six").unwrap(), 3);
        socket.set_read_timeout(Some(WAIT)).unwrap();
        let mut queued = [0; 3];
        assert_eq!(socket.peek(&mut queued).unwrap(), 3);
        assert_eq!(&queued, b"six");
        socket.set_read_timeout(None).unwrap();
        let endpoint = Endpoint::udp(socket, Budget::default()).unwrap();
        let session = Session::new(Limits::pool_default()).unwrap();
        let reports = session
            .run_connected(
                vec![ConnectedJob::new("udp".into(), path, endpoint)],
                |_, _| false,
            )
            .unwrap();
        assert_eq!(reports.len(), 1);
        assert_eq!(reports[0].error, None);
        idle(&session);
        let mut received = [0; 64];
        let n = peer.recv(&mut received).unwrap();
        assert_eq!(&received[..n], b"east");
    }

    #[cfg(windows)]
    #[test]
    fn connected_udp_is_send_only_on_windows() {
        let (socket, _peer) = test_udp_pair();
        assert_eq!(
            Endpoint::udp(socket, Budget::default()).err().unwrap().code,
            "E_CONFIG"
        );

        let dir = TestDir::new();
        let path = dir.guest(
            r#"
              (call $expect (call $recv (i32.const 8) (i32.const 1200)) (i32.const -4))
              (call $expect (call $send (i32.const 0) (i32.const 4)) (i32.const 4))
            "#,
        );
        let (socket, peer) = test_udp_pair();
        let endpoint = Endpoint::udp(
            socket,
            Budget {
                recv_bytes: 0,
                ..Budget::default()
            },
        )
        .unwrap();
        let session = Session::new(Limits::pool_default()).unwrap();
        let reports = session
            .run_connected(
                vec![ConnectedJob::new("udp_tx".into(), path, endpoint)],
                |_, _| false,
            )
            .unwrap();
        assert_eq!(reports.len(), 1);
        assert_eq!(reports[0].error, None);
        idle(&session);
        let mut received = [0; 64];
        let n = peer.recv(&mut received).unwrap();
        assert_eq!(&received[..n], b"east");
    }

    #[test]
    fn nonblocking_empty_receives_consume_the_call_budget() {
        let dir = TestDir::new();
        let path = dir.guest(
            r#"
              (call $expect (call $recv (i32.const 8) (i32.const 1)) (i32.const -6))
              (call $expect (call $recv (i32.const 8) (i32.const 1)) (i32.const -4))
            "#,
        );
        let (stream, _peer) = test_tcp_pair();
        let endpoint = Endpoint::tcp(
            stream,
            Budget {
                calls: 1,
                ..Budget::default()
            },
        )
        .unwrap();
        let session = Session::new(Limits::pool_default()).unwrap();
        let reports = session
            .run_connected(
                vec![ConnectedJob::new("empty".into(), path, endpoint)],
                |_, _| false,
            )
            .unwrap();
        assert_eq!(reports[0].error, None);
        idle(&session);
    }

    #[test]
    fn cancellation_before_first_turn_closes_the_endpoint() {
        let dir = TestDir::new();
        let path = dir.guest(r#"(drop (call $send (i32.const 0) (i32.const 4)))"#);
        let (stream, mut peer) = test_tcp_pair();
        let endpoint = Endpoint::tcp(stream, Budget::default()).unwrap();
        let session = Session::new(Limits::pool_default()).unwrap();
        let reports = session
            .run_connected(
                vec![ConnectedJob::new("cancel".into(), path, endpoint)],
                |_, used| {
                    assert_eq!(used, 0);
                    true
                },
            )
            .unwrap();
        assert_eq!(reports[0].error.as_ref().unwrap().code, "E_STOPPED");
        idle(&session);
        let mut data = [0];
        assert_eq!(peer.read(&mut data).unwrap(), 0);
    }

    #[test]
    fn a_two_guest_batch_never_shares_the_endpoint() {
        let dir = TestDir::new();
        let path = dir.guest(
            r#"
              (call $expect (call $recv (i32.const 8) (i32.const 1)) (i32.const 1))
              (call $expect (call $send (i32.const 8) (i32.const 1)) (i32.const 1))
            "#,
        );
        let (a, mut peer_a) = test_tcp_pair();
        let (b, mut peer_b) = test_tcp_pair();
        peer_a.write_all(b"1").unwrap();
        peer_b.write_all(b"2").unwrap();
        ready_tcp(&a, b'1');
        ready_tcp(&b, b'2');
        let a = Endpoint::tcp(a, Budget::default()).unwrap();
        let b = Endpoint::tcp(b, Budget::default()).unwrap();
        let session = Session::new(Limits::pool_default()).unwrap();
        let reports = session
            .run_connected(
                vec![
                    ConnectedJob::new("a".into(), path.clone(), a),
                    ConnectedJob::new("b".into(), path, b),
                ],
                |_, _| false,
            )
            .unwrap();
        assert_eq!(reports.len(), 2);
        assert!(reports.iter().all(|r| r.error.is_none()), "{reports:?}");
        idle(&session);
        let mut byte = [0];
        peer_a.read_exact(&mut byte).unwrap();
        assert_eq!(&byte, b"1");
        peer_b.read_exact(&mut byte).unwrap();
        assert_eq!(&byte, b"2");
    }

    #[test]
    fn rejected_batch_closes_all_passed_connections_without_execution() {
        let dir = TestDir::new();
        let path = dir.guest(r#"(drop (call $send (i32.const 0) (i32.const 4)))"#);
        let (a, mut peer_a) = test_tcp_pair();
        let (b, mut peer_b) = test_tcp_pair();
        let a = Endpoint::tcp(a, Budget::default()).unwrap();
        let b = Endpoint::tcp(b, Budget::default()).unwrap();
        let session = Session::new(Limits::pool_default()).unwrap();
        let error = session
            .run_connected(
                vec![
                    ConnectedJob::new("present".into(), path, a),
                    ConnectedJob::new("missing".into(), dir.0.join("missing.wasm"), b),
                ],
                |_, _| panic!("a failed load must not enter the scheduler"),
            )
            .unwrap_err();
        assert_eq!(error.code, "E_IO");
        idle(&session);
        let mut byte = [0];
        assert_eq!(peer_a.read(&mut byte).unwrap(), 0);
        assert_eq!(peer_b.read(&mut byte).unwrap(), 0);
    }

    #[test]
    fn a_udp_socket_without_a_peer_is_not_an_endpoint() {
        let socket = UdpSocket::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        // Use a send-only grant so the peer check is reached on Windows too.
        let budget = Budget {
            recv_bytes: 0,
            ..Budget::default()
        };
        assert_eq!(Endpoint::udp(socket, budget).err().unwrap().code, "E_IO");
    }
}
