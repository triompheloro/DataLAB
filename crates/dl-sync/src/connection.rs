// SPDX-License-Identifier: AGPL-3.0-or-later
//! One WebSocket connection (realtime.md, "Common rules" and "Document sync"): authentication,
//! the session, the frames in and out, the limits, the heartbeat, the token's expiry and its
//! renewal, and the end of the connection with its close code. The document's own state is in
//! `actor`.

use std::sync::Arc;
use std::time::Duration;

use serde_json::{Value, json};
use tokio::sync::{mpsc, oneshot};
use tokio::time::{Instant, interval_at, sleep, sleep_until, timeout};
use uuid::Uuid;

use crate::actor::{self, Command, Reply, Request};
use crate::clock::Clock;
use crate::limits::TokenBucket;
use crate::protocol::{self, Frame, Message, Sync};
use crate::service::{ActorHandle, Inbound, Io, Outbound, Service};
use crate::store::Session;
use crate::token::Claims;

/// Why the service ends a connection: the close code and a short reason that holds no data.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct Close {
    pub(crate) code: u16,
    pub(crate) reason: &'static str,
}

impl Close {
    pub(crate) fn new(code: u16) -> Self {
        let reason = match code {
            1001 => "going away",
            4400 => "malformed",
            4401 => "unauthenticated or expired",
            4403 => "permission lost",
            4404 => "unknown document",
            4409 => "schema violation",
            4413 => "message too large",
            4429 => "rate limit",
            _ => "server fault",
        };
        Self { code, reason }
    }

    pub(crate) fn fault() -> Self {
        Self::new(4500)
    }
}

/// How a session is told to end by the service.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Ending {
    /// The permission was lost.
    Revoked,
    /// The service stops.
    Shutdown,
}

/// What ends a connection.
enum End {
    /// The service closes it.
    Close(Close),
    /// The client is gone: nothing to say.
    Gone,
}

impl From<Close> for End {
    fn from(close: Close) -> Self {
        Self::Close(close)
    }
}

#[derive(Default)]
struct State {
    session: Option<Uuid>,
    joined: Option<(ActorHandle, u64)>,
    user: Option<Uuid>,
}

/// Serves a connection to `document` until it ends, then cleans up after it.
pub(crate) async fn serve(service: &Arc<Service>, document: Uuid, mut io: Io) {
    service.metrics.connection(1);
    let mut state = State::default();
    let outcome = run(service, document, &mut io, &mut state).await;
    if let Some(session) = state.session {
        service
            .sessions
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
            .remove(&session);
        if let Err(error) = service.store.close_session(session).await {
            service.logger.error(
                "a session cannot be closed",
                &[("error", error.to_string())],
            );
        }
    }
    if let Some((handle, connection)) = state.joined {
        let _ = handle.sender.send(Command::Leave { connection }).await;
    }
    if let Err(End::Close(close)) = outcome {
        service.metrics.refusal(close.code);
        let mut fields = vec![("code", close.code.to_string())];
        if let Some(user) = state.user {
            fields.push(("user_id", user.to_string()));
        }
        service
            .logger
            .info("connection closed by the service", &fields);
        // A client that does not read does not get to hold the connection for its close either.
        let _ = timeout(
            Duration::from_secs(1),
            io.outbound.send(Outbound::Close(close.code, close.reason)),
        )
        .await;
    }
    service.metrics.connection(-1);
}

/// Queues a message for the client without waiting: a client that does not read lets its queue
/// fill, and is closed with 4500 instead of holding the connection (and its session) forever.
fn send(io: &Io, message: Outbound) -> Result<(), End> {
    io.outbound.try_send(message).map_err(|error| match error {
        mpsc::error::TrySendError::Full(_) => End::Close(Close::fault()),
        mpsc::error::TrySendError::Closed(_) => End::Gone,
    })
}

fn parse_auth(message: Inbound, limit: usize) -> Result<(String, Option<u64>), Close> {
    let Inbound::Text(text) = message else {
        return Err(Close::new(4400));
    };
    if text.len() > limit {
        return Err(Close::new(4413));
    }
    let Ok(Value::Object(fields)) = serde_json::from_str::<Value>(&text) else {
        return Err(Close::new(4400));
    };
    let client_schema = match fields.get("client_schema") {
        None => None,
        Some(version) => Some(version.as_u64().ok_or(Close::new(4400))?),
    };
    match (
        fields.get("type").and_then(Value::as_str),
        fields.get("token").and_then(Value::as_str),
    ) {
        (Some("auth"), Some(token)) => Ok((token.to_owned(), client_schema)),
        _ => Err(Close::new(4400)),
    }
}

/// An authenticated connection that joined its document.
struct Live {
    claims: Claims,
    connection: u64,
    handle: ActorHandle,
    outbox: mpsc::Receiver<actor::Frame>,
    ending: oneshot::Receiver<Ending>,
}

async fn run(
    service: &Arc<Service>,
    document: Uuid,
    io: &mut Io,
    state: &mut State,
) -> Result<(), End> {
    let live = open(service, document, io, state).await?;
    exchange(service, document, io, live).await
}

/// Authenticates, records the session, joins the document and sends `ready` and the first
/// frames of the synchronisation.
async fn open(
    service: &Arc<Service>,
    document: Uuid,
    io: &mut Io,
    state: &mut State,
) -> Result<Live, End> {
    let limits = &service.limits;
    // The first message is `auth`, within the time allowed.
    let first = match timeout(Duration::from_secs(limits.auth_seconds), io.inbound.recv()).await {
        Err(_) => return Err(Close::new(4401).into()),
        Ok(None) => return Err(End::Gone),
        Ok(Some(first)) => first,
    };
    let (token, client_schema) = parse_auth(first, limits.text_bytes)?;
    let claims = service.authenticate(&token, document, None).await?;
    state.user = Some(claims.user);

    // The session is known before it is recorded: the notification a row causes finds it.
    let session = Uuid::new_v4();
    let (ending_tx, ending) = oneshot::channel();
    service
        .sessions
        .lock()
        .unwrap_or_else(std::sync::PoisonError::into_inner)
        .insert(session, ending_tx);
    state.session = Some(session);
    let opened = Session {
        id: session,
        document,
        user: claims.user,
        access: claims.access,
        opened_at: service.clock.unix_seconds(),
    };
    if let Err(error) = service.store.open_session(&opened).await {
        service.logger.error(
            "a session cannot be recorded",
            &[("error", error.to_string())],
        );
        return Err(Close::fault().into());
    }

    let connection = service.next_connection_id();
    let (outbox_tx, outbox) = mpsc::channel::<actor::Frame>(256);
    let joined = service
        .join(document, connection, &claims, outbox_tx)
        .await?;
    let handle = joined.handle.clone();
    state.joined = Some((joined.handle, connection));
    let ready = json!({
        "type": "ready",
        "schema_version": joined.schema_version,
        "access": claims.access.as_str(),
        "server_time": service.clock.unix_seconds(),
    });
    send(io, Outbound::Text(ready.to_string()))?;
    if client_schema.is_some_and(|version| version < u64::from(joined.schema_version)) {
        let migrate = json!({"type": "migrate", "schema_version": joined.schema_version});
        send(io, Outbound::Text(migrate.to_string()))?;
    }
    for frame in joined.initial {
        send(io, Outbound::Binary(frame))?;
    }
    service.logger.info(
        "connection opened",
        &[
            ("user_id", claims.user.to_string()),
            ("document_id", document.to_string()),
            ("access", claims.access.as_str().to_owned()),
        ],
    );
    Ok(Live {
        claims,
        connection,
        handle,
        outbox,
        ending,
    })
}

/// The messages in both directions, the heartbeat and the token's expiry, until the connection
/// ends.
async fn exchange(
    service: &Arc<Service>,
    document: Uuid,
    io: &mut Io,
    mut live: Live,
) -> Result<(), End> {
    let limits = &service.limits;
    let now = Instant::now();
    let mut bucket = TokenBucket::new(limits.frames_per_second, limits.frame_burst, now);
    let mut expiry = Box::pin(sleep(until(live.claims.expires, service.clock.as_ref())));
    let ping_every = Duration::from_secs(limits.ping_seconds);
    let mut ping = interval_at(now + ping_every, ping_every);
    let mut last_seen = now;
    loop {
        tokio::select! {
            message = io.inbound.recv() => {
                let Some(message) = message else { return Err(End::Gone) };
                last_seen = Instant::now();
                match message {
                    // A ping or a pong is a sign of life and counts against the rate like any frame.
                    Inbound::Alive => {
                        if !bucket.allow(last_seen) {
                            return Err(Close::new(4429).into());
                        }
                    }
                    Inbound::Text(text) => {
                        if !bucket.allow(last_seen) {
                            return Err(Close::new(4429).into());
                        }
                        live.claims = control(service, document, &live.claims, &text, limits.text_bytes).await?;
                        expiry.as_mut().reset(Instant::now() + until(live.claims.expires, service.clock.as_ref()));
                    }
                    Inbound::Binary(frame) => {
                        if frame.len() > limits.message_bytes {
                            return Err(Close::new(4413).into());
                        }
                        if !bucket.allow(last_seen) {
                            return Err(Close::new(4429).into());
                        }
                        binary(io, &live.handle, live.connection, &frame).await?;
                    }
                }
            }
            frame = live.outbox.recv() => {
                // The document dropped this connection: unloaded after a fault, or too slow.
                let Some(frame) = frame else { return Err(Close::fault().into()) };
                send(io, match frame {
                    actor::Frame::Binary(bytes) => Outbound::Binary(bytes),
                    actor::Frame::Text(text) => Outbound::Text(text),
                })?;
            }
            ending = &mut live.ending => {
                if ending == Ok(Ending::Revoked) {
                    let revoked = json!({"type": "revoked", "reason": "permission_lost"});
                    send(io, Outbound::Text(revoked.to_string()))?;
                    return Err(Close::new(4403).into());
                }
                return Err(Close::new(1001).into());
            }
            () = &mut expiry => return Err(Close::new(4401).into()),
            _ = ping.tick() => send(io, Outbound::Ping)?,
            () = sleep_until(last_seen + Duration::from_secs(limits.silence_seconds)) => {
                return Err(Close::new(1001).into());
            }
        }
    }
}

/// The time left until second `expires` begins, to the millisecond, rounded down: the connection
/// ends at or before the token's expiry, never after.
fn until(expires: u64, clock: &dyn Clock) -> Duration {
    Duration::from_millis(
        expires
            .saturating_mul(1000)
            .saturating_sub(clock.unix_millis()),
    )
}

/// A control message after `auth`: only `refresh`, with a token for the same user, document and
/// access. The new claims.
async fn control(
    service: &Arc<Service>,
    document: Uuid,
    current: &Claims,
    text: &str,
    limit: usize,
) -> Result<Claims, Close> {
    if text.len() > limit {
        return Err(Close::new(4413));
    }
    let Ok(Value::Object(fields)) = serde_json::from_str::<Value>(text) else {
        return Err(Close::new(4400));
    };
    let (Some("refresh"), Some(token)) = (
        fields.get("type").and_then(Value::as_str),
        fields.get("token").and_then(Value::as_str),
    ) else {
        return Err(Close::new(4400));
    };
    let fresh = service
        .authenticate(token, document, Some(current.user))
        .await?;
    if fresh.user != current.user || fresh.access != current.access {
        service
            .refuse(
                crate::token::Refusal::Permission,
                document,
                Some(current.user),
            )
            .await;
        return Err(Close::new(4403));
    }
    Ok(fresh)
}

async fn binary(io: &Io, handle: &ActorHandle, connection: u64, frame: &[u8]) -> Result<(), End> {
    let Ok(Frame { channel, message }) = protocol::decode(frame) else {
        return Err(Close::new(4400).into());
    };
    // Block channels come with the sheet editor (#158, decision 9).
    if channel != 0 {
        return Err(Close::new(4400).into());
    }
    let request = match message {
        Message::Sync(Sync::Step1(vector)) => Request::Step1(vector.to_vec()),
        Message::Sync(Sync::Step2(update) | Sync::Update(update)) => {
            Request::Update(update.to_vec())
        }
        Message::Awareness(update) => Request::Awareness(update.to_vec()),
    };
    let (reply, answer) = oneshot::channel();
    if handle
        .sender
        .send(Command::Request {
            connection,
            request,
            reply,
        })
        .await
        .is_err()
    {
        return Err(Close::fault().into());
    }
    match answer.await.unwrap_or(Reply::Close(4500)) {
        Reply::Nothing => Ok(()),
        Reply::Frame(frame) => send(io, Outbound::Binary(frame)),
        Reply::Ack(seq) => send(
            io,
            Outbound::Text(json!({"type": "ack", "seq": seq}).to_string()),
        ),
        Reply::Reject {
            reason,
            path,
            close,
        } => {
            send(
                io,
                Outbound::Text(
                    json!({"type": "reject", "reason": reason, "path": path}).to_string(),
                ),
            )?;
            Err(Close::new(close).into())
        }
        Reply::Close(code) => Err(Close::new(code).into()),
    }
}
