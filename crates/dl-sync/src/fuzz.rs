// SPDX-License-Identifier: AGPL-3.0-or-later
//! The fuzz target on incoming frames (test-strategy.md, "Fuzz"): what a client can send before
//! and after `auth`. The first byte chooses the entry point; the rest is the input. None may
//! panic, and a connection that receives a frame it cannot accept ends with a close code of the
//! specification, never with a fault of the service.

use std::sync::Arc;
use std::time::Duration;

use dl_doc::scratch::SCRATCH;
use dl_doc::{Document, PartId};
use ed25519_dalek::SigningKey;
use proptest::prelude::*;
use tokio::sync::mpsc;
use uuid::Uuid;

use crate::clock::ManualClock;
use crate::log::Logger;
use crate::memory::MemoryStore;
use crate::presence::{Presence, sanitise};
use crate::protocol::{self, decode, decode_awareness};
use crate::service::{Inbound, Io, Outbound, Service, Settings};
use crate::token::{Keys, verify};

/// Gives `data` to one of the decoders; whether it was accepted.
fn decode_and_validate(data: &[u8]) -> bool {
    let Some((choice, input)) = data.split_first() else {
        return false;
    };
    match choice % 4 {
        0 => decode(input).is_ok(),
        1 => decode_awareness(input)
            .is_ok_and(|entries| Presence::default().accept(1, "user", entries).is_ok()),
        2 => sanitise(&String::from_utf8_lossy(input), "user").is_ok(),
        _ => {
            let keys = Keys::from_rows(&[(
                "kid".to_owned(),
                SigningKey::from_bytes(&[1; 32])
                    .verifying_key()
                    .to_bytes()
                    .to_vec(),
            )]);
            verify(&keys, &String::from_utf8_lossy(input), "https://h", 1_000).is_ok()
        }
    }
}

const KEY: [u8; 32] = [7; 32];
static KINDS: [&dl_doc::Schema; 1] = [&SCRATCH];

/// A frame sent by a connection that is authenticated and may write: the service ends it with a
/// close code of the specification or keeps serving it.
fn through_a_connection(frame: Vec<u8>) -> Option<u16> {
    let runtime = tokio::runtime::Builder::new_current_thread()
        .enable_time()
        .start_paused(true)
        .build()
        .unwrap();
    runtime.block_on(async move {
        let store = Arc::new(MemoryStore::new());
        store.add_key(
            "0123456789abcdef",
            SigningKey::from_bytes(&KEY).verifying_key().to_bytes(),
        );
        let document = Uuid::new_v4();
        store.add_document(
            document,
            "scratch",
            SCRATCH.version,
            Document::new(&SCRATCH, 1).encode(&PartId::Root).unwrap(),
        );
        let clock = Arc::new(ManualClock::new(1_800_000_000));
        let service = Service::start(
            Settings {
                hostname: "h".to_owned(),
                limits: crate::config::Limits::default(),
                kinds: &KINDS,
            },
            store,
            clock.clone(),
            Logger::new(clock, Box::new(|_| {})),
        )
        .await;
        let (inbound_tx, inbound) = mpsc::channel(16);
        let (outbound, mut outbound_rx) = mpsc::channel(64);
        let serving = tokio::spawn({
            let service = service.clone();
            async move { service.serve(document, Io { inbound, outbound }).await }
        });
        inbound_tx
            .send(Inbound::Text(signed_auth(document)))
            .await
            .unwrap();
        inbound_tx.send(Inbound::Binary(frame)).await.unwrap();
        let mut code = None;
        while let Ok(Some(message)) =
            tokio::time::timeout(Duration::from_secs(1), outbound_rx.recv()).await
        {
            if let Outbound::Close(found, _) = message {
                code = Some(found);
                break;
            }
        }
        drop(inbound_tx);
        // The connection task never panics.
        serving.await.unwrap();
        service.abort();
        code
    })
}

fn signed_auth(document: Uuid) -> String {
    use base64::Engine;
    use ed25519_dalek::Signer;
    let b64 = |bytes: &[u8]| base64::engine::general_purpose::URL_SAFE_NO_PAD.encode(bytes);
    let header = b64(br#"{"alg":"EdDSA","kid":"0123456789abcdef"}"#);
    let payload = b64(serde_json::json!({
        "iss": "https://h", "aud": "sync", "sub": Uuid::from_bytes([1; 16]).to_string(),
        "iat": 1_800_000_000_u64, "exp": 1_800_000_300_u64, "jti": Uuid::new_v4().to_string(),
        "doc": document.to_string(), "access": "write",
    })
    .to_string()
    .as_bytes());
    let signature = SigningKey::from_bytes(&KEY).sign(format!("{header}.{payload}").as_bytes());
    serde_json::json!({"type": "auth", "token": format!("{header}.{payload}.{}", b64(&signature.to_bytes()))})
        .to_string()
}

const ALLOWED_CLOSES: [u16; 6] = [4400, 4403, 4409, 4413, 4429, 1001];

proptest! {
    #![proptest_config(ProptestConfig { cases: 512, ..ProptestConfig::default() })]

    #[test]
    fn random_bytes_never_break_decoding_or_validation_fr_collab_001(data in prop::collection::vec(any::<u8>(), 0..300)) {
        let _ = decode_and_validate(&data);
    }

    #[test]
    fn mutated_frames_never_break_decoding_fr_collab_001(
        flips in prop::collection::vec((any::<prop::sample::Index>(), any::<u8>()), 1..6),
        cut in any::<prop::sample::Index>(),
    ) {
        let mut frame = protocol::encode_awareness(&[protocol::Entry {
            client: 5,
            clock: 3,
            state: r#"{"view":{"tab":"t"},"selection":{"kind":"cell"}}"#.to_owned(),
        }]);
        for (at, value) in flips {
            let at = at.index(frame.len());
            frame[at] = value;
        }
        frame.truncate(cut.index(frame.len() + 1));
        let mut input = vec![0];
        input.extend_from_slice(&frame);
        let _ = decode_and_validate(&input);
        if let Ok(decoded) = decode(&frame)
            && let protocol::Message::Awareness(update) = decoded.message
        {
            let _ = decode_awareness(update).map(|entries| Presence::default().accept(1, "u", entries));
        }
    }
}

proptest! {
    #![proptest_config(ProptestConfig { cases: 64, ..ProptestConfig::default() })]

    #[test]
    fn a_connection_never_ends_with_a_fault_on_any_frame_fr_collab_001(data in prop::collection::vec(any::<u8>(), 0..200)) {
        if let Some(code) = through_a_connection(data) {
            prop_assert!(ALLOWED_CLOSES.contains(&code), "closed with {code}");
        }
    }

    #[test]
    fn a_connection_never_ends_with_a_fault_on_a_mutated_update_fr_collab_001(
        flips in prop::collection::vec((any::<prop::sample::Index>(), any::<u8>()), 0..4),
    ) {
        let update = {
            use yrs::{Map, ReadTxn, Transact, WriteTxn};
            let doc = yrs::Doc::with_client_id(9);
            let before = doc.transact().state_vector();
            {
                let mut txn = doc.transact_mut();
                let content = txn.get_or_insert_map("content");
                content.insert(&mut txn, "x", 1_i32);
            }
            doc.transact().encode_state_as_update_v1(&before)
        };
        let mut frame = protocol::encode_sync(protocol::SyncKind::Update, &update);
        for (at, value) in flips {
            let at = at.index(frame.len());
            frame[at] = value;
        }
        if let Some(code) = through_a_connection(frame) {
            prop_assert!(ALLOWED_CLOSES.contains(&code), "closed with {code}");
        }
    }
}

#[test]
fn the_fuzz_target_accepts_valid_input_and_refuses_noise_fr_collab_001() {
    assert!(!decode_and_validate(&[]));
    assert!(!decode_and_validate(&[0, 9, 9]));
    assert!(decode_and_validate(&[2, b'{', b'}']));
    assert!(!decode_and_validate(&[2, b'[', b']']));
    assert!(!decode_and_validate(&[3, b'a']));
    assert!(decode_and_validate(&[1, 0]));
    assert!(
        through_a_connection(protocol::encode_sync(
            protocol::SyncKind::Update,
            yrs::Update::EMPTY_V1
        ))
        .is_none()
    );
    assert_eq!(through_a_connection(vec![9, 9, 9]), Some(4400));
}
