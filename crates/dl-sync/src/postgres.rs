// SPDX-License-Identifier: AGPL-3.0-or-later
//! The store in PostgreSQL, connected as a login role that is a member of `datalab_sync`: it
//! runs only the statements that role is granted (#158, decision 6). One connection carries all
//! statements; each is one transaction (an update is appended, and a compaction is one
//! statement), so nothing interleaves. A lost connection is opened again at the next call.
//!
//! The connection uses TLS with a client certificate when configured (`DL_INTERNAL_TLS`).

use std::pin::Pin;
use std::sync::Arc;
use std::time::Duration;

use futures_util::stream::{self, Stream, StreamExt};
use rustls::pki_types::pem::PemObject;
use rustls::pki_types::{CertificateDer, PrivateKeyDer};
use rustls::{ClientConfig, RootCertStore};
use serde_json::{Value, json};
use tokio::sync::{Mutex, mpsc};
use tokio_postgres::config::SslMode;
use tokio_postgres::error::SqlState;
use tokio_postgres::{AsyncMessage, Client, NoTls};
use tokio_postgres_rustls::MakeRustlsConnect;
use uuid::Uuid;

use crate::config::{DatabaseConfig, TlsFiles};
use crate::store::{
    Answer, CommandApplied, CommandKind, CutVersion, NewVersion, Outcome, PendingCommand,
    RefusedToken, RestoredVersion, Revocation, Session, Store, StoreError, StoredDocument,
    StoredUpdate,
};

/// The channel the API service notifies when a session lost its permission.
pub const REVOKE_CHANNEL: &str = "datalab_sync_revoke";

/// The channel a new `doc_command` row notifies, with the command's id.
pub const COMMAND_CHANNEL: &str = "datalab_sync_command";

type Driver = Pin<Box<dyn Stream<Item = Result<AsyncMessage, tokio_postgres::Error>> + Send>>;

fn failure(error: &tokio_postgres::Error) -> StoreError {
    // The SQLSTATE says what happened; the message of the server may quote a value.
    StoreError(format!(
        "postgresql: {}",
        error.code().map_or("connection", |code| code.code())
    ))
}

fn tls_error(what: &str) -> StoreError {
    StoreError(format!("TLS files: {what}"))
}

/// The TLS client configuration: the installation's authority and the service's certificate.
fn tls_connector(files: &TlsFiles) -> Result<MakeRustlsConnect, StoreError> {
    let provider = Arc::new(rustls::crypto::ring::default_provider());
    let mut roots = RootCertStore::empty();
    for certificate in CertificateDer::pem_file_iter(&files.authority)
        .map_err(|_| tls_error("the authority cannot be read"))?
    {
        let certificate = certificate.map_err(|_| tls_error("the authority is not PEM"))?;
        roots
            .add(certificate)
            .map_err(|_| tls_error("the authority is not a certificate"))?;
    }
    let chain: Vec<CertificateDer<'static>> = CertificateDer::pem_file_iter(&files.certificate)
        .map_err(|_| tls_error("the certificate cannot be read"))?
        .collect::<Result<_, _>>()
        .map_err(|_| tls_error("the certificate is not PEM"))?;
    let key = PrivateKeyDer::from_pem_file(&files.key)
        .map_err(|_| tls_error("the key cannot be read"))?;
    let config = ClientConfig::builder_with_provider(provider)
        .with_safe_default_protocol_versions()
        .map_err(|_| tls_error("no protocol version"))?
        .with_root_certificates(roots)
        .with_client_auth_cert(chain, key)
        .map_err(|_| tls_error("the key does not match the certificate"))?;
    Ok(MakeRustlsConnect::new(config))
}

/// The store in PostgreSQL.
pub struct PgStore {
    config: tokio_postgres::Config,
    tls: Option<MakeRustlsConnect>,
    client: Mutex<Option<Arc<Client>>>,
}

impl PgStore {
    /// A store that connects when first used.
    ///
    /// # Errors
    /// The TLS files cannot be used.
    pub fn new(database: &DatabaseConfig) -> Result<Self, StoreError> {
        let mut config = tokio_postgres::Config::new();
        config
            .host(&database.host)
            .port(database.port)
            .dbname(&database.name)
            .user(&database.user)
            .application_name("dl-sync")
            .connect_timeout(Duration::from_secs(5));
        if let Some(password) = &database.password {
            config.password(password);
        }
        let tls = database.tls.as_ref().map(tls_connector).transpose()?;
        config.ssl_mode(if tls.is_some() {
            SslMode::Require
        } else {
            SslMode::Disable
        });
        Ok(Self {
            config,
            tls,
            client: Mutex::new(None),
        })
    }

    /// A new connection and the stream that drives it.
    async fn open(&self) -> Result<(Client, Driver), StoreError> {
        if let Some(tls) = &self.tls {
            let (client, mut connection) = self
                .config
                .connect(tls.clone())
                .await
                .map_err(|e| failure(&e))?;
            return Ok((
                client,
                Box::pin(stream::poll_fn(move |cx| connection.poll_message(cx))),
            ));
        }
        let (client, mut connection) = self.config.connect(NoTls).await.map_err(|e| failure(&e))?;
        Ok((
            client,
            Box::pin(stream::poll_fn(move |cx| connection.poll_message(cx))),
        ))
    }

    async fn client(&self) -> Result<Arc<Client>, StoreError> {
        let mut held = self.client.lock().await;
        if let Some(client) = held.as_ref().filter(|client| !client.is_closed()) {
            return Ok(client.clone());
        }
        let (client, mut driver) = self.open().await?;
        tokio::spawn(
            async move { while driver.next().await.is_some_and(|message| message.is_ok()) {} },
        );
        let client = Arc::new(client);
        *held = Some(client.clone());
        Ok(client)
    }

    /// Listens to `channel` until the connection ends, handing each notification `parse` accepts
    /// to `forward`. `first` is sent once the listening has begun: what was missed before it is
    /// then read by whoever receives it.
    async fn listen<T: Clone + Send + 'static>(
        &self,
        channel: &'static str,
        forward: &mpsc::Sender<T>,
        parse: fn(&str) -> Option<T>,
        first: Option<T>,
    ) -> Result<(), StoreError> {
        let (client, mut driver) = self.open().await?;
        let sender = forward.clone();
        let reader = tokio::spawn(async move {
            while let Some(Ok(message)) = driver.next().await {
                if let AsyncMessage::Notification(notification) = message
                    && let Some(item) = parse(notification.payload())
                {
                    let _ = sender.send(item).await;
                }
            }
        });
        client
            .batch_execute(&format!("LISTEN {channel}"))
            .await
            .map_err(|e| failure(&e))?;
        if let Some(first) = first {
            let _ = forward.send(first).await;
        }
        // Until the connection ends.
        let _ = reader.await;
        Err(StoreError("the notification connection ended".to_owned()))
    }

    /// A store of its own connection settings, for a task that listens.
    fn listener(&self) -> Self {
        Self {
            config: self.config.clone(),
            tls: self.tls.clone(),
            client: Mutex::new(None),
        }
    }
}

/// `{"session": "<uuid>", "reason": "…"}`, as the API service notifies.
fn parse_revocation(payload: &str) -> Option<Revocation> {
    let value: Value = serde_json::from_str(payload).ok()?;
    Some(Revocation {
        session: Uuid::parse_str(value.get("session")?.as_str()?).ok()?,
        reason: value.get("reason")?.as_str()?.to_owned(),
    })
}

impl Store for PgStore {
    fn signing_keys(&self) -> Answer<'_, Vec<(String, Vec<u8>)>> {
        Box::pin(async move {
            let client = self.client().await?;
            let rows = client
                .query("SELECT kid, public_key FROM token_key", &[])
                .await
                .map_err(|e| failure(&e))?;
            Ok(rows.iter().map(|row| (row.get(0), row.get(1))).collect())
        })
    }

    fn load(&self, document: Uuid) -> Answer<'_, Option<StoredDocument>> {
        Box::pin(async move {
            let client = self.client().await?;
            let id = document.to_string();
            let Some(row) = client
                .query_opt(
                    "SELECT kind, schema_version, snapshot, snapshot_seq FROM document \
                     WHERE id = $1::text::uuid",
                    &[&id],
                )
                .await
                .map_err(|e| failure(&e))?
            else {
                return Ok(None);
            };
            let (kind, version, snapshot, snapshot_seq): (String, i32, Vec<u8>, i64) =
                (row.get(0), row.get(1), row.get(2), row.get(3));
            let updates = client
                .query(
                    "SELECT seq, \"update\", user_id::text FROM doc_update \
                     WHERE document_id = $1::text::uuid AND seq > $2 ORDER BY seq",
                    &[&id, &snapshot_seq],
                )
                .await
                .map_err(|e| failure(&e))?
                .iter()
                .map(|row| StoredUpdate {
                    seq: row.get(0),
                    update: row.get(1),
                    user: row
                        .get::<_, Option<String>>(2)
                        .and_then(|user| Uuid::parse_str(&user).ok()),
                })
                .collect();
            let covered_seq: i64 = client
                .query_one(
                    "SELECT coalesce(max(covered_seq), 0)::bigint FROM doc_version \
                     WHERE document_id = $1::text::uuid",
                    &[&id],
                )
                .await
                .map_err(|e| failure(&e))?
                .get(0);
            Ok(Some(StoredDocument {
                kind,
                schema_version: u32::try_from(version)
                    .map_err(|_| StoreError("schema version".to_owned()))?,
                snapshot,
                snapshot_seq,
                updates,
                covered_seq,
            }))
        })
    }

    fn append<'a>(&'a self, document: Uuid, user: Uuid, update: &'a [u8]) -> Answer<'a, i64> {
        Box::pin(async move {
            let client = self.client().await?;
            let (document, user) = (document.to_string(), user.to_string());
            let row = client
                .query_opt(
                    "INSERT INTO doc_update (document_id, workspace_id, \"update\", user_id) \
                     SELECT id, workspace_id, $2, $3::text::uuid FROM document \
                     WHERE id = $1::text::uuid RETURNING seq",
                    &[&document, &update, &user],
                )
                .await
                .map_err(|e| failure(&e))?;
            row.map(|row| row.get(0))
                .ok_or_else(|| StoreError("the document is gone".to_owned()))
        })
    }

    fn compact<'a>(
        &'a self,
        document: Uuid,
        snapshot: &'a [u8],
        up_to: i64,
        schema_version: u32,
    ) -> Answer<'a, ()> {
        Box::pin(async move {
            let client = self.client().await?;
            let version = i32::try_from(schema_version)
                .map_err(|_| StoreError("schema version".to_owned()))?;
            // One statement, so one transaction: the snapshot and the deletion appear together.
            client
                .execute(
                    "WITH moved AS (UPDATE document SET snapshot = $2, snapshot_seq = $3, \
                     schema_version = $4 WHERE id = $1::text::uuid RETURNING id) \
                     DELETE FROM doc_update WHERE document_id = $1::text::uuid AND seq <= $3",
                    &[&document.to_string(), &snapshot, &up_to, &version],
                )
                .await
                .map_err(|e| failure(&e))?;
            Ok(())
        })
    }

    fn cut_version<'a>(
        &'a self,
        document: Uuid,
        version: &'a NewVersion<'a>,
    ) -> Answer<'a, Option<CutVersion>> {
        Box::pin(async move {
            let client = self.client().await?;
            let document = document.to_string();
            let content = version.materialised;
            let at = i64::try_from(version.at).unwrap_or(i64::MAX);
            // One statement, so one transaction. The number is the next one of the document; the
            // API service numbers its own versions the same way, and the one that loses the race
            // on the unique index starts again.
            for _ in 0..3 {
                let result = client
                    .query_opt(
                        "WITH last AS (SELECT coalesce(max(covered_seq), 0) AS seq, \
                         coalesce(max(number), 0) AS number FROM doc_version \
                         WHERE document_id = $1::text::uuid) \
                         INSERT INTO doc_version (id, document_id, workspace_id, number, state, \
                         materialised, covered_seq, authors, kind, at) \
                         SELECT $6::text::uuid, d.id, d.workspace_id, last.number + 1, $2, \
                         $3, $4, \
                         coalesce((SELECT array_agg(DISTINCT u.user_id ORDER BY u.user_id) \
                         FROM doc_update u WHERE u.document_id = d.id AND u.seq > last.seq \
                         AND u.seq <= $4 AND u.user_id IS NOT NULL), '{}'), \
                         'automatic', to_timestamp($5::bigint::double precision) \
                         FROM document d, last WHERE d.id = $1::text::uuid AND $4 > last.seq \
                         RETURNING number",
                        &[
                            &document,
                            &version.state,
                            &content,
                            &version.up_to,
                            &at,
                            &Uuid::new_v4().to_string(),
                        ],
                    )
                    .await;
                match result {
                    Ok(row) => return Ok(row.map(|row| CutVersion { number: row.get(0) })),
                    Err(error) if error.code() == Some(&SqlState::UNIQUE_VIOLATION) => {}
                    Err(error) => return Err(failure(&error)),
                }
            }
            Err(StoreError("the version numbers collide".to_owned()))
        })
    }

    fn open_session<'a>(&'a self, session: &'a Session) -> Answer<'a, ()> {
        Box::pin(async move {
            let client = self.client().await?;
            let opened = i64::try_from(session.opened_at).unwrap_or(i64::MAX);
            client
                .execute(
                    "INSERT INTO doc_session (id, document_id, user_id, access, opened_at) \
                     VALUES ($1::text::uuid, $2::text::uuid, $3::text::uuid, $4, to_timestamp($5::bigint::double precision))",
                    &[
                        &session.id.to_string(),
                        &session.document.to_string(),
                        &session.user.to_string(),
                        &session.access.as_str(),
                        &opened,
                    ],
                )
                .await
                .map_err(|e| failure(&e))?;
            Ok(())
        })
    }

    fn close_session(&self, session: Uuid) -> Answer<'_, ()> {
        Box::pin(async move {
            let client = self.client().await?;
            client
                .execute(
                    "DELETE FROM doc_session WHERE id = $1::text::uuid",
                    &[&session.to_string()],
                )
                .await
                .map_err(|e| failure(&e))?;
            Ok(())
        })
    }

    fn clear_sessions(&self, before: u64) -> Answer<'_, ()> {
        Box::pin(async move {
            let client = self.client().await?;
            let before = i64::try_from(before).unwrap_or(i64::MAX);
            client
                .execute("DELETE FROM doc_session WHERE opened_at < to_timestamp($1::bigint::double precision)", &[&before])
                .await
                .map_err(|e| failure(&e))?;
            Ok(())
        })
    }

    fn record_refusal<'a>(&'a self, refusal: &'a RefusedToken) -> Answer<'a, ()> {
        Box::pin(async move {
            let client = self.client().await?;
            let mut details =
                json!({ "reason": refusal.reason, "document_id": refusal.document.to_string() });
            if let Some(user) = refusal.user {
                details["user_id"] = json!(user.to_string());
            }
            client
                .execute(
                    "INSERT INTO audit_inbox (id, event, details) \
                     VALUES ($1::text::uuid, 'document.token_refused', $2::text::jsonb)",
                    &[&Uuid::new_v4().to_string(), &details.to_string()],
                )
                .await
                .map_err(|e| failure(&e))?;
            Ok(())
        })
    }

    fn ping(&self) -> Answer<'_, ()> {
        Box::pin(async move {
            let client = self.client().await?;
            client
                .simple_query("SELECT 1")
                .await
                .map_err(|e| failure(&e))?;
            Ok(())
        })
    }

    fn revocations(&self) -> mpsc::Receiver<Revocation> {
        let (sender, receiver) = mpsc::channel(256);
        let store = self.listener();
        tokio::spawn(async move {
            // The API service repeats a notification the listener missed, so losing the
            // connection for a moment loses nothing for good.
            loop {
                let _ = store
                    .listen(REVOKE_CHANNEL, &sender, parse_revocation, None)
                    .await;
                if sender.is_closed() {
                    return;
                }
                tokio::time::sleep(Duration::from_secs(1)).await;
            }
        });
        receiver
    }

    fn commands(&self) -> mpsc::Receiver<()> {
        let (sender, receiver) = mpsc::channel(64);
        let store = self.listener();
        tokio::spawn(async move {
            // A notification lost with the connection is read from the table at the next
            // wake-up: the first one comes as soon as the listening has begun.
            loop {
                let _ = store
                    .listen(COMMAND_CHANNEL, &sender, |_| Some(()), Some(()))
                    .await;
                if sender.is_closed() {
                    return;
                }
                tokio::time::sleep(Duration::from_secs(1)).await;
            }
        });
        receiver
    }

    fn pending_commands(&self) -> Answer<'_, Vec<PendingCommand>> {
        Box::pin(async move {
            let client = self.client().await?;
            let rows = client
                .query(
                    "SELECT id::text, document_id::text, kind, version_number, \
                     requested_by::text, applied_seq, result_version FROM doc_command \
                     WHERE status = 'pending' ORDER BY created_at, id",
                    &[],
                )
                .await
                .map_err(|e| failure(&e))?;
            let uuid = |text: String| {
                Uuid::parse_str(&text).map_err(|_| StoreError("a command's id".to_owned()))
            };
            rows.iter()
                .map(|row| {
                    Ok(PendingCommand {
                        id: uuid(row.get(0))?,
                        document: uuid(row.get(1))?,
                        kind: CommandKind::parse(row.get::<_, &str>(2))
                            .ok_or_else(|| StoreError("a command's kind".to_owned()))?,
                        version: row.get(3),
                        requested_by: row
                            .get::<_, Option<String>>(4)
                            .and_then(|user| Uuid::parse_str(&user).ok()),
                        applied_seq: row.get(5),
                        result_version: row.get(6),
                    })
                })
                .collect()
        })
    }

    fn version_content(&self, document: Uuid, number: i32) -> Answer<'_, Option<Vec<u8>>> {
        Box::pin(async move {
            let client = self.client().await?;
            let row = client
                .query_opt(
                    "SELECT materialised FROM doc_version \
                     WHERE document_id = $1::text::uuid AND number = $2",
                    &[&document.to_string(), &number],
                )
                .await
                .map_err(|e| failure(&e))?;
            Ok(row.map(|row| row.get(0)))
        })
    }

    fn apply_command<'a>(
        &'a self,
        command: &'a PendingCommand,
        update: &'a [u8],
        version: &'a RestoredVersion<'a>,
    ) -> Answer<'a, CommandApplied> {
        Box::pin(async move {
            let client = self.client().await?;
            let user = command.requested_by.map(|user| user.to_string());
            let at = i64::try_from(version.at).unwrap_or(i64::MAX);
            // One statement, so one transaction: the update, the version that records the draft
            // after it and the mark on the command appear together, and a command that has its
            // sequence number stores nothing again. The number is the next one of the document;
            // a writer that took it meanwhile makes the statement fail on the unique index, and
            // it starts again.
            for _ in 0..3 {
                let result = client
                    .query_one(
                        "WITH cmd AS (SELECT id, applied_seq, result_version FROM doc_command \
                         WHERE id = $1::text::uuid AND status = 'pending' FOR UPDATE), \
                         ins AS (INSERT INTO doc_update (document_id, workspace_id, \"update\", \
                         user_id) SELECT d.id, d.workspace_id, $3, $4::text::uuid \
                         FROM document d, cmd WHERE d.id = $2::text::uuid \
                         AND cmd.applied_seq IS NULL RETURNING seq), \
                         ver AS (INSERT INTO doc_version (id, document_id, workspace_id, number, \
                         state, materialised, covered_seq, authors, kind, at) \
                         SELECT $5::text::uuid, d.id, d.workspace_id, \
                         (SELECT coalesce(max(number), 0) + 1 FROM doc_version \
                         WHERE document_id = d.id), $6, $7, ins.seq, \
                         coalesce((SELECT array_agg(DISTINCT w.user_id ORDER BY w.user_id) \
                         FROM (SELECT u.user_id FROM doc_update u WHERE u.document_id = d.id \
                         AND u.seq > (SELECT coalesce(max(covered_seq), 0) FROM doc_version \
                         WHERE document_id = d.id) AND u.seq <= ins.seq \
                         UNION SELECT $4::text::uuid) w WHERE w.user_id IS NOT NULL), '{}'), \
                         'automatic', to_timestamp($8::bigint::double precision) \
                         FROM document d, ins WHERE d.id = $2::text::uuid RETURNING number), \
                         mark AS (UPDATE doc_command SET applied_seq = ins.seq, \
                         result_version = ver.number FROM ins, ver \
                         WHERE doc_command.id = $1::text::uuid RETURNING applied_seq, \
                         result_version) \
                         SELECT coalesce((SELECT applied_seq FROM mark), \
                         (SELECT applied_seq FROM cmd)), \
                         coalesce((SELECT result_version FROM mark), \
                         (SELECT result_version FROM cmd))",
                        &[
                            &command.id.to_string(),
                            &command.document.to_string(),
                            &update,
                            &user,
                            &Uuid::new_v4().to_string(),
                            &version.state,
                            &version.materialised,
                            &at,
                        ],
                    )
                    .await;
                match result {
                    Ok(row) => {
                        return match (row.get::<_, Option<i64>>(0), row.get::<_, Option<i32>>(1)) {
                            (Some(seq), Some(version)) => Ok(CommandApplied { seq, version }),
                            _ => Err(StoreError("an unknown command or document".to_owned())),
                        };
                    }
                    Err(error) if error.code() == Some(&SqlState::UNIQUE_VIOLATION) => {}
                    Err(error) => return Err(failure(&error)),
                }
            }
            Err(StoreError("the version numbers collide".to_owned()))
        })
    }

    fn finish_command<'a>(&'a self, command: Uuid, outcome: &'a Outcome) -> Answer<'a, ()> {
        Box::pin(async move {
            let client = self.client().await?;
            let id = command.to_string();
            let result = match outcome {
                Outcome::Done(number) => {
                    client
                        .execute(
                            "UPDATE doc_command SET status = 'done', result_version = $2, \
                             handled_at = now() WHERE id = $1::text::uuid AND status = 'pending'",
                            &[&id, number],
                        )
                        .await
                }
                Outcome::Failed(reason) => {
                    client
                        .execute(
                            "UPDATE doc_command SET status = 'failed', reason = $2, \
                             handled_at = now() WHERE id = $1::text::uuid AND status = 'pending'",
                            &[&id, reason],
                        )
                        .await
                }
            };
            result.map_err(|e| failure(&e))?;
            Ok(())
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_notification_is_read_only_when_it_is_what_the_api_service_sends_fr_ws_030() {
        let id = Uuid::new_v4();
        let good = format!(r#"{{"session":"{id}","reason":"permission_lost"}}"#);
        assert_eq!(
            parse_revocation(&good),
            Some(Revocation {
                session: id,
                reason: "permission_lost".to_owned()
            })
        );
        for bad in [
            "",
            "{",
            "[]",
            r#"{"session":"x","reason":"r"}"#,
            r#"{"session":3,"reason":"r"}"#,
            &format!(r#"{{"session":"{id}"}}"#),
        ] {
            assert_eq!(parse_revocation(bad), None, "{bad}");
        }
    }
}
