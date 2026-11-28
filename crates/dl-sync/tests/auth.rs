// SPDX-License-Identifier: AGPL-3.0-or-later
//! Who may connect and for how long (WP-M1-20, acceptance criteria 4 and 5; #158, decisions 1 to
//! 5, 11 and 12): the token checks, its renewal, its expiry, the revocation of a permission, and
//! what is recorded about refusals. Written before the service.
#![allow(clippy::unwrap_used, clippy::expect_used)] // helpers of tests may panic

mod common;

use std::time::Duration;

use common::{KID, START, Token, Wire, site, token, user};
use dl_sync::service::Outbound;
use serde_json::{Value, json};
use uuid::Uuid;

async fn refused_with(site: &common::Site, token: &str) -> u16 {
    let mut wire = site.open();
    wire.send_auth(token);
    wire.closed_with().await
}

fn reasons(site: &common::Site) -> Vec<String> {
    site.store
        .refusals()
        .into_iter()
        .map(|refusal| refusal.reason)
        .collect()
}

#[tokio::test(start_paused = true)]
async fn a_connection_without_auth_is_closed_after_5_seconds_with_4401_t_api_08() {
    let site = site().await;
    let mut wire = site.open();
    assert!(wire.is_quiet(4_900).await);
    assert_eq!(wire.closed_with().await, 4401);
    assert_eq!(wire.rx.recv().await.map(|_| ()), None, "and nothing more");
}

#[tokio::test(start_paused = true)]
async fn a_first_message_that_is_not_auth_closes_with_4400_t_api_08() {
    let site = site().await;
    for first in [
        json!({"type": "refresh", "token": "x"}).to_string(),
        json!({"type": "auth"}).to_string(),
        json!({"type": "auth", "token": 5}).to_string(),
        json!({"type": "auth", "token": "x", "client_schema": "two"}).to_string(),
        "not json".to_owned(),
        "[]".to_owned(),
    ] {
        let mut wire = site.open();
        wire.send_raw_text(&first);
        assert_eq!(wire.closed_with().await, 4400, "{first}");
    }
    let mut wire = site.open();
    wire.send_binary(vec![0, 0, 0]);
    assert_eq!(wire.closed_with().await, 4400);
}

#[tokio::test(start_paused = true)]
async fn a_valid_token_opens_the_document_and_the_session_is_recorded_fr_collab_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    assert_eq!(ann.ready["type"], "ready");
    assert_eq!(ann.ready["server_time"], START);
    let sessions = site.store.sessions();
    assert_eq!(sessions.len(), 1);
    assert_eq!(sessions[0].document, site.document);
    assert_eq!(sessions[0].user, user(1));
    assert_eq!(sessions[0].access.as_str(), "write");
    assert_eq!(sessions[0].opened_at, START);
    drop(ann.wire);
    ann.wire = site.open();
    tokio::time::sleep(Duration::from_millis(100)).await;
    assert!(
        site.store.sessions().is_empty(),
        "the session ends with the connection"
    );
}

#[tokio::test(start_paused = true)]
async fn sessions_of_an_earlier_run_are_cleared_when_the_service_starts_fr_ws_030() {
    let mut site = site().await;
    let old = Uuid::new_v4();
    site.store
        .add_session(old, site.document, user(1), "write", START - 100);
    site.restart().await;
    assert!(
        site.store
            .sessions()
            .iter()
            .all(|session| session.id != old)
    );
}

#[tokio::test(start_paused = true)]
async fn tokens_that_are_not_valid_are_refused_with_4401_and_audited_t_api_08() {
    let site = site().await;
    let document = site.document;
    let base = || Token::new(user(1), document, "write", START, 300);
    let other_key = ed25519_dalek::SigningKey::from_bytes(&[9; 32]);
    let cases: Vec<(&str, String)> = vec![
        ("malformed", "not.a.token".to_owned()),
        ("malformed", "x".repeat(9_000)),
        ("malformed", base().header("alg", json!("none")).sign()),
        ("malformed", base().header("alg", json!("HS256")).sign()),
        ("malformed", base().header("alg", json!("RS256")).sign()),
        (
            "key",
            base().header("kid", json!("ffffffffffffffff")).sign(),
        ),
        ("key", base().header("kid", json!(5)).sign()),
        ("signature", base().sign_with(&other_key)),
        ("audience", base().with("aud", json!("kernels")).sign()),
        ("audience", base().with("aud", json!(["sync"])).sign()),
        (
            "issuer",
            base()
                .with("iss", json!("https://elsewhere.example"))
                .sign(),
        ),
        (
            "expired",
            Token::new(user(1), document, "write", START - 400, 300).sign(),
        ),
        ("expired", base().with("exp", json!(START)).sign()),
        ("malformed", base().with("exp", json!("later")).sign()),
        ("malformed", base().with("jti", json!("not a uuid")).sign()),
        ("malformed", base().with("sub", json!(5)).sign()),
        ("malformed", base().with("sub", json!("not-a-uuid")).sign()),
        ("malformed", base().with("iat", json!(START + 60)).sign()),
        (
            "malformed",
            Token::new(user(1), document, "write", START, 901).sign(),
        ),
        ("malformed", base().with("doc", Value::Null).sign()),
        ("malformed", base().with("access", json!("admin")).sign()),
        ("malformed", base().with("jti", Value::Null).sign()),
        ("malformed", {
            let mut token = base();
            token.claims = json!([1, 2]);
            token.sign()
        }),
    ];
    for (n, (reason, token)) in cases.iter().enumerate() {
        assert_eq!(refused_with(&site, token).await, 4401, "case {n}: {reason}");
        let found = site.store.refusals();
        assert_eq!(found.len(), n + 1);
        assert_eq!(found[n].reason, *reason, "case {n}");
        assert_eq!(found[n].document, Some(document));
    }
}

#[tokio::test(start_paused = true)]
async fn a_token_expiring_exactly_now_is_expired_without_leeway_t_api_08() {
    let site = site().await;
    site.clock.advance(300);
    assert_eq!(
        refused_with(&site, &site.token(user(1), "write")).await,
        4401
    );
    assert_eq!(reasons(&site), ["expired"]);
}

#[tokio::test(start_paused = true)]
async fn a_token_for_another_document_is_refused_with_4403_and_audited_t_api_08() {
    let site = site().await;
    let other = Uuid::new_v4();
    assert_eq!(
        refused_with(&site, &token(user(1), other, "write")).await,
        4403
    );
    let refusal = &site.store.refusals()[0];
    assert_eq!(refusal.reason, "document");
    assert_eq!(refusal.user, Some(user(1)));
    assert_eq!(refusal.document, Some(site.document));
    assert_eq!(site.store.sessions(), Vec::new());
}

#[tokio::test(start_paused = true)]
async fn a_refusal_before_the_signature_is_checked_names_no_user_t_api_08() {
    let site = site().await;
    assert_eq!(refused_with(&site, "a.b.c").await, 4401);
    assert_eq!(site.store.refusals()[0].user, None);
}

#[tokio::test(start_paused = true)]
async fn a_new_key_is_found_when_a_token_names_it_and_a_stale_one_is_dropped_t_api_08() {
    let site = site().await;
    let rotated = ed25519_dalek::SigningKey::from_bytes(&[3; 32]);
    let token = Token::new(user(1), site.document, "write", START, 300)
        .header("kid", json!("aaaaaaaaaaaaaaaa"))
        .sign_with(&rotated);
    // Unknown at first, and the keys are not read again at every attempt.
    assert_eq!(refused_with(&site, &token).await, 4401);
    site.store
        .add_key("aaaaaaaaaaaaaaaa", rotated.verifying_key().to_bytes());
    assert_eq!(
        refused_with(&site, &token).await,
        4401,
        "keys are read at most once a minute"
    );
    site.clock.advance(61);
    let fresh = Token::new(user(1), site.document, "write", START + 61, 300)
        .header("kid", json!("aaaaaaaaaaaaaaaa"))
        .sign_with(&rotated);
    let mut wire = site.open();
    wire.send_auth(&fresh);
    assert_eq!(wire.next_json().await["type"], "ready");
    // The old key leaves the store at a rotation; the service forgets it within a minute.
    site.store.remove_key("aaaaaaaaaaaaaaaa");
    site.clock.advance(61);
    let late = Token::new(user(1), site.document, "write", START + 67, 300)
        .header("kid", json!("aaaaaaaaaaaaaaaa"))
        .sign_with(&rotated);
    assert_eq!(refused_with(&site, &late).await, 4401);
    assert_eq!(reasons(&site).last().unwrap(), "key");
}

#[tokio::test(start_paused = true)]
async fn a_store_that_fails_closes_the_connection_with_4500_t_api_08() {
    let site = site().await;
    site.store.set_failing(true);
    assert_eq!(
        refused_with(&site, &site.token(user(1), "write")).await,
        4500
    );
    site.store.set_failing(false);
}

#[tokio::test(start_paused = true)]
async fn an_unknown_key_cannot_make_the_service_read_the_store_at_will_t_api_08() {
    let site = site().await;
    let reads = site.store.key_reads();
    for _ in 0..10 {
        let bad = Token::new(user(1), site.document, "write", START, 300)
            .header("kid", json!("bbbbbbbbbbbbbbbb"))
            .sign();
        assert_eq!(refused_with(&site, &bad).await, 4401);
    }
    assert!(site.store.key_reads() <= reads + 1);
}

#[tokio::test(start_paused = true)]
async fn refusals_are_rate_limited_in_the_inbox_not_in_the_answer_t_api_08() {
    let site = site().await;
    for _ in 0..300 {
        assert_eq!(refused_with(&site, "a.b.c").await, 4401);
    }
    let recorded = site.store.refusals().len();
    assert!(
        (100..300).contains(&recorded),
        "{recorded} rows for 300 refusals"
    );
}

#[tokio::test(start_paused = true)]
async fn a_failure_to_record_a_refusal_does_not_change_the_answer_t_api_08() {
    let site = site().await;
    site.store.set_failing_inbox(true);
    assert_eq!(refused_with(&site, "a.b.c").await, 4401);
    assert_eq!(site.store.refusals(), Vec::new());
}

#[tokio::test(start_paused = true)]
async fn the_connection_closes_with_4401_when_its_token_expires_t_api_08() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    site.idle(&ann.wire, 290).await;
    assert!(ann.wire.is_quiet(500).await);
    site.idle(&ann.wire, 10).await;
    assert_eq!(ann.wire.closed_with().await, 4401);
}

#[tokio::test(start_paused = true)]
async fn a_refresh_with_the_same_user_document_and_access_extends_the_connection_t_api_08() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    for round in 1..=3u64 {
        site.idle(&ann.wire, 200).await;
        let fresh = Token::new(user(1), site.document, "write", START + 200 * round, 300).sign();
        ann.wire
            .send_text(&json!({"type": "refresh", "token": fresh}));
    }
    // 600 seconds on, past the first token's expiry, the connection still works.
    ann.add_item("i_aaaaaa", "still here");
    assert!(ann.acked().await > 0);
}

#[tokio::test(start_paused = true)]
async fn a_refresh_that_changes_the_user_or_the_access_closes_with_4403_and_is_audited_t_api_08() {
    let site = site().await;
    for (sub, access, reason) in [
        (user(2), "write", "permission"),
        (user(1), "read", "permission"),
    ] {
        let mut ann = site.editor(user(1), "write", 11).await;
        let fresh = Token::new(sub, site.document, access, START, 300).sign();
        ann.wire
            .send_text(&json!({"type": "refresh", "token": fresh}));
        assert_eq!(ann.wire.closed_with().await, 4403);
        assert_eq!(reasons(&site).last().unwrap(), reason);
    }
    let mut ann = site.editor(user(1), "write", 11).await;
    let fresh = token(user(1), Uuid::new_v4(), "write");
    ann.wire
        .send_text(&json!({"type": "refresh", "token": fresh}));
    assert_eq!(ann.wire.closed_with().await, 4403);
    assert_eq!(reasons(&site).last().unwrap(), "document");
}

#[tokio::test(start_paused = true)]
async fn a_refresh_with_an_invalid_token_closes_with_4401_and_is_audited_t_api_08() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    ann.wire
        .send_text(&json!({"type": "refresh", "token": "a.b.c"}));
    assert_eq!(ann.wire.closed_with().await, 4401);
    assert_eq!(reasons(&site), ["malformed"]);
    // The connection's user is known, whatever the token says: the audit names it.
    assert_eq!(site.store.refusals()[0].user, Some(user(1)));
}

#[tokio::test(start_paused = true)]
async fn control_messages_after_auth_are_refresh_only_t_api_08() {
    let site = site().await;
    for message in [
        json!({"type": "auth", "token": "x"}).to_string(),
        json!({"type": "open_block", "block": "tab1/12", "channel": 7}).to_string(),
        json!({"type": "nonsense"}).to_string(),
        json!({"type": "refresh"}).to_string(),
        "{".to_owned(),
    ] {
        let mut ann = site.editor(user(1), "write", 11).await;
        ann.wire.send_raw_text(&message);
        assert_eq!(ann.wire.closed_with().await, 4400, "{message}");
    }
}

#[tokio::test(start_paused = true)]
async fn losing_the_permission_closes_the_connection_with_revoked_and_4403_fr_ws_030() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    let mut bob = site.editor(user(2), "write", 12).await;
    let session = site
        .store
        .sessions()
        .into_iter()
        .find(|session| session.user == user(1))
        .unwrap();
    site.store.revoke(session.id, "permission_lost");
    let revoked = ann.wire.next_json().await;
    assert_eq!(
        revoked,
        json!({"type": "revoked", "reason": "permission_lost"})
    );
    assert_eq!(ann.wire.closed_with().await, 4403);
    // The other editor is not affected.
    bob.add_item("i_aaaaaa", "still working");
    assert!(bob.acked().await > 0);
    // An unknown or ended session is ignored.
    site.store.revoke(Uuid::new_v4(), "permission_lost");
    site.store.revoke(session.id, "permission_lost");
    bob.add_item("i_bbbbbb", "and again");
    assert!(bob.acked().await > 0);
}

#[tokio::test(start_paused = true)]
async fn an_unknown_reason_of_revocation_is_reported_as_permission_lost_fr_ws_030() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    let session = site.store.sessions()[0].id;
    site.store
        .revoke(session, "whatever the other service says");
    assert_eq!(ann.wire.next_json().await["reason"], "permission_lost");
    assert_eq!(ann.wire.closed_with().await, 4403);
}

#[tokio::test(start_paused = true)]
async fn logs_never_hold_a_token_an_update_or_an_awareness_state_t_api_08() {
    let site = site().await;
    let good = site.token(user(1), "write");
    let bad = Token::new(user(1), site.document, "write", START, 300)
        .with("aud", json!("kernels"))
        .sign();
    let mut ann = Editor::connect(&site, &good).await;
    ann.add_item("i_aaaaaa", "a secret value");
    ann.acked().await;
    assert_eq!(refused_with(&site, &bad).await, 4401);
    let logs = site.log_text();
    assert_ne!(logs, "");
    for secret in [good.as_str(), bad.as_str(), "a secret value", KID] {
        assert!(!logs.contains(secret), "{secret} is in the logs: {logs}");
    }
    for line in logs.lines() {
        let entry: Value = serde_json::from_str(line).expect("a log line is JSON");
        for key in ["time", "level", "service", "message"] {
            assert!(entry[key].is_string(), "{line}");
        }
        assert_eq!(entry["service"], "sync");
    }
    assert!(
        logs.contains(&user(1).to_string()),
        "the user id is logged when known"
    );
}

struct Editor;
impl Editor {
    async fn connect(site: &common::Site, token: &str) -> common::Editor {
        let mut editor = common::Editor::new(Wire::open(&site.service, site.document), 11);
        editor.wire.send_auth(token);
        editor.handshake().await;
        editor
    }
}

#[tokio::test(start_paused = true)]
async fn a_second_auth_is_not_accepted_t_api_08() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    ann.wire.send_auth(&site.token(user(1), "write"));
    // A second auth is a control message the connection does not accept.
    assert_eq!(ann.wire.closed_with().await, 4400);
    let _ = Outbound::Ping;
}

#[tokio::test(start_paused = true)]
async fn an_oversize_first_message_closes_with_4413_and_a_flood_of_refreshes_with_4429_t_api_08() {
    let site = site().await;
    let mut wire = site.open();
    wire.send_raw_text(&"x".repeat(70_000));
    assert_eq!(wire.closed_with().await, 4413);
    let mut ann = site.editor(user(1), "write", 11).await;
    let refresh = json!({"type": "refresh", "token": site.token(user(1), "write")});
    for _ in 0..201 {
        ann.wire.send_text(&refresh);
    }
    assert_eq!(ann.wire.closed_with().await, 4429);
}

#[tokio::test(start_paused = true)]
async fn an_older_client_is_told_to_reload_and_a_current_one_is_not_fr_collab_001() {
    let site = site().await;
    let mut old = site.open();
    old.send_text(
        &json!({"type": "auth", "token": site.token(user(1), "write"), "client_schema": 1}),
    );
    assert_eq!(old.next_json().await["type"], "ready");
    assert_eq!(
        old.next_json().await,
        json!({"type": "migrate", "schema_version": 2})
    );
    let mut current = site.open();
    current.send_text(
        &json!({"type": "auth", "token": site.token(user(1), "write"), "client_schema": 2}),
    );
    assert_eq!(current.next_json().await["type"], "ready");
    assert!(matches!(current.next().await, Outbound::Binary(_)));
}

#[tokio::test(start_paused = true)]
async fn keys_that_cannot_be_read_at_start_are_read_at_the_first_connection_t_api_08() {
    let store = std::sync::Arc::new(dl_sync::memory::MemoryStore::new());
    store.add_key(KID, common::signing_key().verifying_key().to_bytes());
    let document = Uuid::new_v4();
    store.add_document(
        document,
        "scratch",
        2,
        dl_doc::Document::new(&dl_doc::scratch::SCRATCH, 1)
            .encode(&dl_doc::PartId::Root)
            .unwrap(),
    );
    store.set_failing(true);
    let clock = std::sync::Arc::new(dl_sync::clock::ManualClock::new(START));
    let logs = std::sync::Arc::new(std::sync::Mutex::new(Vec::new()));
    let sink = logs.clone();
    let logger = dl_sync::log::Logger::new(
        clock.clone(),
        Box::new(move |line| sink.lock().unwrap().push(line)),
    );
    let service = dl_sync::service::Service::start(
        common::settings(dl_sync::config::Limits::default()),
        store.clone(),
        clock.clone(),
        logger,
    )
    .await;
    // No key can be read: the connection ends with a fault of the service, not a refusal.
    let mut wire = Wire::open(&service, document);
    wire.send_auth(&token(user(1), document, "write"));
    assert_eq!(wire.closed_with().await, 4500);
    store.set_failing(false);
    let mut wire = Wire::open(&service, document);
    wire.send_auth(&token(user(1), document, "write"));
    assert_eq!(wire.next_json().await["type"], "ready");
    // Later the store fails again: the keys already held go on verifying, and it is logged.
    store.set_failing(true);
    clock.advance(61);
    let mut wire = Wire::open(&service, document);
    wire.send_auth(&Token::new(user(1), document, "write", START + 61, 300).sign());
    assert_eq!(
        wire.closed_with().await,
        4500,
        "the session cannot be recorded"
    );
    let logs = logs.lock().unwrap().join("\n");
    assert!(logs.contains("signing keys cannot be read yet"), "{logs}");
    assert!(logs.contains("signing keys cannot be read\""), "{logs}");
    assert!(logs.contains("sessions of an earlier run remain"), "{logs}");
}

#[tokio::test(start_paused = true)]
async fn a_connection_never_outlives_its_token_by_a_fraction_of_a_second_t_api_08() {
    let site = site().await;
    // The service's clock reads 0.5 s past the second the token was issued.
    site.clock.advance_millis(500);
    let mut ann = site.editor(user(1), "write", 11).await;
    // The token expires at START + 300 s: 299.5 s from now.
    for _ in 0..29 {
        site.idle(&ann.wire, 10).await;
    }
    site.clock.advance_millis(9_600);
    tokio::time::sleep(Duration::from_millis(4_800)).await;
    ann.wire
        .tx
        .try_send(dl_sync::service::Inbound::Alive)
        .unwrap();
    tokio::time::sleep(Duration::from_millis(4_800)).await;
    // 299.6 s on: the token has expired for 0.1 s and the connection is already closed.
    let mut code = None;
    while let Ok(message) = ann.wire.rx.try_recv() {
        if let Outbound::Close(found, _) = message {
            code = Some(found);
        }
    }
    assert_eq!(code, Some(4401));
}

#[tokio::test(start_paused = true)]
async fn pings_and_pongs_count_against_the_rate_limit_t_api_08() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    for _ in 0..201 {
        ann.wire
            .tx
            .try_send(dl_sync::service::Inbound::Alive)
            .unwrap();
    }
    assert_eq!(ann.wire.closed_with().await, 4429);
}
