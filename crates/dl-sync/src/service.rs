// SPDX-License-Identifier: AGPL-3.0-or-later
//! The service: the connections, the documents they share and what they have in common (keys,
//! sessions, the audit inbox, metrics). The protocol of one connection is in `connection`, the
//! state of one loaded document in `actor`.

use std::collections::HashMap;
use std::sync::Arc;
use std::sync::Mutex;
use std::sync::atomic::{AtomicU64, Ordering};

use dl_doc::Schema;
use tokio::sync::{mpsc, oneshot};
use tokio::task::AbortHandle;
use tokio::time::Instant;
use uuid::Uuid;

use crate::actor::{self, Applied, Command, JoinResult};
use crate::clock::Clock;
use crate::config::Limits;
use crate::connection::{self, Close, Ending};
use crate::limits::TokenBucket;
use crate::log::Logger;
use crate::metrics::Metrics;
use crate::store::{
    CommandKind, Outcome, PendingCommand, RefusedToken, Revocation, Store, StoreError,
};
use crate::token::{self, Claims, Keys, Refusal};

/// What a client sends, as the transport hands it over. A closed channel is a client that left.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Inbound {
    /// A text frame: a control message.
    Text(String),
    /// A binary frame.
    Binary(Vec<u8>),
    /// A protocol ping or pong: a sign of life.
    Alive,
}

/// What the service sends. After `Close` nothing more is sent.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Outbound {
    /// A control message.
    Text(String),
    /// A binary frame.
    Binary(Vec<u8>),
    /// A protocol ping.
    Ping,
    /// The end of the connection, with its close code and a short reason without data.
    Close(u16, &'static str),
}

/// The two ends of one connection.
pub struct Io {
    /// What arrives from the client.
    pub inbound: mpsc::Receiver<Inbound>,
    /// What goes to the client.
    pub outbound: mpsc::Sender<Outbound>,
}

/// What the service is built with.
pub struct Settings {
    /// `DL_HOSTNAME`: tokens are issued by `https://<hostname>`.
    pub hostname: String,
    /// The limits.
    pub limits: Limits,
    /// The document kinds served.
    pub kinds: &'static [&'static Schema],
}

/// The keys are read again when held for this long (at most once a minute, #158 decision 1).
const KEYS_MAX_AGE: u64 = 60;
/// The commands are read again at this interval, whatever was notified: a notification lost with
/// a connection is repaired.
const COMMAND_POLL_SECONDS: u64 = 30;
const AUDIT_PER_SECOND: u32 = 20;
const AUDIT_BURST: u32 = 100;

struct KeyCache {
    keys: Arc<Keys>,
    loaded_at: Option<u64>,
}

pub(crate) struct ActorHandle {
    pub(crate) sender: mpsc::Sender<Command>,
    generation: u64,
    abort: AbortHandle,
}

impl Clone for ActorHandle {
    fn clone(&self) -> Self {
        Self {
            sender: self.sender.clone(),
            generation: self.generation,
            abort: self.abort.clone(),
        }
    }
}

/// What a connection gets from joining a document.
pub(crate) struct Joined {
    pub(crate) handle: ActorHandle,
    pub(crate) schema_version: u32,
    pub(crate) initial: Vec<Vec<u8>>,
}

/// The sync service over a store and a clock.
pub struct Service {
    pub(crate) store: Arc<dyn Store>,
    pub(crate) clock: Arc<dyn Clock>,
    pub(crate) limits: Limits,
    pub(crate) kinds: &'static [&'static Schema],
    pub(crate) metrics: Metrics,
    pub(crate) logger: Logger,
    issuer: String,
    keys: Mutex<KeyCache>,
    audit: Mutex<TokenBucket>,
    registry: Mutex<HashMap<Uuid, ActorHandle>>,
    pub(crate) sessions: Mutex<HashMap<Uuid, oneshot::Sender<Ending>>>,
    next_connection: AtomicU64,
    next_generation: AtomicU64,
    background: Mutex<Vec<AbortHandle>>,
}

fn locked<T>(mutex: &Mutex<T>) -> std::sync::MutexGuard<'_, T> {
    mutex
        .lock()
        .unwrap_or_else(std::sync::PoisonError::into_inner)
}

impl Service {
    /// Starts the service: reads the keys, forgets the sessions of an earlier run, and listens
    /// for revocations.
    pub async fn start(
        settings: Settings,
        store: Arc<dyn Store>,
        clock: Arc<dyn Clock>,
        logger: Logger,
    ) -> Arc<Self> {
        let service = Arc::new(Self {
            store,
            clock,
            limits: settings.limits,
            kinds: settings.kinds,
            metrics: Metrics::default(),
            logger,
            issuer: format!("https://{}", settings.hostname),
            keys: Mutex::new(KeyCache {
                keys: Arc::new(Keys::default()),
                loaded_at: None,
            }),
            audit: Mutex::new(TokenBucket::new(
                AUDIT_PER_SECOND,
                AUDIT_BURST,
                Instant::now(),
            )),
            registry: Mutex::new(HashMap::new()),
            sessions: Mutex::new(HashMap::new()),
            next_connection: AtomicU64::new(1),
            next_generation: AtomicU64::new(1),
            background: Mutex::new(Vec::new()),
        });
        if let Err(error) = service.reload_keys().await {
            service.logger.warn(
                "signing keys cannot be read yet",
                &[("error", error.to_string())],
            );
        }
        if let Err(error) = service
            .store
            .clear_sessions(service.clock.unix_seconds())
            .await
        {
            service.logger.warn(
                "sessions of an earlier run remain",
                &[("error", error.to_string())],
            );
        }
        let revocations = service.store.revocations();
        let task = tokio::spawn(Self::revocations(service.clone(), revocations));
        locked(&service.background).push(task.abort_handle());
        let wakes = service.store.commands();
        let task = tokio::spawn(Self::commands(service.clone(), wakes));
        locked(&service.background).push(task.abort_handle());
        service
    }

    /// The service's metrics.
    pub fn metrics(&self) -> &Metrics {
        &self.metrics
    }

    /// Stops every document and the revocation listener at once, as a kill would: nothing is
    /// flushed. Connections end when they next reach a stopped document.
    pub fn abort(&self) {
        for handle in locked(&self.registry).values() {
            handle.abort.abort();
        }
        for handle in locked(&self.background).drain(..) {
            handle.abort();
        }
    }

    /// Asks every connection to end (a shutdown): they close with 1001.
    pub fn close_all(&self) {
        let sessions: Vec<_> = locked(&self.sessions).drain().collect();
        for (_, sender) in sessions {
            let _ = sender.send(Ending::Shutdown);
        }
    }

    /// The connections open.
    #[must_use]
    pub fn open_connections(&self) -> i64 {
        self.metrics.connections()
    }

    /// Serves one connection to `document` until it ends.
    pub async fn serve(self: &Arc<Self>, document: Uuid, io: Io) {
        connection::serve(self, document, io).await;
    }

    async fn revocations(service: Arc<Self>, mut notifications: mpsc::Receiver<Revocation>) {
        while let Some(revocation) = notifications.recv().await {
            // Whatever the reason the other service gives, the connection learns that its
            // permission was lost: the only reason the notification exists for.
            let session = locked(&service.sessions).remove(&revocation.session);
            if let Some(session) = session {
                let _ = session.send(Ending::Revoked);
            }
        }
    }

    /// Handles the pending commands at start-up, at each notification and at each poll.
    async fn commands(service: Arc<Self>, mut wakes: mpsc::Receiver<()>) {
        loop {
            service.handle_pending().await;
            tokio::select! {
                woken = wakes.recv() => {
                    if woken.is_none() {
                        return;
                    }
                }
                () = tokio::time::sleep(std::time::Duration::from_secs(COMMAND_POLL_SECONDS)) => {}
            }
            while wakes.try_recv().is_ok() {}
        }
    }

    /// One command after the other, oldest first: two commands of a document are handled in the
    /// order they were given.
    async fn handle_pending(self: &Arc<Self>) {
        let pending = match self.store.pending_commands().await {
            Ok(pending) => pending,
            Err(error) => {
                self.logger.warn(
                    "pending commands cannot be read",
                    &[("error", error.to_string())],
                );
                return;
            }
        };
        for command in pending {
            let outcome = match self.dispatch(&command).await {
                Applied::Done(version) => Outcome::Done(version),
                Applied::Failed(reason) => Outcome::Failed(reason),
                // Left pending: the next wake-up handles it again, and what it stored is not
                // stored twice.
                Applied::Retry | Applied::Gone => continue,
            };
            if let Err(error) = self.store.finish_command(command.id, &outcome).await {
                self.logger.error(
                    "a command cannot be marked",
                    &[
                        ("error", error.to_string()),
                        ("document_id", command.document.to_string()),
                    ],
                );
            }
        }
    }

    /// Gives a command to the single writer of its document, loading the document for it. A
    /// notice for editors of a document nobody holds needs no one: it is done.
    async fn dispatch(self: &Arc<Self>, command: &PendingCommand) -> Applied {
        for _ in 0..3 {
            let handle = if command.kind == CommandKind::Announce {
                let held = locked(&self.registry).get(&command.document).cloned();
                match held {
                    Some(handle) => handle,
                    None => return Applied::Done(command.version),
                }
            } else {
                self.handle_for(command.document)
            };
            let (reply, answer) = oneshot::channel();
            let sent = handle
                .sender
                .send(Command::Apply {
                    command: command.clone(),
                    reply,
                })
                .await;
            if sent.is_err() {
                self.forget(command.document, handle.generation);
                continue;
            }
            match answer.await {
                Ok(Applied::Gone) | Err(_) => self.forget(command.document, handle.generation),
                Ok(applied) => return applied,
            }
        }
        Applied::Retry
    }

    async fn reload_keys(&self) -> Result<(), StoreError> {
        let rows = self.store.signing_keys().await?;
        let mut cache = locked(&self.keys);
        cache.keys = Arc::new(Keys::from_rows(&rows));
        cache.loaded_at = Some(self.clock.unix_seconds());
        Ok(())
    }

    async fn current_keys(&self) -> Result<Arc<Keys>, StoreError> {
        let now = self.clock.unix_seconds();
        let reload = {
            let cache = locked(&self.keys);
            match cache.loaded_at {
                None => true,
                Some(at) => {
                    let age = now.saturating_sub(at);
                    age >= KEYS_MAX_AGE
                }
            }
        };
        if reload && let Err(error) = self.reload_keys().await {
            // Keep verifying with the keys already held; without any, nothing can be checked.
            if locked(&self.keys).loaded_at.is_none() {
                return Err(error);
            }
            self.logger.warn(
                "signing keys cannot be read",
                &[("error", error.to_string())],
            );
        }
        Ok(locked(&self.keys).keys.clone())
    }

    /// Verifies a token for a connection to `document`.
    ///
    /// `known_user` is the connection's user when there is one (a refresh): a refusal names it
    /// even when the token's own signature could not.
    pub(crate) async fn authenticate(
        &self,
        token: &str,
        document: Uuid,
        known_user: Option<Uuid>,
    ) -> Result<Claims, Close> {
        let keys = self.current_keys().await.map_err(|error| {
            self.logger.error(
                "the store cannot give the signing keys",
                &[("error", error.to_string())],
            );
            Close::fault()
        })?;
        match token::verify(&keys, token, &self.issuer, self.clock.unix_seconds()) {
            Ok(claims) if claims.document == document => Ok(claims),
            Ok(claims) => {
                self.refuse(Refusal::Document, document, Some(claims.user))
                    .await;
                Err(Close::new(4403))
            }
            Err(reason) => {
                self.refuse(reason, document, known_user).await;
                Err(Close::new(4401))
            }
        }
    }

    /// Writes a refusal to the audit inbox and the log. The inbox is limited in rate, so that a
    /// flood of bad tokens cannot flood the audit log: the answer to the client never changes.
    pub(crate) async fn refuse(&self, reason: Refusal, document: Uuid, user: Option<Uuid>) {
        let mut fields = vec![
            ("reason", reason.as_str().to_owned()),
            ("document_id", document.to_string()),
        ];
        if let Some(user) = user {
            fields.push(("user_id", user.to_string()));
        }
        self.logger.info("token refused", &fields);
        if !locked(&self.audit).allow(Instant::now()) {
            return;
        }
        let refusal = RefusedToken {
            reason: reason.as_str(),
            document,
            user,
        };
        if let Err(error) = self.store.record_refusal(&refusal).await {
            self.logger.error(
                "a refusal cannot be recorded",
                &[("error", error.to_string())],
            );
        }
    }

    pub(crate) fn next_connection_id(&self) -> u64 {
        self.next_connection.fetch_add(1, Ordering::SeqCst)
    }

    fn handle_for(self: &Arc<Self>, document: Uuid) -> ActorHandle {
        let mut registry = locked(&self.registry);
        if let Some(handle) = registry.get(&document) {
            return handle.clone();
        }
        let (sender, receiver) = mpsc::channel(256);
        let generation = self.next_generation.fetch_add(1, Ordering::SeqCst);
        let task = tokio::spawn(actor::run(self.clone(), document, generation, receiver));
        let handle = ActorHandle {
            sender,
            generation,
            abort: task.abort_handle(),
        };
        registry.insert(document, handle.clone());
        handle
    }

    pub(crate) fn forget(&self, document: Uuid, generation: u64) {
        let mut registry = locked(&self.registry);
        if registry
            .get(&document)
            .is_some_and(|handle| handle.generation == generation)
        {
            registry.remove(&document);
        }
    }

    /// Joins a document, loading it if no one holds it.
    pub(crate) async fn join(
        self: &Arc<Self>,
        document: Uuid,
        connection: u64,
        claims: &Claims,
        outbox: mpsc::Sender<actor::Frame>,
    ) -> Result<Joined, Close> {
        for _ in 0..3 {
            let handle = self.handle_for(document);
            let (reply, answer) = oneshot::channel();
            let command = Command::Join {
                connection,
                user: claims.user,
                access: claims.access,
                outbox: outbox.clone(),
                reply,
            };
            if handle.sender.send(command).await.is_err() {
                self.forget(document, handle.generation);
                continue;
            }
            match answer.await {
                Ok(JoinResult::Joined {
                    schema_version,
                    initial,
                }) => {
                    return Ok(Joined {
                        handle,
                        schema_version,
                        initial,
                    });
                }
                Ok(JoinResult::Full) => return Err(Close::new(4429)),
                Ok(JoinResult::NotFound) => return Err(Close::new(4404)),
                Ok(JoinResult::Failed) => return Err(Close::fault()),
                Ok(JoinResult::Gone) | Err(_) => self.forget(document, handle.generation),
            }
        }
        Err(Close::fault())
    }
}

#[cfg(test)]
mod tests {
    use std::time::Duration;

    use dl_doc::scratch::SCRATCH;
    use dl_doc::{Document, PartId};

    use super::*;
    use crate::clock::ManualClock;
    use crate::config::Limits;
    use crate::log::Logger;
    use crate::memory::MemoryStore;

    static KINDS: [&Schema; 1] = [&SCRATCH];

    #[test]
    fn a_command_finds_the_writer_of_its_document_gone_and_loads_the_document_again_fr_ver_002() {
        let runtime = tokio::runtime::Builder::new_current_thread()
            .enable_time()
            .start_paused(true)
            .build()
            .unwrap();
        runtime.block_on(async {
            let store = Arc::new(MemoryStore::new());
            let document = Uuid::new_v4();
            store.add_document(
                document,
                "scratch",
                SCRATCH.version,
                Document::new(&SCRATCH, 1).encode(&PartId::Root).unwrap(),
            );
            let wanted = Document::from_content(
                &SCRATCH,
                9,
                &serde_json::json!({"kind": "scratch", "schema_version": SCRATCH.version,
                    "content": {"settings": {"seed": 4}}}),
            )
            .unwrap()
            .materialise_bytes()
            .unwrap();
            let number = store.add_version_with(document, wanted, false);
            let clock = Arc::new(ManualClock::new(1_800_000_000));
            let service = Service::start(
                Settings {
                    hostname: "h".to_owned(),
                    limits: Limits::default(),
                    kinds: &KINDS,
                },
                store.clone(),
                clock.clone(),
                Logger::new(clock, Box::new(|_| {})),
            )
            .await;
            // The task that holds the document stops, and the registry still names it.
            service.handle_for(document);
            service.abort();
            tokio::time::sleep(Duration::from_millis(10)).await;
            let command = PendingCommand::new(document, CommandKind::Restore, number, None);
            store.add_command(command.clone());
            service.handle_pending().await;
            assert_eq!(store.command_state(command.id).unwrap().status, "done");
            assert_eq!(store.applied_updates(), 1);
        });
    }

    #[test]
    fn a_document_task_whose_last_handle_is_gone_unloads_the_document_fr_collab_001() {
        let runtime = tokio::runtime::Builder::new_current_thread()
            .enable_time()
            .start_paused(true)
            .build()
            .unwrap();
        runtime.block_on(async {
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
                    limits: Limits::default(),
                    kinds: &KINDS,
                },
                store,
                clock.clone(),
                Logger::new(clock, Box::new(|_| {})),
            )
            .await;
            let handle = service.handle_for(document);
            let generation = handle.generation;
            tokio::time::sleep(Duration::from_millis(10)).await;
            assert!(
                service
                    .metrics()
                    .render()
                    .contains("dl_sync_documents_loaded 1")
            );
            // Nobody can send to the task any more: it ends and the document is unloaded.
            drop(handle);
            service.forget(document, generation);
            tokio::time::sleep(Duration::from_millis(10)).await;
            assert!(
                service
                    .metrics()
                    .render()
                    .contains("dl_sync_documents_loaded 0")
            );
            service.abort();
        });
    }

    /// The update inside an awareness frame.
    fn awareness_of(frame: &[u8]) -> Vec<u8> {
        match crate::protocol::decode(frame).unwrap().message {
            crate::protocol::Message::Awareness(update) => update.to_vec(),
            other @ crate::protocol::Message::Sync(_) => {
                panic!("an awareness frame was expected: {other:?}")
            }
        }
    }

    /// A member whose queue is full is dropped from the document whatever it left behind: with a
    /// presence, the others are told of its removal; without one, they are told nothing.
    #[test]
    fn a_member_with_a_full_queue_is_dropped_and_its_presence_is_removed_fr_collab_001() {
        use crate::actor::{Command, Frame, Reply, Request};
        use crate::protocol::{Entry, encode_awareness};
        use crate::token::{Access, Claims};

        let runtime = tokio::runtime::Builder::new_current_thread()
            .enable_time()
            .start_paused(true)
            .build()
            .unwrap();
        runtime.block_on(async {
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
                    limits: Limits::default(),
                    kinds: &KINDS,
                },
                store,
                clock.clone(),
                Logger::new(clock, Box::new(|_| {})),
            )
            .await;
            let claims = Claims {
                user: Uuid::new_v4(),
                document,
                access: Access::Write,
                expires: 1_800_003_600,
            };
            // Ann reads everything; Bob only speaks; the two others never read and hold one frame
            // at most.
            let (ann_outbox, mut ann_frames) = mpsc::channel::<Frame>(64);
            let ann = service
                .join(document, 1, &claims, ann_outbox)
                .await
                .unwrap();
            let (bob_outbox, _bob_frames) = mpsc::channel::<Frame>(64);
            service
                .join(document, 4, &claims, bob_outbox)
                .await
                .unwrap();
            let (silent_outbox, _silent_frames) = mpsc::channel::<Frame>(1);
            service
                .join(document, 2, &claims, silent_outbox)
                .await
                .unwrap();
            let (present_outbox, _present_frames) = mpsc::channel::<Frame>(1);
            service
                .join(document, 3, &claims, present_outbox)
                .await
                .unwrap();
            let send = async |connection: u64, client: u64, clock: u64, state: &str| {
                let (reply, answer) = oneshot::channel();
                let frame = encode_awareness(&[Entry {
                    client,
                    clock,
                    state: state.to_owned(),
                }]);
                let update = awareness_of(&frame);
                ann.handle
                    .sender
                    .send(Command::Request {
                        connection,
                        request: Request::Awareness(update),
                        reply,
                    })
                    .await
                    .unwrap();
                answer.await.unwrap()
            };
            // The fourth has a presence, and it fills the queues of the others.
            assert_eq!(
                send(3, 33, 1, r#"{"view":{"tab":"t_0"}}"#).await,
                Reply::Nothing
            );
            // Bob's presence overflows the queue of the silent one, then that of the other.
            assert_eq!(
                send(4, 44, 1, r#"{"view":{"tab":"t_1"}}"#).await,
                Reply::Nothing
            );
            assert_eq!(
                send(4, 44, 2, r#"{"view":{"tab":"t_2"}}"#).await,
                Reply::Nothing
            );
            // Ann was told of each presence, and of the removal of the only one that was left.
            let mut told = Vec::new();
            while let Ok(Frame::Binary(update)) = ann_frames.try_recv() {
                for entry in crate::protocol::decode_awareness(&awareness_of(&update)).unwrap() {
                    told.push((entry.client, entry.state == "null"));
                }
            }
            assert_eq!(told, [(33, false), (44, false), (44, false), (33, true)]);
            // Both are gone from the document.
            assert_eq!(send(2, 22, 1, "{}").await, Reply::Close(4500));
            assert_eq!(send(3, 33, 9, "{}").await, Reply::Close(4500));
            service.abort();
        });
    }
}
