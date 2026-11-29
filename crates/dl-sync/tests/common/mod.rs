// SPDX-License-Identifier: AGPL-3.0-or-later
//! Helpers of the sync service's tests: signed tokens, an in-process client of the service that
//! speaks the protocol of realtime.md through channels, and an editor with a Yjs document.
#![allow(dead_code)] // each test file uses a part of these helpers
#![allow(clippy::unwrap_used, clippy::expect_used)] // helpers of tests may panic

use std::sync::Arc;
use std::time::Duration;

use dl_doc::scratch::SCRATCH;
use dl_doc::{Document, PartId, Schema};
use dl_sync::clock::ManualClock;
use dl_sync::config::Limits;
use dl_sync::log::Logger;
use dl_sync::memory::MemoryStore;
use dl_sync::protocol;
use dl_sync::service::{Inbound, Io, Outbound, Service, Settings};
use ed25519_dalek::{Signer, SigningKey};
use serde_json::{Value, json};
use tokio::sync::mpsc;
use tokio::task::JoinHandle;
use uuid::Uuid;
use yrs::updates::decoder::Decode;
use yrs::updates::encoder::Encode;
use yrs::{
    Any, Array, ArrayRef, Doc, Map, MapPrelim, MapRef, Out, ReadTxn, StateVector, Text, TextPrelim,
    TextRef, Transact, TransactionMut, Update, WriteTxn,
};

pub const HOSTNAME: &str = "datalab.test";
pub const ISSUER: &str = "https://datalab.test";
pub const START: u64 = 1_800_000_000;
pub const KINDS: &[&Schema] = &[&SCRATCH];

/// The key that signs the tests' tokens, from a fixed seed.
pub fn signing_key() -> SigningKey {
    SigningKey::from_bytes(&[7; 32])
}

/// The identifier of a key: 16 hexadecimal characters, as authentication.md fixes them.
pub const KID: &str = "0123456789abcdef";

pub fn b64(bytes: &[u8]) -> String {
    use base64::Engine;
    base64::engine::general_purpose::URL_SAFE_NO_PAD.encode(bytes)
}

/// What a token carries; every field can be spoiled by a test.
#[derive(Clone)]
pub struct Token {
    pub header: Value,
    pub claims: Value,
}

impl Token {
    pub fn new(user: Uuid, document: Uuid, access: &str, issued: u64, lifetime: u64) -> Self {
        Self {
            header: json!({"alg": "EdDSA", "typ": "JWT", "kid": KID}),
            claims: json!({
                "iss": ISSUER, "aud": "sync", "sub": user.to_string(), "iat": issued,
                "exp": issued + lifetime, "jti": Uuid::new_v4().to_string(),
                "doc": document.to_string(), "access": access, "kind": "scratch",
            }),
        }
    }

    pub fn with(mut self, claim: &str, value: Value) -> Self {
        if value.is_null() {
            self.claims.as_object_mut().unwrap().remove(claim);
        } else {
            self.claims[claim] = value;
        }
        self
    }

    pub fn header(mut self, name: &str, value: Value) -> Self {
        self.header[name] = value;
        self
    }

    pub fn sign_with(&self, key: &SigningKey) -> String {
        let signing_input = format!(
            "{}.{}",
            b64(self.header.to_string().as_bytes()),
            b64(self.claims.to_string().as_bytes())
        );
        let signature = key.sign(signing_input.as_bytes());
        format!("{signing_input}.{}", b64(&signature.to_bytes()))
    }

    pub fn sign(&self) -> String {
        self.sign_with(&signing_key())
    }
}

/// A token for `access` to `document`, valid for 5 minutes from `START`.
pub fn token(user: Uuid, document: Uuid, access: &str) -> String {
    Token::new(user, document, access, START, 300).sign()
}

pub struct Site {
    pub service: Arc<Service>,
    pub store: Arc<MemoryStore>,
    pub clock: Arc<ManualClock>,
    pub document: Uuid,
    pub logs: Arc<std::sync::Mutex<Vec<String>>>,
}

pub fn settings(limits: Limits) -> Settings {
    Settings {
        hostname: HOSTNAME.to_owned(),
        limits,
        kinds: KINDS,
    }
}

/// A service on an in-memory store holding one empty `scratch` document.
pub async fn site() -> Site {
    site_with(Limits::default()).await
}

pub async fn site_with(limits: Limits) -> Site {
    let store = Arc::new(MemoryStore::new());
    store.add_key(KID, signing_key().verifying_key().to_bytes());
    let document = Uuid::new_v4();
    store.add_document(
        document,
        "scratch",
        SCRATCH.version,
        Document::new(&SCRATCH, 1).encode(&PartId::Root).unwrap(),
    );
    let clock = Arc::new(ManualClock::new(START));
    let logs = Arc::new(std::sync::Mutex::new(Vec::new()));
    let sink = logs.clone();
    let logger = Logger::new(
        clock.clone(),
        Box::new(move |line| sink.lock().unwrap().push(line)),
    );
    let service = Service::start(settings(limits), store.clone(), clock.clone(), logger).await;
    Site {
        service,
        store,
        clock,
        document,
        logs,
    }
}

impl Site {
    /// A restarted service: new actors and connections over the same store.
    pub async fn restart(&mut self) {
        self.service.abort();
        let clock = self.clock.clone();
        let logger = Logger::new(clock.clone(), Box::new(|_| {}));
        self.service = Service::start(
            settings(Limits::default()),
            self.store.clone(),
            clock,
            logger,
        )
        .await;
    }

    pub fn token(&self, user: Uuid, access: &str) -> String {
        token(user, self.document, access)
    }

    /// Opens a connection and authenticates it; the first messages are left unread.
    pub fn open(&self) -> Wire {
        Wire::open(&self.service, self.document)
    }

    pub async fn editor(&self, user: Uuid, access: &str, client_id: u64) -> Editor {
        let mut editor = Editor::new(self.open(), client_id);
        editor.wire.send_auth(&self.token(user, access));
        editor.handshake().await;
        editor
    }

    /// Lets `seconds` pass for the service's clock and its timers together, with the client
    /// answering pings.
    pub async fn idle(&self, wire: &Wire, seconds: u64) {
        for _ in 0..seconds / 10 {
            self.clock.advance(10);
            tokio::time::sleep(Duration::from_secs(10)).await;
            let _ = wire.tx.try_send(Inbound::Alive);
        }
    }

    pub fn log_text(&self) -> String {
        self.logs.lock().unwrap().join("\n")
    }
}

/// One connection to the service, as the WebSocket adapter drives it.
pub struct Wire {
    pub tx: mpsc::Sender<Inbound>,
    pub rx: mpsc::Receiver<Outbound>,
    pub task: JoinHandle<()>,
}

impl Wire {
    pub fn open(service: &Arc<Service>, document: Uuid) -> Self {
        let (tx, inbound) = mpsc::channel(1024);
        let (outbound, rx) = mpsc::channel(1024);
        let service = service.clone();
        let task = tokio::spawn(async move {
            service.serve(document, Io { inbound, outbound }).await;
        });
        Self { tx, rx, task }
    }

    pub fn send_text(&self, value: &Value) {
        self.tx
            .try_send(Inbound::Text(value.to_string()))
            .expect("the connection is open");
    }

    pub fn send_raw_text(&self, text: &str) {
        self.tx
            .try_send(Inbound::Text(text.to_owned()))
            .expect("the connection is open");
    }

    pub fn send_binary(&self, frame: Vec<u8>) {
        self.tx
            .try_send(Inbound::Binary(frame))
            .expect("the connection is open");
    }

    pub fn send_auth(&self, token: &str) {
        self.send_text(&json!({"type": "auth", "token": token, "client_schema": SCRATCH.version}));
    }

    /// Waits `seconds` of virtual time, answering the service's pings as a client does.
    pub async fn idle(&self, seconds: u64) {
        for _ in 0..seconds / 10 {
            tokio::time::sleep(Duration::from_secs(10)).await;
            let _ = self.tx.try_send(Inbound::Alive);
        }
    }

    /// The next message, or a panic after ten virtual seconds.
    pub async fn next(&mut self) -> Outbound {
        tokio::time::timeout(Duration::from_secs(10), self.rx.recv())
            .await
            .expect("the service answers")
            .expect("the connection is still open")
    }

    /// The next message that is not a protocol ping.
    pub async fn next_message(&mut self) -> Outbound {
        loop {
            match self.next().await {
                Outbound::Ping => {}
                other => return other,
            }
        }
    }

    pub async fn next_json(&mut self) -> Value {
        match self.next_message().await {
            Outbound::Text(text) => serde_json::from_str(&text).unwrap(),
            other => panic!("a control message was expected, got {other:?}"),
        }
    }

    pub async fn next_frame(&mut self) -> Vec<u8> {
        match self.next_message().await {
            Outbound::Binary(frame) => frame,
            other => panic!("a binary frame was expected, got {other:?}"),
        }
    }

    /// The close code the connection ends with; messages before it are dropped.
    pub async fn closed_with(&mut self) -> u16 {
        loop {
            if let Outbound::Close(code, _) = self.next().await {
                return code;
            }
        }
    }

    /// Whether nothing arrives within `milliseconds` of virtual time.
    pub async fn is_quiet(&mut self, milliseconds: u64) -> bool {
        match tokio::time::timeout(Duration::from_millis(milliseconds), self.rx.recv()).await {
            Err(_) => true,
            Ok(Some(Outbound::Ping)) => Box::pin(self.is_quiet(milliseconds)).await,
            Ok(_) => false,
        }
    }
}

/// An editor: a Yjs document that follows the service through the protocol.
pub struct Editor {
    pub wire: Wire,
    pub doc: Doc,
    pub ready: Value,
    /// The `seq` of each acknowledged update, in order.
    pub acks: Vec<i64>,
    /// The last update or step 2 received.
    pub last_incoming: Vec<u8>,
}

impl Editor {
    pub fn new(wire: Wire, client_id: u64) -> Self {
        Self {
            wire,
            doc: Doc::with_client_id(client_id),
            ready: Value::Null,
            acks: Vec::new(),
            last_incoming: Vec::new(),
        }
    }

    /// Reads `ready`, then runs the synchronisation of realtime.md: the editor sends its state
    /// vector, receives the service's step 2 and its step 1, and answers the latter.
    pub async fn handshake(&mut self) {
        self.ready = self.wire.next_json().await;
        assert_eq!(self.ready["type"], "ready", "{}", self.ready);
        self.synchronise().await;
    }

    /// The synchronisation after `ready` has been read.
    pub async fn synchronise(&mut self) {
        let step1 = protocol::encode_sync(protocol::SyncKind::Step1, &self.state_vector());
        self.wire.send_binary(step1);
        // The service's step 1 (answered at once), its step 2, and the acknowledgement of the
        // answer, which is a step 2 as well.
        // A read connection's step 2 changes nothing and is not acknowledged.
        let (mut step1_seen, mut step2_seen) = (false, false);
        let mut ack_seen = self.ready["access"] == "read";
        while !(step1_seen && step2_seen && ack_seen) {
            match self.receive().await {
                Received::Step1 => step1_seen = true,
                Received::Update => step2_seen = true,
                Received::Awareness(_) => {}
                Received::Control(message) => {
                    assert_eq!(message["type"], "ack", "{message}");
                    ack_seen = true;
                }
            }
        }
    }

    /// Connects again after a disconnection, keeping the document: what was done meanwhile goes
    /// up in the answer to the service's step 1.
    pub async fn reconnect(&mut self, site: &Site, user: Uuid, access: &str) {
        self.wire = site.open();
        self.wire.send_auth(&site.token(user, access));
        self.handshake().await;
    }

    /// An update that creates a root type the schema does not declare.
    pub fn edit_unsent_root(&mut self, name: &str) -> Vec<u8> {
        let name = name.to_owned();
        let before = self.doc.transact().state_vector();
        {
            let mut txn = self.doc.transact_mut();
            let other = txn.get_or_insert_map(name.as_str());
            other.insert(&mut txn, "x", Any::Bool(true));
        }
        self.doc.transact().encode_state_as_update_v1(&before)
    }

    /// Sets `settings.seed`: a change of one scalar, which never outgrows its limit.
    pub fn set_seed(&mut self, value: u32) -> Vec<u8> {
        self.edit(move |txn, content| {
            map(txn, &content, "settings").insert(txn, "seed", Any::from(f64::from(value)));
        })
    }

    pub fn seed(&self) -> Option<f64> {
        let txn = self.doc.transact();
        let content = txn.get_map("content")?;
        match map(&txn, &content, "settings").get(&txn, "seed") {
            Some(Out::Any(Any::Number(value))) => value.as_f64(),
            _ => None,
        }
    }

    /// Reads one message and applies it; returns what it was.
    pub async fn receive(&mut self) -> Received {
        match self.wire.next_message().await {
            Outbound::Binary(frame) => self.apply_frame(&frame),
            Outbound::Text(text) => {
                let message: Value = serde_json::from_str(&text).unwrap();
                if message["type"] == "ack" {
                    self.acks.push(message["seq"].as_i64().unwrap());
                }
                Received::Control(message)
            }
            other => panic!("unexpected {other:?}"),
        }
    }

    pub fn apply_frame(&mut self, frame: &[u8]) -> Received {
        let decoded = protocol::decode(frame).unwrap();
        match decoded.message {
            protocol::Message::Sync(sync) => match sync {
                protocol::Sync::Step1(vector) => {
                    let vector = StateVector::decode_v1(vector).unwrap();
                    let update = self.doc.transact().encode_state_as_update_v1(&vector);
                    self.wire
                        .send_binary(protocol::encode_sync(protocol::SyncKind::Step2, &update));
                    Received::Step1
                }
                protocol::Sync::Step2(update) | protocol::Sync::Update(update) => {
                    self.last_incoming = update.to_vec();
                    self.doc
                        .transact_mut()
                        .apply_update(Update::decode_v1(update).unwrap())
                        .unwrap();
                    Received::Update
                }
            },
            protocol::Message::Awareness(update) => Received::Awareness(update.to_vec()),
        }
    }

    pub fn state_vector(&self) -> Vec<u8> {
        self.doc.transact().state_vector().encode_v1()
    }

    /// Makes a local change and sends it to the service; returns its update.
    pub fn edit(&mut self, change: impl FnOnce(&mut TransactionMut, MapRef)) -> Vec<u8> {
        let update = self.edit_unsent(change);
        self.send_update(&update);
        update
    }

    pub fn edit_unsent(&mut self, change: impl FnOnce(&mut TransactionMut, MapRef)) -> Vec<u8> {
        let before = self.doc.transact().state_vector();
        {
            let mut txn = self.doc.transact_mut();
            let root = txn.get_or_insert_map("content");
            change(&mut txn, root);
        }
        self.doc.transact().encode_state_as_update_v1(&before)
    }

    pub fn send_update(&self, update: &[u8]) {
        self.wire
            .send_binary(protocol::encode_sync(protocol::SyncKind::Update, update));
    }

    pub fn add_item(&mut self, id: &str, words: &str) -> Vec<u8> {
        let id = id.to_owned();
        let words = words.to_owned();
        self.edit(move |txn, content| {
            add_item(txn, &content, &id, &words);
        })
    }

    /// Reads messages until an `ack` arrives; returns its `seq`.
    pub async fn acked(&mut self) -> i64 {
        loop {
            if let Received::Control(message) = self.receive().await {
                if message["type"] == "ack" {
                    return message["seq"].as_i64().unwrap();
                }
                if message["type"] == "version" {
                    continue;
                }
                panic!("unexpected control message {message}");
            }
        }
    }

    /// The item ids of this editor's copy, in order.
    pub fn item_ids(&self) -> Vec<String> {
        let txn = self.doc.transact();
        let content = txn.get_map("content").expect("content");
        let items = map(&txn, &content, "items");
        array(&txn, &items, "order")
            .iter(&txn)
            .map(|entry| match entry {
                Out::Any(Any::String(id)) => id.to_string(),
                other => panic!("{other:?}"),
            })
            .collect()
    }
}

#[derive(Debug)]
pub enum Received {
    Step1,
    Update,
    Awareness(Vec<u8>),
    Control(Value),
}

pub fn map(txn: &impl ReadTxn, parent: &MapRef, key: &str) -> MapRef {
    match parent.get(txn, key) {
        Some(Out::YMap(map)) => map,
        other => panic!("{key} is not a map: {other:?}"),
    }
}

pub fn array(txn: &impl ReadTxn, parent: &MapRef, key: &str) -> ArrayRef {
    match parent.get(txn, key) {
        Some(Out::YArray(array)) => array,
        other => panic!("{key} is not an array: {other:?}"),
    }
}

pub fn text(txn: &impl ReadTxn, parent: &MapRef, key: &str) -> TextRef {
    match parent.get(txn, key) {
        Some(Out::YText(text)) => text,
        other => panic!("{key} is not a text: {other:?}"),
    }
}

pub fn add_item(txn: &mut TransactionMut, content: &MapRef, id: &str, words: &str) -> MapRef {
    let items = map(txn, content, "items");
    array(txn, &items, "order").push_back(txn, Any::from(id));
    let entries = map(txn, &items, "items");
    let item = entries.insert(
        txn,
        id,
        MapPrelim::from_iter(std::iter::empty::<(&str, Any)>()),
    );
    item.insert(txn, "text", TextPrelim::new(words));
    item.insert(
        txn,
        "props",
        MapPrelim::from_iter(std::iter::empty::<(&str, Any)>()),
    );
    item
}

pub fn type_title(txn: &mut TransactionMut, content: &MapRef, at: u32, words: &str) {
    text(txn, content, "title").insert(txn, at, words);
}

/// The document a fresh client of the store would load: the stored snapshot and updates,
/// merged and opened.
pub fn stored_content(site: &Site) -> String {
    let (snapshot, updates) = site.store.stored(site.document);
    let mut states = vec![snapshot];
    states.extend(updates.into_iter().map(|(_, update)| update));
    let slices: Vec<&[u8]> = states.iter().map(Vec::as_slice).collect();
    let merged = dl_doc::merge_updates(&slices).unwrap();
    let document = Document::open(&SCRATCH, 2, &merged, &[]).unwrap();
    String::from_utf8(document.materialise_bytes().unwrap()).unwrap()
}

pub fn user(n: u8) -> Uuid {
    Uuid::from_bytes([n; 16])
}

/// The CRDT state a release whose scratch schema was version 1 stored: a title and an item with
/// a `name`, and no cell block.
pub fn version_one_state() -> Vec<u8> {
    use yrs::{ArrayPrelim, TextPrelim};
    let doc = Doc::with_client_id(50);
    {
        let mut txn = doc.transact_mut();
        let meta = txn.get_or_insert_map("meta");
        meta.insert(&mut txn, "kind", "scratch");
        meta.insert(&mut txn, "schema_version", 1.0_f64);
        let content = txn.get_or_insert_map("content");
        content.insert(&mut txn, "title", TextPrelim::new("Plans"));
        let items = content.insert(
            &mut txn,
            "items",
            MapPrelim::from_iter(std::iter::empty::<(&str, Any)>()),
        );
        items.insert(&mut txn, "order", ArrayPrelim::from(["i_aaaaaa"]));
        let entries = items.insert(
            &mut txn,
            "items",
            MapPrelim::from_iter(std::iter::empty::<(&str, Any)>()),
        );
        let item = entries.insert(
            &mut txn,
            "i_aaaaaa",
            MapPrelim::from_iter(std::iter::empty::<(&str, Any)>()),
        );
        item.insert(&mut txn, "name", "old name");
        item.insert(&mut txn, "text", TextPrelim::new("x"));
        item.insert(
            &mut txn,
            "props",
            MapPrelim::from_iter(std::iter::empty::<(&str, Any)>()),
        );
        content.insert(
            &mut txn,
            "grid",
            MapPrelim::from_iter(std::iter::empty::<(&str, Any)>()),
        );
    }
    doc.transact()
        .encode_state_as_update_v1(&StateVector::default())
}

impl Site {
    /// A service over a store that holds one more document, of `kind` and `version`, whose
    /// state is `snapshot`.
    pub fn add_document(&self, kind: &str, version: u32, snapshot: Vec<u8>) -> Uuid {
        let id = Uuid::new_v4();
        self.store.add_document(id, kind, version, snapshot);
        id
    }
}
