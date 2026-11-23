// SPDX-License-Identifier: AGPL-3.0-or-later
//! Criterion 5: a document at an older schema version is migrated on load; a newer one is refused
//! with a clear error (`NFR-MNT-006`).

use serde_json::{Value, json};
use yrs::{Any, Array, Doc, Map, MapRef, ReadTxn, StateVector, TextPrelim, Transact, WriteTxn};

use super::{content, empty_array, empty_map, grid_block};
use crate::scratch::{SCRATCH, SCRATCH_V1_FAILS};
use crate::{BlockId, Document, LoadError, PartId, Rejection, Rule};

fn version_one() -> Value {
    json!({
        "kind": "scratch",
        "schema_version": 1,
        "content": {
            "title": "Plans",
            "items": [{ "id": "i_aaaaaa", "name": "old name", "text": "x", "done": true, "props": {} }],
            "grid": [[1, 0, "cell"]]
        }
    })
}

/// A CRDT state written by the release whose scratch schema was version 1.
fn version_one_state(version: f64, kind: &str) -> (Vec<u8>, Vec<u8>) {
    let doc = Doc::with_client_id(50);
    {
        let mut txn = doc.transact_mut();
        let meta = txn.get_or_insert_map("meta");
        meta.insert(&mut txn, "kind", kind);
        meta.insert(&mut txn, "schema_version", version);
        let content: MapRef = txn.get_or_insert_map("content");
        content.insert(&mut txn, "title", TextPrelim::new("Plans"));
        let items = content.insert(&mut txn, "items", empty_map());
        items
            .insert(&mut txn, "order", empty_array())
            .push_back(&mut txn, "i_aaaaaa");
        let item =
            items
                .insert(&mut txn, "items", empty_map())
                .insert(&mut txn, "i_aaaaaa", empty_map());
        item.insert(&mut txn, "name", "old name");
        item.insert(&mut txn, "text", TextPrelim::new("x"));
        item.insert(&mut txn, "props", empty_map());
        content
            .insert(&mut txn, "grid", empty_map())
            .insert(&mut txn, "0", true);
    }
    let block = Doc::with_client_id(50);
    {
        let mut txn = block.transact_mut();
        txn.get_or_insert_map("cells")
            .insert(&mut txn, "1:0", "cell");
    }
    let encode = |d: &Doc| {
        d.transact()
            .encode_state_as_update_v1(&StateVector::default())
    };
    (encode(&doc), encode(&block))
}

fn grid_zero() -> BlockId {
    BlockId {
        path: "grid".into(),
        index: 0,
    }
}

#[test]
fn content_at_an_older_version_is_migrated_on_load_nfr_mnt_006() {
    let document = Document::from_content(&SCRATCH, 2, &version_one()).unwrap();
    assert_eq!(document.migrated_from(), Some(1));
    assert_eq!(
        content(&document),
        r#"{"content":{"grid":[[1,0,"cell"]],"items":[{"done":true,"id":"i_aaaaaa","label":"old name","props":{},"text":"x"}],"settings":{},"tags":{},"title":"Plans"},"kind":"scratch","schema_version":2}"#
    );
}

#[test]
fn a_shared_state_at_an_older_version_is_migrated_on_open_nfr_mnt_006() {
    let (root, block) = version_one_state(1.0, "scratch");
    let document = Document::open(&SCRATCH, 2, &root, &[(grid_zero(), block.as_slice())]).unwrap();
    assert_eq!(document.migrated_from(), Some(1));
    assert!(content(&document).contains(r#""label":"old name""#));
    assert!(content(&document).contains(r#""grid":[[1,0,"cell"]]"#));
    let reopened = Document::open(
        &SCRATCH,
        3,
        &document.encode(&PartId::Root).unwrap(),
        &[(
            grid_zero(),
            document.encode(&grid_block(0)).unwrap().as_slice(),
        )],
    )
    .unwrap();
    assert_eq!(reopened.migrated_from(), None);
    assert_eq!(content(&reopened), content(&document));
}

#[test]
fn an_older_shared_state_needs_all_its_blocks_to_migrate_nfr_mnt_006() {
    let (root, _) = version_one_state(1.0, "scratch");
    assert_eq!(
        Document::open(&SCRATCH, 2, &root, &[]).unwrap_err(),
        LoadError::BlockNotLoaded(grid_zero())
    );
}

#[test]
fn a_newer_version_is_refused_with_a_clear_error_nfr_mnt_006() {
    let mut newer = version_one();
    newer["schema_version"] = json!(3);
    let error = Document::from_content(&SCRATCH, 2, &newer).unwrap_err();
    assert_eq!(
        error,
        LoadError::NewerSchema {
            found: 3,
            supported: 2
        }
    );
    assert_eq!(
        error.to_string(),
        "the document was written with schema version 3 of its kind; this release reads up to version 2"
    );
    let (root, _) = version_one_state(3.0, "scratch");
    assert_eq!(
        Document::open(&SCRATCH, 2, &root, &[]).unwrap_err(),
        LoadError::NewerSchema {
            found: 3,
            supported: 2
        }
    );
}

#[test]
fn a_version_without_a_migration_is_refused_nfr_mnt_006() {
    let mut old = version_one();
    old["schema_version"] = json!(0);
    let error = Document::from_content(&SCRATCH, 2, &old).unwrap_err();
    assert_eq!(error, LoadError::UnknownSchema { found: 0 });
    assert_eq!(
        error.to_string(),
        "schema version 0 of this kind is not known to this release"
    );
    let (root, _) = version_one_state(0.0, "scratch");
    assert_eq!(
        Document::open(&SCRATCH, 2, &root, &[]).unwrap_err(),
        LoadError::UnknownSchema { found: 0 }
    );
}

#[test]
fn a_failing_migration_is_reported_with_its_version_nfr_mnt_006() {
    let error = Document::from_content(&SCRATCH_V1_FAILS, 2, &version_one()).unwrap_err();
    assert_eq!(
        error,
        LoadError::Migration {
            from: 1,
            message: "no items allowed".into()
        }
    );
    assert_eq!(
        error.to_string(),
        "the migration from schema version 1 failed: no items allowed"
    );
}

#[test]
fn another_kind_is_refused_nfr_mnt_006() {
    let mut recipe = version_one();
    recipe["kind"] = json!("recipe");
    let error = Document::from_content(&SCRATCH, 2, &recipe).unwrap_err();
    assert_eq!(
        error,
        LoadError::WrongKind {
            found: "recipe".into(),
            expected: "scratch"
        }
    );
    assert_eq!(error.to_string(), "the document is a recipe, not a scratch");
    let (root, _) = version_one_state(2.0, "recipe");
    assert_eq!(
        Document::open(&SCRATCH, 2, &root, &[]).unwrap_err(),
        LoadError::WrongKind {
            found: "recipe".into(),
            expected: "scratch"
        }
    );
}

#[test]
fn a_header_that_cannot_be_read_is_refused_nfr_mnt_006() {
    let rejected = |node: &str, rule| {
        LoadError::Rejected(Rejection {
            node: node.into(),
            rule,
        })
    };
    for (value, node, rule) in [
        (json!([]), "", Rule::WrongType),
        (
            json!({ "schema_version": 2, "content": {} }),
            "kind",
            Rule::Missing,
        ),
        (
            json!({ "kind": "scratch", "content": {} }),
            "schema_version",
            Rule::Missing,
        ),
        (
            json!({ "kind": "scratch", "schema_version": 2.5, "content": {} }),
            "schema_version",
            Rule::WrongType,
        ),
        (
            json!({ "kind": "scratch", "schema_version": 2, "content": [] }),
            "content",
            Rule::WrongType,
        ),
        (
            json!({ "kind": "scratch", "schema_version": 2, "content": {}, "x": 1 }),
            "x",
            Rule::UnknownField,
        ),
    ] {
        assert_eq!(
            Document::from_content(&SCRATCH, 2, &value).unwrap_err(),
            rejected(node, rule)
        );
    }
    let doc = Doc::with_client_id(5);
    {
        let mut txn = doc.transact_mut();
        txn.get_or_insert_map("meta")
            .insert(&mut txn, "kind", Any::from("scratch"));
    }
    let state = doc
        .transact()
        .encode_state_as_update_v1(&StateVector::default());
    assert_eq!(
        Document::open(&SCRATCH, 2, &state, &[]).unwrap_err(),
        rejected("meta/schema_version", Rule::Missing)
    );
    assert_eq!(
        Document::open(&SCRATCH, 2, &[9, 9], &[]).unwrap_err(),
        rejected("", Rule::Malformed)
    );
}

#[test]
fn content_that_breaks_the_schema_is_refused_on_load_fr_collab_003() {
    let rejected = |node: &str, rule| {
        LoadError::Rejected(Rejection {
            node: node.into(),
            rule,
        })
    };
    let load = |body: Value| {
        Document::from_content(
            &SCRATCH,
            2,
            &json!({ "kind": "scratch", "schema_version": 2, "content": body }),
        )
        .unwrap_err()
    };
    assert_eq!(
        load(json!({ "title": 3 })),
        rejected("title", Rule::WrongType)
    );
    assert_eq!(
        load(json!({ "title": "é".repeat(201) })),
        rejected("title", Rule::TooLong { max: 200 })
    );
    assert_eq!(
        load(json!({ "other": 1 })),
        rejected("other", Rule::UnknownField)
    );
    assert_eq!(
        load(json!({ "items": {} })),
        rejected("items", Rule::WrongType)
    );
    assert_eq!(
        load(json!({ "items": [3] })),
        rejected("items/0", Rule::WrongType)
    );
    assert_eq!(
        load(json!({ "items": [{}] })),
        rejected("items/0/id", Rule::Missing)
    );
    assert_eq!(
        load(json!({ "items": [{ "id": "bad" }] })),
        rejected("items/bad", Rule::BadIdentifier)
    );
    assert_eq!(
        load(json!({ "items": [{ "id": "i_aaaaaa" }, { "id": "i_aaaaaa" }] })),
        rejected("items/i_aaaaaa", Rule::Duplicate)
    );
    assert_eq!(
        load(json!({ "items": [{ "id": "i_aaaaaa", "rank": "high" }] })),
        rejected("items/i_aaaaaa/rank", Rule::WrongType)
    );
    assert_eq!(
        load(json!({ "items": [{ "id": "i_aaaaaa", "props": [] }] })),
        rejected("items/i_aaaaaa/props", Rule::WrongType)
    );
    let many: Vec<Value> = (0..51)
        .map(|n| json!({ "id": format!("i_{n:06}") }))
        .collect();
    assert_eq!(
        load(json!({ "items": many })),
        rejected("items", Rule::TooMany { max: 50 })
    );
    assert_eq!(
        load(json!({ "tags": [] })),
        rejected("tags", Rule::WrongType)
    );
    assert_eq!(
        load(json!({ "tags": { "bad": {} } })),
        rejected("tags/bad", Rule::BadIdentifier)
    );
    let tags: serde_json::Map<String, Value> =
        (0..11).map(|n| (format!("g_{n}"), json!({}))).collect();
    assert_eq!(
        load(json!({ "tags": tags })),
        rejected("tags", Rule::TooMany { max: 10 })
    );
    assert_eq!(
        load(json!({ "grid": {} })),
        rejected("grid", Rule::WrongType)
    );
    assert_eq!(
        load(json!({ "grid": [[0, 0]] })),
        rejected("grid/0", Rule::WrongType)
    );
    assert_eq!(
        load(json!({ "grid": [[0, -1, "x"]] })),
        rejected("grid/0", Rule::WrongType)
    );
    assert_eq!(
        load(json!({ "grid": [[64, 0, "x"]] })),
        rejected("grid/64:0", Rule::OutOfRange)
    );
    assert_eq!(
        load(json!({ "grid": [[0, 0, 1]] })),
        rejected("grid/0:0", Rule::WrongType)
    );
    assert_eq!(
        load(json!({ "grid": [[0, 0, "x"], [0, 0, "y"]] })),
        rejected("grid/0:0", Rule::Duplicate)
    );
}

#[test]
fn absent_containers_load_as_empty_ones_fr_collab_003() {
    let document = Document::from_content(&SCRATCH, 2, &json!({ "kind": "scratch", "schema_version": 2, "content": { "items": [{ "id": "i_aaaaaa" }] } })).unwrap();
    assert!(content(&document).contains(r#""items":[{"id":"i_aaaaaa","props":{},"text":""}]"#));
    assert_eq!(document.migrated_from(), None);
}
