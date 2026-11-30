// SPDX-License-Identifier: AGPL-3.0-or-later
//! Limits, presence and the heartbeat (WP-M1-20, acceptance criterion 6; #158, decisions 9 to 11;
//! FR-COLLAB-004). Written before the service.
#![allow(clippy::unwrap_used, clippy::expect_used)] // helpers of tests may panic

mod common;

use std::time::Duration;

async fn settle() {
    tokio::time::sleep(Duration::from_millis(100)).await;
}

use common::{Received, add_item, site, user};
use dl_sync::config::Limits;
use dl_sync::protocol::{self, Entry};
use dl_sync::service::{Inbound, Outbound};
use serde_json::{Value, json};

fn awareness(client: u64, clock: u64, state: &Value) -> Vec<u8> {
    protocol::encode_awareness(&[Entry {
        client,
        clock,
        state: state.to_string(),
    }])
}

fn entries(frame: &[u8]) -> Vec<(u64, u64, Value)> {
    let decoded = protocol::decode(frame).unwrap();
    let protocol::Message::Awareness(update) = decoded.message else {
        panic!("awareness expected");
    };
    protocol::decode_awareness(update)
        .unwrap()
        .into_iter()
        .map(|entry| {
            (
                entry.client,
                entry.clock,
                serde_json::from_str(&entry.state).unwrap(),
            )
        })
        .collect()
}

#[tokio::test(start_paused = true)]
async fn a_message_over_1_mb_closes_with_4413_and_others_are_not_affected_fr_collab_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    let mut bob = site.editor(user(2), "write", 12).await;
    ann.wire.send_binary(vec![0; 1_048_577]);
    assert_eq!(ann.wire.closed_with().await, 4413);
    bob.add_item("i_aaaaaa", "fine");
    assert!(bob.acked().await > 0);
    // A text message over its own limit is refused the same way.
    let mut carl = site.editor(user(3), "write", 13).await;
    carl.wire.send_raw_text(&"x".repeat(70_000));
    assert_eq!(carl.wire.closed_with().await, 4413);
}

#[tokio::test(start_paused = true)]
async fn a_message_of_exactly_1_mb_is_read_not_refused_fr_collab_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    // Malformed as a frame, so closed with 4400: the size alone did not refuse it.
    ann.wire.send_binary(vec![0; 1_048_576]);
    assert_eq!(ann.wire.closed_with().await, 4400);
}

#[tokio::test(start_paused = true)]
async fn more_than_60_frames_a_second_after_a_burst_of_200_closes_with_4429_fr_collab_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    let mut bob = site.editor(user(2), "write", 12).await;
    let empty = protocol::encode_sync(protocol::SyncKind::Update, yrs::Update::EMPTY_V1);
    // The burst: 200 frames at once are allowed.
    for _ in 0..200 {
        ann.wire.send_binary(empty.clone());
    }
    ann.wire.send_binary(empty.clone());
    assert_eq!(ann.wire.closed_with().await, 4429);
    // The other editor works as before.
    bob.add_item("i_aaaaaa", "fine");
    assert!(bob.acked().await > 0);
}

#[tokio::test(start_paused = true)]
async fn a_client_that_stays_under_60_frames_a_second_is_never_limited_fr_collab_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    let empty = protocol::encode_sync(protocol::SyncKind::Update, yrs::Update::EMPTY_V1);
    for _ in 0..10 {
        for _ in 0..60 {
            ann.wire.send_binary(empty.clone());
        }
        tokio::time::sleep(Duration::from_secs(1)).await;
    }
    ann.add_item("i_aaaaaa", "still here");
    // The acknowledgements of the empty updates come first.
    let mut acks = 0;
    while acks < 601 {
        if let Received::Control(message) = ann.receive().await {
            assert_eq!(message["type"], "ack");
            acks += 1;
        }
    }
}

#[tokio::test(start_paused = true)]
async fn the_51st_client_of_a_document_is_refused_with_4429_fr_collab_001() {
    let site = site().await;
    let mut editors = Vec::new();
    for n in 0..50u8 {
        editors.push(site.editor(user(n + 1), "read", u64::from(n) + 100).await);
    }
    let mut late = site.open();
    late.send_auth(&site.token(user(99), "read"));
    assert_eq!(late.closed_with().await, 4429);
    // One leaves; the place is free.
    editors.pop();
    tokio::time::sleep(Duration::from_millis(100)).await;
    let again = site.editor(user(99), "read", 200).await;
    assert_eq!(again.ready["type"], "ready");
}

#[tokio::test(start_paused = true)]
async fn limits_can_be_lowered_by_the_configuration_fr_collab_001() {
    let limits = Limits {
        clients_per_document: 1,
        ..Limits::default()
    };
    let site = common::site_with(limits).await;
    let _ann = site.editor(user(1), "write", 11).await;
    let mut bob = site.open();
    bob.send_auth(&site.token(user(2), "write"));
    assert_eq!(bob.closed_with().await, 4429);
}

#[tokio::test(start_paused = true)]
async fn an_update_that_would_exceed_the_document_limit_is_rejected_too_large_fr_collab_001() {
    let limits = Limits {
        document_bytes: 2_000,
        ..Limits::default()
    };
    let site = common::site_with(limits).await;
    let mut ann = site.editor(user(1), "write", 11).await;
    ann.add_item("i_aaaaaa", &"words ".repeat(100));
    assert!(ann.acked().await > 0, "a small document is fine");
    let before = common::stored_content(&site);
    let big = ann.edit_unsent(|txn, content| {
        add_item(txn, &content, "i_bbbbbb", &"x".repeat(900));
        add_item(txn, &content, "i_dddddd", &"y".repeat(900));
    });
    ann.send_update(&big);
    let reject = ann.wire.next_json().await;
    assert_eq!(
        reject,
        json!({"type": "reject", "reason": "too_large", "path": ""})
    );
    assert_eq!(ann.wire.closed_with().await, 4413);
    assert_eq!(
        common::stored_content(&site),
        before,
        "nothing of it was stored"
    );
    // The document is intact for the next editor, which can still add what fits.
    let mut bob = site.editor(user(2), "write", 12).await;
    assert_eq!(bob.item_ids(), ["i_aaaaaa"]);
    bob.add_item("i_cccccc", "short");
    assert!(bob.acked().await > 0);
}

#[tokio::test(start_paused = true)]
async fn presence_is_relayed_with_the_user_set_by_the_server_fr_collab_004() {
    let site = site().await;
    let ann = site.editor(user(1), "write", 11).await;
    let mut bob = site.editor(user(2), "read", 12).await;
    let state = json!({
        "user": {"id": "someone else", "name": "Mallory", "color": "red"},
        "selection": {"kind": "cell", "tab": "t_1", "range": "B4:C9"},
        "editing": {"element": "c_7ha2p0", "field": "source"},
        "view": {"tab": "t_1"},
    });
    ann.wire.send_binary(awareness(11, 1, &state));
    let Received::Awareness(update) = bob.receive().await else {
        panic!("awareness expected");
    };
    let frame = protocol::encode_awareness(&protocol::decode_awareness(&update).unwrap());
    let seen = entries(&frame);
    assert_eq!(seen.len(), 1);
    assert_eq!((seen[0].0, seen[0].1), (11, 1));
    assert_eq!(
        seen[0].2["user"],
        json!({"id": user(1).to_string(), "color": seen[0].2["user"]["color"]})
    );
    let color = seen[0].2["user"]["color"].as_str().unwrap();
    assert!((1..=8).any(|n| color == format!("presence-{n}")), "{color}");
    assert_eq!(seen[0].2["selection"], state["selection"]);
    assert_eq!(seen[0].2["view"], state["view"]);
    // The colour of a user does not change.
    let again = site.editor(user(1), "write", 13).await;
    again.wire.send_binary(awareness(13, 1, &json!({})));
    let Received::Awareness(second) = bob.receive().await else {
        panic!("awareness expected");
    };
    let second = protocol::decode_awareness(&second).unwrap();
    let second: Value = serde_json::from_str(&second[0].state).unwrap();
    assert_eq!(second["user"]["color"], seen[0].2["user"]["color"]);
    // A state without `user` gets one as well.
    assert_eq!(second["user"]["id"], user(1).to_string());
}

#[tokio::test(start_paused = true)]
async fn a_read_connection_may_send_presence_fr_collab_004() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    let viewer = site.editor(user(2), "read", 12).await;
    viewer
        .wire
        .send_binary(awareness(12, 1, &json!({"view": {"tab": "t_1"}})));
    assert!(matches!(ann.receive().await, Received::Awareness(_)));
}

#[tokio::test(start_paused = true)]
async fn a_new_client_receives_the_presence_of_those_present_and_their_departure_fr_collab_004() {
    let site = site().await;
    let ann = site.editor(user(1), "write", 11).await;
    ann.wire
        .send_binary(awareness(11, 3, &json!({"view": {"tab": "t_1"}})));
    ann.wire
        .send_binary(awareness(11, 4, &json!({"view": {"tab": "t_2"}})));
    tokio::time::sleep(Duration::from_millis(50)).await;
    let mut bob = common::Editor::new(site.open(), 12);
    bob.wire.send_auth(&site.token(user(2), "write"));
    bob.ready = bob.wire.next_json().await;
    bob.wire.send_binary(protocol::encode_sync(
        protocol::SyncKind::Step1,
        &bob.state_vector(),
    ));
    let mut seen = None;
    while seen.is_none() {
        if let Received::Awareness(update) = bob.receive().await {
            seen = Some(update);
        }
    }
    let update = seen.expect("the present states are sent");
    let present = protocol::decode_awareness(&update).unwrap();
    assert_eq!((present[0].client, present[0].clock), (11, 4));
    assert!(present[0].state.contains("t_2"));
    // When Ann leaves, her state is removed for the others: the clock goes up, the state is null.
    drop(ann);
    let update = loop {
        if let Received::Awareness(update) = bob.receive().await {
            break update;
        }
    };
    let removal = protocol::decode_awareness(&update).unwrap();
    assert_eq!(
        (
            removal[0].client,
            removal[0].clock,
            removal[0].state.as_str()
        ),
        (11, 5, "null")
    );
}

#[tokio::test(start_paused = true)]
async fn a_client_can_remove_its_own_presence_and_an_older_clock_is_ignored_fr_collab_004() {
    let site = site().await;
    let ann = site.editor(user(1), "write", 11).await;
    let mut bob = site.editor(user(2), "write", 12).await;
    ann.wire
        .send_binary(awareness(11, 5, &json!({"view": {"tab": "t_1"}})));
    assert!(matches!(bob.receive().await, Received::Awareness(_)));
    ann.wire
        .send_binary(awareness(11, 2, &json!({"view": {"tab": "t_9"}})));
    assert!(
        bob.wire.is_quiet(300).await,
        "an older state is not relayed"
    );
    ann.wire.send_binary(protocol::encode_awareness(&[Entry {
        client: 11,
        clock: 6,
        state: "null".to_owned(),
    }]));
    let Received::Awareness(update) = bob.receive().await else {
        panic!("a removal was expected");
    };
    assert_eq!(
        protocol::decode_awareness(&update).unwrap()[0].state,
        "null"
    );
}

#[tokio::test(start_paused = true)]
async fn presence_of_another_connections_client_id_closes_with_4400_fr_collab_004() {
    let site = site().await;
    let ann = site.editor(user(1), "write", 11).await;
    let mut bob = site.editor(user(2), "write", 12).await;
    ann.wire.send_binary(awareness(11, 1, &json!({})));
    bob.wire
        .send_binary(awareness(11, 2, &json!({"view": {"tab": "t_1"}})));
    assert_eq!(bob.wire.closed_with().await, 4400);
}

#[tokio::test(start_paused = true)]
async fn too_many_client_ids_on_one_connection_close_with_4400_fr_collab_004() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    for id in 0..8 {
        ann.wire.send_binary(awareness(100 + id, 1, &json!({})));
    }
    ann.wire.send_binary(awareness(999, 1, &json!({})));
    assert_eq!(ann.wire.closed_with().await, 4400);
}

#[tokio::test(start_paused = true)]
async fn a_malformed_presence_state_closes_with_4400_and_a_large_one_with_4413_fr_collab_004() {
    let site = site().await;
    let bad: Vec<(Vec<u8>, u16)> = vec![
        (awareness(11, 1, &json!({"cursor": {"x": 1}})), 4400),
        (
            awareness(11, 1, &json!({"selection": {"kind": "teleport"}})),
            4400,
        ),
        (awareness(11, 1, &json!({"selection": "cell"})), 4400),
        (awareness(11, 1, &json!({"view": 3})), 4400),
        (awareness(11, 1, &json!([])), 4400),
        (awareness(11, 1, &json!("text")), 4400),
        (
            protocol::encode_awareness(&[Entry {
                client: 11,
                clock: 1,
                state: "{".to_owned(),
            }]),
            4400,
        ),
        (
            awareness(11, 1, &json!({"editing": {"field": "x".repeat(5_000)}})),
            4413,
        ),
        (vec![0, 1, 0xff], 4400),
        (vec![0, 1, 3, 1, 2, 3], 4400),
        (vec![0, 1, 2, 0, 9], 4400),
        (vec![0, 7, 0], 4400),
        (vec![9, 0, 0], 4400),
        (vec![0, 0, 3, 0], 4400),
        (vec![], 4400),
    ];
    for (frame, code) in bad {
        let mut ann = site.editor(user(1), "write", 11).await;
        ann.wire.send_binary(frame.clone());
        assert_eq!(ann.wire.closed_with().await, code, "{frame:?}");
    }
    for kind in [
        "cell",
        "visual",
        "step",
        "notebook_cell",
        "measure",
        "relationship",
    ] {
        let ann = site.editor(user(1), "write", 11).await;
        let mut bob = site.editor(user(2), "write", 12).await;
        ann.wire
            .send_binary(awareness(11, 1, &json!({"selection": {"kind": kind}})));
        assert!(
            matches!(bob.receive().await, Received::Awareness(_)),
            "{kind}"
        );
    }
}

#[tokio::test(start_paused = true)]
async fn another_channel_than_the_root_closes_with_4400_fr_collab_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    let mut frame = protocol::encode_sync(protocol::SyncKind::Update, yrs::Update::EMPTY_V1);
    frame[0] = 7;
    ann.wire.send_binary(frame);
    assert_eq!(ann.wire.closed_with().await, 4400);
}

#[tokio::test(start_paused = true)]
async fn frames_that_are_not_in_the_protocol_close_with_4400_fr_collab_001() {
    let site = site().await;
    for frame in [
        vec![],
        vec![0],
        vec![0, 2, 0],
        vec![0, 0, 3, 0],
        vec![0, 0, 2],
        vec![0, 0, 2, 5, 1],
        vec![0, 0, 2, 0, 9],
        vec![0, 0, 0xff],
        vec![0xff; 12],
    ] {
        let mut ann = site.editor(user(1), "write", 11).await;
        ann.wire.send_binary(frame.clone());
        assert_eq!(ann.wire.closed_with().await, 4400, "{frame:?}");
    }
}

#[tokio::test(start_paused = true)]
async fn a_state_vector_that_cannot_be_read_closes_with_4400_fr_collab_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    ann.wire.send_binary(protocol::encode_sync(
        protocol::SyncKind::Step1,
        &[0xff, 0xff, 0xff],
    ));
    assert_eq!(ann.wire.closed_with().await, 4400);
}

#[tokio::test(start_paused = true)]
async fn the_service_pings_every_20_seconds_and_drops_a_silent_client_after_45_fr_collab_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    tokio::time::sleep(Duration::from_secs(19)).await;
    assert!(ann.wire.rx.try_recv().is_err());
    tokio::time::sleep(Duration::from_secs(2)).await;
    assert!(matches!(ann.wire.rx.try_recv(), Ok(Outbound::Ping)));
    // Any sign of life, a pong included, keeps the connection.
    ann.wire.tx.send(Inbound::Alive).await.unwrap();
    tokio::time::sleep(Duration::from_secs(30)).await;
    ann.wire.tx.send(Inbound::Alive).await.unwrap();
    tokio::time::sleep(Duration::from_secs(30)).await;
    // Then nothing for 45 seconds.
    tokio::time::sleep(Duration::from_secs(46)).await;
    assert_eq!(ann.wire.closed_with().await, 1001);
}

#[tokio::test(start_paused = true)]
async fn a_client_that_hangs_up_leaves_cleanly_fr_collab_001() {
    let site = site().await;
    let ann = site.editor(user(1), "write", 11).await;
    let task = ann.wire.task;
    drop(ann.wire.tx);
    task.await.unwrap();
    assert_eq!(site.store.sessions(), Vec::new());
}

#[tokio::test(start_paused = true)]
async fn a_slow_reader_is_dropped_and_does_not_hold_the_others_back_fr_collab_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    // Bob never reads: his queue fills and he is dropped, and his presence goes with him.
    let bob = site.editor(user(2), "write", 12).await;
    bob.wire.send_binary(awareness(12, 1, &json!({})));
    for n in 0..1_500 {
        ann.set_seed(n);
        ann.acked().await;
        tokio::time::sleep(Duration::from_millis(20)).await;
    }
    // Without reading anything of what he was sent, his connection has ended and so has his session.
    settle().await;
    assert!(
        bob.wire.task.is_finished(),
        "his connection ended by itself"
    );
    assert_eq!(site.store.sessions().len(), 1, "only Ann's session is left");
    ann.set_seed(5_000);
    assert!(ann.acked().await > 0);
}

#[tokio::test(start_paused = true)]
async fn the_service_counts_connections_updates_and_refusals_for_the_metrics_nfr_ops_004() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    ann.add_item("i_aaaaaa", "x");
    ann.acked().await;
    let metrics = site.service.metrics().render();
    assert!(metrics.contains("dl_sync_connections 1"), "{metrics}");
    assert!(metrics.contains("dl_sync_documents_loaded 1"), "{metrics}");
    assert!(
        metrics.contains("dl_sync_updates_stored_total 1"),
        "{metrics}"
    );
    let mut bad = site.open();
    bad.send_auth("a.b.c");
    bad.closed_with().await;
    let metrics = site.service.metrics().render();
    assert!(
        metrics.contains("dl_sync_refusals_total{code=\"4401\"} 1"),
        "{metrics}"
    );
}

#[tokio::test(start_paused = true)]
async fn many_small_updates_that_compact_to_little_are_never_refused_for_size_fr_collab_001() {
    let limits = Limits {
        document_bytes: 2_000,
        compact_after_updates: 20,
        ..Limits::default()
    };
    let site = common::site_with(limits).await;
    let mut ann = site.editor(user(1), "write", 11).await;
    // Their sum is far above the limit, the document they make is not.
    for n in 0..120 {
        ann.set_seed(n);
        assert!(ann.acked().await > 0);
        tokio::time::sleep(Duration::from_millis(20)).await;
    }
    assert_eq!(ann.seed(), Some(119.0));
}

#[tokio::test(start_paused = true)]
async fn a_clock_beyond_what_a_browser_holds_is_malformed_fr_collab_004() {
    let site = site().await;
    for clock in [(1_u64 << 53) + 1, u64::MAX] {
        let mut ann = site.editor(user(1), "write", 11).await;
        ann.wire.send_binary(awareness(11, clock, &json!({})));
        assert_eq!(ann.wire.closed_with().await, 4400, "{clock}");
    }
    // The largest clock accepted can still be removed.
    let ann = site.editor(user(1), "write", 11).await;
    let mut bob = site.editor(user(2), "write", 12).await;
    ann.wire.send_binary(awareness(11, 1 << 53, &json!({})));
    assert!(matches!(bob.receive().await, Received::Awareness(_)));
    drop(ann);
    let Received::Awareness(update) = bob.receive().await else {
        panic!("a removal was expected");
    };
    assert_eq!(
        protocol::decode_awareness(&update).unwrap()[0].clock,
        (1 << 53) + 1
    );
}

#[tokio::test(start_paused = true)]
async fn updates_summing_past_the_limit_are_kept_when_the_document_still_fits_fr_collab_001() {
    let limits = Limits {
        document_bytes: 2_000,
        ..Limits::default()
    };
    let site = common::site_with(limits).await;
    let mut ann = site.editor(user(1), "write", 11).await;
    // The sum of the updates passes the limit before any compaction, the document stays small:
    // the size is measured, found within the limit, and nothing is refused.
    for n in 0..160 {
        ann.set_seed(n);
        assert!(ann.acked().await > 0);
        tokio::time::sleep(Duration::from_millis(20)).await;
    }
    assert_eq!(ann.seed(), Some(159.0));
}
