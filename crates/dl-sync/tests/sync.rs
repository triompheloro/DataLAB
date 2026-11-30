// SPDX-License-Identifier: AGPL-3.0-or-later
//! The sync of documents (WP-M1-20, acceptance criteria 1 to 3, 7 and 8): several editors on one
//! document, persistence before acknowledgement, rejection of invalid updates, reconnection and
//! compaction. Written before the service.
#![allow(clippy::unwrap_used, clippy::expect_used)] // helpers of tests may panic

mod common;

use std::time::Duration;

use common::{Editor, Received, add_item, site, user};
use dl_sync::protocol;
use yrs::updates::decoder::Decode;
use yrs::{ReadTxn, StateVector, Transact, Update};

/// Lets the service finish what it does: virtual time moves while every task waits.
async fn settle() {
    tokio::time::sleep(Duration::from_millis(50)).await;
}

#[tokio::test(start_paused = true)]
async fn two_editors_each_receive_the_others_update_fr_collab_001_fr_collab_002() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    let mut bob = site.editor(user(2), "write", 12).await;
    assert_eq!(ann.ready["access"], "write");
    assert_eq!(ann.ready["schema_version"], 2);
    ann.add_item("i_aaaaaa", "from ann");
    assert!(matches!(bob.receive().await, Received::Update));
    assert_eq!(bob.item_ids(), ["i_aaaaaa"]);
    assert!(ann.acked().await > 0);
    bob.add_item("i_bbbbbb", "from bob");
    assert!(matches!(ann.receive().await, Received::Update));
    assert_eq!(ann.item_ids(), ["i_aaaaaa", "i_bbbbbb"]);
}

#[tokio::test(start_paused = true)]
async fn concurrent_editors_converge_with_the_stored_document_fr_collab_001() {
    let site = site().await;
    let mut editors = Vec::new();
    for n in 0..5u8 {
        editors.push(site.editor(user(n + 1), "write", u64::from(n) + 20).await);
    }
    // Every editor adds three items at the same time, without reading in between.
    for round in 0..3 {
        for (n, editor) in editors.iter_mut().enumerate() {
            editor.add_item(&format!("i_{n}{round}aaaa"), "word");
        }
    }
    settle().await;
    for editor in &mut editors {
        // Each reads until it holds the 15 items: its own 3 acknowledged, 12 relayed.
        while editor.item_ids().len() < 15 {
            editor.receive().await;
        }
    }
    let reference = editors[0].item_ids();
    for editor in &editors {
        assert_eq!(editor.item_ids(), reference, "the editors converge");
    }
    let stored = common::stored_content(&site);
    for id in &reference {
        assert!(stored.contains(id.as_str()), "{id} is stored: {stored}");
    }
}

#[tokio::test(start_paused = true)]
async fn an_update_is_acknowledged_only_after_it_is_stored_nfr_rel_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    assert_eq!(site.store.stored(site.document).1, Vec::new());
    ann.add_item("i_aaaaaa", "one");
    let first = ann.acked().await;
    // At the moment the acknowledgement arrives, the row exists with that sequence number.
    let stored = site.store.stored(site.document).1;
    assert_eq!(stored.len(), 1);
    assert_eq!(stored[0].0, first);
    ann.add_item("i_bbbbbb", "two");
    let second = ann.acked().await;
    assert!(second > first);
    assert_eq!(site.store.stored(site.document).1.len(), 2);
}

#[tokio::test(start_paused = true)]
async fn killing_the_service_between_store_and_acknowledgement_loses_nothing_nfr_rel_001() {
    let mut site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    site.store.stall_after_append(true);
    let update = ann.add_item("i_aaaaaa", "kept");
    // The row is stored, the service never answers: it is killed here.
    while site.store.stored(site.document).1.is_empty() {
        tokio::time::sleep(Duration::from_millis(10)).await;
    }
    site.store.stall_after_append(false);
    assert!(
        ann.wire.is_quiet(1_000).await,
        "no acknowledgement was sent"
    );
    site.restart().await;
    assert_eq!(site.store.stored(site.document).1.len(), 1);

    // The client never saw the acknowledgement: it reconnects and sends the update again.
    let mut again = site.editor(user(1), "write", 11).await;
    assert_eq!(
        again.item_ids(),
        ["i_aaaaaa"],
        "the stored update is in the document"
    );
    again.send_update(&update);
    let seq = again.acked().await;
    assert_eq!(seq, site.store.stored(site.document).1[0].0);
    assert_eq!(
        site.store.stored(site.document).1.len(),
        1,
        "a resent update is not stored twice"
    );
}

#[tokio::test(start_paused = true)]
async fn an_update_that_could_not_be_stored_is_never_acknowledged_or_broadcast_nfr_rel_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    let mut bob = site.editor(user(2), "write", 12).await;
    site.store.set_failing(true);
    ann.add_item("i_aaaaaa", "lost");
    assert_eq!(ann.wire.closed_with().await, 4500);
    // Bob's connection ends too, as the document is unloaded; nothing of the update reaches him.
    assert_eq!(bob.wire.closed_with().await, 4500);
    site.store.set_failing(false);
    // The document is loaded again from what is stored: the update is not in it.
    let again = site.editor(user(2), "write", 12).await;
    assert_eq!(again.item_ids(), Vec::<String>::new());
    assert_eq!(site.store.stored(site.document).1, Vec::new());
}

#[tokio::test(start_paused = true)]
async fn a_resent_update_is_acknowledged_without_being_stored_again_nfr_rel_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    let update = ann.add_item("i_aaaaaa", "once");
    let seq = ann.acked().await;
    ann.send_update(&update);
    assert_eq!(ann.acked().await, seq);
    assert_eq!(site.store.stored(site.document).1.len(), 1);
    // An empty update changes nothing either.
    ann.send_update(Update::EMPTY_V1);
    assert_eq!(ann.acked().await, seq);
    assert_eq!(site.store.stored(site.document).1.len(), 1);
}

#[tokio::test(start_paused = true)]
async fn a_deletion_is_stored_and_a_resent_deletion_is_not_nfr_rel_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    ann.add_item("i_aaaaaa", "x");
    ann.acked().await;
    let deletion = ann.edit(|txn, content| {
        let items = common::map(txn, &content, "items");
        yrs::Array::remove(&common::array(txn, &items, "order"), txn, 0);
        yrs::Map::remove(&common::map(txn, &items, "items"), txn, "i_aaaaaa");
    });
    let seq = ann.acked().await;
    assert_eq!(site.store.stored(site.document).1.len(), 2);
    ann.send_update(&deletion);
    assert_eq!(ann.acked().await, seq);
    assert_eq!(site.store.stored(site.document).1.len(), 2);
}

#[tokio::test(start_paused = true)]
async fn an_update_that_breaks_the_schema_is_rejected_neither_stored_nor_broadcast_fr_collab_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    let mut bob = site.editor(user(2), "write", 12).await;
    let broken = ann.edit_unsent_root("elsewhere");
    ann.send_update(&broken);
    let reject = ann.wire.next_json().await;
    assert_eq!(reject["type"], "reject");
    assert_eq!(reject["reason"], "unknown_field");
    assert!(reject["path"].is_string());
    assert_eq!(ann.wire.closed_with().await, 4409);
    assert!(bob.wire.is_quiet(500).await, "nothing was broadcast");
    assert!(
        site.store.stored(site.document).1.is_empty(),
        "nothing was stored"
    );
}

#[tokio::test(start_paused = true)]
async fn a_rejection_names_the_rule_and_the_node_fr_collab_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    let flood = ann.edit_unsent(|txn, content| {
        for n in 0..51 {
            add_item(txn, &content, &format!("i_{n:06}"), "x");
        }
    });
    ann.send_update(&flood);
    let reject = ann.wire.next_json().await;
    assert_eq!(reject["reason"], "too_many");
    assert_eq!(reject["path"], "items");
    assert_eq!(ann.wire.closed_with().await, 4409);
    assert_eq!(site.store.stored(site.document).1, Vec::new());
}

#[tokio::test(start_paused = true)]
async fn malformed_bytes_are_rejected_not_stored_fr_collab_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    ann.send_update(&[0xff, 0xff, 0xff]);
    let reject = ann.wire.next_json().await;
    assert_eq!(reject["reason"], "malformed");
    assert_eq!(ann.wire.closed_with().await, 4409);
    assert_eq!(site.store.stored(site.document).1, Vec::new());
}

#[tokio::test(start_paused = true)]
async fn an_update_that_depends_on_a_missing_one_is_rejected_fr_collab_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    ann.edit_unsent(|txn, content| {
        add_item(txn, &content, "i_aaaaaa", "never sent");
    });
    // The next update builds on the first, which the service never received.
    let second = ann.edit_unsent(|txn, content| {
        add_item(txn, &content, "i_bbbbbb", "depends");
    });
    ann.send_update(&second);
    assert_eq!(ann.wire.next_json().await["reason"], "missing_dependencies");
    assert_eq!(ann.wire.closed_with().await, 4409);
}

#[tokio::test(start_paused = true)]
async fn a_reconnecting_editor_receives_exactly_the_missing_updates_fr_collab_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    let mut bob = site.editor(user(2), "write", 12).await;
    ann.add_item("i_aaaaaa", "seen by both");
    ann.acked().await;
    bob.receive().await;
    // Ann loses her connection; Bob keeps working.
    let held = ann.doc.transact().state_vector();
    ann.wire = site.open();
    settle().await;
    bob.add_item("i_bbbbbb", "while ann was away");
    bob.acked().await;
    bob.add_item("i_cccccc", "also");
    bob.acked().await;
    // Ann edits offline, then reconnects.
    ann.edit_unsent(|txn, content| {
        add_item(txn, &content, "i_dddddd", "typed offline");
    });
    ann.reconnect(&site, user(1), "write").await;
    // Her step 2 held exactly what she lacked: a part of the whole state that extends hers.
    let whole = bob
        .doc
        .transact()
        .encode_state_as_update_v1(&StateVector::default());
    assert!(ann.last_incoming.len() < whole.len(), "not the whole state");
    assert!(
        Update::decode_v1(&ann.last_incoming)
            .unwrap()
            .extends(&held)
    );
    // Her offline edit was sent in answer to the service's step 1 and is acknowledged.
    assert!(*ann.acks.last().unwrap() > 0);
    while bob.item_ids().len() < 4 {
        bob.receive().await;
    }
    let mut found = ann.item_ids();
    assert_eq!(
        bob.item_ids(),
        found,
        "both editors end with the same order"
    );
    found.sort();
    assert_eq!(found, ["i_aaaaaa", "i_bbbbbb", "i_cccccc", "i_dddddd"]);
}

#[tokio::test(start_paused = true)]
async fn a_reconnection_with_nothing_missing_receives_nothing_new_fr_collab_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    ann.add_item("i_aaaaaa", "x");
    ann.acked().await;
    ann.reconnect(&site, user(1), "write").await;
    let update = Update::decode_v1(&ann.last_incoming).unwrap();
    assert!(!update.extends(&ann.doc.transact().state_vector()));
    assert!(ann.wire.is_quiet(1_000).await, "nothing is sent again");
    assert_eq!(site.store.stored(site.document).1.len(), 1);
}

#[tokio::test(start_paused = true)]
async fn a_compaction_after_500_updates_keeps_what_a_new_editor_loads_fr_collab_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    for n in 1..=499 {
        ann.set_seed(n);
        ann.acked().await;
        tokio::time::sleep(Duration::from_millis(20)).await;
    }
    assert_eq!(site.store.stored(site.document).1.len(), 499, "not yet");
    let before = common::stored_content(&site);
    ann.set_seed(500);
    let last = ann.acked().await;
    settle().await;
    let (snapshot, updates) = site.store.stored(site.document);
    assert!(updates.is_empty(), "the folded updates are deleted");
    assert_eq!(site.store.snapshot_seq(site.document), last);
    assert_ne!(snapshot, Vec::<u8>::new());
    assert_ne!(before, common::stored_content(&site));
    let fresh = site.editor(user(2), "read", 30).await;
    assert_eq!(
        fresh.seed(),
        Some(500.0),
        "a new editor loads the same content"
    );
    assert_eq!(ann.seed(), Some(500.0));
}

#[tokio::test(start_paused = true)]
async fn a_compaction_runs_60_seconds_after_the_first_uncompacted_update_fr_collab_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    ann.set_seed(1);
    ann.acked().await;
    ann.set_seed(2);
    ann.acked().await;
    site.idle(&ann.wire, 50).await;
    assert_eq!(site.store.stored(site.document).1.len(), 2);
    site.idle(&ann.wire, 20).await;
    assert_eq!(site.store.stored(site.document).1, Vec::new());
    let fresh = site.editor(user(2), "read", 30).await;
    assert_eq!(fresh.seed(), Some(2.0));
    // Nothing new, nothing to compact: the snapshot is not rewritten.
    let writes = site.store.compactions();
    site.idle(&ann.wire, 150).await;
    assert_eq!(site.store.compactions(), writes);
}

#[tokio::test(start_paused = true)]
async fn a_compaction_runs_when_the_last_editor_leaves_fr_collab_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    let bob = site.editor(user(2), "write", 12).await;
    ann.set_seed(7);
    ann.acked().await;
    drop(bob);
    settle().await;
    assert_eq!(
        site.store.stored(site.document).1.len(),
        1,
        "an editor remains"
    );
    drop(ann);
    settle().await;
    assert_eq!(site.store.stored(site.document).1, Vec::new());
    let fresh = site.editor(user(3), "write", 13).await;
    assert_eq!(fresh.seed(), Some(7.0));
}

#[tokio::test(start_paused = true)]
async fn a_failed_compaction_loses_nothing_and_is_tried_again_nfr_rel_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    ann.set_seed(5);
    ann.acked().await;
    site.store.set_failing_compaction(true);
    site.idle(&ann.wire, 70).await;
    assert_eq!(
        site.store.stored(site.document).1.len(),
        1,
        "the update is still stored"
    );
    ann.set_seed(6);
    ann.acked().await;
    site.store.set_failing_compaction(false);
    site.idle(&ann.wire, 70).await;
    assert_eq!(site.store.stored(site.document).1, Vec::new());
    let fresh = site.editor(user(2), "read", 30).await;
    assert_eq!(fresh.seed(), Some(6.0));
}

#[tokio::test(start_paused = true)]
async fn a_read_connection_receives_updates_and_may_answer_the_handshake_fr_collab_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    let mut viewer = site.editor(user(2), "read", 12).await;
    assert_eq!(viewer.ready["access"], "read");
    ann.add_item("i_aaaaaa", "x");
    assert!(matches!(viewer.receive().await, Received::Update));
    assert_eq!(viewer.item_ids(), ["i_aaaaaa"]);
    // Its step 2 and the empty update change nothing: they are not refused.
    viewer.send_update(Update::EMPTY_V1);
    assert!(viewer.wire.is_quiet(500).await);
}

#[tokio::test(start_paused = true)]
async fn an_update_from_a_read_connection_closes_it_and_is_not_stored_fr_collab_001() {
    let site = site().await;
    let mut viewer = site.editor(user(2), "read", 12).await;
    let update = viewer.edit_unsent(|txn, content| {
        add_item(txn, &content, "i_aaaaaa", "x");
    });
    viewer.send_update(&update);
    assert_eq!(viewer.wire.closed_with().await, 4403);
    assert_eq!(site.store.stored(site.document).1, Vec::new());
}

#[tokio::test(start_paused = true)]
async fn step_2_frames_of_a_peer_go_through_the_same_checks_fr_collab_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    let update = ann.edit_unsent(|txn, content| {
        add_item(txn, &content, "i_aaaaaa", "x");
    });
    ann.wire
        .send_binary(protocol::encode_sync(protocol::SyncKind::Step2, &update));
    assert!(ann.acked().await > 0);
    assert_eq!(site.store.stored(site.document).1.len(), 1);
}

#[tokio::test(start_paused = true)]
async fn a_document_the_service_does_not_hold_is_refused_with_4404_fr_collab_001() {
    let site = site().await;
    let other = uuid::Uuid::new_v4();
    let mut wire = common::Wire::open(&site.service, other);
    wire.send_auth(&common::token(user(1), other, "write"));
    assert_eq!(wire.closed_with().await, 4404);
}

#[tokio::test(start_paused = true)]
async fn a_document_at_an_older_schema_version_is_migrated_and_stored_nfr_mnt_006() {
    let site = site().await;
    let id = site.add_document("scratch", 1, common::version_one_state());
    let mut wire = common::Wire::open(&site.service, id);
    wire.send_text(&serde_json::json!({
        "type": "auth", "token": common::token(user(1), id, "write"), "client_schema": 1,
    }));
    let ready = wire.next_json().await;
    assert_eq!(
        (ready["type"].as_str(), ready["schema_version"].as_u64()),
        (Some("ready"), Some(2))
    );
    // The client's build is older than the document's schema: it is told to reload.
    assert_eq!(
        wire.next_json().await,
        serde_json::json!({"type": "migrate", "schema_version": 2})
    );
    // The migrated state replaced the stored one at once, under the new version.
    assert_eq!(site.store.schema_version(id), 2);
    assert_eq!(site.store.stored(id).1, Vec::<(i64, Vec<u8>)>::new());
    let mut editor = common::Editor::new(wire, 11);
    editor.ready = ready;
    editor.synchronise().await;
    assert_eq!(editor.item_ids(), ["i_aaaaaa"]);
}

#[tokio::test(start_paused = true)]
async fn a_document_the_service_cannot_load_closes_the_connection_with_4500_nfr_rel_001() {
    let site = site().await;
    let unknown_kind = site.add_document("recipe", 1, Vec::new());
    let damaged = site.add_document("scratch", 2, vec![0xff, 0xff, 0xff]);
    for id in [unknown_kind, damaged] {
        let mut wire = common::Wire::open(&site.service, id);
        wire.send_auth(&common::token(user(1), id, "write"));
        assert_eq!(wire.closed_with().await, 4500, "{id}");
    }
    // Stored updates that cannot be merged are as damaged as a snapshot.
    let merged = site.add_document(
        "scratch",
        2,
        dl_doc::Document::new(&dl_doc::scratch::SCRATCH, 1)
            .encode(&dl_doc::PartId::Root)
            .unwrap(),
    );
    site.store.add_raw_update(merged, &[0xff, 0xff]);
    let mut wire = common::Wire::open(&site.service, merged);
    wire.send_auth(&common::token(user(1), merged, "write"));
    assert_eq!(wire.closed_with().await, 4500);
    // A store that cannot answer is the same.
    site.store.set_failing_load(true);
    let mut wire = site.open();
    wire.send_auth(&site.token(user(1), "write"));
    assert_eq!(wire.closed_with().await, 4500);
}

#[tokio::test(start_paused = true)]
async fn the_next_update_after_a_kill_closes_the_old_connection_with_4500_nfr_rel_001() {
    let mut site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    site.restart().await;
    ann.add_item("i_aaaaaa", "sent to a service that is gone");
    assert_eq!(ann.wire.closed_with().await, 4500);
    assert_eq!(
        site.store.stored(site.document).1,
        Vec::<(i64, Vec<u8>)>::new()
    );
}

#[tokio::test(start_paused = true)]
async fn a_document_whose_task_is_gone_is_loaded_again_by_the_next_connection_nfr_rel_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    ann.add_item("i_aaaaaa", "kept");
    ann.acked().await;
    // The task of the document ends abruptly; the service itself goes on.
    site.service.abort();
    let again = site.editor(user(2), "read", 12).await;
    assert_eq!(again.item_ids(), ["i_aaaaaa"]);
}

#[tokio::test(start_paused = true)]
async fn the_revocation_listener_ends_when_the_store_stops_notifying_fr_ws_030() {
    let site = site().await;
    // A second service on the same store takes over the notifications: the first one's channel
    // closes and its listener ends without harm.
    let clock = site.clock.clone();
    let second = dl_sync::service::Service::start(
        common::settings(dl_sync::config::Limits::default()),
        site.store.clone(),
        clock.clone(),
        dl_sync::log::Logger::new(clock, Box::new(|_| {})),
    )
    .await;
    settle().await;
    let mut ann = Editor::new(common::Wire::open(&second, site.document), 11);
    ann.wire.send_auth(&site.token(user(1), "write"));
    ann.handshake().await;
    let session = site.store.sessions()[0].id;
    site.store.revoke(session, "permission_lost");
    assert_eq!(ann.wire.next_json().await["type"], "revoked");
}

#[tokio::test(start_paused = true)]
async fn a_viewer_whose_step_2_carries_a_delete_set_is_not_closed_fr_collab_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    ann.add_item("i_aaaaaa", "x");
    ann.acked().await;
    ann.edit(|txn, content| {
        let items = common::map(txn, &content, "items");
        yrs::Array::remove(&common::array(txn, &items, "order"), txn, 0);
        yrs::Map::remove(&common::map(txn, &items, "items"), txn, "i_aaaaaa");
    });
    ann.acked().await;
    // Yjs's step 2 always carries the delete set, which a viewer shares with the document.
    let mut viewer = site.editor(user(2), "read", 12).await;
    assert!(viewer.wire.is_quiet(500).await);
    viewer.reconnect(&site, user(2), "read").await;
    assert!(viewer.wire.is_quiet(500).await);
    assert_eq!(
        site.store.stored(site.document).1.len(),
        2,
        "nothing of it was stored"
    );
    // A change is still refused, and the document is as it was.
    let before = common::stored_content(&site);
    viewer.add_item("i_bbbbbb", "not allowed");
    assert_eq!(viewer.wire.closed_with().await, 4403);
    assert_eq!(common::stored_content(&site), before);
    let late = site.editor(user(3), "read", 13).await;
    assert_eq!(late.item_ids(), Vec::<String>::new());
}

#[tokio::test(start_paused = true)]
async fn an_unreadable_update_from_a_read_connection_closes_it_and_is_not_stored_fr_collab_001() {
    let site = site().await;
    let mut viewer = site.editor(user(2), "read", 12).await;
    viewer.send_update(&[0xff, 0xff, 0xff, 0xff]);
    assert_eq!(viewer.wire.closed_with().await, 4403);
    assert_eq!(site.store.stored(site.document).1, Vec::new());
}

#[tokio::test(start_paused = true)]
async fn a_connection_whose_document_task_is_gone_closes_with_4500_nfr_rel_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    // The task of the document ends abruptly while Ann is connected.
    // Its update is on the wire before the connection has seen it end.
    site.service.abort();
    ann.add_item("i_aaaaaa", "lost");
    assert_eq!(ann.wire.closed_with().await, 4500);
}
