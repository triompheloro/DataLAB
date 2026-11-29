// SPDX-License-Identifier: AGPL-3.0-or-later
//! What the service needs of its database, as an interface: PostgreSQL in the running service
//! ([`crate::postgres`]), memory in the tests ([`crate::memory`]). The statements the service may
//! run are the grants of the `datalab_sync` role (#158, decision 6).

use std::future::Future;
use std::pin::Pin;

use tokio::sync::mpsc;
use uuid::Uuid;

use crate::token::Access;

/// The store is unreachable or refused a statement. The message is for the log and holds no
/// data value.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct StoreError(pub String);

impl std::fmt::Display for StoreError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter.write_str(&self.0)
    }
}

impl std::error::Error for StoreError {}

/// A stored update and its sequence number.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct StoredUpdate {
    /// The `doc_update.seq` of the row.
    pub seq: i64,
    /// The update, as the editor sent it.
    pub update: Vec<u8>,
    /// Who sent it; `None` once the user is deleted.
    pub user: Option<Uuid>,
}

/// A document as it is stored: a snapshot and the updates after it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct StoredDocument {
    /// The document's kind.
    pub kind: String,
    /// The schema version of the snapshot.
    pub schema_version: u32,
    /// The compacted state.
    pub snapshot: Vec<u8>,
    /// The last update folded into the snapshot.
    pub snapshot_seq: i64,
    /// The updates after it, oldest first.
    pub updates: Vec<StoredUpdate>,
    /// The last update the versions cover: 0 when there is none.
    pub covered_seq: i64,
}

/// A version to cut: the state of the document and its content at a sequence number.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct NewVersion<'a> {
    /// The CRDT state, which holds every update up to `up_to`.
    pub state: &'a [u8],
    /// The materialised content of that state, as JSON bytes.
    pub materialised: &'a [u8],
    /// The last update the state holds.
    pub up_to: i64,
    /// The time, in seconds since the epoch.
    pub at: u64,
}

/// A version the store recorded.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct CutVersion {
    /// Its number among the document's versions.
    pub number: i32,
}

/// What a command asks of the document (WP-M1-41, #172 decisions 2 and 10).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum CommandKind {
    /// Restore the content of a version, as a new version.
    Restore,
    /// Return the draft to the published version: a restore the API service resolved.
    Discard,
    /// Tell the connected editors that the API service wrote a version.
    Announce,
}

impl CommandKind {
    /// The word of `doc_command.kind`.
    #[must_use]
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Restore => "restore",
            Self::Discard => "discard",
            Self::Announce => "announce",
        }
    }

    /// The kind a `doc_command.kind` names.
    #[must_use]
    pub fn parse(word: &str) -> Option<Self> {
        match word {
            "restore" => Some(Self::Restore),
            "discard" => Some(Self::Discard),
            "announce" => Some(Self::Announce),
            _ => None,
        }
    }
}

/// A command the service has not finished.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct PendingCommand {
    /// Its identifier: commands are idempotent by it.
    pub id: Uuid,
    /// The document it concerns.
    pub document: Uuid,
    /// What it asks.
    pub kind: CommandKind,
    /// The version to restore, or the one to announce.
    pub version: i32,
    /// The user who asked; `None` once the user is deleted.
    pub requested_by: Option<Uuid>,
    /// The `doc_update.seq` that holds its change, once stored.
    pub applied_seq: Option<i64>,
    /// The number of the version stored with its change, once stored.
    pub result_version: Option<i32>,
}

impl PendingCommand {
    /// A new command, as the API service inserts it.
    #[must_use]
    pub fn new(
        document: Uuid,
        kind: CommandKind,
        version: i32,
        requested_by: Option<Uuid>,
    ) -> Self {
        Self {
            id: Uuid::new_v4(),
            document,
            kind,
            version,
            requested_by,
            applied_seq: None,
            result_version: None,
        }
    }
}

/// How a command ended.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Outcome {
    /// The draft is as the command asked; the number of the version that holds that content.
    Done(i32),
    /// The command cannot be done: the stable code of the reason. The draft is unchanged.
    Failed(String),
}

/// The version that records a restore: the state after the restore and its content. It is stored
/// with the restore's update, in the same statement, so that it holds exactly the restored draft.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct RestoredVersion<'a> {
    /// The CRDT state after the update.
    pub state: &'a [u8],
    /// Its materialised content, as JSON bytes.
    pub materialised: &'a [u8],
    /// The time, in seconds since the epoch.
    pub at: u64,
}

/// What storing a command's change gave.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct CommandApplied {
    /// The `doc_update.seq` of the change.
    pub seq: i64,
    /// The number of the version recorded with it.
    pub version: i32,
}

/// A notification that a session lost its permission (`datalab_sync_revoke`).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Revocation {
    /// The `doc_session` the notification names.
    pub session: Uuid,
    /// Why, as the API service says it.
    pub reason: String,
}

/// A refused token, for the audit log: identifiers only.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct RefusedToken {
    /// The reason of the vocabulary of `token::Refusal`.
    pub reason: &'static str,
    /// The document of the connection.
    pub document: Uuid,
    /// The user, when the token's signature was good enough to name one.
    pub user: Option<Uuid>,
}

/// An open connection, for `doc_session`.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Session {
    /// The session's identifier.
    pub id: Uuid,
    /// The document.
    pub document: Uuid,
    /// The user.
    pub user: Uuid,
    /// The access of the token.
    pub access: Access,
    /// When it opened, in seconds since the epoch.
    pub opened_at: u64,
}

/// What a statement of the store gives: a future, boxed so that the store is a trait object and
/// the service is one type whatever the store.
pub type Answer<'a, T> = Pin<Box<dyn Future<Output = Result<T, StoreError>> + Send + 'a>>;

/// The database of the sync service.
pub trait Store: Send + Sync + 'static {
    /// The public keys of `token_key`: identifier and 32 raw bytes.
    fn signing_keys(&self) -> Answer<'_, Vec<(String, Vec<u8>)>>;

    /// A document, or `None` if there is none.
    fn load(&self, document: Uuid) -> Answer<'_, Option<StoredDocument>>;

    /// Appends an update and returns its sequence number. The caller appends one update of a
    /// document at a time (#160, N2).
    fn append<'a>(&'a self, document: Uuid, user: Uuid, update: &'a [u8]) -> Answer<'a, i64>;

    /// In one transaction: sets the snapshot, its sequence number and schema version, and
    /// deletes the updates up to that number.
    fn compact<'a>(
        &'a self,
        document: Uuid,
        snapshot: &'a [u8],
        up_to: i64,
        schema_version: u32,
    ) -> Answer<'a, ()>;

    /// Records an automatic version, in one statement: its number, and the users of the updates
    /// after the previous version up to `up_to`. `None` when the versions already cover `up_to`
    /// (the API service may have cut one since).
    fn cut_version<'a>(
        &'a self,
        document: Uuid,
        version: &'a NewVersion<'a>,
    ) -> Answer<'a, Option<CutVersion>>;

    /// The commands not yet done or failed, oldest first.
    fn pending_commands(&self) -> Answer<'_, Vec<PendingCommand>>;

    /// The materialised content of a version, or `None` if the document has no such version.
    fn version_content(&self, document: Uuid, number: i32) -> Answer<'_, Option<Vec<u8>>>;

    /// Stores the update that carries out `command` and the version that records the draft after
    /// it, in one statement that also records both on the command: they appear together or not
    /// at all. A command that already has its sequence number gets it, and its version, back and
    /// nothing is stored: the same command is never applied twice.
    fn apply_command<'a>(
        &'a self,
        command: &'a PendingCommand,
        update: &'a [u8],
        version: &'a RestoredVersion<'a>,
    ) -> Answer<'a, CommandApplied>;

    /// Marks a command done, with the number of the version that holds the content it asked for,
    /// or failed.
    fn finish_command<'a>(&'a self, command: Uuid, outcome: &'a Outcome) -> Answer<'a, ()>;

    /// A wake-up for each notification of `datalab_sync_command`: the service then reads what is
    /// pending. Called once, when the service starts.
    fn commands(&self) -> mpsc::Receiver<()>;

    /// Records an open connection in `doc_session`.
    fn open_session<'a>(&'a self, session: &'a Session) -> Answer<'a, ()>;

    /// Removes a connection from `doc_session`.
    fn close_session(&self, session: Uuid) -> Answer<'_, ()>;

    /// Removes the sessions opened before `before`: those of a service that is gone.
    fn clear_sessions(&self, before: u64) -> Answer<'_, ()>;

    /// Writes a refused token to `audit_inbox`.
    fn record_refusal<'a>(&'a self, refusal: &'a RefusedToken) -> Answer<'a, ()>;

    /// Whether the database answers.
    fn ping(&self) -> Answer<'_, ()>;

    /// The notifications of `datalab_sync_revoke`. Called once, when the service starts.
    fn revocations(&self) -> mpsc::Receiver<Revocation>;
}
