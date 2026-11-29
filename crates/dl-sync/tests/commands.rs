// SPDX-License-Identifier: AGPL-3.0-or-later
//! The command channel of the sync service (WP-M1-41; #172, decisions 2 and 10): restoring a
//! version and discarding changes change the draft only through a command the service handles in
//! the document's single writer. Written before the code.
#![allow(clippy::unwrap_used, clippy::expect_used)] // helpers of tests may panic

mod common;

use std::time::Duration;

use common::{Editor, Site, site, site_with, stored_content, user};
use dl_doc::Document;
use dl_doc::scratch::SCRATCH;
use dl_sync::config::Limits;
use dl_sync::store::{CommandKind, PendingCommand};
use proptest::prelude::*;
use serde_json::{Value, json};
use uuid::Uuid;

async fn settle() {
    tokio::time::sleep(Duration::from_millis(50)).await;
}

/// The content of a `scratch` document as the core materialises it, byte for byte: what a
/// version stores.
fn content(title: &str, seed: u32, items: &[&str]) -> Vec<u8> {
    let items: Vec<Value> = items
        .iter()
        .map(|id| json!({"id": id, "text": id, "props": {}}))
        .collect();
    let value = json!({
        "kind": "scratch", "schema_version": SCRATCH.version,
        "content": {"title": title, "settings": {"seed": seed}, "items": items},
    });
    Document::from_content(&SCRATCH, 9, &value)
        .unwrap()
        .materialise_bytes()
        .unwrap()
}

/// Everything an editor receives until nothing arrives for a while; control messages are
/// returned in order.
async fn drain(editor: &mut Editor) -> Vec<Value> {
    let mut controls = Vec::new();
    while let Ok(received) =
        tokio::time::timeout(Duration::from_millis(500), editor.receive()).await
    {
        if let common::Received::Control(message) = received {
            controls.push(message);
        }
    }
    controls
}

fn versions_of(controls: &[Value]) -> Vec<(i64, String)> {
    controls
        .iter()
        .filter(|message| message["type"] == "version")
        .map(|message| {
            (
                message["number"].as_i64().unwrap(),
                message["author_id"].as_str().unwrap_or("").to_owned(),
            )
        })
        .collect()
}

fn state_of(site: &Site, command: &PendingCommand) -> (String, Option<i32>, Option<String>) {
    let state = site.store.command_state(command.id).expect("the command");
    (state.status, state.version, state.reason)
}

/// Limits that keep the updates of a test in the store until it looks.
fn slow_compaction() -> Limits {
    Limits {
        compact_after_seconds: 1_000_000,
        ..Limits::default()
    }
}

// --- Criterion 1: restore --------------------------------------------------------------------

#[tokio::test(start_paused = true)]
async fn restoring_a_version_makes_a_new_version_equal_to_it_and_removes_nothing_fr_ver_002() {
    let site = site_with(slow_compaction()).await;
    let mut ann = site.editor(user(1), "write", 11).await;
    ann.set_seed(1);
    ann.acked().await;
    drop(ann);
    settle().await;
    // The last editor left: that is version 1.
    assert_eq!(site.store.versions(site.document).len(), 1);
    let first = site.store.versions(site.document)[0].materialised.clone();
    let mut bob = site.editor(user(2), "write", 12).await;
    bob.set_seed(2);
    bob.acked().await;
    let command = PendingCommand::new(site.document, CommandKind::Restore, 1, Some(user(3)));
    site.store.add_command(command.clone());
    let controls = drain(&mut bob).await;
    assert_eq!(bob.seed(), Some(1.0), "the editor follows the restore");
    let versions = site.store.versions(site.document);
    // Nothing is removed: the draft before the restore is kept as a version of its own, and the
    // restore is a new version after it.
    assert_eq!(versions.len(), 3);
    assert_eq!(
        versions.iter().map(|v| v.number).collect::<Vec<_>>(),
        [1, 2, 3]
    );
    assert!(
        versions[1].materialised != first,
        "the draft before the restore"
    );
    assert_eq!(versions[2].materialised, first, "equal to version 1");
    assert_eq!(versions[2].authors, [user(3)]);
    assert_eq!(stored_content(&site).as_bytes(), first.as_slice());
    assert_eq!(
        state_of(&site, &command),
        ("done".to_owned(), Some(3), None)
    );
    // The editors are told of both versions, the last one with the user who restored.
    assert_eq!(
        versions_of(&controls),
        [(2, user(2).to_string()), (3, user(3).to_string())]
    );
}

#[tokio::test(start_paused = true)]
async fn restoring_a_version_equal_to_the_draft_changes_nothing_fr_ver_002() {
    let site = site_with(slow_compaction()).await;
    let number =
        site.store
            .add_version_with(site.document, stored_content(&site).into_bytes(), false);
    let command = PendingCommand::new(site.document, CommandKind::Restore, number, Some(user(1)));
    site.store.add_command(command.clone());
    settle().await;
    assert_eq!(site.store.applied_updates(), 0, "no update");
    assert_eq!(
        site.store.versions(site.document).len(),
        1,
        "no new version"
    );
    assert_eq!(
        state_of(&site, &command),
        ("done".to_owned(), Some(number), None)
    );
}

fn small_content() -> impl Strategy<Value = (String, u32, Vec<String>)> {
    (
        "[a-z ]{0,20}",
        0u32..1000,
        proptest::collection::btree_set("i_[a-z]{6}", 0..4)
            .prop_map(|set| set.into_iter().collect::<Vec<_>>()),
    )
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(24))]

    /// For any draft S and any version C, the content after restore(C) is C.
    #[test]
    fn the_content_after_a_restore_equals_the_content_of_the_version_fr_ver_002(
        draft in small_content(),
        target in small_content(),
    ) {
        let runtime = tokio::runtime::Builder::new_current_thread()
            .enable_time()
            .start_paused(true)
            .build()
            .unwrap();
        runtime.block_on(async {
            let site = site_with(slow_compaction()).await;
            let ids: Vec<&str> = draft.2.iter().map(String::as_str).collect();
            let state = Document::from_content(
                &SCRATCH,
                9,
                &serde_json::from_slice(&content(&draft.0, draft.1, &ids)).unwrap(),
            )
            .unwrap();
            site.store.add_raw_update(
                site.document,
                &state.encode(&dl_doc::PartId::Root).unwrap(),
            );
            let ids: Vec<&str> = target.2.iter().map(String::as_str).collect();
            let wanted = content(&target.0, target.1, &ids);
            let number = site.store.add_version_with(site.document, wanted.clone(), false);
            let command =
                PendingCommand::new(site.document, CommandKind::Restore, number, Some(user(1)));
            site.store.add_command(command.clone());
            settle().await;
            let state = state_of(&site, &command);
            assert_eq!(state.0, "done", "{state:?}");
            assert_eq!(stored_content(&site).as_bytes(), wanted.as_slice());
        });
    }
}

// --- Criterion 2: discard, for every connected editor -------------------------------------------

#[tokio::test(start_paused = true)]
async fn discarding_returns_every_editor_to_the_published_content_and_they_converge_fr_ver_003() {
    let site = site_with(slow_compaction()).await;
    let mut ann = site.editor(user(1), "write", 11).await;
    let mut bob = site.editor(user(2), "write", 12).await;
    let mut viewer = site.editor(user(4), "read", 14).await;
    ann.set_seed(1);
    ann.add_item("i_aaaaaa", "ann");
    ann.acked().await;
    ann.acked().await;
    let published = site
        .store
        .add_version_with(site.document, content("", 7, &["i_pppppp"]), true);
    drain(&mut bob).await;
    // Bob types at the moment the command is taken.
    bob.add_item("i_bbbbbb", "bob");
    let command = PendingCommand::new(
        site.document,
        CommandKind::Discard,
        published,
        Some(user(1)),
    );
    site.store.add_command(command.clone());
    drain(&mut ann).await;
    drain(&mut bob).await;
    drain(&mut viewer).await;
    assert_eq!(
        state_of(&site, &command).0,
        "done",
        "{:?}",
        state_of(&site, &command)
    );
    let mut carol = site.editor(user(5), "write", 15).await;
    drain(&mut carol).await;
    for editor in [&ann, &bob, &viewer, &carol] {
        assert_eq!(editor.seed(), Some(7.0), "the published content");
        assert!(
            !editor.item_ids().contains(&"i_aaaaaa".to_owned()),
            "what was typed before the command is gone"
        );
        assert!(editor.item_ids().contains(&"i_pppppp".to_owned()));
    }
    // Whatever the order bob's edit and the command were taken in, everyone has the same
    // document, and it is what the store holds.
    assert_eq!(ann.item_ids(), bob.item_ids());
    assert_eq!(ann.item_ids(), viewer.item_ids());
    assert_eq!(ann.item_ids(), carol.item_ids());
    let stored: Value = serde_json::from_str(&stored_content(&site)).unwrap();
    let ids: Vec<String> = stored["content"]["items"]
        .as_array()
        .unwrap()
        .iter()
        .map(|item| item["id"].as_str().unwrap().to_owned())
        .collect();
    assert_eq!(ids, ann.item_ids());
}

// --- Criterion 3: idempotence --------------------------------------------------------------------

#[tokio::test(start_paused = true)]
async fn a_command_handled_twice_after_a_restart_changes_the_draft_once_fr_ver_002() {
    let mut site = site_with(slow_compaction()).await;
    let wanted = content("kept", 5, &["i_aaaaaa"]);
    let number = site
        .store
        .add_version_with(site.document, wanted.clone(), false);
    // The service stores the update and the mark fails: the restart between the two.
    site.store.set_failing_finish(true);
    let command = PendingCommand::new(site.document, CommandKind::Restore, number, Some(user(1)));
    site.store.add_command(command.clone());
    settle().await;
    assert_eq!(state_of(&site, &command).0, "pending");
    assert_eq!(site.store.applied_updates(), 1, "the update is stored");
    site.restart().await;
    settle().await;
    assert_eq!(state_of(&site, &command).0, "pending", "still not marked");
    // An editor types after the restore, before the command is marked: the second handling must
    // neither replace again nor report a version that holds the typing.
    let mut ann = site.editor(user(2), "write", 12).await;
    ann.set_seed(9);
    ann.acked().await;
    site.store.set_failing_finish(false);
    site.idle(&ann.wire, 40).await;
    let (status, version, _) = state_of(&site, &command);
    assert_eq!(status, "done");
    assert_eq!(site.store.applied_updates(), 1, "once");
    let version = usize::try_from(version.expect("a version")).unwrap();
    assert_eq!(
        site.store.versions(site.document)[version - 1].materialised,
        wanted,
        "the version reported is the restored content, not the draft since"
    );
    let stored: Value = serde_json::from_str(&stored_content(&site)).unwrap();
    assert_eq!(
        stored["content"]["settings"]["seed"], 9.0,
        "the typing stays"
    );
    drain(&mut ann).await;
    assert_eq!(
        ann.seed(),
        Some(9.0),
        "the editor's typing is not replaced again"
    );
}

#[tokio::test(start_paused = true)]
async fn a_restore_the_draft_already_equals_reports_a_version_of_that_content_fr_ver_002() {
    let site = site_with(slow_compaction()).await;
    let mut ann = site.editor(user(1), "write", 11).await;
    ann.set_seed(4);
    ann.acked().await;
    let wanted = stored_content(&site).into_bytes();
    let number = site
        .store
        .add_version_with(site.document, wanted.clone(), false);
    // The draft moves and comes back: it equals the version, with changes no version covers.
    ann.set_seed(5);
    ann.acked().await;
    ann.set_seed(4);
    ann.acked().await;
    let command = PendingCommand::new(site.document, CommandKind::Restore, number, Some(user(1)));
    site.store.add_command(command.clone());
    drain(&mut ann).await;
    let (status, version, _) = state_of(&site, &command);
    assert_eq!(status, "done");
    assert_eq!(site.store.applied_updates(), 0, "nothing to store");
    let version = usize::try_from(version.expect("a version")).unwrap();
    assert_eq!(
        site.store.versions(site.document)[version - 1].materialised,
        wanted
    );
}

#[tokio::test(start_paused = true)]
async fn a_broken_document_never_writes_the_restore_it_could_not_store_fr_ver_002() {
    let site = site_with(slow_compaction()).await;
    let draft = Document::from_content(
        &SCRATCH,
        9,
        &serde_json::from_slice(&content("draft", 1, &[])).unwrap(),
    )
    .unwrap();
    site.store
        .add_raw_update(site.document, &draft.encode(&dl_doc::PartId::Root).unwrap());
    let before = stored_content(&site);
    let wanted = content("kept", 5, &[]);
    let number = site
        .store
        .add_version_with(site.document, wanted.clone(), false);
    // The document is loaded for the command alone, with an update still to fold; storing the
    // restore fails.
    site.store.set_failing_apply(true);
    let command = PendingCommand::new(site.document, CommandKind::Restore, number, Some(user(1)));
    site.store.add_command(command.clone());
    settle().await;
    assert_eq!(state_of(&site, &command).0, "pending");
    assert_eq!(
        site.store.compactions(),
        0,
        "nothing is folded after a failure"
    );
    assert_eq!(site.store.snapshot_seq(site.document), 0);
    assert_eq!(
        stored_content(&site),
        before,
        "the unstored restore is nowhere"
    );
    // The next attempt restores correctly.
    site.store.set_failing_apply(false);
    tokio::time::sleep(Duration::from_secs(31)).await;
    assert_eq!(state_of(&site, &command).0, "done");
    assert_eq!(stored_content(&site).as_bytes(), wanted.as_slice());
}

#[tokio::test(start_paused = true)]
async fn the_same_command_noticed_twice_is_handled_once_fr_ver_002() {
    let site = site_with(slow_compaction()).await;
    let number = site
        .store
        .add_version_with(site.document, content("kept", 5, &[]), false);
    let command = PendingCommand::new(site.document, CommandKind::Restore, number, Some(user(1)));
    site.store.add_command(command.clone());
    site.store.add_command(command.clone());
    settle().await;
    assert_eq!(state_of(&site, &command).0, "done");
    assert_eq!(site.store.applied_updates(), 1);
    // A notification that arrives after the command is done changes nothing.
    site.store.wake_commands();
    settle().await;
    assert_eq!(site.store.applied_updates(), 1);
}

// --- Criterion 4: loading and start-up -----------------------------------------------------------

#[tokio::test(start_paused = true)]
async fn a_document_that_is_not_loaded_is_loaded_for_its_command_fr_ver_003() {
    let site = site_with(slow_compaction()).await;
    let published = site
        .store
        .add_version_with(site.document, content("published", 3, &[]), true);
    let command = PendingCommand::new(
        site.document,
        CommandKind::Discard,
        published,
        Some(user(1)),
    );
    // Nobody is connected: the service has not loaded the document.
    assert!(
        site.service
            .metrics()
            .render()
            .contains("dl_sync_documents_loaded 0\n")
    );
    site.store.add_command(command.clone());
    settle().await;
    assert_eq!(state_of(&site, &command).0, "done");
    assert_eq!(
        stored_content(&site).as_bytes(),
        site.store
            .versions(site.document)
            .last()
            .unwrap()
            .materialised
            .as_slice()
    );
    // Nobody holds it afterwards: the document is folded and unloaded.
    assert_eq!(site.store.stored(site.document).1.len(), 0);
    assert!(
        site.service
            .metrics()
            .render()
            .contains("dl_sync_documents_loaded 0\n")
    );
}

#[tokio::test(start_paused = true)]
async fn commands_waiting_at_start_up_are_handled_in_order_fr_ver_002() {
    let mut site = site_with(slow_compaction()).await;
    let one = site
        .store
        .add_version_with(site.document, content("one", 1, &[]), false);
    let two = site
        .store
        .add_version_with(site.document, content("two", 2, &[]), false);
    // Two commands were stored while the service was down; the later one wins.
    site.service.abort();
    let first = PendingCommand::new(site.document, CommandKind::Restore, one, Some(user(1)));
    let second = PendingCommand::new(site.document, CommandKind::Restore, two, Some(user(1)));
    site.store.add_command(first.clone());
    site.store.add_command(second.clone());
    settle().await;
    assert_eq!(state_of(&site, &first).0, "pending");
    site.restart().await;
    settle().await;
    assert_eq!(state_of(&site, &first).0, "done");
    assert_eq!(state_of(&site, &second).0, "done");
    let stored: Value = serde_json::from_str(&stored_content(&site)).unwrap();
    assert_eq!(stored["content"]["settings"]["seed"], 2.0);
}

// --- Refusals ------------------------------------------------------------------------------------

#[tokio::test(start_paused = true)]
async fn a_command_the_draft_cannot_take_fails_and_leaves_the_draft_alone_fr_ver_002() {
    let site = site_with(slow_compaction()).await;
    let mut ann = site.editor(user(1), "write", 11).await;
    ann.set_seed(4);
    ann.acked().await;
    let long = "x".repeat(300);
    let wrong_kind = br#"{"kind":"sheet","schema_version":2,"content":{}}"#.to_vec();
    let too_long = format!(
        r#"{{"kind":"scratch","schema_version":{},"content":{{"title":"{long}"}}}}"#,
        SCRATCH.version
    )
    .into_bytes();
    let missing = 99;
    let cases = [
        (
            site.store
                .add_version_with(site.document, wrong_kind, false),
            "wrong_kind",
        ),
        (
            site.store.add_version_with(site.document, too_long, false),
            "too_long",
        ),
        (
            site.store
                .add_version_with(site.document, b"not json".to_vec(), false),
            "malformed",
        ),
        (missing, "version_not_found"),
    ];
    let before = stored_content(&site);
    for (number, reason) in cases {
        let command =
            PendingCommand::new(site.document, CommandKind::Restore, number, Some(user(1)));
        site.store.add_command(command.clone());
        drain(&mut ann).await;
        assert_eq!(
            state_of(&site, &command),
            ("failed".to_owned(), None, Some(reason.to_owned()))
        );
        assert_eq!(
            stored_content(&site),
            before,
            "{reason}: the draft is unchanged"
        );
        assert_eq!(ann.seed(), Some(4.0));
    }
}

#[tokio::test(start_paused = true)]
async fn a_command_on_a_document_that_is_gone_fails_fr_ver_002() {
    let site = site().await;
    let command = PendingCommand::new(Uuid::new_v4(), CommandKind::Restore, 1, Some(user(1)));
    site.store.add_command(command.clone());
    settle().await;
    assert_eq!(
        state_of(&site, &command),
        (
            "failed".to_owned(),
            None,
            Some("document_not_found".to_owned())
        )
    );
}

// --- Named versions and publications reach the editors (#172, decision 10) ----------------------

#[tokio::test(start_paused = true)]
async fn a_named_version_and_a_publication_reach_the_editors_as_version_frames_fr_ver_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    let mut viewer = site.editor(user(2), "read", 12).await;
    let number = site
        .store
        .add_version_with(site.document, content("", 0, &[]), true);
    let command = PendingCommand::new(site.document, CommandKind::Announce, number, Some(user(1)));
    site.store.add_command(command.clone());
    for editor in [&mut ann, &mut viewer] {
        let controls = drain(editor).await;
        let frame = controls
            .iter()
            .find(|message| message["type"] == "version")
            .expect("a version frame");
        assert_eq!(frame["number"], number);
        assert_eq!(frame["kind"], "named");
        assert_eq!(frame["author_id"], user(1).to_string());
    }
    assert_eq!(state_of(&site, &command).0, "done");
}

#[tokio::test(start_paused = true)]
async fn announcing_a_version_of_a_document_nobody_holds_loads_nothing_fr_ver_001() {
    let site = site().await;
    let command = PendingCommand::new(site.document, CommandKind::Announce, 1, None);
    site.store.add_command(command.clone());
    settle().await;
    assert_eq!(state_of(&site, &command).0, "done");
    assert!(
        site.service
            .metrics()
            .render()
            .contains("dl_sync_documents_loaded 0\n")
    );
}

// --- Trouble with the store, and limits ------------------------------------------------------------

#[tokio::test(start_paused = true)]
async fn a_version_that_cannot_be_read_leaves_the_command_pending_and_the_draft_alone_fr_ver_002() {
    let site = site_with(slow_compaction()).await;
    let wanted = content("kept", 5, &[]);
    let number = site
        .store
        .add_version_with(site.document, wanted.clone(), false);
    let before = stored_content(&site);
    site.store.set_failing_content(true);
    let command = PendingCommand::new(site.document, CommandKind::Restore, number, Some(user(1)));
    site.store.add_command(command.clone());
    settle().await;
    assert_eq!(state_of(&site, &command).0, "pending");
    assert_eq!(stored_content(&site), before);
    assert_eq!(site.store.applied_updates(), 0);
    // The next poll finds the store well again.
    site.store.set_failing_content(false);
    tokio::time::sleep(Duration::from_secs(31)).await;
    assert_eq!(state_of(&site, &command).0, "done");
    assert_eq!(stored_content(&site).as_bytes(), wanted.as_slice());
}

#[tokio::test(start_paused = true)]
async fn a_draft_that_cannot_be_recorded_first_is_not_replaced_fr_ver_002() {
    let site = site_with(slow_compaction()).await;
    let mut ann = site.editor(user(1), "write", 11).await;
    ann.set_seed(1);
    ann.acked().await;
    let number = site
        .store
        .add_version_with(site.document, content("kept", 5, &[]), false);
    // The draft has changes no version covers, and a version cannot be written: the command
    // must not replace what nothing records.
    ann.set_seed(2);
    ann.acked().await;
    site.store.set_failing_versions(true);
    let command = PendingCommand::new(site.document, CommandKind::Restore, number, Some(user(1)));
    site.store.add_command(command.clone());
    drain(&mut ann).await;
    assert_eq!(state_of(&site, &command).0, "pending");
    assert_eq!(site.store.applied_updates(), 0, "nothing replaced");
    assert_eq!(ann.seed(), Some(2.0));
    site.store.set_failing_versions(false);
    site.idle(&ann.wire, 40).await;
    drain(&mut ann).await;
    assert_eq!(state_of(&site, &command).0, "done");
    assert_eq!(ann.seed(), Some(5.0));
    assert_eq!(site.store.versions(site.document).len(), 3);
}

#[tokio::test(start_paused = true)]
async fn a_restore_larger_than_the_document_limit_fails_and_keeps_the_draft_fr_ver_002() {
    let site = site_with(Limits {
        document_bytes: 1_500,
        ..slow_compaction()
    })
    .await;
    let mut ann = site.editor(user(1), "write", 11).await;
    ann.set_seed(3);
    ann.acked().await;
    let words = "word ".repeat(150);
    let ids = ["i_aaaaaa", "i_bbbbbb", "i_cccccc"];
    let items: Vec<Value> = ids
        .iter()
        .map(|id| json!({"id": id, "text": words, "props": {}}))
        .collect();
    let big = Document::from_content(
        &SCRATCH,
        9,
        &json!({"kind": "scratch", "schema_version": SCRATCH.version,
            "content": {"items": items}}),
    )
    .unwrap()
    .materialise_bytes()
    .unwrap();
    let number = site.store.add_version_with(site.document, big, false);
    let command = PendingCommand::new(site.document, CommandKind::Restore, number, Some(user(1)));
    site.store.add_command(command.clone());
    drain(&mut ann).await;
    assert_eq!(
        state_of(&site, &command),
        ("failed".to_owned(), None, Some("too_large".to_owned()))
    );
    assert_eq!(site.store.applied_updates(), 0);
    assert_eq!(ann.seed(), Some(3.0));
    assert_eq!(ann.item_ids(), Vec::<String>::new());
}

#[tokio::test(start_paused = true)]
async fn a_restore_with_editors_connected_folds_the_updates_it_adds_and_keeps_the_document_fr_ver_002()
 {
    let site = site_with(Limits {
        compact_after_updates: 2,
        ..slow_compaction()
    })
    .await;
    let mut ann = site.editor(user(1), "write", 11).await;
    ann.set_seed(1);
    ann.acked().await;
    let wanted = content("kept", 5, &[]);
    let number = site
        .store
        .add_version_with(site.document, wanted.clone(), false);
    let command = PendingCommand::new(site.document, CommandKind::Restore, number, Some(user(1)));
    site.store.add_command(command.clone());
    drain(&mut ann).await;
    assert_eq!(state_of(&site, &command).0, "done");
    assert!(site.store.compactions() > 0, "folded after the command");
    // The editor still holds the document: it types on, and a second command follows.
    ann.set_seed(7);
    ann.acked().await;
    let again = PendingCommand::new(site.document, CommandKind::Restore, number, Some(user(1)));
    site.store.add_command(again.clone());
    drain(&mut ann).await;
    assert_eq!(state_of(&site, &again).0, "done");
    assert_eq!(ann.seed(), Some(5.0));
}

#[tokio::test(start_paused = true)]
async fn commands_noticed_together_are_all_handled_in_order_fr_ver_002() {
    let site = site_with(slow_compaction()).await;
    let one = site
        .store
        .add_version_with(site.document, content("one", 1, &[]), false);
    let two = site
        .store
        .add_version_with(site.document, content("two", 2, &[]), false);
    // Both are added before the service reads: it is woken twice and reads both at once.
    let first = PendingCommand::new(site.document, CommandKind::Restore, one, Some(user(1)));
    let second = PendingCommand::new(site.document, CommandKind::Restore, two, Some(user(1)));
    site.store.add_command(first.clone());
    site.store.add_command(second.clone());
    settle().await;
    assert_eq!(state_of(&site, &first).0, "done");
    assert_eq!(state_of(&site, &second).0, "done");
    let stored: Value = serde_json::from_str(&stored_content(&site)).unwrap();
    assert_eq!(
        stored["content"]["settings"]["seed"], 2.0,
        "the later command wins"
    );
}
