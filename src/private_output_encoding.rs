//! CLI-only representation of the fixed private output file.
use serde::Serialize;
use toyboxes::{Error, Result, isolation::TRANSFER_CAP};

const ALPHABET: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

#[derive(Serialize)]
pub(super) struct EncodedOutput {
    schema_version: u8,
    encoding: &'static str,
    byte_length: usize,
    content: String,
}

impl EncodedOutput {
    pub(super) fn from_bytes(bytes: Vec<u8>) -> Result<Self> {
        let byte_length = bytes.len();
        if byte_length > TRANSFER_CAP {
            return Err(Error::new(
                "E_SIZE",
                "private output exceeds the transfer limit",
            ));
        }
        // At most ceil(65,536 / 3) groups, each producing four ASCII bytes.
        let mut content = String::new();
        content
            .try_reserve_exact(byte_length.div_ceil(3) * 4)
            .map_err(|_| Error::new("E_MEMORY", "unable to reserve encoded private output"))?;
        for group in bytes.chunks(3) {
            let a = group[0];
            let b = group.get(1).copied().unwrap_or(0);
            let c = group.get(2).copied().unwrap_or(0);
            content.push(symbol(a >> 2));
            content.push(symbol((a & 3) << 4 | b >> 4));
            content.push(if group.len() > 1 {
                symbol((b & 15) << 2 | c >> 6)
            } else {
                '='
            });
            content.push(if group.len() > 2 { symbol(c & 63) } else { '=' });
        }
        Ok(Self {
            schema_version: 1,
            encoding: "base64",
            byte_length,
            content,
        })
    }
}

fn symbol(index: u8) -> char {
    char::from(ALPHABET[usize::from(index)])
}
