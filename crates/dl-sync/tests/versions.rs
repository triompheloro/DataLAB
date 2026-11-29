// SPDX-License-Identifier: AGPL-3.0-or-later
//! The sync service cuts versions (WP-M1-40, acceptance criterion 1; #172, decision 1): one every
//! 10 minutes of activity, one when the last editor leaves, and one before a compaction would fold
//! updates that no version covers, so that the authors never depend on rows compaction deletes.
//! Written before the code.
#![allow(clippy::unwrap_used, clippy::expect_used)] // helpers of tests may panic

mod common;

use std::time::Duration;

use common::{Editor, Received, Site, Token, site, site_with, user};
use dl_sync::clock::Clock;
use dl_sync::config::Limits;
use serde_json::Value;
use uuid::Uuid;

/// Updates are compacted only when many accumulate: the rule of the 10 minutes shows alone.
fn slow_compaction() -> Limits {
    Limits {
        compact_after_seconds: 1_000_000,
        ..Limits::default()
    }
}

async fn settle() {
    tokio::time::sleep(Duration::from_millis(50)).await;
}

/// Lets `seconds` pass while the editor stays connected: a token lasts 5 minutes, so a new one
/// is sent every 200 seconds, as a browser does.
async fn pass(site: &Site, editor: &Editor, who: Uuid, access: &str, seconds: u64) {
    let mut left = seconds;
    while left > 0 {
        let step = left.min(200);
        site.idle(&editor.wire, step).await;
        let token = Token::new(who, site.document, access, site.clock.unix_seconds(), 300).sign();
        editor
            .wire
            .send_text(&serde_json::json!({"type": "refresh", "token": token}));
        left -= step;
    }
}

/// An editor connecting now, whatever the clock shows.
async fn now(site: &Site, who: Uuid, access: &str, client: u64) -> Editor {
    let mut editor = Editor::new(site.open(), client);
    let token = Token::new(who, site.document, access, site.clock.unix_seconds(), 300).sign();
    editor.wire.send_auth(&token);
    editor.handshake().await;
    editor
}

/// Reads until a `version` message arrives.
async fn next_version(editor: &mut Editor) -> Value {
    loop {
        if let Received::Control(message) = editor.receive().await {
            if message["type"] == "version" {
                return message;
            }
        }
    }
}

fn seed_of(materialised: &[u8]) -> f64 {
    let content: Value = serde_json::from_slice(materialised).unwrap();
    content["content"]["settings"]["seed"].as_f64().unwrap()
}

#[tokio::test(start_paused = true)]
async fn an_automatic_version_is_cut_after_10_minutes_of_activity_fr_ver_001() {
    let site = site_with(slow_compaction()).await;
    let mut ann = site.editor(user(1), "write", 11).await;
    ann.set_seed(1);
    let covered = ann.acked().await;
    pass(&site, &ann, user(1), "write", 590).await;
    assert_eq!(site.store.versions(site.document).len(), 0, "not yet");
    pass(&site, &ann, user(1), "write", 20).await;
    let versions = site.store.versions(site.document);
    assert_eq!(versions.len(), 1);
    let version = &versions[0];
    assert_eq!((version.number, version.kind.as_str()), (1, "automatic"));
    assert_eq!(version.covered_seq, covered);
    assert_eq!(version.authors, [user(1)]);
    assert_eq!(seed_of(&version.materialised), 1.0);
    assert!(version.at >= common::START + 590);
    let message = next_version(&mut ann).await;
    assert_eq!(message["number"], 1);
    assert_eq!(message["kind"], "automatic");
    assert_eq!(message["author_id"], user(1).to_string());
    // Nothing changed since: no other version, however long the document stays open.
    pass(&site, &ann, user(1), "write", 1_200).await;
    assert_eq!(site.store.versions(site.document).len(), 1);
}

#[tokio::test(start_paused = true)]
async fn a_version_holds_the_state_it_covers_and_the_authors_since_the_previous_one_fr_ver_001() {
    let site = site_with(slow_compaction()).await;
    let mut ann = site.editor(user(1), "write", 11).await;
    ann.set_seed(1);
    ann.acked().await;
    pass(&site, &ann, user(1), "write", 610).await;
    let mut bob = now(&site, user(2), "write", 12).await;
    bob.set_seed(2);
    bob.acked().await;
    pass(&site, &bob, user(2), "write", 610).await;
    let versions = site.store.versions(site.document);
    assert_eq!(versions.len(), 2);
    // Each version has exactly the state it covers, whatever came after it.
    assert_eq!(seed_of(&versions[0].materialised), 1.0);
    assert_eq!(seed_of(&versions[1].materialised), 2.0);
    assert_eq!(versions[0].authors, [user(1)]);
    assert_eq!(
        versions[1].authors,
        [user(2)],
        "the authors since the previous version"
    );
    assert_eq!(versions[1].number, 2);
    assert!(versions[1].covered_seq > versions[0].covered_seq);
}

#[tokio::test(start_paused = true)]
async fn the_authors_survive_a_compaction_between_two_versions_fr_ver_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    let mut bob = site.editor(user(2), "write", 12).await;
    ann.set_seed(1);
    ann.acked().await;
    bob.set_seed(2);
    bob.acked().await;
    site.idle(&ann.wire, 70).await;
    // The compaction deleted the rows that carry the users; the version has them.
    assert_eq!(site.store.stored(site.document).1, Vec::new());
    let versions = site.store.versions(site.document);
    assert_eq!(versions.len(), 1, "cut before the compaction");
    assert_eq!(versions[0].authors, [user(1), user(2)]);
    assert_eq!(
        versions[0].covered_seq,
        site.store.snapshot_seq(site.document)
    );
    assert_eq!(seed_of(&versions[0].materialised), 2.0);
    // The next version names only those who edited since.
    let mut carol = site.editor(user(3), "write", 13).await;
    carol.set_seed(3);
    carol.acked().await;
    site.idle(&carol.wire, 70).await;
    let versions = site.store.versions(site.document);
    assert_eq!(versions.len(), 2);
    assert_eq!(versions[1].authors, [user(3)]);
}

#[tokio::test(start_paused = true)]
async fn a_compaction_waits_when_no_version_can_be_cut_fr_ver_001() {
    let site = site().await;
    let mut ann = site.editor(user(1), "write", 11).await;
    site.store.set_failing_versions(true);
    ann.set_seed(5);
    ann.acked().await;
    site.idle(&ann.wire, 70).await;
    // The updates, and so their authors, stay where they are.
    assert_eq!(site.store.stored(site.document).1.len(), 1);
    assert_eq!(site.store.compactions(), 0);
    site.store.set_failing_versions(false);
    site.idle(&ann.wire, 70).await;
    assert_eq!(site.store.stored(site.document).1, Vec::new());
    assert_eq!(site.store.versions(site.document)[0].authors, [user(1)]);
}

#[tokio::test(start_paused = true)]
async fn a_failed_cut_is_tried_again_after_10_more_minutes_fr_ver_001() {
    let site = site_with(slow_compaction()).await;
    let mut ann = site.editor(user(1), "write", 11).await;
    site.store.set_failing_versions(true);
    ann.set_seed(1);
    ann.acked().await;
    pass(&site, &ann, user(1), "write", 610).await;
    assert_eq!(site.store.versions(site.document).len(), 0);
    site.store.set_failing_versions(false);
    pass(&site, &ann, user(1), "write", 610).await;
    assert_eq!(site.store.versions(site.document).len(), 1);
}

#[tokio::test(start_paused = true)]
async fn a_version_is_cut_when_the_last_editor_leaves_fr_ver_001() {
    let site = site_with(slow_compaction()).await;
    let mut ann = site.editor(user(1), "write", 11).await;
    let bob = site.editor(user(2), "write", 12).await;
    let mut carol = site.editor(user(3), "read", 13).await;
    ann.set_seed(7);
    ann.acked().await;
    drop(bob);
    settle().await;
    assert!(
        site.store.versions(site.document).is_empty(),
        "an editor remains"
    );
    drop(ann);
    settle().await;
    let versions = site.store.versions(site.document);
    assert_eq!(versions.len(), 1);
    assert_eq!(versions[0].authors, [user(1)]);
    assert_eq!(seed_of(&versions[0].materialised), 7.0);
    // A reader who stays is told.
    let message = next_version(&mut carol).await;
    assert_eq!(message["number"], 1);
    assert_eq!(message["author_id"], user(1).to_string());
}

#[tokio::test(start_paused = true)]
async fn opening_and_closing_a_document_without_a_change_cuts_nothing_fr_ver_001() {
    let site = site().await;
    let ann = site.editor(user(1), "write", 11).await;
    drop(ann);
    settle().await;
    assert_eq!(site.store.versions(site.document).len(), 0);
}

#[tokio::test(start_paused = true)]
async fn a_version_another_service_cut_over_the_same_updates_is_not_repeated_fr_ver_003() {
    let site = site_with(slow_compaction()).await;
    let mut ann = site.editor(user(1), "write", 11).await;
    ann.set_seed(1);
    let covered = ann.acked().await;
    // The API service publishes: a version over everything stored so far.
    site.store.add_version_covering(site.document, covered);
    pass(&site, &ann, user(1), "write", 610).await;
    drop(ann);
    settle().await;
    assert_eq!(site.store.versions(site.document).len(), 1);
}

#[tokio::test(start_paused = true)]
async fn a_restarted_service_knows_what_the_versions_cover_fr_ver_001() {
    let mut site = site_with(slow_compaction()).await;
    let mut ann = site.editor(user(1), "write", 11).await;
    ann.set_seed(1);
    ann.acked().await;
    pass(&site, &ann, user(1), "write", 610).await;
    assert_eq!(site.store.versions(site.document).len(), 1);
    site.restart().await;
    let again = now(&site, user(2), "write", 12).await;
    drop(again);
    settle().await;
    assert_eq!(
        site.store.versions(site.document).len(),
        1,
        "nothing new to cover"
    );
    // Updates stored after the last version are found again at loading.
    let mut bob = now(&site, user(2), "write", 13).await;
    bob.set_seed(2);
    bob.acked().await;
    site.service.abort();
    site.restart().await;
    let last = now(&site, user(3), "write", 14).await;
    drop(last);
    settle().await;
    let versions = site.store.versions(site.document);
    assert_eq!(versions.len(), 2);
    assert_eq!(versions[1].authors, [user(2)]);
}
