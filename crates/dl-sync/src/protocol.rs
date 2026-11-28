// SPDX-License-Identifier: AGPL-3.0-or-later
//! The binary frames of realtime.md, "Binary frames": a channel, a kind and a payload, with the
//! Yjs sync and awareness messages inside. Decoding is strict: a frame that is not exactly one
//! message is malformed.

/// The kind of a frame that carries a Yjs sync message.
pub const KIND_SYNC: u64 = 0;
/// The kind of a frame that carries a Yjs awareness message.
pub const KIND_AWARENESS: u64 = 1;

/// A frame that is not in the protocol.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Malformed;

/// The three messages of the Yjs sync protocol.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SyncKind {
    /// A state vector: what the sender has.
    Step1,
    /// The changes the receiver lacks.
    Step2,
    /// A change.
    Update,
}

/// A Yjs sync message and its payload.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Sync<'a> {
    /// A state vector.
    Step1(&'a [u8]),
    /// The changes a state vector lacks.
    Step2(&'a [u8]),
    /// A change.
    Update(&'a [u8]),
}

/// What a frame carries.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Message<'a> {
    /// A sync message.
    Sync(Sync<'a>),
    /// An awareness update, as Yjs encodes it.
    Awareness(&'a [u8]),
}

/// A decoded frame.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Frame<'a> {
    /// The channel; 0 is the document root.
    pub channel: u64,
    /// The message.
    pub message: Message<'a>,
}

/// One client's entry of an awareness update.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Entry {
    /// The Yjs client id.
    pub client: u64,
    /// The entry's clock; it only goes up.
    pub clock: u64,
    /// A JSON state, or `null` for a client that left.
    pub state: String,
}

struct Reader<'a> {
    bytes: &'a [u8],
}

impl<'a> Reader<'a> {
    fn var_uint(&mut self) -> Result<u64, Malformed> {
        let mut value: u64 = 0;
        for shift in (0..70).step_by(7) {
            let (&byte, rest) = self.bytes.split_first().ok_or(Malformed)?;
            self.bytes = rest;
            let part = u64::from(byte & 0x7f);
            if shift == 63 && part > 1 {
                return Err(Malformed);
            }
            value |= part << shift;
            if byte & 0x80 == 0 {
                return Ok(value);
            }
        }
        Err(Malformed)
    }

    fn var_bytes(&mut self) -> Result<&'a [u8], Malformed> {
        let length = usize::try_from(self.var_uint()?).map_err(|_| Malformed)?;
        if length > self.bytes.len() {
            return Err(Malformed);
        }
        let (found, rest) = self.bytes.split_at(length);
        self.bytes = rest;
        Ok(found)
    }

    fn finished(&self) -> Result<(), Malformed> {
        if self.bytes.is_empty() {
            Ok(())
        } else {
            Err(Malformed)
        }
    }
}

fn write_var_uint(out: &mut Vec<u8>, mut value: u64) {
    while value >= 0x80 {
        out.push(u8::try_from(value & 0x7f).unwrap_or(0) | 0x80);
        value >>= 7;
    }
    out.push(u8::try_from(value).unwrap_or(0));
}

fn write_var_bytes(out: &mut Vec<u8>, bytes: &[u8]) {
    write_var_uint(out, bytes.len() as u64);
    out.extend_from_slice(bytes);
}

/// Decodes a binary frame.
///
/// # Errors
/// The frame is not exactly one message of the protocol.
pub fn decode(frame: &[u8]) -> Result<Frame<'_>, Malformed> {
    let mut reader = Reader { bytes: frame };
    let channel = reader.var_uint()?;
    let kind = reader.var_uint()?;
    let message = match kind {
        KIND_SYNC => {
            let step = reader.var_uint()?;
            let payload = reader.var_bytes()?;
            Message::Sync(match step {
                0 => Sync::Step1(payload),
                1 => Sync::Step2(payload),
                2 => Sync::Update(payload),
                _ => return Err(Malformed),
            })
        }
        KIND_AWARENESS => Message::Awareness(reader.var_bytes()?),
        _ => return Err(Malformed),
    };
    reader.finished()?;
    Ok(Frame { channel, message })
}

/// A sync message on channel 0.
#[must_use]
pub fn encode_sync(kind: SyncKind, payload: &[u8]) -> Vec<u8> {
    let mut out = vec![0, u8::try_from(KIND_SYNC).unwrap_or(0)];
    out.push(match kind {
        SyncKind::Step1 => 0,
        SyncKind::Step2 => 1,
        SyncKind::Update => 2,
    });
    write_var_bytes(&mut out, payload);
    out
}

/// An awareness message on channel 0.
#[must_use]
pub fn encode_awareness(entries: &[Entry]) -> Vec<u8> {
    let mut update = Vec::new();
    write_var_uint(&mut update, entries.len() as u64);
    for entry in entries {
        write_var_uint(&mut update, entry.client);
        write_var_uint(&mut update, entry.clock);
        write_var_bytes(&mut update, entry.state.as_bytes());
    }
    let mut out = vec![0, u8::try_from(KIND_AWARENESS).unwrap_or(1)];
    write_var_bytes(&mut out, &update);
    out
}

/// Decodes an awareness update.
///
/// # Errors
/// The update is not a list of entries, or a state is not UTF-8.
pub fn decode_awareness(update: &[u8]) -> Result<Vec<Entry>, Malformed> {
    let mut reader = Reader { bytes: update };
    let count = reader.var_uint()?;
    let mut entries = Vec::new();
    for _ in 0..count {
        let client = reader.var_uint()?;
        let clock = reader.var_uint()?;
        let state = std::str::from_utf8(reader.var_bytes()?).map_err(|_| Malformed)?;
        entries.push(Entry {
            client,
            clock,
            state: state.to_owned(),
        });
    }
    reader.finished()?;
    Ok(entries)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn frames_round_trip_and_varuints_cover_the_whole_range_fr_collab_001() {
        for value in [0, 1, 127, 128, 300, u64::from(u32::MAX), u64::MAX] {
            let mut out = Vec::new();
            write_var_uint(&mut out, value);
            assert_eq!(Reader { bytes: &out }.var_uint(), Ok(value));
        }
        for (kind, payload) in [
            (SyncKind::Step1, &b"sv"[..]),
            (SyncKind::Step2, &[]),
            (SyncKind::Update, &[7; 300]),
        ] {
            let frame = encode_sync(kind, payload);
            let decoded = decode(&frame).unwrap();
            assert_eq!(decoded.channel, 0);
            let expected = match kind {
                SyncKind::Step1 => Sync::Step1(payload),
                SyncKind::Step2 => Sync::Step2(payload),
                SyncKind::Update => Sync::Update(payload),
            };
            assert_eq!(decoded.message, Message::Sync(expected));
        }
        let entries = vec![
            Entry {
                client: 1,
                clock: 2,
                state: "{}".to_owned(),
            },
            Entry {
                client: 300,
                clock: 0,
                state: "null".to_owned(),
            },
        ];
        let frame = encode_awareness(&entries);
        // channel, kind, then the update, whose length fits in one byte.
        let update = &frame[3..];
        assert_eq!(decode(&frame).unwrap().message, Message::Awareness(update));
        assert_eq!(decode_awareness(update).unwrap(), entries);
    }

    #[test]
    fn what_is_not_exactly_one_message_is_malformed_fr_collab_001() {
        for frame in [
            &[][..],
            &[0],
            &[0, 0],
            &[0, 0, 3, 0],
            &[0, 0, 0, 5, 1],
            &[0, 0, 0, 0, 0],
            &[0, 2, 0],
            &[0, 1],
            &[0xff; 11],
            &[0x80, 0x80, 0x80, 0x80, 0x80, 0x80, 0x80, 0x80, 0x80, 0x02],
            &[0x80, 0x80, 0x80, 0x80, 0x80, 0x80, 0x80, 0x80, 0x80, 0x81],
        ] {
            assert_eq!(decode(frame), Err(Malformed), "{frame:?}");
        }
        // An awareness update with a count that exceeds its bytes, trailing bytes, bad UTF-8.
        assert_eq!(decode_awareness(&[200]), Err(Malformed));
        assert_eq!(decode_awareness(&[0, 9]), Err(Malformed));
        assert_eq!(decode_awareness(&[1, 1, 1, 1, 0xff]), Err(Malformed));
        assert_eq!(decode_awareness(&[1, 1, 1, 5, b'x']), Err(Malformed));
        assert_eq!(decode_awareness(&[3, 1, 1, 0]), Err(Malformed));
        assert_eq!(decode_awareness(&[2, 1, 1, 0, 1, 1, 0]).unwrap().len(), 2);
    }
}
