// SPDX-License-Identifier: AGPL-3.0-or-later
//! The service on a real PostgreSQL, as the role `datalab_sync` (WP-M1-20, acceptance criteria 2,
//! 5 and 8; #158, decisions 1 to 6; NFR-REL-001, FR-WS-030, T-API-08). The cluster is started
//! from the installed binaries and migrated with the project's command (see `cluster`).
#![allow(clippy::unwrap_used, clippy::expect_used)] // helpers of tests may panic

mod cluster;
mod common;

use std::sync::Arc;
use std::time::Duration;

use cluster::{TestDatabase, cluster};
use common::{Editor, KID, KINDS, START, Wire, signing_key, token};
use dl_sync::clock::ManualClock;
use dl_sync::config::Limits;
use dl_sync::log::Logger;
use dl_sync::postgres::PgStore;
use dl_sync::service::{Service, Settings};
use dl_sync::store::{
    CommandKind, NewVersion, Outcome, PendingCommand, RefusedToken, RestoredVersion, Session, Store,
};
use dl_sync::token::Access;
use uuid::Uuid;

fn store(database: &TestDatabase) -> PgStore {
    PgStore::new(&database.config()).unwrap()
}

async fn with_key(database: &TestDatabase) {
    let admin = database.admin().await;
    let key = signing_key().verifying_key().to_bytes().to_vec();
    admin
        .execute(
            "INSERT INTO token_key (kid, public_key) VALUES ($1, $2)",
            &[&KID, &key],
        )
        .await
        .unwrap();
}

async fn service(database: &TestDatabase, limits: Limits) -> (Arc<Service>, Arc<ManualClock>) {
    service_at(database, limits, START).await
}

/// A service whose clock reads `start`: the start-up clear removes the sessions opened before it.
async fn service_at(
    database: &TestDatabase,
    limits: Limits,
    start: u64,
) -> (Arc<Service>, Arc<ManualClock>) {
    let clock = Arc::new(ManualClock::new(start));
    let logger = Logger::new(clock.clone(), Box::new(|_| {}));
    let service = Service::start(
        Settings {
            hostname: common::HOSTNAME.to_owned(),
            limits,
            kinds: KINDS,
        },
        Arc::new(store(database)),
        clock.clone(),
        logger,
    )
    .await;
    (service, clock)
}

async fn editor(
    service: &Arc<Service>,
    database: &TestDatabase,
    access: &str,
    client: u64,
) -> Editor {
    let mut editor = Editor::new(Wire::open(service, database.document), client);
    editor
        .wire
        .send_auth(&token(database.user, database.document, access));
    editor.handshake().await;
    editor
}

#[tokio::test]
async fn documents_updates_and_compaction_round_trip_nfr_rel_001() {
    let database = cluster().database();
    let store = store(&database);
    let loaded = store.load(database.document).await.unwrap().unwrap();
    assert_eq!(
        (
            loaded.kind.as_str(),
            loaded.schema_version,
            loaded.snapshot_seq
        ),
        ("scratch", 2, 0)
    );
    assert_eq!(loaded.updates, []);
    assert_eq!(store.load(Uuid::new_v4()).await.unwrap(), None);

    let first = store
        .append(database.document, database.user, b"one")
        .await
        .unwrap();
    let second = store
        .append(database.document, database.user, b"two")
        .await
        .unwrap();
    let third = store
        .append(database.document, database.user, b"three")
        .await
        .unwrap();
    assert!(first < second && second < third);
    let loaded = store.load(database.document).await.unwrap().unwrap();
    let held: Vec<(i64, &[u8])> = loaded
        .updates
        .iter()
        .map(|stored| (stored.seq, stored.update.as_slice()))
        .collect();
    assert_eq!(
        held,
        [(first, &b"one"[..]), (second, b"two"), (third, b"three")]
    );

    // A compaction up to the second update keeps the third, and the snapshot stands for the others.
    store
        .compact(database.document, b"folded", second, 3)
        .await
        .unwrap();
    let loaded = store.load(database.document).await.unwrap().unwrap();
    assert_eq!(loaded.snapshot, b"folded");
    assert_eq!((loaded.snapshot_seq, loaded.schema_version), (second, 3));
    assert_eq!(loaded.updates.len(), 1);
    assert_eq!(loaded.updates[0].seq, third);
    // The update row carries the document's workspace and the user.
    let admin = database.admin().await;
    let row = admin
        .query_one(
            "SELECT workspace_id::text, user_id::text FROM doc_update",
            &[],
        )
        .await
        .unwrap();
    assert_eq!(row.get::<_, String>(0), database.workspace.to_string());
    assert_eq!(row.get::<_, String>(1), database.user.to_string());

    // A document that is gone cannot receive updates.
    assert!(
        store
            .append(Uuid::new_v4(), database.user, b"x")
            .await
            .is_err()
    );
}

#[tokio::test]
async fn keys_sessions_and_refusals_are_read_and_written_as_the_sync_role_fr_ws_030() {
    let database = cluster().database();
    with_key(&database).await;
    let store = store(&database);
    let keys = store.signing_keys().await.unwrap();
    assert_eq!(keys.len(), 1);
    assert_eq!(keys[0].0, KID);
    assert_eq!(keys[0].1, signing_key().verifying_key().to_bytes());

    let session = Session {
        id: Uuid::new_v4(),
        document: database.document,
        user: database.user,
        access: Access::Write,
        opened_at: START,
    };
    store.open_session(&session).await.unwrap();
    let admin = database.admin().await;
    let row = admin
        .query_one(
            "SELECT access, extract(epoch FROM opened_at)::bigint FROM doc_session WHERE id = $1::text::uuid",
            &[&session.id.to_string()],
        )
        .await
        .unwrap();
    assert_eq!(row.get::<_, String>(0), "write");
    assert_eq!(row.get::<_, i64>(1), i64::try_from(START).unwrap());
    // Sessions of an earlier run go; a session opened since stays.
    let newer = Session {
        id: Uuid::new_v4(),
        opened_at: START + 100,
        ..session.clone()
    };
    store.open_session(&newer).await.unwrap();
    store.clear_sessions(START + 50).await.unwrap();
    let ids: Vec<String> = admin
        .query("SELECT id::text FROM doc_session", &[])
        .await
        .unwrap()
        .iter()
        .map(|row| row.get(0))
        .collect();
    assert_eq!(ids, [newer.id.to_string()]);
    store.close_session(newer.id).await.unwrap();
    assert_eq!(
        admin
            .query("SELECT id FROM doc_session", &[])
            .await
            .unwrap()
            .len(),
        0
    );

    // A refusal is an inbox row that the API service drains into the audit chain.
    store
        .record_refusal(&RefusedToken {
            reason: "signature",
            document: database.document,
            user: Some(database.user),
        })
        .await
        .unwrap();
    store
        .record_refusal(&RefusedToken {
            reason: "malformed",
            document: database.document,
            user: None,
        })
        .await
        .unwrap();
    let rows = admin
        .query(
            "SELECT event, details::text FROM audit_inbox ORDER BY at, id",
            &[],
        )
        .await
        .unwrap();
    assert_eq!(rows.len(), 2);
    let mut details: Vec<serde_json::Value> = rows
        .iter()
        .map(|row| {
            assert_eq!(row.get::<_, String>(0), "document.token_refused");
            serde_json::from_str(&row.get::<_, String>(1)).unwrap()
        })
        .collect();
    details.sort_by_key(|value| value["reason"].as_str().unwrap().to_owned());
    assert_eq!(details[0]["reason"], "malformed");
    assert!(details[0].get("user_id").is_none());
    assert_eq!(details[1]["user_id"], database.user.to_string());
    assert_eq!(details[1]["document_id"], database.document.to_string());
    store.ping().await.unwrap();
}

#[tokio::test]
async fn the_sync_role_has_exactly_the_grants_of_decision_6_t_api_08() {
    let database = cluster().database();
    let (client, connection) = tokio_postgres::Config::new()
        .host("127.0.0.1")
        .port(database.port)
        .user(cluster::SYNC_LOGIN)
        .dbname(&database.name)
        .connect(tokio_postgres::NoTls)
        .await
        .unwrap();
    tokio::spawn(connection);
    for forbidden in [
        "UPDATE document SET kind = 'sheet'",
        "UPDATE document SET workspace_id = workspace_id",
        "DELETE FROM document",
        "INSERT INTO token_key (kid, public_key) VALUES ('x', '\\x00')",
        "DELETE FROM token_key",
        "SELECT * FROM audit_inbox",
        "DELETE FROM audit_inbox",
        "SELECT * FROM \"user\"",
        "SELECT * FROM object",
        "UPDATE doc_update SET \"update\" = ''",
        "TRUNCATE doc_update",
        "UPDATE doc_version SET name = 'x'",
        "DELETE FROM doc_version",
        // A command is answered, never written or rewritten (WP-M1-41).
        "UPDATE doc_command SET kind = 'discard'",
        "UPDATE doc_command SET version_number = 2",
        "DELETE FROM doc_command",
        "INSERT INTO doc_command (id, document_id, workspace_id, kind, version_number) \
         SELECT gen_random_uuid(), id, workspace_id, 'restore', 1 FROM document",
    ] {
        let error = client.batch_execute(forbidden).await.unwrap_err();
        assert_eq!(
            error.code().map(tokio_postgres::error::SqlState::code),
            Some("42501"),
            "{forbidden}"
        );
    }
    // What it is granted.
    client
        .batch_execute("UPDATE document SET snapshot_seq = snapshot_seq")
        .await
        .unwrap();
    client
        .batch_execute("SELECT * FROM token_key")
        .await
        .unwrap();
}

#[tokio::test]
async fn the_store_connects_again_after_its_connection_is_cut_nfr_rel_001() {
    let database = cluster().database();
    let store = store(&database);
    store.ping().await.unwrap();
    let admin = database.admin().await;
    admin
        .execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name = 'dl-sync' AND datname = current_database()",
            &[],
        )
        .await
        .unwrap();
    tokio::time::sleep(Duration::from_millis(300)).await;
    store.ping().await.unwrap();
    // A database that does not answer is an error, not a hang.
    let mut config = database.config();
    config.port = 1;
    let unreachable = PgStore::new(&config).unwrap();
    assert!(unreachable.ping().await.is_err());
    assert!(unreachable.signing_keys().await.is_err());
}

#[tokio::test]
async fn revocations_arrive_from_the_notification_channel_and_survive_a_lost_connection_fr_ws_030()
{
    let database = cluster().database();
    let store = store(&database);
    let mut revocations = store.revocations();
    let admin = database.admin().await;
    let notify = |payload: String| {
        let admin = &admin;
        async move {
            admin
                .execute("SELECT pg_notify('datalab_sync_revoke', $1)", &[&payload])
                .await
                .unwrap();
        }
    };
    // The listener needs a moment to subscribe.
    let session = Uuid::new_v4();
    let payload = format!(r#"{{"session":"{session}","reason":"permission_lost"}}"#);
    let mut received = None;
    for _ in 0..50 {
        notify("not a notification".to_owned()).await;
        notify(payload.clone()).await;
        if let Ok(Some(revocation)) =
            tokio::time::timeout(Duration::from_millis(100), revocations.recv()).await
        {
            received = Some(revocation);
            break;
        }
    }
    let revocation = received.expect("a revocation arrives");
    assert_eq!(revocation.session, session);
    assert_eq!(revocation.reason, "permission_lost");

    // The listener's connection is cut: it connects again and the next notification arrives.
    while revocations.try_recv().is_ok() {}
    admin
        .execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity \
             WHERE application_name = 'dl-sync' AND query LIKE 'LISTEN%' AND datname = current_database()",
            &[],
        )
        .await
        .unwrap();
    let mut again = None;
    for _ in 0..100 {
        notify(payload.clone()).await;
        if let Ok(Some(revocation)) =
            tokio::time::timeout(Duration::from_millis(100), revocations.recv()).await
        {
            again = Some(revocation);
            break;
        }
    }
    assert_eq!(again.expect("it listens again").session, session);
}

#[tokio::test]
async fn the_service_keeps_every_acknowledged_update_across_a_restart_nfr_rel_001() {
    let database = cluster().database();
    with_key(&database).await;
    let (first, _) = service(&database, Limits::default()).await;
    let mut ann = editor(&first, &database, "write", 11).await;
    ann.add_item("i_aaaaaa", "one");
    let one = ann.acked().await;
    ann.add_item("i_bbbbbb", "two");
    let two = ann.acked().await;
    assert!(two > one);
    // The session is a row while the connection lives.
    let admin = database.admin().await;
    let sessions = admin
        .query_one("SELECT count(*) FROM doc_session", &[])
        .await
        .unwrap();
    assert_eq!(sessions.get::<_, i64>(0), 1);
    // The service is killed with its client connected: nothing is flushed.
    first.abort();
    drop(ann);
    // A later start, as a restart is: the second service clears what was opened before it. (With
    // the same second the clear removes nothing, and the test would depend on the dead
    // connection's own late deletion winning the race with the count below.)
    let (second, _) = service_at(&database, Limits::default(), START + 60).await;
    let sessions = admin
        .query_one("SELECT count(*) FROM doc_session", &[])
        .await
        .unwrap();
    assert_eq!(
        sessions.get::<_, i64>(0),
        0,
        "the sessions of the dead service are cleared"
    );
    let again = editor(&second, &database, "read", 12).await;
    assert_eq!(again.item_ids(), ["i_aaaaaa", "i_bbbbbb"]);
}

/// A NUL in a text is content the core accepts: the bytes are stored as they are (#172, 12).
async fn stores_a_nul_as_it_is(
    store: &PgStore,
    admin: &tokio_postgres::Client,
    database: &TestDatabase,
    base: &NewVersion<'_>,
) {
    let with_nul = NewVersion {
        materialised: br#"{"content":{"title":"a\u0000b"}}"#,
        ..*base
    };
    store
        .cut_version(database.document, &with_nul)
        .await
        .unwrap()
        .unwrap();
    let stored: Vec<u8> = admin
        .query_one("SELECT materialised FROM doc_version WHERE number = 4", &[])
        .await
        .unwrap()
        .get(0);
    assert_eq!(stored, with_nul.materialised);
}

#[tokio::test]
async fn versions_are_numbered_and_name_their_authors_in_postgres_fr_ver_001() {
    let database = cluster().database();
    let store = store(&database);
    let admin = database.admin().await;
    let version = |up_to: i64| NewVersion {
        state: b"state",
        materialised: br#"{"content":{}}"#,
        up_to,
        at: START,
    };
    // Nothing is stored yet: nothing to cover.
    assert_eq!(
        store.cut_version(database.document, &version(0)).await,
        Ok(None)
    );
    let first = store
        .append(database.document, database.user, b"one")
        .await
        .unwrap();
    let second = store
        .append(database.document, database.user, b"two")
        .await
        .unwrap();
    let cut = store
        .cut_version(database.document, &version(second))
        .await
        .unwrap();
    assert_eq!(cut.map(|cut| cut.number), Some(1));
    let row = admin
        .query_one(
            "SELECT covered_seq, authors::text, kind, is_published, name, state FROM doc_version",
            &[],
        )
        .await
        .unwrap();
    assert_eq!(row.get::<_, i64>(0), second);
    assert_eq!(row.get::<_, String>(1), format!("{{{}}}", database.user));
    assert_eq!(row.get::<_, String>(2), "automatic");
    assert!(!row.get::<_, bool>(3));
    assert_eq!(row.get::<_, Option<String>>(4), None);
    assert_eq!(row.get::<_, Vec<u8>>(5), b"state");
    // The same updates are not covered twice, whoever covered them.
    assert_eq!(
        store.cut_version(database.document, &version(second)).await,
        Ok(None)
    );
    assert!(first < second);
    // The loaded document says what the versions cover.
    let loaded = store.load(database.document).await.unwrap().unwrap();
    assert_eq!(loaded.covered_seq, second);
    assert_eq!(loaded.updates[0].user, Some(database.user));
    // The API service published a version over a later update: the next one counts from there.
    let third = store
        .append(database.document, database.user, b"three")
        .await
        .unwrap();
    admin
        .execute(
            "INSERT INTO doc_version (id, document_id, workspace_id, number, state, materialised, \
             covered_seq, kind, is_published) SELECT gen_random_uuid(), id, workspace_id, 2, \
             '\\x00', '\\x7b7d', $1, 'named', true FROM document",
            &[&third],
        )
        .await
        .unwrap();
    assert_eq!(
        store.cut_version(database.document, &version(third)).await,
        Ok(None)
    );
    let fourth = store
        .append(database.document, database.user, b"four")
        .await
        .unwrap();
    let cut = store
        .cut_version(database.document, &version(fourth))
        .await
        .unwrap();
    assert_eq!(cut.map(|cut| cut.number), Some(3));
    let authors: String = admin
        .query_one(
            "SELECT authors::text FROM doc_version WHERE number = 3",
            &[],
        )
        .await
        .unwrap()
        .get(0);
    assert_eq!(authors, format!("{{{}}}", database.user));
    // A document that is gone, or content that is not text, is an error.
    assert_eq!(
        store
            .cut_version(Uuid::new_v4(), &version(fourth + 1))
            .await,
        Ok(None)
    );
    stores_a_nul_as_it_is(&store, &admin, &database, &version(fourth + 1)).await;
}

#[tokio::test]
async fn compaction_in_postgres_cuts_a_version_first_fr_ver_001() {
    let database = cluster().database();
    with_key(&database).await;
    let limits = Limits {
        compact_after_updates: 2,
        ..Limits::default()
    };
    let (service, _) = service(&database, limits).await;
    let mut ann = editor(&service, &database, "write", 11).await;
    for n in 1..=2 {
        ann.set_seed(n);
        ann.acked().await;
    }
    let admin = database.admin().await;
    for _ in 0..50 {
        let row = admin
            .query_one(
                "SELECT (SELECT count(*) FROM doc_update), \
                 (SELECT count(*) FROM doc_version) FROM document",
                &[],
            )
            .await
            .unwrap();
        if row.get::<_, i64>(0) == 0 {
            assert_eq!(
                row.get::<_, i64>(1),
                1,
                "the version was cut before the compaction"
            );
            let version = admin
                .query_one(
                    "SELECT authors::text, convert_from(materialised, 'UTF8') FROM doc_version",
                    &[],
                )
                .await
                .unwrap();
            assert_eq!(
                version.get::<_, String>(0),
                format!("{{{}}}", database.user)
            );
            assert!(version.get::<_, String>(1).contains("\"seed\":2"));
            return;
        }
        tokio::time::sleep(Duration::from_millis(50)).await;
    }
    panic!("the second update triggers the compaction");
}

#[tokio::test]
async fn a_nul_in_a_text_does_not_stop_versions_or_compaction_fr_ver_001() {
    let database = cluster().database();
    with_key(&database).await;
    let limits = Limits {
        compact_after_updates: 1,
        ..Limits::default()
    };
    let (service, _) = service(&database, limits).await;
    let mut ann = editor(&service, &database, "write", 11).await;
    ann.edit(|txn, content| common::type_title(txn, &content, 0, "a\u{0}b"));
    ann.acked().await;
    let admin = database.admin().await;
    for _ in 0..50 {
        let row = admin
            .query_one(
                "SELECT (SELECT count(*) FROM doc_update), \
                 (SELECT count(*) FROM doc_version) FROM document",
                &[],
            )
            .await
            .unwrap();
        if row.get::<_, i64>(0) == 0 {
            assert_eq!(
                row.get::<_, i64>(1),
                1,
                "the version was cut before the compaction"
            );
            let content: Vec<u8> = admin
                .query_one("SELECT materialised FROM doc_version", &[])
                .await
                .unwrap()
                .get(0);
            let text = String::from_utf8(content).unwrap();
            assert!(text.contains("a\\u0000b"), "{text}");
            return;
        }
        tokio::time::sleep(Duration::from_millis(50)).await;
    }
    panic!("the update triggers the compaction");
}

#[tokio::test]
async fn compaction_in_postgres_keeps_what_a_new_editor_loads_fr_collab_001() {
    let database = cluster().database();
    with_key(&database).await;
    let limits = Limits {
        compact_after_updates: 3,
        ..Limits::default()
    };
    let (service, _) = service(&database, limits).await;
    let mut ann = editor(&service, &database, "write", 11).await;
    for n in 1..=3 {
        ann.set_seed(n);
        ann.acked().await;
    }
    let admin = database.admin().await;
    let mut compacted = false;
    for _ in 0..50 {
        let row = admin
            .query_one(
                "SELECT (SELECT count(*) FROM doc_update), snapshot_seq FROM document",
                &[],
            )
            .await
            .unwrap();
        if row.get::<_, i64>(0) == 0 {
            assert!(row.get::<_, i64>(1) > 0);
            compacted = true;
            break;
        }
        tokio::time::sleep(Duration::from_millis(50)).await;
    }
    assert!(compacted, "the third update triggers the compaction");
    ann.set_seed(4);
    ann.acked().await;
    let fresh = editor(&service, &database, "read", 12).await;
    assert_eq!(fresh.seed(), Some(4.0));
    drop(fresh);
    drop(ann);
    // Whoever loads it from the database alone gets the same content.
    let (restarted, _) = service_after(&database, &service).await;
    let late = editor(&restarted, &database, "read", 13).await;
    assert_eq!(late.seed(), Some(4.0));
}

async fn service_after(
    database: &TestDatabase,
    old: &Arc<Service>,
) -> (Arc<Service>, Arc<ManualClock>) {
    old.abort();
    service(database, Limits::default()).await
}

#[tokio::test]
async fn removing_a_permission_closes_the_connection_within_the_delay_fr_ws_030() {
    let database = cluster().database();
    with_key(&database).await;
    let (service, _) = service(&database, Limits::default()).await;
    let mut ann = editor(&service, &database, "write", 11).await;
    let admin = database.admin().await;
    let row = admin
        .query_one("SELECT id::text FROM doc_session", &[])
        .await
        .unwrap();
    let session: String = row.get(0);
    // What the API service sends when it finds the session has lost its level.
    let mut told = false;
    for _ in 0..50 {
        admin
            .execute(
                "SELECT pg_notify('datalab_sync_revoke', $1)",
                &[&format!(
                    r#"{{"session":"{session}","reason":"permission_lost"}}"#
                )],
            )
            .await
            .unwrap();
        if let Ok(message) =
            tokio::time::timeout(Duration::from_millis(100), ann.wire.rx.recv()).await
        {
            told = true;
            let message = message.unwrap();
            assert_eq!(
                message,
                dl_sync::service::Outbound::Text(
                    r#"{"reason":"permission_lost","type":"revoked"}"#.to_owned()
                )
            );
            break;
        }
    }
    assert!(told, "the connection is told");
    assert_eq!(ann.wire.closed_with().await, 4403);
    tokio::time::sleep(Duration::from_millis(100)).await;
    let left = admin
        .query_one("SELECT count(*) FROM doc_session", &[])
        .await
        .unwrap();
    assert_eq!(left.get::<_, i64>(0), 0);
}

#[tokio::test]
async fn a_refused_token_lands_in_the_inbox_t_api_08() {
    let database = cluster().database();
    with_key(&database).await;
    let (service, _) = service(&database, Limits::default()).await;
    let mut wire = Wire::open(&service, database.document);
    wire.send_auth(&token(database.user, Uuid::new_v4(), "write"));
    assert_eq!(wire.closed_with().await, 4403);
    let admin = database.admin().await;
    let row = admin
        .query_one(
            "SELECT details->>'reason', details->>'user_id' FROM audit_inbox",
            &[],
        )
        .await
        .unwrap();
    assert_eq!(row.get::<_, String>(0), "document");
    assert_eq!(row.get::<_, String>(1), database.user.to_string());
}

#[tokio::test]
async fn the_connection_to_postgresql_uses_tls_with_a_client_certificate_nfr_sec_001() {
    let database = cluster().database();
    let certificates = cluster().certificates();
    let store = PgStore::new(&database.tls_config(certificates.files.clone())).unwrap();
    store.ping().await.unwrap();
    let admin = database.admin().await;
    let row = admin
        .query_one(
            "SELECT ssl FROM pg_stat_ssl s JOIN pg_stat_activity a USING (pid) \
             WHERE a.application_name = 'dl-sync' AND a.usename = $1",
            &[&cluster::SYNC_TLS_LOGIN],
        )
        .await
        .unwrap();
    assert!(row.get::<_, bool>(0));
    // A certificate from another authority is refused by the server.
    let stranger = PgStore::new(&database.tls_config(certificates.stranger.clone())).unwrap();
    assert!(stranger.ping().await.is_err());
    // Without TLS, the role that needs a certificate cannot connect.
    let mut plain = database.tls_config(certificates.files.clone());
    plain.tls = None;
    assert!(PgStore::new(&plain).unwrap().ping().await.is_err());
}

#[tokio::test]
async fn tls_files_that_cannot_be_used_stop_the_service_before_it_connects_nfr_sec_001() {
    let database = cluster().database();
    let certificates = cluster().certificates();
    let folder = cluster().root.join("tls");
    let missing = folder.join("missing.pem");
    let junk = folder.join("junk.pem");
    std::fs::write(
        &junk,
        "-----BEGIN CERTIFICATE-----\n!!!!\n-----END CERTIFICATE-----\n",
    )
    .unwrap();
    let not_a_certificate = folder.join("not-a-certificate.pem");
    std::fs::write(
        &not_a_certificate,
        "-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n",
    )
    .unwrap();
    let good = certificates.files.clone();
    let bad = |change: &dyn Fn(&mut dl_sync::config::TlsFiles)| {
        let mut files = good.clone();
        change(&mut files);
        PgStore::new(&database.tls_config(files))
            .err()
            .map(|error| error.to_string())
    };
    for (what, message) in [
        (
            bad(&|f| f.authority = missing.clone()),
            "the authority cannot be read",
        ),
        (
            bad(&|f| f.authority = junk.clone()),
            "the authority is not PEM",
        ),
        (
            bad(&|f| f.authority = not_a_certificate.clone()),
            "the authority is not a certificate",
        ),
        (
            bad(&|f| f.certificate = missing.clone()),
            "the certificate cannot be read",
        ),
        (
            bad(&|f| f.certificate = junk.clone()),
            "the certificate is not PEM",
        ),
        (bad(&|f| f.key = missing.clone()), "the key cannot be read"),
        (
            bad(&|f| f.key = certificates.stranger.key.clone()),
            "the key does not match the certificate",
        ),
    ] {
        assert!(what.expect("an error").contains(message), "{message}");
    }
}

#[tokio::test]
async fn every_statement_reports_a_failure_instead_of_panicking_nfr_rel_001() {
    // The `postgres` database has none of the service's tables: each statement fails.
    let database = cluster().database();
    let mut config = database.config();
    config.name = "postgres".to_owned();
    config.password = Some("not needed with trust".to_owned());
    let store = PgStore::new(&config).unwrap();
    let id = Uuid::new_v4();
    let session = Session {
        id,
        document: id,
        user: id,
        access: Access::Read,
        opened_at: START,
    };
    assert!(store.signing_keys().await.is_err());
    assert!(store.load(id).await.is_err());
    assert!(store.append(id, id, b"x").await.is_err());
    assert!(store.compact(id, b"x", 1, 1).await.is_err());
    assert!(store.open_session(&session).await.is_err());
    assert!(store.close_session(id).await.is_err());
    assert!(store.clear_sessions(1).await.is_err());
    let refusal = RefusedToken {
        reason: "key",
        document: id,
        user: Some(id),
    };
    assert!(store.record_refusal(&refusal).await.is_err());
    let command = PendingCommand::new(id, CommandKind::Restore, 1, Some(id));
    assert!(store.pending_commands().await.is_err());
    assert!(store.version_content(id, 1).await.is_err());
    let restored = RestoredVersion {
        state: b"s",
        materialised: b"{}",
        at: START,
    };
    assert!(
        store
            .apply_command(&command, b"x", &restored)
            .await
            .is_err()
    );
    assert!(store.finish_command(id, &Outcome::Done(1)).await.is_err());
    assert!(
        store
            .finish_command(id, &Outcome::Failed("x".to_owned()))
            .await
            .is_err()
    );
    store.ping().await.unwrap();
}

#[tokio::test]
async fn a_schema_version_that_does_not_fit_is_an_error_not_a_wrong_number_nfr_rel_001() {
    let database = cluster().database();
    let store = store(&database);
    assert!(
        store
            .compact(database.document, b"x", 1, u32::MAX)
            .await
            .is_err()
    );
    cluster().execute(
        &database.name,
        &format!(
            "UPDATE document SET schema_version = -1 WHERE id = '{}'",
            database.document
        ),
    );
    assert!(store.load(database.document).await.is_err());
}

#[tokio::test]
async fn the_listener_stops_when_nobody_listens_any_more_fr_ws_030() {
    let database = cluster().database();
    let store = store(&database);
    let revocations = store.revocations();
    tokio::time::sleep(Duration::from_millis(300)).await;
    drop(revocations);
    let admin = database.admin().await;
    admin
        .execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity \
             WHERE application_name = 'dl-sync' AND query LIKE 'LISTEN%' AND datname = current_database()",
            &[],
        )
        .await
        .unwrap();
    // It does not connect again: no LISTEN backend reappears.
    tokio::time::sleep(Duration::from_millis(1_500)).await;
    let row = admin
        .query_one(
            "SELECT count(*) FROM pg_stat_activity WHERE application_name = 'dl-sync' AND query LIKE 'LISTEN%' AND datname = current_database()",
            &[],
        )
        .await
        .unwrap();
    assert_eq!(row.get::<_, i64>(0), 0);
}

/// A restore command as the API service inserts it.
async fn insert_command(
    database: &TestDatabase,
    kind: &str,
    version: i32,
    by: Option<Uuid>,
) -> Uuid {
    let id = Uuid::new_v4();
    database
        .admin()
        .await
        .execute(
            "INSERT INTO doc_command (id, document_id, workspace_id, kind, version_number, \
             requested_by) SELECT $1::text::uuid, id, workspace_id, $2, $3, $4::text::uuid \
             FROM document",
            &[
                &id.to_string(),
                &kind,
                &version,
                &by.map(|user| user.to_string()),
            ],
        )
        .await
        .unwrap();
    id
}

/// A version as the API service writes it: named, with the content it was given.
async fn insert_version(
    database: &TestDatabase,
    number: i32,
    materialised: &[u8],
    published: bool,
) {
    database
        .admin()
        .await
        .execute(
            "INSERT INTO doc_version (id, document_id, workspace_id, number, state, materialised, \
             covered_seq, kind, is_published) SELECT gen_random_uuid(), id, workspace_id, $1, \
             '\\x00', $2, 0, 'named', $3 FROM document",
            &[&number, &materialised, &published],
        )
        .await
        .unwrap();
}

#[tokio::test]
async fn commands_are_read_applied_once_and_answered_in_postgres_fr_ver_002() {
    let database = cluster().database();
    let store = store(&database);
    let admin = database.admin().await;
    insert_version(&database, 1, br#"{"content":{}}"#, false).await;
    let id = insert_command(&database, "restore", 1, Some(database.user)).await;
    let pending = store.pending_commands().await.unwrap();
    assert_eq!(pending.len(), 1);
    let command = pending[0].clone();
    assert_eq!(
        (command.id, command.document, command.kind, command.version),
        (id, database.document, CommandKind::Restore, 1)
    );
    assert_eq!(command.requested_by, Some(database.user));
    assert_eq!(command.applied_seq, None);
    assert_eq!(
        store.version_content(database.document, 1).await.unwrap(),
        Some(br#"{"content":{}}"#.to_vec())
    );
    assert_eq!(
        store.version_content(database.document, 9).await.unwrap(),
        None
    );
    // The update and the version that records it are stored once, however often the command is
    // applied: in one statement, so that no version of later typing is ever taken for it.
    let restored = RestoredVersion {
        state: b"state",
        materialised: br#"{"content":{"a":1}}"#,
        at: START,
    };
    let applied = store
        .apply_command(&command, b"change", &restored)
        .await
        .unwrap();
    assert_eq!(applied.version, 2, "the next number after version 1");
    assert_eq!(
        store
            .apply_command(&command, b"change", &restored)
            .await
            .unwrap(),
        applied
    );
    let rows = admin
        .query_one("SELECT count(*), max(user_id::text) FROM doc_update", &[])
        .await
        .unwrap();
    assert_eq!(rows.get::<_, i64>(0), 1);
    assert_eq!(
        rows.get::<_, Option<String>>(1),
        Some(database.user.to_string())
    );
    let version = admin
        .query_one(
            "SELECT count(*) OVER (), covered_seq, authors::text, kind, materialised \
             FROM doc_version WHERE number = 2",
            &[],
        )
        .await
        .unwrap();
    assert_eq!(version.get::<_, i64>(0), 1);
    assert_eq!(version.get::<_, i64>(1), applied.seq);
    assert_eq!(
        version.get::<_, String>(2),
        format!("{{{}}}", database.user)
    );
    assert_eq!(version.get::<_, String>(3), "automatic");
    assert_eq!(version.get::<_, Vec<u8>>(4), restored.materialised);
    let pending = store.pending_commands().await.unwrap();
    assert_eq!(pending[0].applied_seq, Some(applied.seq));
    assert_eq!(pending[0].result_version, Some(2));
    // Marked done, the command says which version it made.
    store.finish_command(id, &Outcome::Done(2)).await.unwrap();
    let row = admin
        .query_one(
            "SELECT status, result_version, reason, handled_at IS NOT NULL FROM doc_command",
            &[],
        )
        .await
        .unwrap();
    assert_eq!(row.get::<_, String>(0), "done");
    assert_eq!(row.get::<_, Option<i32>>(1), Some(2));
    assert_eq!(row.get::<_, Option<String>>(2), None);
    assert!(row.get::<_, bool>(3));
    assert_eq!(store.pending_commands().await.unwrap(), Vec::new());
    // A command that failed says why; it is never applied afterwards.
    let failing = insert_command(&database, "discard", 7, None).await;
    store
        .finish_command(failing, &Outcome::Failed("version_not_found".to_owned()))
        .await
        .unwrap();
    let row = admin
        .query_one(
            "SELECT status, result_version, reason FROM doc_command WHERE id = $1::text::uuid",
            &[&failing.to_string()],
        )
        .await
        .unwrap();
    assert_eq!(row.get::<_, String>(0), "failed");
    assert_eq!(row.get::<_, Option<i32>>(1), None);
    assert_eq!(row.get::<_, String>(2), "version_not_found");
    let ghost = PendingCommand::new(database.document, CommandKind::Restore, 1, None);
    assert!(
        store.apply_command(&ghost, b"x", &restored).await.is_err(),
        "an unknown command"
    );
}

#[tokio::test]
async fn a_command_inserted_by_the_api_service_restores_the_draft_for_connected_editors_fr_ver_002()
{
    let database = cluster().database();
    with_key(&database).await;
    let (service, _) = service(&database, Limits::default()).await;
    let mut ann = editor(&service, &database, "write", 11).await;
    ann.set_seed(3);
    ann.acked().await;
    let wanted = dl_doc::Document::from_content(
        &dl_doc::scratch::SCRATCH,
        9,
        &serde_json::json!({"kind": "scratch", "schema_version": dl_doc::scratch::SCRATCH.version,
            "content": {"settings": {"seed": 8}}}),
    )
    .unwrap()
    .materialise_bytes()
    .unwrap();
    insert_version(&database, 1, &wanted, true).await;
    // The trigger of the insert notifies the service: nothing else tells it.
    let id = insert_command(&database, "discard", 1, Some(database.user)).await;
    let mut seen = Vec::new();
    while ann.seed() != Some(8.0) {
        let received = tokio::time::timeout(Duration::from_secs(10), ann.receive())
            .await
            .expect("the editor follows the command");
        if let common::Received::Control(message) = received {
            seen.push(message["type"].as_str().unwrap().to_owned());
        }
    }
    assert!(seen.contains(&"version".to_owned()), "{seen:?}");
    let admin = database.admin().await;
    let mut state = String::new();
    for _ in 0..50 {
        state = admin
            .query_one(
                "SELECT status FROM doc_command WHERE id = $1::text::uuid",
                &[&id.to_string()],
            )
            .await
            .unwrap()
            .get(0);
        if state == "done" {
            break;
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    assert_eq!(state, "done");
    let versions: i64 = admin
        .query_one("SELECT count(*) FROM doc_version", &[])
        .await
        .unwrap()
        .get(0);
    assert_eq!(
        versions, 3,
        "the draft before, and the restored one, beside version 1"
    );
    // A new editor loads the restored draft.
    let late = editor(&service, &database, "read", 12).await;
    assert_eq!(late.seed(), Some(8.0));
}

#[tokio::test]
async fn a_command_whose_user_is_gone_is_stored_without_an_author_fr_ver_002() {
    let database = cluster().database();
    let store = store(&database);
    let admin = database.admin().await;
    let id = insert_command(&database, "restore", 1, None).await;
    let command = store.pending_commands().await.unwrap().remove(0);
    assert_eq!((command.id, command.requested_by), (id, None));
    let restored = RestoredVersion {
        state: b"state",
        materialised: br#"{"content":{}}"#,
        at: START,
    };
    let applied = store
        .apply_command(&command, b"change", &restored)
        .await
        .unwrap();
    let row = admin
        .query_one(
            "SELECT (SELECT user_id::text FROM doc_update), authors::text FROM doc_version",
            &[],
        )
        .await
        .unwrap();
    assert_eq!(row.get::<_, Option<String>>(0), None);
    assert_eq!(row.get::<_, String>(1), "{}");
    assert_eq!(applied.version, 1);
    // An announcement is answered with the version it announces.
    let notice = insert_command(&database, "announce", 7, None).await;
    store
        .finish_command(notice, &Outcome::Done(7))
        .await
        .unwrap();
    let row = admin
        .query_one(
            "SELECT result_version FROM doc_command WHERE id = $1::text::uuid",
            &[&notice.to_string()],
        )
        .await
        .unwrap();
    assert_eq!(row.get::<_, Option<i32>>(0), Some(7));
}

#[tokio::test]
async fn the_command_listener_stops_when_nobody_listens_any_more_fr_ver_002() {
    let database = cluster().database();
    let store = store(&database);
    let wakes = store.commands();
    tokio::time::sleep(Duration::from_millis(300)).await;
    drop(wakes);
    let admin = database.admin().await;
    admin
        .execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity \
             WHERE application_name = 'dl-sync' AND query LIKE 'LISTEN%' AND datname = current_database()",
            &[],
        )
        .await
        .unwrap();
    tokio::time::sleep(Duration::from_millis(1_500)).await;
    let row = admin
        .query_one(
            "SELECT count(*) FROM pg_stat_activity WHERE application_name = 'dl-sync' AND query LIKE 'LISTEN%' AND datname = current_database()",
            &[],
        )
        .await
        .unwrap();
    assert_eq!(row.get::<_, i64>(0), 0);
}

/// Makes the next insert into `doc_version` take a number another version has, once: the race
/// two writers of one document can run (the sequence is not rolled back with the statement).
async fn collide_once(database: &TestDatabase) {
    let admin = database.admin().await;
    admin
        .batch_execute(
            "CREATE SEQUENCE collisions; GRANT USAGE ON SEQUENCE collisions TO PUBLIC; \
             CREATE FUNCTION collide() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN \
             IF nextval('collisions') = 1 THEN NEW.number := 1; END IF; RETURN NEW; END $$; \
             CREATE TRIGGER collide BEFORE INSERT ON doc_version \
             FOR EACH ROW EXECUTE FUNCTION collide();",
        )
        .await
        .unwrap();
}

#[tokio::test]
async fn a_version_number_another_writer_took_is_taken_again_fr_ver_002() {
    let database = cluster().database();
    let store = store(&database);
    let admin = database.admin().await;
    insert_version(&database, 1, br#"{"content":{}}"#, false).await;
    insert_command(&database, "restore", 1, Some(database.user)).await;
    let command = store.pending_commands().await.unwrap().remove(0);
    collide_once(&database).await;
    let restored = RestoredVersion {
        state: b"state",
        materialised: br#"{"content":{"a":1}}"#,
        at: START,
    };
    let applied = store
        .apply_command(&command, b"change", &restored)
        .await
        .unwrap();
    // The first attempt lost the number; the second took the next one, and stored one update.
    assert_eq!(applied.version, 2);
    let count = admin
        .query_one("SELECT count(*) FROM doc_update", &[])
        .await
        .unwrap();
    assert_eq!(count.get::<_, i64>(0), 1, "the failed attempt left nothing");
}

#[tokio::test]
async fn a_number_taken_meanwhile_does_not_stop_an_automatic_version_fr_ver_001() {
    let database = cluster().database();
    let store = store(&database);
    insert_version(&database, 1, br#"{"content":{}}"#, false).await;
    let seq = store
        .append(database.document, database.user, b"one")
        .await
        .unwrap();
    collide_once(&database).await;
    let cut = store
        .cut_version(
            database.document,
            &NewVersion {
                state: b"state",
                materialised: br#"{"content":{}}"#,
                up_to: seq,
                at: START,
            },
        )
        .await
        .unwrap();
    assert_eq!(cut.map(|cut| cut.number), Some(2));
}

#[tokio::test]
async fn a_notice_of_the_server_does_not_end_the_stores_connection_nfr_rel_001() {
    let database = cluster().database();
    let admin = database.admin().await;
    admin
        .batch_execute(
            "CREATE FUNCTION say_noted() RETURNS trigger LANGUAGE plpgsql AS \
             $$ BEGIN RAISE NOTICE 'noted'; RETURN NEW; END $$; \
             CREATE TRIGGER say_noted BEFORE INSERT ON doc_update \
             FOR EACH ROW EXECUTE FUNCTION say_noted()",
        )
        .await
        .unwrap();
    let store = store(&database);
    let first = store
        .append(database.document, database.user, b"one")
        .await
        .unwrap();
    // The notice came on the connection the store keeps: it is still the one that answers.
    let second = store
        .append(database.document, database.user, b"two")
        .await
        .unwrap();
    assert!(first < second);
    let sessions = admin
        .query_one(
            "SELECT count(*) FROM pg_stat_activity WHERE application_name = 'dl-sync' AND datname = current_database()",
            &[],
        )
        .await
        .unwrap();
    assert_eq!(sessions.get::<_, i64>(0), 1, "one connection served both");
}

#[tokio::test]
async fn a_version_is_not_cut_again_for_updates_a_version_already_covers_fr_ver_001() {
    let database = cluster().database();
    let store = store(&database);
    let seq = store
        .append(database.document, database.user, b"one")
        .await
        .unwrap();
    let version = NewVersion {
        state: b"state",
        materialised: br#"{"content":{}}"#,
        up_to: seq,
        at: START,
    };
    let first = store
        .cut_version(database.document, &version)
        .await
        .unwrap();
    assert_eq!(first.map(|cut| cut.number), Some(1));
    // Nothing came after: the same updates make no second version.
    assert_eq!(
        store
            .cut_version(database.document, &version)
            .await
            .unwrap(),
        None
    );
    // A document that does not exist has none either.
    assert_eq!(
        store.cut_version(Uuid::new_v4(), &version).await.unwrap(),
        None
    );
}

#[tokio::test]
async fn a_version_the_database_refuses_is_an_error_and_not_tried_again_fr_ver_001() {
    let database = cluster().database();
    let store = store(&database);
    let admin = database.admin().await;
    let seq = store
        .append(database.document, database.user, b"one")
        .await
        .unwrap();
    // Any failure but a taken number is final: it is reported at once.
    admin
        .batch_execute(
            "CREATE FUNCTION refuse_version() RETURNS trigger LANGUAGE plpgsql AS \
             $$ BEGIN RAISE EXCEPTION 'refused'; END $$; \
             CREATE TRIGGER refuse_version BEFORE INSERT ON doc_version \
             FOR EACH ROW EXECUTE FUNCTION refuse_version()",
        )
        .await
        .unwrap();
    let version = NewVersion {
        state: b"state",
        materialised: br#"{"content":{}}"#,
        up_to: seq,
        at: START,
    };
    assert!(
        store
            .cut_version(database.document, &version)
            .await
            .is_err()
    );
    let count = admin
        .query_one("SELECT count(*) FROM doc_version", &[])
        .await
        .unwrap();
    assert_eq!(count.get::<_, i64>(0), 0);
}
