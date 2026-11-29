// SPDX-License-Identifier: AGPL-3.0-or-later
//! `diff`: the elements added, removed and changed between two documents, by identifier
//! (`FR-VER-002`; #172). Written before the code.

use proptest::prelude::*;
use serde_json::{Value, json};

use super::replacing::contents;
use crate::ChangeKind::{Added, Changed, Removed};
use crate::scratch::SCRATCH;
use crate::{Change, ChangeKind, LoadError, diff};

#[allow(clippy::needless_pass_by_value)]
fn whole(body: Value) -> Value {
    json!({ "kind": "scratch", "schema_version": 2, "content": body })
}

fn paths(changes: &[Change]) -> Vec<(String, ChangeKind)> {
    changes.iter().map(|c| (c.path.clone(), c.kind)).collect()
}

fn between(a: &Value, b: &Value) -> Vec<(String, ChangeKind)> {
    paths(&diff(&SCRATCH, a, b).unwrap())
}

/// The change list read the other way round.
fn inverse(changes: &[Change]) -> Vec<Change> {
    let mut inverted: Vec<Change> = changes
        .iter()
        .map(|change| Change {
            path: change.path.clone(),
            kind: match change.kind {
                ChangeKind::Added => ChangeKind::Removed,
                ChangeKind::Removed => ChangeKind::Added,
                ChangeKind::Changed => ChangeKind::Changed,
            },
        })
        .collect();
    inverted.sort();
    inverted
}

proptest! {
    #![proptest_config(ProptestConfig { cases: 256, ..ProptestConfig::default() })]

    #[test]
    fn identical_documents_have_no_difference_fr_ver_002(a in contents()) {
        prop_assert!(diff(&SCRATCH, &a, &a).unwrap().is_empty());
    }

    #[test]
    fn the_difference_of_a_and_b_is_the_inverse_of_that_of_b_and_a_fr_ver_002(
        a in contents(),
        b in contents(),
    ) {
        let forward = diff(&SCRATCH, &a, &b).unwrap();
        let backward = diff(&SCRATCH, &b, &a).unwrap();
        prop_assert_eq!(inverse(&forward), backward);
    }
}

#[test]
fn documents_that_materialise_alike_are_identical_fr_ver_002() {
    let a = whole(json!({ "items": [{ "id": "i_aaaaaa" }] }));
    let b = whole(json!({
        "title": "",
        "items": [{ "id": "i_aaaaaa", "text": "" }],
        "tags": {},
    }));
    assert_eq!(between(&a, &b), Vec::new());
}

#[test]
fn it_lists_exactly_what_was_added_removed_and_changed_fr_ver_002() {
    let a = whole(json!({
        "title": "one",
        "settings": { "seed": 1.0 },
        "items": [
            { "id": "i_aaaaaa", "text": "keep", "label": "x" },
            { "id": "i_bbbbbb", "text": "gone" },
            { "id": "i_cccccc", "done": true },
        ],
        "tags": { "g_1": { "name": "a" }, "g_2": {} },
        "grid": [[0, 0, "a"], [1, 1, "b"], [2, 2, "c"]],
    }));
    let b = whole(json!({
        "title": "two",
        "items": [
            { "id": "i_aaaaaa", "text": "kept", "label": "x" },
            { "id": "i_cccccc", "done": true, "props": { "colour": "red" } },
            { "id": "i_dddddd" },
        ],
        "tags": { "g_1": { "name": "a" }, "g_3": {} },
        "grid": [[0, 0, "a"], [1, 1, "B"], [3, 3, "d"]],
    }));
    let mut expected = vec![
        ("title", Changed),
        ("settings/seed", Changed),
        ("items/i_aaaaaa/text", Changed),
        ("items/i_bbbbbb", Removed),
        ("items/i_cccccc/props/colour", Changed),
        ("items/i_dddddd", Added),
        ("tags/g_2", Removed),
        ("tags/g_3", Added),
        ("grid/1:1", Changed),
        ("grid/2:2", Removed),
        ("grid/3:3", Added),
    ];
    expected.sort_by(|x, y| (x.0, x.1).cmp(&(y.0, y.1)));
    let expected: Vec<(String, ChangeKind)> = expected
        .into_iter()
        .map(|(path, kind)| (path.to_owned(), kind))
        .collect();
    assert_eq!(between(&a, &b), expected);
}

#[test]
fn a_moved_item_is_reported_as_changed_fr_ver_002() {
    let a = whole(json!({ "items": [
        { "id": "i_aaaaaa" }, { "id": "i_bbbbbb" }, { "id": "i_cccccc" },
    ] }));
    let b = whole(json!({ "items": [
        { "id": "i_bbbbbb" }, { "id": "i_cccccc" }, { "id": "i_aaaaaa" },
    ] }));
    let changed: Vec<String> = between(&a, &b)
        .into_iter()
        .inspect(|(_, kind)| assert_eq!(*kind, ChangeKind::Changed))
        .map(|(path, _)| path)
        .collect();
    assert!(
        changed.contains(&"items/i_aaaaaa".to_owned()),
        "{changed:?}"
    );
    assert!(changed.iter().all(|path| path.starts_with("items/")));
}

#[test]
fn a_value_that_appears_or_disappears_is_a_change_fr_ver_002() {
    let a = whole(json!({ "items": [{ "id": "i_aaaaaa" }] }));
    let b =
        whole(json!({ "items": [{ "id": "i_aaaaaa", "rank": 3.0, "props": { "colour": "c" } }] }));
    assert_eq!(
        between(&a, &b),
        vec![
            (
                "items/i_aaaaaa/props/colour".to_owned(),
                ChangeKind::Changed
            ),
            ("items/i_aaaaaa/rank".to_owned(), ChangeKind::Changed),
        ]
    );
}

#[test]
fn an_older_document_is_compared_in_the_current_schema_fr_ver_002() {
    let old = json!({
        "kind": "scratch",
        "schema_version": 1,
        "content": { "items": [{ "id": "i_aaaaaa", "name": "n" }] },
    });
    let new = whole(json!({ "items": [{ "id": "i_aaaaaa", "label": "n" }] }));
    assert_eq!(between(&old, &new), Vec::new());
}

#[test]
fn it_refuses_a_document_that_breaks_the_kind_fr_ver_002() {
    let good = whole(json!({}));
    let bad = whole(json!({ "title": "x".repeat(201) }));
    assert!(matches!(
        diff(&SCRATCH, &good, &bad),
        Err(LoadError::Rejected(_))
    ));
    assert!(matches!(
        diff(&SCRATCH, &bad, &good),
        Err(LoadError::Rejected(_))
    ));
    let other = json!({ "kind": "sheet", "schema_version": 2, "content": {} });
    assert!(matches!(
        diff(&SCRATCH, &good, &other),
        Err(LoadError::WrongKind { .. })
    ));
}

#[test]
fn a_signed_zero_is_a_difference_fr_ver_002() {
    let at = |rank: f64| whole(json!({ "items": [{ "id": "i_aaaaaa", "rank": rank }] }));
    assert_eq!(
        between(&at(-0.0), &at(0.0)),
        vec![("items/i_aaaaaa/rank".to_owned(), Changed)]
    );
    assert_eq!(
        between(&at(0.0), &at(-0.0)),
        vec![("items/i_aaaaaa/rank".to_owned(), Changed)]
    );
    assert_eq!(between(&at(1.0), &at(1.0)), Vec::new());
    let cell = |value: &str| whole(json!({ "grid": [[0, 0, value]] }));
    assert_eq!(between(&cell("a"), &cell("a")), Vec::new());
}
