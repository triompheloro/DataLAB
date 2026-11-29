// SPDX-License-Identifier: AGPL-3.0-or-later
//! The store in memory: what the tests of the protocol, the limits and the recovery run on. It
//! can be made to fail or to stall, to test what the service does then.

use std::collections::HashMap;
use std::future::ready;
use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};

use tokio::sync::mpsc;
use uuid::Uuid;

use crate::store::{
    Answer, CommandApplied, CutVersion, NewVersion, Outcome, PendingCommand, RefusedToken,
    RestoredVersion, Revocation, Session, Store, StoreError, StoredDocument, StoredUpdate,
};

/// A version as the store holds it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Version {
    /// Its number among the document's versions.
    pub number: i32,
    /// `automatic` for the ones the sync service cuts.
    pub kind: String,
    /// The last update it covers.
    pub covered_seq: i64,
    /// The users of the updates since the previous version, in order.
    pub authors: Vec<Uuid>,
    /// The CRDT state.
    pub state: Vec<u8>,
    /// The content, as JSON bytes.
    pub materialised: Vec<u8>,
    /// When it was cut, in seconds since the epoch.
    pub at: u64,
    /// Whether it was published.
    pub published: bool,
}

/// What a command's row says.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct CommandState {
    /// `pending`, `done` or `failed`.
    pub status: String,
    /// The number of the version the command made, once done.
    pub version: Option<i32>,
    /// Why it failed.
    pub reason: Option<String>,
}

struct CommandRow {
    command: PendingCommand,
    state: CommandState,
}

struct Held {
    versions: Vec<Version>,
    kind: String,
    schema_version: u32,
    snapshot: Vec<u8>,
    snapshot_seq: i64,
    updates: Vec<StoredUpdate>,
}

/// A refusal as the inbox holds it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Refusal {
    /// The reason.
    pub reason: String,
    /// The document.
    pub document: Option<Uuid>,
    /// The user.
    pub user: Option<Uuid>,
}

#[derive(Default)]
struct Inner {
    keys: HashMap<String, Vec<u8>>,
    documents: HashMap<Uuid, Held>,
    next_seq: i64,
    sessions: Vec<Session>,
    refusals: Vec<Refusal>,
    commands: Vec<CommandRow>,
}

/// The store in memory.
pub struct MemoryStore {
    inner: Mutex<Inner>,
    failing: AtomicBool,
    failing_compaction: AtomicBool,
    failing_inbox: AtomicBool,
    failing_load: AtomicBool,
    failing_versions: AtomicBool,
    failing_finish: AtomicBool,
    failing_apply: AtomicBool,
    failing_content: AtomicBool,
    stall: AtomicBool,
    compactions: AtomicUsize,
    applied: AtomicUsize,
    key_reads: AtomicUsize,
    revoke_tx: Mutex<mpsc::Sender<Revocation>>,
    command_tx: Mutex<mpsc::Sender<()>>,
}

impl Default for MemoryStore {
    fn default() -> Self {
        Self::new()
    }
}

impl MemoryStore {
    /// An empty store.
    #[must_use]
    pub fn new() -> Self {
        let (revoke_tx, _) = mpsc::channel(1);
        let (command_tx, _) = mpsc::channel(1);
        Self {
            inner: Mutex::new(Inner::default()),
            failing: AtomicBool::new(false),
            failing_compaction: AtomicBool::new(false),
            failing_inbox: AtomicBool::new(false),
            failing_load: AtomicBool::new(false),
            failing_versions: AtomicBool::new(false),
            failing_finish: AtomicBool::new(false),
            failing_apply: AtomicBool::new(false),
            failing_content: AtomicBool::new(false),
            stall: AtomicBool::new(false),
            compactions: AtomicUsize::new(0),
            applied: AtomicUsize::new(0),
            key_reads: AtomicUsize::new(0),
            revoke_tx: Mutex::new(revoke_tx),
            command_tx: Mutex::new(command_tx),
        }
    }

    fn inner(&self) -> std::sync::MutexGuard<'_, Inner> {
        self.inner
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
    }

    fn check(&self) -> Result<(), StoreError> {
        if self.failing.load(Ordering::SeqCst) {
            Err(StoreError("the store is failing".to_owned()))
        } else {
            Ok(())
        }
    }

    /// Adds a public key.
    pub fn add_key(&self, id: &str, key: [u8; 32]) {
        self.inner().keys.insert(id.to_owned(), key.to_vec());
    }

    /// Removes a public key, as a rotation does.
    pub fn remove_key(&self, id: &str) {
        self.inner().keys.remove(id);
    }

    /// Adds a document with its first snapshot.
    pub fn add_document(&self, id: Uuid, kind: &str, schema_version: u32, snapshot: Vec<u8>) {
        self.inner().documents.insert(
            id,
            Held {
                versions: Vec::new(),
                kind: kind.to_owned(),
                schema_version,
                snapshot,
                snapshot_seq: 0,
                updates: Vec::new(),
            },
        );
    }

    /// Adds a session row, as a service that is gone would have left.
    pub fn add_session(&self, id: Uuid, document: Uuid, user: Uuid, access: &str, opened_at: u64) {
        let access = if access == "write" {
            crate::token::Access::Write
        } else {
            crate::token::Access::Read
        };
        self.inner().sessions.push(Session {
            id,
            document,
            user,
            access,
            opened_at,
        });
    }

    /// A document's snapshot and the updates after it, as `(seq, update)`.
    #[must_use]
    pub fn stored(&self, document: Uuid) -> (Vec<u8>, Vec<(i64, Vec<u8>)>) {
        let inner = self.inner();
        inner.documents.get(&document).map_or_else(
            || (Vec::new(), Vec::new()),
            |held| {
                (
                    held.snapshot.clone(),
                    held.updates
                        .iter()
                        .map(|u| (u.seq, u.update.clone()))
                        .collect(),
                )
            },
        )
    }

    /// The sequence number up to which a document's snapshot holds the updates.
    #[must_use]
    pub fn snapshot_seq(&self, document: Uuid) -> i64 {
        self.inner()
            .documents
            .get(&document)
            .map_or(0, |held| held.snapshot_seq)
    }

    /// The open sessions.
    #[must_use]
    pub fn sessions(&self) -> Vec<Session> {
        self.inner().sessions.clone()
    }

    /// The refusals written to the inbox.
    #[must_use]
    pub fn refusals(&self) -> Vec<Refusal> {
        self.inner().refusals.clone()
    }

    /// How many updates were stored for commands.
    #[must_use]
    pub fn applied_updates(&self) -> usize {
        self.applied.load(Ordering::SeqCst)
    }

    /// How many times the keys were read.
    #[must_use]
    pub fn key_reads(&self) -> usize {
        self.key_reads.load(Ordering::SeqCst)
    }

    /// How many compactions were written.
    #[must_use]
    pub fn compactions(&self) -> usize {
        self.compactions.load(Ordering::SeqCst)
    }

    /// Sends a notification of `datalab_sync_revoke`.
    pub fn revoke(&self, session: Uuid, reason: &str) {
        let sender = self
            .revoke_tx
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        let _ = sender.try_send(Revocation {
            session,
            reason: reason.to_owned(),
        });
    }

    /// Every statement fails while set.
    pub fn set_failing(&self, failing: bool) {
        self.failing.store(failing, Ordering::SeqCst);
    }

    /// Compactions fail while set.
    pub fn set_failing_compaction(&self, failing: bool) {
        self.failing_compaction.store(failing, Ordering::SeqCst);
    }

    /// Writes to the inbox fail while set.
    pub fn set_failing_inbox(&self, failing: bool) {
        self.failing_inbox.store(failing, Ordering::SeqCst);
    }

    /// Loading a document fails while set.
    pub fn set_failing_load(&self, failing: bool) {
        self.failing_load.store(failing, Ordering::SeqCst);
    }

    /// Cutting a version fails while set.
    pub fn set_failing_versions(&self, failing: bool) {
        self.failing_versions.store(failing, Ordering::SeqCst);
    }

    /// Marking a command fails while set: the service stopped between storing and marking.
    pub fn set_failing_finish(&self, failing: bool) {
        self.failing_finish.store(failing, Ordering::SeqCst);
    }

    /// Reading the content of a version fails while set.
    pub fn set_failing_content(&self, failing: bool) {
        self.failing_content.store(failing, Ordering::SeqCst);
    }

    /// Storing a command's change fails while set.
    pub fn set_failing_apply(&self, failing: bool) {
        self.failing_apply.store(failing, Ordering::SeqCst);
    }

    /// Adds a command, as the API service inserts it, and wakes the service. A command that is
    /// already there (the same identifier) is not added again.
    pub fn add_command(&self, command: PendingCommand) {
        {
            let mut inner = self.inner();
            if inner
                .commands
                .iter()
                .any(|row| row.command.id == command.id)
            {
                return;
            }
            inner.commands.push(CommandRow {
                command,
                state: CommandState {
                    status: "pending".to_owned(),
                    version: None,
                    reason: None,
                },
            });
        }
        self.wake_commands();
    }

    /// Sends the notification of `datalab_sync_command`.
    pub fn wake_commands(&self) {
        let sender = self
            .command_tx
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner);
        let _ = sender.try_send(());
    }

    /// A command's state, or `None` if there is no such command.
    #[must_use]
    pub fn command_state(&self, command: Uuid) -> Option<CommandState> {
        self.inner()
            .commands
            .iter()
            .find(|row| row.command.id == command)
            .map(|row| row.state.clone())
    }

    /// Adds a version of a document written as the API service writes one: `named`, over the
    /// updates stored so far, holding `materialised`. Returns its number.
    pub fn add_version_with(&self, document: Uuid, materialised: Vec<u8>, published: bool) -> i32 {
        let mut inner = self.inner();
        let Some(held) = inner.documents.get_mut(&document) else {
            return 0;
        };
        let number = held.versions.iter().map(|v| v.number).max().unwrap_or(0) + 1;
        let covered_seq = held
            .updates
            .last()
            .map_or(held.snapshot_seq, |stored| stored.seq);
        held.versions.push(Version {
            number,
            kind: "named".to_owned(),
            covered_seq,
            authors: Vec::new(),
            state: Vec::new(),
            materialised,
            at: 0,
            published,
        });
        number
    }

    /// A document's versions, oldest first.
    #[must_use]
    pub fn versions(&self, document: Uuid) -> Vec<Version> {
        self.inner()
            .documents
            .get(&document)
            .map_or_else(Vec::new, |held| held.versions.clone())
    }

    /// Adds a version over the updates up to `covered_seq`, as the API service does when it
    /// publishes.
    pub fn add_version_covering(&self, document: Uuid, covered_seq: i64) {
        if let Some(held) = self.inner().documents.get_mut(&document) {
            let number = held.versions.last().map_or(1, |last| last.number + 1);
            held.versions.push(Version {
                number,
                kind: "named".to_owned(),
                covered_seq,
                authors: Vec::new(),
                state: Vec::new(),
                materialised: Vec::new(),
                at: 0,
                published: false,
            });
        }
    }

    /// Adds an update row as it is, without any check: what a damaged store could hold.
    pub fn add_raw_update(&self, document: Uuid, update: &[u8]) {
        let mut inner = self.inner();
        inner.next_seq += 1;
        let seq = inner.next_seq;
        if let Some(held) = inner.documents.get_mut(&document) {
            held.updates.push(StoredUpdate {
                seq,
                update: update.to_vec(),
                user: None,
            });
        }
    }

    /// The schema version a document is stored at.
    #[must_use]
    pub fn schema_version(&self, document: Uuid) -> u32 {
        self.inner()
            .documents
            .get(&document)
            .map_or(0, |held| held.schema_version)
    }

    /// While set, an append stores its row and then never returns: the service is killed at the
    /// moment between the store and the acknowledgement.
    pub fn stall_after_append(&self, stall: bool) {
        self.stall.store(stall, Ordering::SeqCst);
    }
}

impl MemoryStore {
    fn keys(&self) -> Result<Vec<(String, Vec<u8>)>, StoreError> {
        self.check()?;
        self.key_reads.fetch_add(1, Ordering::SeqCst);
        Ok(self
            .inner()
            .keys
            .iter()
            .map(|(id, key)| (id.clone(), key.clone()))
            .collect())
    }

    fn document(&self, document: Uuid) -> Result<Option<StoredDocument>, StoreError> {
        self.check()?;
        if self.failing_load.load(Ordering::SeqCst) {
            return Err(StoreError("loading fails".to_owned()));
        }
        Ok(self
            .inner()
            .documents
            .get(&document)
            .map(|held| StoredDocument {
                kind: held.kind.clone(),
                schema_version: held.schema_version,
                snapshot: held.snapshot.clone(),
                snapshot_seq: held.snapshot_seq,
                updates: held.updates.clone(),
                covered_seq: held
                    .versions
                    .iter()
                    .map(|v| v.covered_seq)
                    .max()
                    .unwrap_or(0),
            }))
    }

    fn fold(
        &self,
        document: Uuid,
        snapshot: &[u8],
        up_to: i64,
        schema_version: u32,
    ) -> Result<(), StoreError> {
        self.check()?;
        if self.failing_compaction.load(Ordering::SeqCst) {
            return Err(StoreError("compaction fails".to_owned()));
        }
        let mut inner = self.inner();
        let held = inner
            .documents
            .get_mut(&document)
            .ok_or_else(|| StoreError("the document is gone".to_owned()))?;
        held.snapshot = snapshot.to_vec();
        held.snapshot_seq = up_to;
        held.schema_version = schema_version;
        held.updates.retain(|stored| stored.seq > up_to);
        self.compactions.fetch_add(1, Ordering::SeqCst);
        Ok(())
    }

    fn cut(
        &self,
        document: Uuid,
        version: &NewVersion<'_>,
    ) -> Result<Option<CutVersion>, StoreError> {
        self.check()?;
        if self.failing_versions.load(Ordering::SeqCst) {
            return Err(StoreError("cutting a version fails".to_owned()));
        }
        let mut inner = self.inner();
        let held = inner
            .documents
            .get_mut(&document)
            .ok_or_else(|| StoreError("the document is gone".to_owned()))?;
        let previous = held
            .versions
            .iter()
            .map(|v| v.covered_seq)
            .max()
            .unwrap_or(0);
        if version.up_to <= previous {
            return Ok(None);
        }
        let mut authors: Vec<Uuid> = held
            .updates
            .iter()
            .filter(|stored| stored.seq > previous && stored.seq <= version.up_to)
            .filter_map(|stored| stored.user)
            .collect();
        authors.sort();
        authors.dedup();
        let number = held.versions.iter().map(|v| v.number).max().unwrap_or(0) + 1;
        held.versions.push(Version {
            number,
            kind: "automatic".to_owned(),
            covered_seq: version.up_to,
            authors,
            state: version.state.to_vec(),
            materialised: version.materialised.to_vec(),
            at: version.at,
            published: false,
        });
        Ok(Some(CutVersion { number }))
    }

    fn pending(&self) -> Result<Vec<PendingCommand>, StoreError> {
        self.check()?;
        Ok(self
            .inner()
            .commands
            .iter()
            .filter(|row| row.state.status == "pending")
            .map(|row| row.command.clone())
            .collect())
    }

    fn content(&self, document: Uuid, number: i32) -> Result<Option<Vec<u8>>, StoreError> {
        self.check()?;
        if self.failing_content.load(Ordering::SeqCst) {
            return Err(StoreError("reading a version fails".to_owned()));
        }
        Ok(self.inner().documents.get(&document).and_then(|held| {
            held.versions
                .iter()
                .find(|version| version.number == number)
                .map(|version| version.materialised.clone())
        }))
    }

    fn apply(
        &self,
        command: &PendingCommand,
        update: &[u8],
        version: &RestoredVersion<'_>,
    ) -> Result<CommandApplied, StoreError> {
        self.check()?;
        if self.failing_apply.load(Ordering::SeqCst) {
            return Err(StoreError("storing a command fails".to_owned()));
        }
        let mut inner = self.inner();
        let index = inner
            .commands
            .iter()
            .position(|row| row.command.id == command.id && row.state.status == "pending")
            .ok_or_else(|| StoreError("an unknown command".to_owned()))?;
        let held = &inner.commands[index].command;
        if let (Some(seq), Some(number)) = (held.applied_seq, held.result_version) {
            return Ok(CommandApplied {
                seq,
                version: number,
            });
        }
        inner.next_seq += 1;
        let seq = inner.next_seq;
        let document = inner
            .documents
            .get_mut(&command.document)
            .ok_or_else(|| StoreError("the document is gone".to_owned()))?;
        document.updates.push(StoredUpdate {
            seq,
            update: update.to_vec(),
            user: command.requested_by,
        });
        // The version in the same step: the users of the updates it covers that no version
        // covered yet, and the user who asked.
        let previous = document
            .versions
            .iter()
            .map(|v| v.covered_seq)
            .max()
            .unwrap_or(0);
        let mut authors: Vec<Uuid> = document
            .updates
            .iter()
            .filter(|stored| stored.seq > previous && stored.seq <= seq)
            .filter_map(|stored| stored.user)
            .collect();
        authors.sort();
        authors.dedup();
        let number = document
            .versions
            .iter()
            .map(|v| v.number)
            .max()
            .unwrap_or(0)
            + 1;
        document.versions.push(Version {
            number,
            kind: "automatic".to_owned(),
            covered_seq: seq,
            authors,
            state: version.state.to_vec(),
            materialised: version.materialised.to_vec(),
            at: version.at,
            published: false,
        });
        inner.commands[index].command.applied_seq = Some(seq);
        inner.commands[index].command.result_version = Some(number);
        self.applied.fetch_add(1, Ordering::SeqCst);
        Ok(CommandApplied {
            seq,
            version: number,
        })
    }

    fn finish(&self, command: Uuid, outcome: &Outcome) -> Result<(), StoreError> {
        self.check()?;
        if self.failing_finish.load(Ordering::SeqCst) {
            return Err(StoreError("marking a command fails".to_owned()));
        }
        let mut inner = self.inner();
        let row = inner
            .commands
            .iter_mut()
            .find(|row| row.command.id == command)
            .ok_or_else(|| StoreError("an unknown command".to_owned()))?;
        row.state = match outcome {
            Outcome::Failed(reason) => CommandState {
                status: "failed".to_owned(),
                version: None,
                reason: Some(reason.clone()),
            },
            Outcome::Done(number) => CommandState {
                status: "done".to_owned(),
                version: Some(*number),
                reason: None,
            },
        };
        Ok(())
    }

    fn refuse(&self, refusal: &RefusedToken) -> Result<(), StoreError> {
        self.check()?;
        if self.failing_inbox.load(Ordering::SeqCst) {
            return Err(StoreError("the inbox is failing".to_owned()));
        }
        self.inner().refusals.push(Refusal {
            reason: refusal.reason.to_owned(),
            document: Some(refusal.document),
            user: refusal.user,
        });
        Ok(())
    }
}

impl Store for MemoryStore {
    fn signing_keys(&self) -> Answer<'_, Vec<(String, Vec<u8>)>> {
        Box::pin(ready(self.keys()))
    }

    fn load(&self, document: Uuid) -> Answer<'_, Option<StoredDocument>> {
        Box::pin(ready(self.document(document)))
    }

    fn append<'a>(&'a self, document: Uuid, user: Uuid, update: &'a [u8]) -> Answer<'a, i64> {
        Box::pin(async move {
            self.check()?;
            let seq = {
                let mut inner = self.inner();
                inner.next_seq += 1;
                let seq = inner.next_seq;
                let held = inner
                    .documents
                    .get_mut(&document)
                    .ok_or_else(|| StoreError("the document is gone".to_owned()))?;
                held.updates.push(StoredUpdate {
                    seq,
                    update: update.to_vec(),
                    user: Some(user),
                });
                seq
            };
            if self.stall.load(Ordering::SeqCst) {
                std::future::pending::<()>().await;
            }
            Ok(seq)
        })
    }

    fn compact<'a>(
        &'a self,
        document: Uuid,
        snapshot: &'a [u8],
        up_to: i64,
        schema_version: u32,
    ) -> Answer<'a, ()> {
        Box::pin(ready(self.fold(document, snapshot, up_to, schema_version)))
    }

    fn cut_version<'a>(
        &'a self,
        document: Uuid,
        version: &'a NewVersion<'a>,
    ) -> Answer<'a, Option<CutVersion>> {
        Box::pin(ready(self.cut(document, version)))
    }

    fn pending_commands(&self) -> Answer<'_, Vec<PendingCommand>> {
        Box::pin(ready(self.pending()))
    }

    fn version_content(&self, document: Uuid, number: i32) -> Answer<'_, Option<Vec<u8>>> {
        Box::pin(ready(self.content(document, number)))
    }

    fn apply_command<'a>(
        &'a self,
        command: &'a PendingCommand,
        update: &'a [u8],
        version: &'a RestoredVersion<'a>,
    ) -> Answer<'a, CommandApplied> {
        Box::pin(ready(self.apply(command, update, version)))
    }

    fn finish_command<'a>(&'a self, command: Uuid, outcome: &'a Outcome) -> Answer<'a, ()> {
        Box::pin(ready(self.finish(command, outcome)))
    }

    fn commands(&self) -> mpsc::Receiver<()> {
        let (sender, receiver) = mpsc::channel(64);
        *self
            .command_tx
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner) = sender;
        receiver
    }

    fn open_session<'a>(&'a self, session: &'a Session) -> Answer<'a, ()> {
        Box::pin(ready(
            self.check()
                .map(|()| self.inner().sessions.push(session.clone())),
        ))
    }

    fn close_session(&self, session: Uuid) -> Answer<'_, ()> {
        Box::pin(ready(self.check().map(|()| {
            self.inner().sessions.retain(|held| held.id != session);
        })))
    }

    fn clear_sessions(&self, before: u64) -> Answer<'_, ()> {
        Box::pin(ready(self.check().map(|()| {
            self.inner()
                .sessions
                .retain(|held| held.opened_at >= before);
        })))
    }

    fn record_refusal<'a>(&'a self, refusal: &'a RefusedToken) -> Answer<'a, ()> {
        Box::pin(ready(self.refuse(refusal)))
    }

    fn ping(&self) -> Answer<'_, ()> {
        Box::pin(ready(self.check()))
    }

    fn revocations(&self) -> mpsc::Receiver<Revocation> {
        let (sender, receiver) = mpsc::channel(64);
        *self
            .revoke_tx
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner) = sender;
        receiver
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::token::Access;

    #[tokio::test]
    async fn a_store_refuses_what_concerns_a_document_it_does_not_hold_nfr_rel_001() {
        let store = MemoryStore::default();
        let missing = Uuid::new_v4();
        assert_eq!(store.stored(missing), (Vec::new(), Vec::new()));
        assert_eq!(store.snapshot_seq(missing), 0);
        assert_eq!(store.schema_version(missing), 0);
        assert!(store.append(missing, missing, b"x").await.is_err());
        assert!(store.compact(missing, b"x", 1, 1).await.is_err());
        store.add_raw_update(missing, b"x");
        assert_eq!(store.load(missing).await, Ok(None));
        store.add_session(missing, missing, missing, "read", 1);
        store.add_session(Uuid::new_v4(), missing, missing, "write", 1);
        assert_eq!(store.sessions().len(), 2);
        assert_eq!(store.sessions()[0].access, Access::Read);
    }

    #[tokio::test]
    async fn commands_are_answered_once_and_only_known_ones_fr_ver_002() {
        use crate::store::{CommandKind, Outcome, PendingCommand, RestoredVersion};
        let store = MemoryStore::default();
        let document = Uuid::new_v4();
        store.add_document(document, "scratch", 2, Vec::new());
        let user = Uuid::new_v4();
        let command = PendingCommand::new(document, CommandKind::Restore, 1, Some(user));
        let recorded = RestoredVersion {
            state: b"s",
            materialised: b"{}",
            at: 5,
        };
        // A command nobody added is unknown, whatever is asked of it.
        assert!(
            store
                .apply_command(&command, b"u", &recorded)
                .await
                .is_err()
        );
        assert!(
            store
                .finish_command(command.id, &Outcome::Done(1))
                .await
                .is_err()
        );
        assert_eq!(store.command_state(command.id), None);
        store.add_command(command.clone());
        let first = store
            .apply_command(&command, b"u", &recorded)
            .await
            .unwrap();
        // The pending list carries what was stored, and a second application stores nothing.
        let pending = store.pending_commands().await.unwrap();
        assert_eq!(pending[0].applied_seq, Some(first.seq));
        assert_eq!(
            store
                .apply_command(&pending[0], b"u", &recorded)
                .await
                .unwrap(),
            first
        );
        assert_eq!(store.applied_updates(), 1);
        assert_eq!(store.versions(document)[0].authors, [user]);
        // A command of a document the store does not hold cannot be applied.
        let lost = PendingCommand::new(Uuid::new_v4(), CommandKind::Restore, 1, None);
        store.add_command(lost.clone());
        assert!(store.apply_command(&lost, b"u", &recorded).await.is_err());
        // Answered, a command is no longer pending and cannot be applied again.
        store
            .finish_command(command.id, &Outcome::Done(1))
            .await
            .unwrap();
        assert_eq!(store.pending_commands().await.unwrap().len(), 1);
        assert!(
            store
                .apply_command(&command, b"u", &recorded)
                .await
                .is_err()
        );
        // The store being down is an error for every statement of the channel.
        store.set_failing(true);
        assert!(store.pending_commands().await.is_err());
        assert!(store.version_content(document, 1).await.is_err());
        store.set_failing(false);
        store.set_failing_content(true);
        assert!(store.version_content(document, 1).await.is_err());
        store.set_failing_content(false);
        assert_eq!(
            store.version_content(document, 1).await,
            Ok(Some(b"{}".to_vec()))
        );
        assert_eq!(store.version_content(Uuid::new_v4(), 1).await, Ok(None));
        assert_eq!(store.add_version_with(Uuid::new_v4(), Vec::new(), false), 0);
        store.add_version_covering(Uuid::new_v4(), 1);
        assert_eq!(store.versions(document).len(), 1);
    }
}
