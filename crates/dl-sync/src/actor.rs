// SPDX-License-Identifier: AGPL-3.0-or-later
//! One loaded document: the single writer of its updates (#158, decision 13; #160, N2). Its task
//! owns the document, the connected clients and their presence, and handles one command at a
//! time, so that updates are appended and compacted one at a time and in order.
//!
//! An update is applied to the document (which validates it), appended to the store, and only
//! then acknowledged and relayed (`NFR-REL-001`). When the store fails after the document took
//! the update, the document in memory is no longer what is stored: the task ends, its clients
//! are closed, and the next connection loads the stored state again.

use std::collections::HashMap;
use std::panic::{AssertUnwindSafe, catch_unwind};
use std::sync::Arc;

use dl_doc::{Document, LoadError, PartId, Rule, Schema, merge_updates, replace};
use serde_json::json;
use tokio::sync::{mpsc, oneshot};
use tokio::time::{Instant, sleep_until};
use uuid::Uuid;
use yrs::StateVector;
use yrs::Update;
use yrs::updates::decoder::Decode;

use crate::presence::Presence;
use crate::protocol::{self, SyncKind};
use crate::service::Service;
use crate::store::{CommandKind, NewVersion, PendingCommand, RestoredVersion};
use crate::token::Access;

/// The client id of the service's own replica: it never edits.
const REPLICA: u64 = 0;
const ROOT: PartId = PartId::Root;

/// A message for a connection: a binary frame of the sync protocol or a control message.
#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) enum Frame {
    Binary(Vec<u8>),
    Text(String),
}

/// What a connection asks of its document.
pub(crate) enum Request {
    /// A client's state vector: answer with what it lacks.
    Step1(Vec<u8>),
    /// A change, from a step 2 or an update.
    Update(Vec<u8>),
    /// An awareness update.
    Awareness(Vec<u8>),
}

/// The answer to a request.
#[derive(Debug, PartialEq, Eq)]
pub(crate) enum Reply {
    /// Nothing to send back.
    Nothing,
    /// A frame for the asker alone.
    Frame(Vec<u8>),
    /// The update is stored, with this sequence number.
    Ack(i64),
    /// The update broke a rule: tell why, then close with `close`.
    Reject {
        reason: String,
        path: String,
        close: u16,
    },
    /// Close the connection.
    Close(u16),
}

/// How a join ended.
pub(crate) enum JoinResult {
    Joined {
        schema_version: u32,
        initial: Vec<Vec<u8>>,
    },
    Full,
    NotFound,
    Failed,
    /// The document unloaded meanwhile: ask again.
    Gone,
}

/// How a command ended in the document's task.
#[derive(Debug, PartialEq, Eq)]
pub(crate) enum Applied {
    /// The draft is as the command asked; the number of the version that holds that content.
    Done(i32),
    /// The command cannot be done; the stable code of the reason. The draft is unchanged.
    Failed(String),
    /// A statement failed: the command stays pending and is handled again later.
    Retry,
    /// The document unloaded meanwhile: ask again.
    Gone,
}

pub(crate) enum Command {
    Apply {
        command: PendingCommand,
        reply: oneshot::Sender<Applied>,
    },
    Join {
        connection: u64,
        user: Uuid,
        access: Access,
        outbox: mpsc::Sender<Frame>,
        reply: oneshot::Sender<JoinResult>,
    },
    Request {
        connection: u64,
        request: Request,
        reply: oneshot::Sender<Reply>,
    },
    Leave {
        connection: u64,
    },
}

struct Member {
    user: Uuid,
    access: Access,
    outbox: mpsc::Sender<Frame>,
}

struct Actor {
    service: Arc<Service>,
    id: Uuid,
    schema: &'static Schema,
    document: Document,
    last_seq: i64,
    uncompacted: u32,
    first_uncompacted: Option<Instant>,
    /// An upper bound of the compacted size: the last known size plus what was added since.
    approx_bytes: usize,
    limit: usize,
    members: HashMap<u64, Member>,
    presence: Presence,
    broken: bool,
    /// The last update the versions cover.
    covered_seq: i64,
    /// When the first change since the last version was stored.
    dirty_since: Option<Instant>,
    /// The user of the last stored update.
    last_author: Option<Uuid>,
}

enum Unloadable {
    NotFound,
    Failed,
}

/// The largest compacted document of a kind: 5 times the base for a sheet (realtime.md).
fn limit_for(kind: &str, base: usize) -> usize {
    if kind == "sheet" { base * 5 } else { base }
}

fn guarded_decode(bytes: &[u8]) -> Option<Update> {
    catch_unwind(AssertUnwindSafe(|| Update::decode_v1(bytes).ok()))
        .ok()
        .flatten()
}

/// The stable code of a rule of the schema; the same as the bindings give (`dl-py`).
fn rule_code(rule: Rule) -> &'static str {
    match rule {
        Rule::Malformed => "malformed",
        Rule::MissingDependencies => "missing_dependencies",
        Rule::NotLoaded => "not_loaded",
        Rule::NotIndexed => "not_indexed",
        Rule::IndexRemoved => "index_removed",
        Rule::UnknownPart => "unknown_part",
        Rule::UnknownField => "unknown_field",
        Rule::Missing => "missing",
        Rule::WrongType => "wrong_type",
        Rule::BadIdentifier => "bad_identifier",
        Rule::Duplicate => "duplicate",
        Rule::TooMany { .. } => "too_many",
        Rule::TooLong { .. } => "too_long",
        Rule::OutOfRange => "out_of_range",
        Rule::NotFinite => "not_finite",
        Rule::NotAllowed => "not_allowed",
        Rule::OutsideBlock => "outside_block",
        Rule::Header => "header",
        Rule::ClientRange => "client_range",
        Rule::ClientUsed => "client_used",
    }
}

/// Why `replace` refused: the code of its rule, or one word for what is not a rule.
fn reason_of(error: &LoadError) -> String {
    match error {
        LoadError::Rejected(rejection) => rule_code(rejection.rule),
        LoadError::WrongKind { .. } => "wrong_kind",
        LoadError::NewerSchema { .. } => "newer_schema",
        LoadError::UnknownSchema { .. } => "unknown_schema",
        LoadError::Migration { .. } => "migration",
        LoadError::BlockNotLoaded(_) => "not_loaded",
    }
    .to_owned()
}

/// A client id for one command: drawn at random above 2^32 and below 2^53, so that it collides
/// neither with a browser, which Yjs draws on 32 bits, nor, but for a chance of one in 2^52, with
/// an earlier command (#172, decision 2). `replace` refuses an id the state has used, and the
/// caller draws again.
fn command_client() -> u64 {
    const FIRST: u64 = 1 << 32;
    const SPAN: u64 = (1 << 53) - FIRST;
    let drawn = u64::try_from(Uuid::new_v4().as_u128() & u128::from(u64::MAX)).unwrap_or(0);
    FIRST + drawn % SPAN
}

/// The update that turns `state` into `wanted`, written under a client id `draw` gives; a client
/// id the state has used is drawn again, a few times, before the command fails.
fn replacement(
    schema: &'static Schema,
    state: &[u8],
    wanted: &serde_json::Value,
    mut draw: impl FnMut() -> u64,
) -> Result<Vec<u8>, Applied> {
    for _ in 0..8 {
        match replace(schema, draw(), state, wanted) {
            Ok(bytes) => return Ok(bytes),
            Err(LoadError::Rejected(rejection)) if rejection.rule == Rule::ClientUsed => {}
            Err(error) => return Err(Applied::Failed(reason_of(&error))),
        }
    }
    Err(Applied::Failed("client_used".to_owned()))
}

impl Actor {
    async fn load(service: Arc<Service>, id: Uuid) -> Result<Self, Unloadable> {
        let stored = match service.store.load(id).await {
            Ok(Some(stored)) => stored,
            Ok(None) => return Err(Unloadable::NotFound),
            Err(error) => {
                service.logger.error(
                    "a document cannot be loaded",
                    &[
                        ("error", error.to_string()),
                        ("document_id", id.to_string()),
                    ],
                );
                return Err(Unloadable::Failed);
            }
        };
        let fail = |what: &str| {
            service
                .logger
                .error(what, &[("document_id", id.to_string())]);
            Unloadable::Failed
        };
        let schema = service
            .kinds
            .iter()
            .find(|schema| schema.kind == stored.kind)
            .copied()
            .ok_or_else(|| fail("a document is of a kind this build does not serve"))?;
        let merged = if stored.updates.is_empty() {
            stored.snapshot.clone()
        } else {
            let mut states: Vec<&[u8]> = vec![&stored.snapshot];
            states.extend(stored.updates.iter().map(|stored| stored.update.as_slice()));
            merge_updates(&states).map_err(|_| fail("stored updates cannot be merged"))?
        };
        let document = Document::open(schema, REPLICA, &merged, &[])
            .map_err(|_| fail("a stored document cannot be opened"))?;
        let migrated = document.migrated_from().is_some();
        let pending = u32::try_from(stored.updates.len()).unwrap_or(u32::MAX);
        let last_seq = stored
            .updates
            .last()
            .map_or(stored.snapshot_seq, |last| last.seq);
        let mut actor = Self {
            limit: limit_for(&stored.kind, service.limits.document_bytes),
            last_seq,
            covered_seq: stored.covered_seq,
            dirty_since: (last_seq > stored.covered_seq).then(Instant::now),
            last_author: stored.updates.last().and_then(|last| last.user),
            uncompacted: pending,
            first_uncompacted: (pending > 0).then(Instant::now),
            approx_bytes: merged.len(),
            service,
            id,
            schema,
            document,
            members: HashMap::new(),
            presence: Presence::default(),
            broken: false,
        };
        if migrated {
            // The migrated state replaces the stored one at once, under the new version.
            actor.uncompacted = actor.uncompacted.max(1);
            actor.compact().await;
        }
        Ok(actor)
    }

    fn join(
        &mut self,
        connection: u64,
        user: Uuid,
        access: Access,
        outbox: mpsc::Sender<Frame>,
    ) -> JoinResult {
        if self.members.len() >= self.service.limits.clients_per_document {
            return JoinResult::Full;
        }
        // The root part is always loaded, so its state vector is always there.
        let vector = self.document.state_vector(&ROOT).unwrap_or_default();
        self.members.insert(
            connection,
            Member {
                user,
                access,
                outbox,
            },
        );
        let mut initial = vec![protocol::encode_sync(SyncKind::Step1, &vector)];
        let present = self.presence.present();
        if !present.is_empty() {
            initial.push(protocol::encode_awareness(&present));
        }
        JoinResult::Joined {
            schema_version: self.schema.version,
            initial,
        }
    }

    fn leave(&mut self, connection: u64) {
        self.members.remove(&connection);
        let removals = self.presence.leave(connection);
        if !removals.is_empty() {
            self.broadcast(connection, &protocol::encode_awareness(&removals));
        }
    }

    /// Sends a frame to every member but `except`. A member whose queue is full is dropped: its
    /// connection closes, and it resynchronises when it comes back.
    fn broadcast(&mut self, except: u64, frame: &[u8]) {
        self.send_to_all(except, &Frame::Binary(frame.to_vec()));
    }

    fn send_to_all(&mut self, except: u64, frame: &Frame) {
        let slow: Vec<u64> = self
            .members
            .iter()
            .filter(|(connection, _)| **connection != except)
            .filter(|(_, member)| member.outbox.try_send(frame.clone()).is_err())
            .map(|(connection, _)| *connection)
            .collect();
        for connection in slow {
            self.members.remove(&connection);
            // The presence of a client that is gone is removed for the others at its leave.
            let removals = self.presence.leave(connection);
            if !removals.is_empty() {
                self.broadcast(except, &protocol::encode_awareness(&removals));
            }
        }
    }

    async fn request(&mut self, connection: u64, request: Request) -> Reply {
        let Some(member) = self.members.get(&connection) else {
            return Reply::Close(4500);
        };
        let (user, access) = (member.user, member.access);
        match request {
            Request::Step1(vector) => match self.document.diff(&ROOT, &vector) {
                Ok(update) => Reply::Frame(protocol::encode_sync(SyncKind::Step2, &update)),
                Err(_) => Reply::Close(4400),
            },
            Request::Update(update) => self.update(connection, user, access, update).await,
            Request::Awareness(update) => {
                let Ok(entries) = protocol::decode_awareness(&update) else {
                    return Reply::Close(4400);
                };
                match self.presence.accept(connection, &user.to_string(), entries) {
                    Err(fault) => Reply::Close(fault.close_code()),
                    Ok(relayed) => {
                        if !relayed.is_empty() {
                            self.broadcast(connection, &protocol::encode_awareness(&relayed));
                        }
                        Reply::Nothing
                    }
                }
            }
        }
    }

    fn restore(&mut self, state: &[u8]) {
        match Document::open(self.schema, REPLICA, state, &[]) {
            Ok(document) => self.document = document,
            Err(_) => self.broken = true,
        }
    }

    /// A read connection answers the handshake with a step 2 that carries the delete set it
    /// already shares with the document: that changes nothing and is accepted (never stored nor
    /// relayed). Anything that changes the state is refused with 4403, and the state is put back.
    fn read_update(&mut self, bytes: &[u8]) -> Reply {
        if guarded_decode(bytes).as_ref().is_some_and(Update::is_empty) {
            return Reply::Nothing;
        }
        let before = self.document.encode(&ROOT).unwrap_or_default();
        let applied = self.document.apply(&ROOT, bytes).is_ok();
        if applied && self.document.encode(&ROOT).unwrap_or_default() == before {
            return Reply::Nothing;
        }
        self.restore(&before);
        Reply::Close(4403)
    }

    async fn update(
        &mut self,
        connection: u64,
        user: Uuid,
        access: Access,
        bytes: Vec<u8>,
    ) -> Reply {
        if access == Access::Read {
            return self.read_update(&bytes);
        }
        let decoded = guarded_decode(&bytes);
        if decoded.as_ref().is_some_and(Update::is_empty) {
            return Reply::Ack(self.last_seq);
        }
        // An update that adds no structure may still carry deletions, or be a resend: apply it
        // and compare the states to know.
        let repeats = match (&decoded, self.document.state_vector(&ROOT)) {
            (Some(update), Ok(vector)) => {
                StateVector::decode_v1(&vector).is_ok_and(|vector| !update.extends(&vector))
            }
            _ => false,
        };
        let near_limit = self.approx_bytes + bytes.len() > self.limit;
        let before = if repeats || near_limit {
            self.document.encode(&ROOT).unwrap_or_default()
        } else {
            Vec::new()
        };
        if let Err(rejection) = self.document.apply(&ROOT, &bytes) {
            return Reply::Reject {
                reason: rule_code(rejection.rule).to_owned(),
                path: rejection.node,
                close: 4409,
            };
        }
        let after = if repeats || near_limit {
            self.document.encode(&ROOT).unwrap_or_default()
        } else {
            Vec::new()
        };
        if near_limit {
            let size = after.len();
            if size > self.limit {
                // An empty state cannot be opened: the document is then dropped and loaded again.
                self.restore(&before);
                return Reply::Reject {
                    reason: "too_large".to_owned(),
                    path: String::new(),
                    close: 4413,
                };
            }
            self.approx_bytes = size;
        }
        if repeats && before == after {
            return Reply::Ack(self.last_seq);
        }
        match self.service.store.append(self.id, user, &bytes).await {
            Ok(seq) => {
                self.last_seq = seq;
                self.uncompacted += 1;
                self.first_uncompacted.get_or_insert_with(Instant::now);
                self.dirty_since.get_or_insert_with(Instant::now);
                self.last_author = Some(user);
                self.approx_bytes += bytes.len();
                self.service.metrics.update_stored();
                self.broadcast(connection, &protocol::encode_sync(SyncKind::Update, &bytes));
                Reply::Ack(seq)
            }
            Err(error) => {
                // The document in memory has the update and the store does not.
                self.service.logger.error(
                    "an update cannot be stored",
                    &[
                        ("error", error.to_string()),
                        ("document_id", self.id.to_string()),
                    ],
                );
                self.broken = true;
                Reply::Close(4500)
            }
        }
    }

    /// Handles a command in the single writer (#172, decisions 2 and 10).
    async fn command(&mut self, command: PendingCommand) -> Applied {
        match command.kind {
            CommandKind::Announce => {
                let message = json!({
                    "type": "version",
                    "number": command.version,
                    "kind": "named",
                    "author_id": command.requested_by.map(|user| user.to_string()),
                });
                self.send_to_all(u64::MAX, &Frame::Text(message.to_string()));
                Applied::Done(command.version)
            }
            CommandKind::Restore | CommandKind::Discard => match command.applied_seq {
                // Its change and its version were stored together (a restart between storing and
                // marking): the loaded draft holds the change already, and the version is the
                // one stored with it, whatever was typed since.
                Some(_) => command.result_version.map_or(Applied::Retry, Applied::Done),
                None => self.replace_with(&command).await,
            },
        }
    }

    /// Turns the draft into the content of the command's version: the draft as it is goes into a
    /// version first, so that nothing the editors typed is lost; then one update on the same root
    /// is stored together with the version that records the draft after it, in one statement, so
    /// that the version the command reports holds exactly the restored content. The update is
    /// then broadcast and the version announced.
    async fn replace_with(&mut self, command: &PendingCommand) -> Applied {
        let store = self.service.store.clone();
        let content = match store.version_content(self.id, command.version).await {
            Ok(Some(content)) => content,
            Ok(None) => return Applied::Failed("version_not_found".to_owned()),
            Err(error) => return self.command_trouble("a version cannot be read", &error),
        };
        let Ok(wanted) = serde_json::from_slice::<serde_json::Value>(&content) else {
            return Applied::Failed("malformed".to_owned());
        };
        if !self.cut_version().await {
            return Applied::Retry;
        }
        // The root part is always loaded: its state is always there.
        let state = self.document.encode(&ROOT).unwrap_or_default();
        let update = match replacement(self.schema, &state, &wanted, command_client) {
            Ok(update) => update,
            Err(ended) => return ended,
        };
        if let Err(rejection) = self.document.apply(&ROOT, &update) {
            self.restore(&state);
            return Applied::Failed(rule_code(rejection.rule).to_owned());
        }
        let after = self.document.encode(&ROOT).unwrap_or_default();
        let Ok(materialised) = self.document.materialise_bytes() else {
            self.restore(&state);
            return Applied::Failed("unreadable".to_owned());
        };
        if after == state {
            // The draft is the version already (an update can carry the deletions the state
            // holds and change nothing): that version holds the content asked for.
            return Applied::Done(command.version);
        }
        if after.len() > self.limit {
            self.restore(&state);
            return Applied::Failed("too_large".to_owned());
        }
        let recorded = RestoredVersion {
            state: &after,
            materialised: &materialised,
            at: self.service.clock.unix_seconds(),
        };
        match store.apply_command(command, &update, &recorded).await {
            Ok(applied) => {
                self.last_seq = applied.seq;
                self.covered_seq = applied.seq;
                self.dirty_since = None;
                self.uncompacted += 1;
                self.first_uncompacted.get_or_insert_with(Instant::now);
                self.last_author = command.requested_by;
                self.approx_bytes = after.len();
                self.service.metrics.update_stored();
                self.broadcast(u64::MAX, &protocol::encode_sync(SyncKind::Update, &update));
                let message = json!({
                    "type": "version",
                    "number": applied.version,
                    "kind": "automatic",
                    "author_id": command.requested_by.map(|user| user.to_string()),
                });
                self.send_to_all(u64::MAX, &Frame::Text(message.to_string()));
                Applied::Done(applied.version)
            }
            Err(error) => {
                // The document in memory has the update and the store does not.
                self.broken = true;
                self.command_trouble("a command cannot be stored", &error)
            }
        }
    }

    fn command_trouble(&self, what: &str, error: &crate::store::StoreError) -> Applied {
        self.service.logger.error(
            what,
            &[
                ("error", error.to_string()),
                ("document_id", self.id.to_string()),
            ],
        );
        Applied::Retry
    }

    /// Records the state as an automatic version when updates exist that no version covers, and
    /// tells the clients. False when it could not be recorded; the next attempt comes after the
    /// usual delay.
    async fn cut_version(&mut self) -> bool {
        if self.last_seq <= self.covered_seq {
            self.dirty_since = None;
            return true;
        }
        let Ok(state) = self.document.encode(&ROOT) else {
            self.broken = true;
            return false;
        };
        let cut = match self.document.materialise_bytes() {
            Ok(content) => {
                let version = NewVersion {
                    state: &state,
                    materialised: &content,
                    up_to: self.last_seq,
                    at: self.service.clock.unix_seconds(),
                };
                self.service
                    .store
                    .cut_version(self.id, &version)
                    .await
                    .map_err(|error| error.to_string())
            }
            Err(_) => Err("the content cannot be materialised".to_owned()),
        };
        match cut {
            Ok(cut) => {
                self.covered_seq = self.last_seq;
                self.dirty_since = None;
                if let Some(cut) = cut {
                    let message = json!({
                        "type": "version",
                        "number": cut.number,
                        "kind": "automatic",
                        "author_id": self.last_author.map(|user| user.to_string()),
                    });
                    self.send_to_all(u64::MAX, &Frame::Text(message.to_string()));
                }
                true
            }
            Err(error) => {
                self.service.logger.error(
                    "a version cannot be recorded",
                    &[("error", error), ("document_id", self.id.to_string())],
                );
                self.dirty_since = Some(Instant::now());
                false
            }
        }
    }

    /// Folds the stored updates into the snapshot, after a version has covered them: their
    /// authors are kept there, and nothing else keeps them. A failure leaves everything stored;
    /// the next attempt comes after the usual delay.
    async fn compact(&mut self) {
        if self.uncompacted == 0 {
            return;
        }
        if !self.cut_version().await {
            self.first_uncompacted = Some(Instant::now());
            return;
        }
        let Ok(state) = self.document.encode(&ROOT) else {
            self.broken = true;
            return;
        };
        match self
            .service
            .store
            .compact(self.id, &state, self.last_seq, self.schema.version)
            .await
        {
            Ok(()) => {
                self.uncompacted = 0;
                self.first_uncompacted = None;
                self.approx_bytes = state.len();
            }
            Err(error) => {
                self.service.logger.error(
                    "a document cannot be compacted",
                    &[
                        ("error", error.to_string()),
                        ("document_id", self.id.to_string()),
                    ],
                );
                self.first_uncompacted = Some(Instant::now());
            }
        }
    }
}

/// The task of one document: loads it, serves the commands, unloads it when the last client
/// leaves.
pub(crate) async fn run(
    service: Arc<Service>,
    id: Uuid,
    generation: u64,
    mut commands: mpsc::Receiver<Command>,
) {
    match Actor::load(service.clone(), id).await {
        Err(unloadable) => {
            commands.close();
            refuse_all(&mut commands, Some(unloadable)).await;
        }
        Ok(mut actor) => {
            service.metrics.document(1);
            serve(&mut actor, &mut commands).await;
            commands.close();
            refuse_all(&mut commands, None).await;
            service.metrics.document(-1);
        }
    }
    service.forget(id, generation);
}

/// Answers what is left in the queue of a task that ends: joins and commands are told to ask
/// again, or why the document cannot be loaded.
async fn refuse_all(commands: &mut mpsc::Receiver<Command>, unloadable: Option<Unloadable>) {
    while let Some(command) = commands.recv().await {
        match command {
            Command::Join { reply, .. } => {
                let _ = reply.send(match unloadable {
                    Some(Unloadable::NotFound) => JoinResult::NotFound,
                    Some(Unloadable::Failed) => JoinResult::Failed,
                    None => JoinResult::Gone,
                });
            }
            Command::Apply { reply, .. } => {
                let _ = reply.send(match unloadable {
                    Some(Unloadable::NotFound) => Applied::Failed("document_not_found".to_owned()),
                    Some(Unloadable::Failed) => Applied::Retry,
                    None => Applied::Gone,
                });
            }
            Command::Request { reply, .. } => {
                let _ = reply.send(Reply::Close(4500));
            }
            Command::Leave { .. } => {}
        }
    }
}

async fn serve(actor: &mut Actor, commands: &mut mpsc::Receiver<Command>) {
    let after = std::time::Duration::from_secs(actor.service.limits.compact_after_seconds);
    let versions_after = std::time::Duration::from_secs(actor.service.limits.version_after_seconds);
    loop {
        let due = actor.first_uncompacted.map(|first| first + after);
        let version_due = actor.dirty_since.map(|since| since + versions_after);
        let command = tokio::select! {
            command = commands.recv() => command,
            () = async { sleep_until(due.unwrap_or_else(Instant::now)).await }, if due.is_some() => {
                actor.compact().await;
                continue;
            }
            () = async { sleep_until(version_due.unwrap_or_else(Instant::now)).await }, if version_due.is_some() => {
                actor.cut_version().await;
                continue;
            }
        };
        let Some(command) = command else { return };
        match command {
            Command::Apply { command, reply } => {
                let applied = actor.command(command).await;
                let _ = reply.send(applied);
                if actor.broken {
                    // What is in memory is not what is stored: nothing of it is folded or
                    // recorded, and the clients load the stored document again.
                    actor.members.clear();
                    return;
                }
                if actor.uncompacted >= actor.service.limits.compact_after_updates {
                    actor.compact().await;
                }
                if actor.members.is_empty() {
                    // Nobody holds the document: it was loaded for the command alone.
                    actor.compact().await;
                    return;
                }
            }
            Command::Join {
                connection,
                user,
                access,
                outbox,
                reply,
            } => {
                let _ = reply.send(actor.join(connection, user, access, outbox));
            }
            Command::Request {
                connection,
                request,
                reply,
            } => {
                let answer = actor.request(connection, request).await;
                let _ = reply.send(answer);
                if actor.uncompacted >= actor.service.limits.compact_after_updates {
                    actor.compact().await;
                }
            }
            Command::Leave { connection } => {
                actor.leave(connection);
                if actor.dirty_since.is_some()
                    && !actor
                        .members
                        .values()
                        .any(|member| member.access == Access::Write)
                {
                    // The last editor is gone: what they did is a version.
                    actor.cut_version().await;
                }
                if actor.members.is_empty() {
                    actor.compact().await;
                    return;
                }
            }
        }
        if actor.broken {
            // Clients see their queue close and reconnect to a document loaded from the store.
            actor.members.clear();
            return;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_rule_has_the_code_the_bindings_give_it_fr_collab_001() {
        // The codes of `dl-py` (`shared::rule_code`): a client sees the same word in every runtime.
        let codes = [
            (Rule::Malformed, "malformed"),
            (Rule::MissingDependencies, "missing_dependencies"),
            (Rule::NotLoaded, "not_loaded"),
            (Rule::NotIndexed, "not_indexed"),
            (Rule::IndexRemoved, "index_removed"),
            (Rule::UnknownPart, "unknown_part"),
            (Rule::UnknownField, "unknown_field"),
            (Rule::Missing, "missing"),
            (Rule::WrongType, "wrong_type"),
            (Rule::BadIdentifier, "bad_identifier"),
            (Rule::Duplicate, "duplicate"),
            (Rule::TooMany { max: 1 }, "too_many"),
            (Rule::TooLong { max: 1 }, "too_long"),
            (Rule::OutOfRange, "out_of_range"),
            (Rule::NotFinite, "not_finite"),
            (Rule::NotAllowed, "not_allowed"),
            (Rule::OutsideBlock, "outside_block"),
            (Rule::Header, "header"),
            (Rule::ClientRange, "client_range"),
            (Rule::ClientUsed, "client_used"),
        ];
        for (rule, code) in codes {
            assert_eq!(rule_code(rule), code);
        }
    }

    #[test]
    fn a_client_id_the_state_used_is_drawn_again_and_only_a_few_times_fr_ver_002() {
        use dl_doc::scratch::SCRATCH;
        let state = Document::new(&SCRATCH, 1).encode(&ROOT).unwrap();
        let wanted = json!({"kind": "scratch", "schema_version": SCRATCH.version,
            "content": {"settings": {"seed": 3}}});
        // The first id is the state's own: the second is taken.
        let mut ids = [1_u64, 1 << 40].into_iter();
        let update = replacement(&SCRATCH, &state, &wanted, || ids.next().unwrap()).unwrap();
        let mut document = Document::open(&SCRATCH, 7, &state, &[]).unwrap();
        document.apply(&ROOT, &update).unwrap();
        assert!(
            String::from_utf8(document.materialise_bytes().unwrap())
                .unwrap()
                .contains(r#""seed":3"#)
        );
        // An id that is always used ends the command, which fails and changes nothing.
        let mut draws = 0;
        let ended = replacement(&SCRATCH, &state, &wanted, || {
            draws += 1;
            1
        });
        assert_eq!(ended, Err(Applied::Failed("client_used".to_owned())));
        assert_eq!(draws, 8);
        // Another refusal is not drawn again.
        let wrong = json!({"kind": "sheet", "schema_version": 1, "content": {}});
        assert_eq!(
            replacement(&SCRATCH, &state, &wrong, || 1 << 40),
            Err(Applied::Failed("wrong_kind".to_owned()))
        );
        // Ids of a command are above 2^32 and below 2^53.
        for _ in 0..50 {
            let id = command_client();
            assert!((1 << 32..1 << 53).contains(&id));
        }
    }

    #[test]
    fn a_sheet_may_be_five_times_larger_than_other_kinds_fr_collab_001() {
        assert_eq!(limit_for("sheet", 20), 100);
        assert_eq!(limit_for("dashboard", 20), 20);
    }

    // The command channel again, inside the crate: the unit-test build of the crate has its own
    // copy of the code, which the integration tests of `tests/commands.rs` do not run.
    mod commands {
        use std::sync::Arc;
        use std::time::Duration;

        use dl_doc::scratch::SCRATCH;
        use dl_doc::{Document, PartId};
        use uuid::Uuid;

        use crate::clock::ManualClock;
        use crate::config::Limits;
        use crate::log::Logger;
        use crate::memory::MemoryStore;
        use crate::service::{Service, Settings};
        use crate::store::{CommandKind, PendingCommand};

        static KINDS: [&dl_doc::Schema; 1] = [&SCRATCH];

        fn content(title: &str, seed: u32) -> Vec<u8> {
            let value = serde_json::json!({"kind": "scratch", "schema_version": SCRATCH.version,
                "content": {"title": title, "settings": {"seed": seed}}});
            Document::from_content(&SCRATCH, 9, &value)
                .unwrap()
                .materialise_bytes()
                .unwrap()
        }

        /// A service over a store with one empty document, and the commands to run on it.
        fn run(limits: Limits, scenario: impl AsyncFnOnce(&MemoryStore, Uuid)) {
            let runtime = tokio::runtime::Builder::new_current_thread()
                .enable_time()
                .start_paused(true)
                .build()
                .unwrap();
            runtime.block_on(async move {
                let store = Arc::new(MemoryStore::new());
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
                        limits,
                        kinds: &KINDS,
                    },
                    store.clone(),
                    clock.clone(),
                    Logger::new(clock, Box::new(|_| {})),
                )
                .await;
                scenario(&store, document).await;
                service.abort();
            });
        }

        async fn wait() {
            tokio::time::sleep(Duration::from_secs(31)).await;
        }

        fn status(
            store: &MemoryStore,
            command: &PendingCommand,
        ) -> (String, Option<i32>, Option<String>) {
            let state = store.command_state(command.id).unwrap();
            (state.status, state.version, state.reason)
        }

        #[test]
        fn a_restore_makes_a_version_and_one_that_changes_nothing_reports_the_one_asked_for_fr_ver_002()
         {
            run(Limits::default(), async |store, document| {
                let wanted = content("kept", 5);
                let number = store.add_version_with(document, wanted.clone(), false);
                let user = Uuid::new_v4();
                let first = PendingCommand::new(document, CommandKind::Restore, number, Some(user));
                store.add_command(first.clone());
                wait().await;
                let (state, version, _) = status(store, &first);
                assert_eq!((state.as_str(), version), ("done", Some(number + 1)));
                assert_eq!(store.versions(document)[1].materialised, wanted);
                assert_eq!(store.versions(document)[1].authors, [user]);
                // The draft is the version now: asking again stores nothing.
                let again = PendingCommand::new(document, CommandKind::Discard, number, Some(user));
                store.add_command(again.clone());
                wait().await;
                assert_eq!(
                    status(store, &again),
                    ("done".to_owned(), Some(number), None)
                );
                assert_eq!(store.applied_updates(), 1);
                // A notice for a document nobody holds needs no one.
                let notice = PendingCommand::new(document, CommandKind::Announce, 9, None);
                store.add_command(notice.clone());
                wait().await;
                assert_eq!(status(store, &notice), ("done".to_owned(), Some(9), None));
            });
        }

        #[test]
        fn what_cannot_be_restored_fails_and_what_cannot_be_stored_waits_fr_ver_002() {
            run(Limits::default(), async |store, document| {
                let wanted = content("kept", 5);
                let number = store.add_version_with(document, wanted, false);
                let bad = store.add_version_with(document, b"not json".to_vec(), false);
                let missing = PendingCommand::new(document, CommandKind::Restore, 99, None);
                let unreadable = PendingCommand::new(document, CommandKind::Restore, bad, None);
                let gone = PendingCommand::new(Uuid::new_v4(), CommandKind::Restore, 1, None);
                for command in [&missing, &unreadable, &gone] {
                    store.add_command(command.clone());
                }
                wait().await;
                assert_eq!(
                    status(store, &missing).2.as_deref(),
                    Some("version_not_found")
                );
                assert_eq!(status(store, &unreadable).2.as_deref(), Some("malformed"));
                assert_eq!(
                    status(store, &gone).2.as_deref(),
                    Some("document_not_found")
                );
                // A version that cannot be read, a draft that cannot be recorded and an update
                // that cannot be stored leave the command pending, and the next poll does it.
                let waiting = PendingCommand::new(document, CommandKind::Restore, number, None);
                store.set_failing_content(true);
                store.add_command(waiting.clone());
                wait().await;
                assert_eq!(status(store, &waiting).0, "pending");
                store.set_failing_content(false);
                store.set_failing_apply(true);
                wait().await;
                assert_eq!(status(store, &waiting).0, "pending");
                assert_eq!(store.compactions(), 0, "a broken document folds nothing");
                store.set_failing_apply(false);
                wait().await;
                assert_eq!(status(store, &waiting).0, "done");
            });
        }

        #[test]
        fn a_restore_too_large_for_its_document_fails_fr_ver_002() {
            run(
                Limits {
                    document_bytes: 800,
                    ..Limits::default()
                },
                async |store, document| {
                    let words = "word ".repeat(150);
                    let items: Vec<_> = ["i_aaaaaa", "i_bbbbbb"]
                        .iter()
                        .map(|id| serde_json::json!({"id": id, "text": words, "props": {}}))
                        .collect();
                    let value = serde_json::json!({"kind": "scratch",
                        "schema_version": SCRATCH.version, "content": {"items": items}});
                    let big = Document::from_content(&SCRATCH, 9, &value)
                        .unwrap()
                        .materialise_bytes()
                        .unwrap();
                    let number = store.add_version_with(document, big, false);
                    let command = PendingCommand::new(document, CommandKind::Restore, number, None);
                    store.add_command(command.clone());
                    wait().await;
                    assert_eq!(status(store, &command).2.as_deref(), Some("too_large"));
                    assert_eq!(store.applied_updates(), 0);
                },
            );
        }
    }
}
