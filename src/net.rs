//! Experimental capabilities for dedicated, already-connected sockets.
//!
//! The operator supplies the peer, routing and transport authentication.
//! There is no resolver, connect/bind API, guest-controlled destination, or
//! listener. Supply a dedicated socket with no live aliases and no linger
//! configuration. Setting nonblocking mode affects aliases, if any; sharing
//! or reconfiguring the underlying socket violates the embedding contract.
//!
//! Quotas limit guest I/O, not wire bytes, OS socket buffers, or peer behavior.

use crate::{Error, Result};
use std::io::{self, Read, Write};
use std::net::{SocketAddr, TcpStream, UdpSocket};

pub(crate) const MAX_TRANSFER: usize = 4096;
const MAX_DATAGRAM: usize = 1200;
const MAX_BUDGET_BYTES: u32 = 1 << 20;
const MAX_CALLS: u32 = 1024;
const INVALID: i32 = -1;
const QUOTA: i32 = -4;
const RETRY: i32 = -6;
const IO_ERROR: i32 = -7;
const TRUNCATED: i32 = -8;

/// Remaining byte and call quotas assigned to one endpoint for one run.
/// Zero is allowed and denies that direction (or all calls).
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Budget {
    pub send_bytes: u32,
    pub recv_bytes: u32,
    pub calls: u32,
}

impl Default for Budget {
    fn default() -> Self {
        Self {
            send_bytes: 64 << 10,
            recv_bytes: 64 << 10,
            calls: 64,
        }
    }
}

impl Budget {
    fn validate(self) -> Result<()> {
        if self.send_bytes > MAX_BUDGET_BYTES
            || self.recv_bytes > MAX_BUDGET_BYTES
            || self.calls > MAX_CALLS
        {
            return Err(Error::new(
                "E_CONFIG",
                "endpoint budget exceeds 1 MiB per direction or 1024 calls",
            ));
        }
        Ok(())
    }
}

enum Connection {
    Tcp(TcpStream),
    Udp { socket: UdpSocket, peer: SocketAddr },
}

/// An operator-provided capability to exchange bytes with an already-connected
/// peer. This type deliberately exposes no socket handle or peer mutation.
pub struct Endpoint {
    io: Connection,
    remaining: Budget,
}

impl Endpoint {
    /// Consumes a connected TCP stream and sets it nonblocking. Its peer
    /// and transport parameters have already been chosen by the operator.
    pub fn tcp(stream: TcpStream, budget: Budget) -> Result<Self> {
        budget.validate()?;
        stream.peer_addr().map_err(endpoint_error)?;
        stream.set_nonblocking(true).map_err(endpoint_error)?;
        Ok(Self {
            io: Connection::Tcp(stream),
            remaining: budget,
        })
    }

    /// Consumes a connected UDP socket and sets it nonblocking. The guest
    /// can only send to and receive from the existing peer. Windows accepts
    /// UDP grants only with recv_bytes == 0 because WinSock recvfrom may not
    /// provide sender provenance on a connected socket.
    pub fn udp(socket: UdpSocket, budget: Budget) -> Result<Self> {
        budget.validate()?;
        if cfg!(windows) && budget.recv_bytes != 0 {
            return Err(Error::new(
                "E_CONFIG",
                "connected UDP receive is not supported on Windows",
            ));
        }
        let peer = socket.peer_addr().map_err(endpoint_error)?;
        socket.set_nonblocking(true).map_err(endpoint_error)?;
        Ok(Self {
            io: Connection::Udp { socket, peer },
            remaining: budget,
        })
    }

    pub(crate) fn send(&mut self, data: &[u8]) -> i32 {
        let is_udp = matches!(self.io, Connection::Udp { .. });
        let max = if is_udp { MAX_DATAGRAM } else { MAX_TRANSFER };
        if data.is_empty() || data.len() > max {
            return INVALID;
        }
        let request = data.len() as u32;
        if !admit(
            &mut self.remaining.calls,
            self.remaining.send_bytes,
            request,
        ) {
            return QUOTA;
        }
        let outcome = match &mut self.io {
            Connection::Tcp(stream) => match stream.write(data) {
                Ok(0) => Outcome::Error,
                Ok(n) => Outcome::Transferred(n),
                Err(e) => from_error(e),
            },
            Connection::Udp { socket, .. } => match socket.send(data) {
                Ok(n) if n == data.len() => Outcome::Transferred(n),
                Ok(_) => Outcome::Error,
                Err(e) => from_error(e),
            },
        };
        charge(&mut self.remaining.send_bytes, request, outcome)
    }

    pub(crate) fn recv(&mut self, dst: &mut [u8]) -> i32 {
        let is_udp = matches!(self.io, Connection::Udp { .. });
        let min = if is_udp { MAX_DATAGRAM } else { 1 };
        if !(min..=MAX_TRANSFER).contains(&dst.len()) {
            return INVALID;
        }
        let request = if is_udp { MAX_DATAGRAM } else { dst.len() } as u32;
        if !admit(
            &mut self.remaining.calls,
            self.remaining.recv_bytes,
            request,
        ) {
            return QUOTA;
        }
        let outcome = match &mut self.io {
            Connection::Tcp(stream) => match stream.read(dst) {
                Ok(n) => Outcome::Transferred(n),
                Err(e) => from_error(e),
            },
            Connection::Udp { socket, peer } => {
                // Even a connected socket could have queued datagrams from
                // before connect. Check source before exposing the bytes.
                // Use one extra byte privately to detect truncation.
                let mut scratch = [0_u8; MAX_DATAGRAM + 1];
                match socket.recv_from(&mut scratch) {
                    Ok((_, source)) if !same_peer(*peer, source) => Outcome::Error,
                    Ok((n, _)) if n > MAX_DATAGRAM => Outcome::Truncated,
                    Ok((n, _)) => {
                        dst[..n].copy_from_slice(&scratch[..n]);
                        Outcome::Transferred(n)
                    }
                    Err(e) => from_error(e),
                }
            }
        };
        charge(&mut self.remaining.recv_bytes, request, outcome)
    }
}

fn endpoint_error(_: io::Error) -> Error {
    Error::new(
        "E_IO",
        "endpoint must be connected and support nonblocking I/O",
    )
}

fn admit(calls: &mut u32, bytes: u32, request: u32) -> bool {
    if *calls == 0 || bytes < request {
        return false;
    }
    *calls -= 1;
    true
}

enum Outcome {
    Transferred(usize),
    Retry,
    Error,
    Truncated,
}

fn from_error(e: io::Error) -> Outcome {
    match e.kind() {
        io::ErrorKind::WouldBlock | io::ErrorKind::Interrupted => Outcome::Retry,
        _ => Outcome::Error,
    }
}

/// Scope ID identifies the IPv6 link for link-local addresses. Traffic class
/// and flow label are not part of the peer identity.
fn same_peer(pinned: SocketAddr, received: SocketAddr) -> bool {
    match (pinned, received) {
        (SocketAddr::V6(p), SocketAddr::V6(r)) => {
            p.ip() == r.ip() && p.port() == r.port() && p.scope_id() == r.scope_id()
        }
        (p, r) => p == r,
    }
}

fn charge(bytes: &mut u32, request: u32, outcome: Outcome) -> i32 {
    match outcome {
        Outcome::Transferred(n) if n <= request as usize => {
            *bytes -= n as u32;
            n as i32
        }
        Outcome::Retry => RETRY,
        Outcome::Transferred(_) | Outcome::Error => {
            *bytes -= request;
            IO_ERROR
        }
        Outcome::Truncated => {
            *bytes -= request;
            TRUNCATED
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::{Shutdown, TcpListener};
    use std::thread;
    use std::time::{Duration, Instant};

    fn tcp_pair() -> (TcpStream, TcpStream) {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let operator = TcpStream::connect(listener.local_addr().unwrap()).unwrap();
        let (peer, _) = listener.accept().unwrap();
        peer.set_read_timeout(Some(Duration::from_secs(2))).unwrap();
        (operator, peer)
    }

    fn udp_pair() -> (UdpSocket, UdpSocket) {
        let operator = UdpSocket::bind("127.0.0.1:0").unwrap();
        let peer = UdpSocket::bind("127.0.0.1:0").unwrap();
        operator.connect(peer.local_addr().unwrap()).unwrap();
        peer.connect(operator.local_addr().unwrap()).unwrap();
        (operator, peer)
    }

    fn until_ready(mut io: impl FnMut() -> i32) -> i32 {
        let deadline = Instant::now() + Duration::from_secs(2);
        loop {
            let outcome = io();
            if outcome != RETRY || Instant::now() >= deadline {
                return outcome;
            }
            thread::sleep(Duration::from_millis(2));
        }
    }

    #[test]
    fn peer_identity_includes_address_port_and_ipv6_scope() {
        // Address comparison only: this makes no claim about IPv6 availability.
        use std::net::{Ipv6Addr, SocketAddrV6};
        let v4: SocketAddr = "127.0.0.1:12003".parse().unwrap();
        let v6 = |flow, scope| {
            SocketAddr::V6(SocketAddrV6::new(Ipv6Addr::LOCALHOST, 12003, flow, scope))
        };
        assert!(same_peer(v4, v4));
        assert!(!same_peer(v4, "127.0.0.1:12004".parse().unwrap()));
        assert!(!same_peer(v4, "127.0.0.2:12003".parse().unwrap()));
        assert!(!same_peer(v4, v6(0, 0)));
        assert!(!same_peer(v6(0, 2), v6(0, 3)));
        assert!(same_peer(v6(1, 2), v6(2, 2)));
    }

    #[test]
    fn budget_checks_and_connected_udp_required() {
        for budget in [
            Budget {
                send_bytes: MAX_BUDGET_BYTES + 1,
                ..Budget::default()
            },
            Budget {
                recv_bytes: MAX_BUDGET_BYTES + 1,
                ..Budget::default()
            },
            Budget {
                calls: MAX_CALLS + 1,
                ..Budget::default()
            },
        ] {
            assert_eq!(budget.validate().unwrap_err().code, "E_CONFIG");
        }
        let socket = UdpSocket::bind("127.0.0.1:0").unwrap();
        assert_eq!(
            Endpoint::udp(
                socket,
                Budget {
                    recv_bytes: 0,
                    ..Budget::default()
                }
            )
            .err()
            .unwrap()
            .code,
            "E_IO"
        );
    }

    #[test]
    fn tcp_invalid_quota_retry_and_success_accounting() {
        let (operator, mut peer) = tcp_pair();
        let mut endpoint = Endpoint::tcp(
            operator,
            Budget {
                send_bytes: 3,
                recv_bytes: 8,
                calls: 2,
            },
        )
        .unwrap();
        assert_eq!(endpoint.send(b""), INVALID);
        assert_eq!(endpoint.send(b"abcd"), QUOTA);
        assert_eq!(endpoint.remaining.calls, 2);
        let mut dst = [0; 8];
        assert_eq!(endpoint.recv(&mut dst), RETRY);
        assert_eq!(endpoint.remaining.recv_bytes, 8);
        assert_eq!(endpoint.send(b"abc"), 3);
        assert_eq!(endpoint.remaining.send_bytes, 0);
        let mut buffer = [0; 3];
        peer.read_exact(&mut buffer).unwrap();
        assert_eq!(&buffer, b"abc");
        assert_eq!(endpoint.recv(&mut dst), QUOTA);
    }

    #[test]
    fn tcp_read_charges_actual_and_eof_does_not_charge_bytes() {
        let (operator, mut peer) = tcp_pair();
        let budget = Budget {
            recv_bytes: 9,
            calls: MAX_CALLS,
            ..Budget::default()
        };
        let mut endpoint = Endpoint::tcp(operator, budget).unwrap();
        peer.write_all(b"abc").unwrap();
        peer.shutdown(Shutdown::Write).unwrap();

        let mut output = [0; 3];
        let mut read = 0;
        while read < output.len() {
            let received = until_ready(|| endpoint.recv(&mut output[read..]));
            assert!(received > 0);
            read += received as usize;
        }
        assert_eq!(&output, b"abc");
        assert_eq!(endpoint.remaining.recv_bytes, 6);
        assert_eq!(until_ready(|| endpoint.recv(&mut [0; 1])), 0);
        assert_eq!(endpoint.remaining.recv_bytes, 6);
    }

    #[cfg(not(windows))]
    #[test]
    fn udp_discards_oversize_and_debits_reserved_receive_size() {
        let (operator, peer) = udp_pair();
        let budget = Budget {
            recv_bytes: (2 * MAX_DATAGRAM) as u32,
            calls: MAX_CALLS,
            ..Budget::default()
        };
        let mut endpoint = Endpoint::udp(operator, budget).unwrap();
        let mut dst = [0x1f; MAX_DATAGRAM];
        assert_eq!(endpoint.recv(&mut dst[..MAX_DATAGRAM - 1]), INVALID);
        peer.send(&[0; MAX_DATAGRAM + 1]).unwrap();
        assert_eq!(until_ready(|| endpoint.recv(&mut dst)), TRUNCATED);
        assert_eq!(dst, [0x1f; MAX_DATAGRAM]);
        assert_eq!(endpoint.remaining.recv_bytes, MAX_DATAGRAM as u32);

        let payload = [2; MAX_DATAGRAM];
        peer.send(&payload).unwrap();
        assert_eq!(until_ready(|| endpoint.recv(&mut dst)), MAX_DATAGRAM as i32);
        assert_eq!(dst, payload);
        assert_eq!(endpoint.remaining.recv_bytes, 0);
        assert_eq!(endpoint.recv(&mut dst), QUOTA);
    }

    #[cfg(windows)]
    #[test]
    fn windows_rejects_udp_with_receive_budget() {
        let (operator, _peer) = udp_pair();
        assert_eq!(
            Endpoint::udp(operator, Budget::default())
                .err()
                .unwrap()
                .code,
            "E_CONFIG"
        );
    }

    #[test]
    fn udp_send_rejects_oversize_and_delivers_one_datagram() {
        let (operator, peer) = udp_pair();
        peer.set_read_timeout(Some(Duration::from_secs(2))).unwrap();
        let budget = Budget {
            send_bytes: 4,
            recv_bytes: 0,
            ..Budget::default()
        };
        let mut endpoint = Endpoint::udp(operator, budget).unwrap();
        assert_eq!(endpoint.send(&[0; MAX_DATAGRAM + 1]), INVALID);
        assert_eq!(endpoint.send(b"notes"), QUOTA);
        assert_eq!(endpoint.remaining.calls, budget.calls);
        assert_eq!(endpoint.send(b"note"), 4);
        let mut dst = [0; 8];
        assert_eq!(peer.recv(&mut dst).unwrap(), 4);
        assert_eq!(&dst[..4], b"note");
        assert_eq!(endpoint.remaining.send_bytes, 0);
    }
}
