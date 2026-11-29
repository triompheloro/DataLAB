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

/// The bytes `content` materialises to: what a version stores and the services compare.
pub fn normal_text(content: &Value) -> String {
    content_of(&doc_of(content))
}

fn content_of(document: &Document) -> String {
    String::from_utf8(document.materialise_bytes().unwrap()).unwrap()
}

/// Applies `update` to `state` as the sync service would and returns the materialised bytes.
fn applied(state: &[u8], update: &[u8]) -> String {
    let mut document = Document::open(&SCRATCH, 5, state, &[]).unwrap();
    document.apply(&PartId::Root, update).unwrap();
    content_of(&document)
}

fn rejected(result: Result<Vec<u8>, LoadError>) -> (String, String) {
    match result.unwrap_err() {
        LoadError::Rejected(r) => (r.node, format!("{:?}", r.rule)),
        other => panic!("{other:?}"),
    }
}

/// Numbers where an exact comparison matters: both zeros, integers and fractions, the largest
/// and smallest the kind allows, and the smallest positive double.
const RANKS: [f64; 12] = [
    -0.0,
    0.0,
    1.0,
    -1.0,
    0.1,
    0.300_000_000_000_000_04,
    123_456.0,
    1e6,
    -1e6,
    5e-324,
    -5e-324,
    0.5,
];
const SEEDS: [f64; 6] = [0.0, -0.0, 1.0, 999_999_999.0, 1e9, 0.1];

/// What a text is made of: letters, accents, an emoji, a skin-tone sequence, a family joined by
/// zero-width joiners, a combining mark and an astral letter.
const GLYPHS: [&str; 10] = [
    "a",
    "b",
    " ",
    "é",
    "日",
    "😀",
    "👍🏽",
    "👨\u{200d}👩\u{200d}👧",
    "e\u{301}",
    "𝔘",
];

fn glyphs(most: usize) -> impl Strategy<Value = String> {
    prop::collection::vec(prop::sample::select(GLYPHS.to_vec()), 0..=most)
        .prop_map(|parts| parts.concat())
}

/// Random contents of the `scratch` kind: items with every kind of field, tags, a title.
pub fn contents() -> impl Strategy<Value = Value> {
    let item = (
        "[a-z0-9]{6,8}",
        prop::option::of(glyphs(12)),
        prop::option::of(any::<bool>()),
        prop::option::of(prop::sample::select(RANKS.to_vec())),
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
                object.insert("rank".into(), json!(rank));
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
        prop::option::of(glyphs(12)),
        prop::option::of(prop::sample::select(SEEDS.to_vec())),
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
                body.insert("settings".into(), json!({ "seed": seed }));
            }
            body.insert("items".into(), Value::Array(items));
            body.insert("tags".into(), json!(tags));
            whole(Value::Object(body))
        })
}

/// One local change of an editor.
#[derive(Clone, Debug)]
pub enum Op {
    TitleInsert(String, bool),
    TitleDeleteFirst,
    AddItem(usize, String),
    DeleteItem(usize),
    /// The record goes and its place in the order stays (a dangling order entry).
    DropRecord(usize),
    /// The id is ordered a second time (the result of two concurrent moves).
    OrderAgain(usize),
    MoveItem(usize),
    SetRank(usize, f64),
    ItemText(usize, String),
    AddTag(usize, String),
    RemoveTag(usize),
}

const ITEM_IDS: [&str; 4] = ["i_aaaaaa", "i_bbbbbb", "i_cccccc", "i_dddddd"];
const TAG_IDS: [&str; 3] = ["g_1", "g_2", "g_3"];

pub fn ops() -> impl Strategy<Value = Op> {
    prop_oneof![
        (glyphs(4), any::<bool>()).prop_map(|(text, end)| Op::TitleInsert(text, end)),
        Just(Op::TitleDeleteFirst),
        (0usize..4, glyphs(4)).prop_map(|(k, text)| Op::AddItem(k, text)),
        (0usize..4).prop_map(Op::DeleteItem),
        (0usize..4).prop_map(Op::DropRecord),
        (0usize..4).prop_map(Op::OrderAgain),
        (0usize..4).prop_map(Op::MoveItem),
        (0usize..4, prop::sample::select(RANKS.to_vec())).prop_map(|(k, v)| Op::SetRank(k, v)),
        (0usize..4, glyphs(4)).prop_map(|(k, text)| Op::ItemText(k, text)),
        (0usize..3, "[a-z]{0,4}").prop_map(|(k, name)| Op::AddTag(k, name)),
        (0usize..3).prop_map(Op::RemoveTag),
    ]
}

fn has(txn: &yrs::TransactionMut, parent: &yrs::MapRef, key: &str) -> bool {
    parent.get(txn, key).is_some()
}

/// Makes `op` as the editor does, when what it changes is there.
fn make(txn: &mut yrs::TransactionMut, c: &yrs::MapRef, op: &Op) {
    use yrs::{Array, GetString};
    let items = super::map(txn, c, "items");
    let records = super::map(txn, &items, "items");
    let order = super::array(txn, &items, "order");
    let here = |k: usize| has(txn, &records, ITEM_IDS[k]);
    match op {
        Op::TitleInsert(words, end) => {
            let title = text(txn, c, "title");
            let at = if *end {
                u32::try_from(title.get_string(txn).len()).unwrap()
            } else {
                0
            };
            title.insert(txn, at, words);
        }
        Op::TitleDeleteFirst => {
            let title = text(txn, c, "title");
            if let Some(first) = title.get_string(txn).chars().next() {
                title.remove_range(txn, 0, u32::try_from(first.len_utf8()).unwrap());
            }
        }
        Op::AddItem(k, words) if !here(*k) => {
            add_item(txn, c, ITEM_IDS[*k], words);
        }
        Op::DeleteItem(k) if here(*k) => delete_item(txn, c, ITEM_IDS[*k]),
        Op::DropRecord(k) if here(*k) => {
            records.remove(txn, ITEM_IDS[*k]);
        }
        Op::OrderAgain(k) if here(*k) => {
            order.push_back(txn, Any::from(ITEM_IDS[*k]));
        }
        Op::MoveItem(k) if here(*k) => {
            delete_order_entry(txn, &order, ITEM_IDS[*k]);
            order.push_back(txn, Any::from(ITEM_IDS[*k]));
        }
        Op::SetRank(k, value) if here(*k) => {
            item(txn, c, ITEM_IDS[*k]).insert(txn, "rank", Any::from(*value));
        }
        Op::ItemText(k, words) if here(*k) => {
            let target = text(txn, &item(txn, c, ITEM_IDS[*k]), "text");
            target.insert(txn, 0, words);
        }
        Op::AddTag(k, name) => {
            let tags = super::map(txn, c, "tags");
            let tag = tags.insert(txn, TAG_IDS[*k], super::empty_map());
            tag.insert(txn, "name", name.as_str());
        }
        Op::RemoveTag(k) => {
            super::map(txn, c, "tags").remove(txn, TAG_IDS[*k]);
        }
        _ => {}
    }
}

fn delete_order_entry(txn: &mut yrs::TransactionMut, order: &yrs::ArrayRef, id: &str) {
    use yrs::Array;
    let at = order
        .iter(txn)
        .position(|entry| matches!(entry, yrs::Out::Any(Any::String(s)) if &*s == id));
    if let Some(at) = at {
        order.remove(txn, u32::try_from(at).unwrap());
    }
}

/// A state made by several editors that start from `base`, make `edits` concurrently (an editor
/// sees what the others did before it only when `sync` says so), and whose updates are merged in
/// the order `shuffle` gives. This is the state a document reaches in the sync service.
pub fn merged_state(base: &Value, edits: &[(usize, bool, Op)], shuffle: &[u32]) -> Vec<u8> {
    let document = doc_of(base);
    let editors: Vec<Client> = (0..3).map(|n| Client::join(&document, 100 + n)).collect();
    let mut updates: Vec<Vec<u8>> = Vec::new();
    for (editor, sync, op) in edits {
        if *sync {
            for update in &updates {
                editors[*editor].receive(update);
            }
        }
        updates.push(editors[*editor].edit(|txn, c| make(txn, &c, op)));
    }
    let merger = Client::join(&document, 999);
    let mut order: Vec<usize> = (0..updates.len()).collect();
    order.sort_by_key(|at| shuffle.get(*at).copied().unwrap_or(0));
    for at in order {
        merger.receive(&updates[at]);
    }
    merger.state()
}

pub fn histories() -> impl Strategy<Value = (Value, Vec<(usize, bool, Op)>, Vec<u32>)> {
    (
        contents(),
        prop::collection::vec((0usize..3, any::<bool>(), ops()), 0..14),
        prop::collection::vec(any::<u32>(), 14),
    )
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
        prop_assert_eq!(applied(&state, &update), normal_text(&to));
    }

    #[test]
    fn a_state_of_many_editors_replaced_by_any_content_materialises_to_it_fr_ver_002(
        (base, edits, shuffle) in histories(),
        to in contents(),
    ) {
        let state = merged_state(&base, &edits, &shuffle);
        let update = replace(&SCRATCH, 77, &state, &to).unwrap();
        prop_assert_eq!(applied(&state, &update), normal_text(&to));
        // And back to what it held before, whatever the edits left in the order.
        let before = Document::open(&SCRATCH, 5, &state, &[]).unwrap().materialise().unwrap();
        let again = replace(&SCRATCH, 78, &state, &before).unwrap();
        prop_assert_eq!(applied(&state, &again), normal_text(&before));
    }

    #[test]
    fn replacing_a_state_by_its_own_content_changes_nothing_fr_ver_002(from in contents()) {
        let state = state_of(&from);
        let update = replace(&SCRATCH, 77, &state, &from).unwrap();
        prop_assert_eq!(applied(&state, &update), normal_text(&from));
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
    assert_eq!(applied(&merged, &update), normal_text(&target));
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
    assert_eq!(applied(&state, &update), normal_text(&to));
}

#[test]
fn replace_of_an_unchanged_empty_document_is_accepted_fr_ver_002() {
    let state = new_document().encode(&PartId::Root).unwrap();
    let update = replace(&SCRATCH, 77, &state, &normal(&whole(json!({})))).unwrap();
    assert_eq!(applied(&state, &update), normal_text(&whole(json!({}))));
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

#[test]
fn a_signed_zero_is_restored_byte_for_byte_fr_ver_002() {
    // The version holds 0.0; an editor made the draft -0.0 (JavaScript's Math.round(-0.4)).
    let version = whole(json!({ "items": [{ "id": "i_aaaaaa", "rank": 0.0 }] }));
    let state = state_of(&version);
    let mut document = Document::open(&SCRATCH, 5, &state, &[]).unwrap();
    let editor = Client::join(&document, 12);
    let negative = editor.edit(|txn, c| {
        item(txn, &c, "i_aaaaaa").insert(txn, "rank", Any::from(-0.0f64));
    });
    document.apply(&PartId::Root, &negative).unwrap();
    let draft = document.encode(&PartId::Root).unwrap();
    assert!(
        content(&document).contains(r#""rank":-0.0"#),
        "{}",
        content(&document)
    );
    let update = replace(&SCRATCH, 77, &draft, &version).unwrap();
    let restored = applied(&draft, &update);
    assert_eq!(restored, normal_text(&version));
    assert!(restored.contains(r#""rank":0.0"#), "{restored}");
    // And the other way round.
    let back = replace(
        &SCRATCH,
        78,
        &state,
        &whole(json!({ "items": [{ "id": "i_aaaaaa", "rank": -0.0 }] })),
    )
    .unwrap();
    assert!(applied(&state, &back).contains(r#""rank":-0.0"#));
}

#[test]
fn numbers_are_replaced_exactly_fr_ver_002() {
    let numbers = [
        json!(-0.0),
        json!(0.0),
        json!(0),
        json!(1),
        json!(1.0),
        json!(0.1),
        json!(0.300_000_000_000_000_04),
        json!(1e6),
        json!(-1e6),
        json!(999_999),
        json!(5e-324),
    ];
    for from in &numbers {
        for to in &numbers {
            let at = |rank: &Value| whole(json!({ "items": [{ "id": "i_aaaaaa", "rank": rank }] }));
            let state = state_of(&at(from));
            let update = replace(&SCRATCH, 77, &state, &at(to)).unwrap();
            assert_eq!(
                applied(&state, &update),
                normal_text(&at(to)),
                "{from} to {to}"
            );
        }
    }
    let seeds = [json!(999_999_999), json!(1e9), json!(1_000_000_000)];
    for from in &seeds {
        for to in &seeds {
            let at = |seed: &Value| whole(json!({ "settings": { "seed": seed } }));
            let state = state_of(&at(from));
            let update = replace(&SCRATCH, 77, &state, &at(to)).unwrap();
            assert_eq!(
                applied(&state, &update),
                normal_text(&at(to)),
                "{from} to {to}"
            );
        }
    }
}

#[test]
fn a_client_id_must_be_new_and_fit_53_bits_fr_ver_002() {
    // The state was written by client 1, and `2^53 - 1` is the last id a Yjs client can take.
    let state = state_of(&whole(json!({ "title": "t" })));
    let to = whole(json!({ "title": "u" }));
    assert_eq!(
        rejected(replace(&SCRATCH, 1, &state, &to)),
        (String::new(), "ClientUsed".to_owned())
    );
    for too_wide in [1u64 << 53, u64::MAX] {
        assert_eq!(
            rejected(replace(&SCRATCH, too_wide, &state, &to)),
            (String::new(), "ClientRange".to_owned())
        );
    }
    assert!(replace(&SCRATCH, (1 << 53) - 1, &state, &to).is_ok());
    assert!(replace(&SCRATCH, 1 << 40, &state, &to).is_ok());
}

#[test]
fn a_draft_edited_by_several_people_returns_to_its_published_content_fr_ver_003() {
    // Discarding changes is a replacement by the published content.
    let published = whole(json!({
        "title": "Q3",
        "items": [{ "id": "i_aaaaaa", "text": "kept", "rank": 0.0 }],
        "tags": { "g_1": { "name": "x" } },
    }));
    let mut document = doc_of(&published);
    let editors = [Client::join(&document, 12), Client::join(&document, 13)];
    let edits = [
        editors[0].edit(|txn, c| {
            text(txn, &c, "title").insert(txn, 0, "draft ");
            add_item(txn, &c, "i_bbbbbb", "new");
        }),
        editors[1].edit(|txn, c| {
            delete_item(txn, &c, "i_aaaaaa");
            super::map(txn, &c, "tags").remove(txn, "g_1");
        }),
    ];
    for edit in &edits {
        document.apply(&PartId::Root, edit).unwrap();
    }
    assert_ne!(content(&document), normal_text(&published));
    let draft = document.encode(&PartId::Root).unwrap();
    let update = replace(&SCRATCH, 77, &draft, &published).unwrap();
    assert_eq!(applied(&draft, &update), normal_text(&published));
}
