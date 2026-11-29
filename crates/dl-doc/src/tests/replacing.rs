// SPDX-License-Identifier: AGPL-3.0-or-later
//! `replace`: a state is turned into exactly the target content, as one update on the same
//! root, that the document accepts, and that merges with concurrent changes (`FR-VER-002`,
//! `FR-VER-003`; #172). Written before the code.

use std::collections::BTreeMap;

use proptest::prelude::*;
use serde_json::{Value, json};
use yrs::{Any, Doc, Map, MapPrelim, Text, TextPrelim, Transact, WriteTxn};

use super::{Client, add_item, content, delete_item, index_block, item, new_document, text};
use crate::scratch::{SCRATCH, SCRATCH_V1_FAILS};
use crate::{Document, LoadError, PartId, replace};

pub fn doc_of(content: &Value) -> Document {
    Document::from_content(&SCRATCH, 1, content).unwrap()
}

/// The state of the document holding `content`.
pub fn state_of(content: &Value) -> Vec<u8> {
    doc_of(content).encode(&PartId::Root).unwrap()
}

/// What `content` materialises to: its normal form.
pub fn normal(content: &Value) -> Value {
    doc_of(content).materialise().unwrap()
}

#[allow(clippy::needless_pass_by_value)]
fn whole(body: Value) -> Value {
    json!({ "kind": "scratch", "schema_version": 2, "content": body })
}

/// Applies `update` to `state` as the sync service would and returns the materialised content.
fn applied(state: &[u8], update: &[u8]) -> Value {
    let mut document = Document::open(&SCRATCH, 5, state, &[]).unwrap();
    document.apply(&PartId::Root, update).unwrap();
    document.materialise().unwrap()
}

fn rejected(result: Result<Vec<u8>, LoadError>) -> (String, String) {
    match result.unwrap_err() {
        LoadError::Rejected(r) => (r.node, format!("{:?}", r.rule)),
        other => panic!("{other:?}"),
    }
}

/// Random contents of the `scratch` kind: items with every kind of field, tags, a title.
pub fn contents() -> impl Strategy<Value = Value> {
    let words = "[ab é日]{0,12}";
    let item = (
        "[a-z0-9]{6,8}",
        prop::option::of(words),
        prop::option::of(any::<bool>()),
        prop::option::of(-1000i32..1000),
        prop::option::of("[a-z]{0,5}"),
        prop::option::of(prop::sample::select(vec!["open", "closed"])),
        prop::option::of("[a-z]{0,5}"),
    )
        .prop_map(|(id, text, done, rank, label, status, colour)| {
            let mut object = serde_json::Map::new();
            object.insert("id".into(), json!(format!("i_{id}")));
            if let Some(text) = text {
                object.insert("text".into(), json!(text));
            }
            if let Some(done) = done {
                object.insert("done".into(), json!(done));
            }
            if let Some(rank) = rank {
                object.insert("rank".into(), json!(f64::from(rank)));
            }
            if let Some(label) = label {
                object.insert("label".into(), json!(label));
            }
            if let Some(status) = status {
                object.insert("status".into(), json!(status));
            }
            if let Some(colour) = colour {
                object.insert("props".into(), json!({ "colour": colour }));
            }
            Value::Object(object)
        });
    (
        prop::option::of(words),
        prop::option::of(0u32..1000),
        prop::collection::vec(item, 0..6),
        prop::collection::btree_map("[a-z0-9]{1,4}", prop::option::of("[a-z]{0,5}"), 0..4),
    )
        .prop_map(|(title, seed, items, tags)| {
            let mut seen = std::collections::BTreeSet::new();
            let items: Vec<Value> = items
                .into_iter()
                .filter(|item| seen.insert(item["id"].as_str().unwrap().to_owned()))
                .collect();
            let tags: BTreeMap<String, Value> = tags
                .into_iter()
                .map(|(id, name)| {
                    let record = name.map_or_else(|| json!({}), |name| json!({ "name": name }));
                    (format!("g_{id}"), record)
                })
                .collect();
            let mut body = serde_json::Map::new();
            if let Some(title) = title {
                body.insert("title".into(), json!(title));
            }
            if let Some(seed) = seed {
                body.insert("settings".into(), json!({ "seed": f64::from(seed) }));
            }
            body.insert("items".into(), Value::Array(items));
            body.insert("tags".into(), json!(tags));
            whole(Value::Object(body))
        })
}

proptest! {
    #![proptest_config(ProptestConfig { cases: 256, ..ProptestConfig::default() })]

    #[test]
    fn a_state_replaced_by_any_content_materialises_to_it_fr_ver_002(
        from in contents(),
        to in contents(),
    ) {
        let state = state_of(&from);
        let update = replace(&SCRATCH, 77, &state, &to).unwrap();
        prop_assert_eq!(applied(&state, &update), normal(&to));
    }

    #[test]
    fn replacing_a_state_by_its_own_content_changes_nothing_fr_ver_002(from in contents()) {
        let state = state_of(&from);
        let update = replace(&SCRATCH, 77, &state, &from).unwrap();
        prop_assert_eq!(applied(&state, &update), normal(&from));
    }
}

#[test]
fn the_update_is_accepted_by_validation_on_the_same_root_fr_ver_002() {
    let state = state_of(&whole(
        json!({ "title": "old", "items": [{ "id": "i_aaaaaa" }] }),
    ));
    let to = whole(json!({ "title": "new", "items": [{ "id": "i_bbbbbb", "text": "x" }] }));
    let update = replace(&SCRATCH, 77, &state, &to).unwrap();
    let mut document = Document::open(&SCRATCH, 5, &state, &[]).unwrap();
    assert_eq!(document.apply(&PartId::Root, &update), Ok(()));
    // Only the changes: it carries no second root, so the header and the root types are the
    // original ones and a client that already has the state converges by applying it.
    let other = Client::join(&document, 31);
    other.receive(&update);
    assert!(
        content(&document).contains(r#""title":"new""#),
        "{}",
        content(&document)
    );
}

#[test]
fn replace_edits_a_text_by_its_changed_middle_only_fr_ver_002() {
    let state = state_of(&whole(json!({ "title": "héllo wörld" })));
    let to = whole(json!({ "title": "héllo, wörld" }));
    let update = replace(&SCRATCH, 77, &state, &to).unwrap();
    // A client that typed at the end concurrently keeps its letters.
    let mut document = Document::open(&SCRATCH, 5, &state, &[]).unwrap();
    let editor = Client::join(&document, 12);
    let typed = editor.edit(|txn, c| {
        let title = text(txn, &c, "title");
        let end = title.len(txn);
        title.insert(txn, end, "!");
    });
    document.apply(&PartId::Root, &update).unwrap();
    document.apply(&PartId::Root, &typed).unwrap();
    assert!(content(&document).contains(r#""title":"héllo, wörld!""#));
}

#[test]
fn replace_merges_with_concurrent_edits_of_other_clients_fr_ver_002() {
    let base = whole(json!({
        "title": "t",
        "items": [{ "id": "i_aaaaaa", "text": "hello" }, { "id": "i_bbbbbb", "text": "bye" }],
    }));
    let state = state_of(&base);
    let target = whole(json!({
        "title": "t",
        "items": [{ "id": "i_aaaaaa", "text": "hello there" }],
    }));
    let update = replace(&SCRATCH, 77, &state, &target).unwrap();
    // Another client, from the same state, edits the title, adds an item and edits the item
    // that the replacement removes.
    let reader = Document::open(&SCRATCH, 5, &state, &[]).unwrap();
    let editor = Client::join(&reader, 12);
    let theirs = editor.edit(|txn, c| {
        let title = text(txn, &c, "title");
        title.insert(txn, 1, "itle");
        add_item(txn, &c, "i_cccccc", "new");
        let removed = item(txn, &c, "i_bbbbbb");
        yrs::Map::insert(&removed, txn, "done", true);
    });
    let mut one = Document::open(&SCRATCH, 5, &state, &[]).unwrap();
    one.apply(&PartId::Root, &update).unwrap();
    one.apply(&PartId::Root, &theirs).unwrap();
    let mut two = Document::open(&SCRATCH, 6, &state, &[]).unwrap();
    two.apply(&PartId::Root, &theirs).unwrap();
    two.apply(&PartId::Root, &update).unwrap();
    assert_eq!(content(&one), content(&two));
    let merged = one.materialise().unwrap();
    assert_eq!(merged["content"]["title"], "title");
    let ids: Vec<&str> = merged["content"]["items"]
        .as_array()
        .unwrap()
        .iter()
        .map(|item| item["id"].as_str().unwrap())
        .collect();
    assert!(
        ids.contains(&"i_aaaaaa") && ids.contains(&"i_cccccc"),
        "{ids:?}"
    );
    assert!(!ids.contains(&"i_bbbbbb"), "{ids:?}");
}

#[test]
fn replace_on_a_state_that_already_merged_other_edits_gives_exactly_the_target_fr_ver_002() {
    let state = state_of(&whole(
        json!({ "items": [{ "id": "i_aaaaaa", "text": "x" }] }),
    ));
    let mut document = Document::open(&SCRATCH, 5, &state, &[]).unwrap();
    let editors = [Client::join(&document, 12), Client::join(&document, 13)];
    for (n, editor) in editors.iter().enumerate() {
        let update = editor.edit(|txn, c| {
            add_item(txn, &c, &format!("i_dddddd{n}"), "y");
            delete_item(txn, &c, "i_aaaaaa");
        });
        document.apply(&PartId::Root, &update).unwrap();
    }
    let merged = document.encode(&PartId::Root).unwrap();
    let target = whole(json!({ "title": "back", "items": [{ "id": "i_aaaaaa", "text": "x" }] }));
    let update = replace(&SCRATCH, 77, &merged, &target).unwrap();
    assert_eq!(applied(&merged, &update), normal(&target));
}

#[test]
fn replace_reorders_items_and_removes_values_fr_ver_002() {
    let from = whole(json!({
        "settings": { "seed": 4.0 },
        "items": [
            { "id": "i_aaaaaa", "label": "a", "props": { "colour": "red" } },
            { "id": "i_bbbbbb", "status": "open" },
            { "id": "i_cccccc" },
        ],
        "tags": { "g_1": { "name": "one" }, "g_2": {} },
    }));
    let to = whole(json!({
        "items": [
            { "id": "i_cccccc", "rank": 2.0 },
            { "id": "i_aaaaaa", "done": false },
            { "id": "i_bbbbbb" },
        ],
        "tags": { "g_2": { "name": "two" }, "g_3": {} },
    }));
    let state = state_of(&from);
    let update = replace(&SCRATCH, 77, &state, &to).unwrap();
    assert_eq!(applied(&state, &update), normal(&to));
}

#[test]
fn replace_of_an_unchanged_empty_document_is_accepted_fr_ver_002() {
    let state = new_document().encode(&PartId::Root).unwrap();
    let update = replace(&SCRATCH, 77, &state, &normal(&whole(json!({})))).unwrap();
    assert_eq!(applied(&state, &update), normal(&whole(json!({}))));
}

#[test]
fn replace_refuses_content_that_breaks_the_kind_fr_ver_002() {
    let state = state_of(&whole(json!({})));
    let long = "x".repeat(201);
    let cases = [
        (
            whole(json!({ "title": long })),
            "title",
            "TooLong { max: 200 }",
        ),
        (whole(json!({ "nope": 1 })), "nope", "UnknownField"),
        (
            whole(json!({ "items": [{ "id": "bad" }] })),
            "items/bad",
            "BadIdentifier",
        ),
        (
            whole(json!({ "items": [{ "id": "i_aaaaaa", "status": "other" }] })),
            "items/i_aaaaaa/status",
            "NotAllowed",
        ),
    ];
    for (content, node, rule) in cases {
        assert_eq!(
            rejected(replace(&SCRATCH, 77, &state, &content)),
            (node.to_owned(), rule.to_owned())
        );
    }
}

#[test]
fn replace_refuses_content_of_another_kind_or_a_newer_schema_fr_ver_002() {
    let state = state_of(&whole(json!({})));
    let other = json!({ "kind": "sheet", "schema_version": 2, "content": {} });
    assert!(matches!(
        replace(&SCRATCH, 77, &state, &other),
        Err(LoadError::WrongKind { .. })
    ));
    let newer = json!({ "kind": "scratch", "schema_version": 3, "content": {} });
    assert!(matches!(
        replace(&SCRATCH, 77, &state, &newer),
        Err(LoadError::NewerSchema { .. })
    ));
}

#[test]
fn replace_refuses_a_state_of_another_kind_or_bytes_fr_ver_002() {
    let state = state_of(&whole(json!({})));
    let other = json!({ "kind": "scratch", "schema_version": 2, "content": {} });
    // A document of a kind whose schema is not the one given is refused when opened.
    let foreign = Doc::with_client_id(3);
    {
        let mut txn = foreign.transact_mut();
        let meta = txn.get_or_insert_map("meta");
        meta.insert(&mut txn, "kind", "sheet");
        meta.insert(&mut txn, "schema_version", Any::from(2.0));
    }
    let foreign =
        yrs::ReadTxn::encode_state_as_update_v1(&foreign.transact(), &yrs::StateVector::default());
    assert!(matches!(
        replace(&SCRATCH, 77, &foreign, &other),
        Err(LoadError::WrongKind { .. })
    ));
    assert_eq!(
        rejected(replace(&SCRATCH, 77, &[0xff, 0xff], &other)),
        (String::new(), "Malformed".to_owned())
    );
    assert!(replace(&SCRATCH, 77, &state, &other).is_ok());
}

#[test]
fn replace_refuses_blocks_that_are_not_loaded_fr_ver_002() {
    let state = state_of(&whole(json!({})));
    let with_cells = whole(json!({ "grid": [[0, 0, "a"]] }));
    assert_eq!(
        rejected(replace(&SCRATCH, 77, &state, &with_cells)),
        ("grid".to_owned(), "NotLoaded".to_owned())
    );
    // A state that indexes a block, too: its cells are in a part this call does not have.
    let indexed = {
        let mut document = new_document();
        let editor = Client::join(&document, 9);
        let update = editor.edit(|txn, c| index_block(txn, &c, 0));
        document.apply(&PartId::Root, &update).unwrap();
        document.encode(&PartId::Root).unwrap()
    };
    assert_eq!(
        rejected(replace(&SCRATCH, 77, &indexed, &whole(json!({})))),
        ("grid".to_owned(), "NotLoaded".to_owned())
    );
}

#[test]
fn replace_refuses_a_state_of_an_older_schema_version_fr_ver_002() {
    // A stored state at schema version 1: it must be migrated and stored first, because the
    // update would be on a root that a migration replaces.
    let old = Doc::with_client_id(3);
    {
        let mut txn = old.transact_mut();
        let meta = txn.get_or_insert_map("meta");
        meta.insert(&mut txn, "kind", "scratch");
        meta.insert(&mut txn, "schema_version", Any::from(1.0));
        let content = txn.get_or_insert_map("content");
        content.insert(&mut txn, "title", TextPrelim::new(""));
        let items = content.insert(
            &mut txn,
            "items",
            MapPrelim::from_iter(std::iter::empty::<(&str, Any)>()),
        );
        items.insert(&mut txn, "order", yrs::ArrayPrelim::from(Vec::<Any>::new()));
        items.insert(
            &mut txn,
            "items",
            MapPrelim::from_iter(std::iter::empty::<(&str, Any)>()),
        );
        content.insert(
            &mut txn,
            "grid",
            MapPrelim::from_iter(std::iter::empty::<(&str, Any)>()),
        );
    }
    let state =
        yrs::ReadTxn::encode_state_as_update_v1(&old.transact(), &yrs::StateVector::default());
    assert_eq!(
        rejected(replace(&SCRATCH, 77, &state, &whole(json!({})))),
        ("meta/schema_version".to_owned(), "Header".to_owned())
    );
    // A migration that fails is reported as it is.
    assert!(matches!(
        replace(&SCRATCH_V1_FAILS, 77, &state, &whole(json!({}))),
        Err(LoadError::Migration { .. })
    ));
}

#[test]
fn replace_refuses_a_result_beyond_the_limits_of_a_state_fr_ver_002() {
    // Another client already added the maximum number of tags; the target is valid alone.
    let state = state_of(&whole(json!({})));
    let target = whole(json!({ "tags": { "g_1": {} } }));
    let update = replace(&SCRATCH, 77, &state, &target).unwrap();
    let mut document = Document::open(&SCRATCH, 5, &state, &[]).unwrap();
    let editor = Client::join(&document, 12);
    let theirs = editor.edit(|txn, c| {
        let tags = super::map(txn, &c, "tags");
        for n in 0..10 {
            tags.insert(txn, format!("g_x{n}"), super::empty_map());
        }
    });
    document.apply(&PartId::Root, &theirs).unwrap();
    // The sync service refuses the update that would exceed the bound, as for any update.
    assert!(document.apply(&PartId::Root, &update).is_err());
}
