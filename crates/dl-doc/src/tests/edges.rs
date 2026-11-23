// SPDX-License-Identifier: AGPL-3.0-or-later
//! Edge cases of the structure that concurrent editing or hostile input can produce.

use serde_json::json;
use yrs::{Any, Array, Doc, Map, ReadTxn, StateVector, Transact, WriteTxn};

use super::{Client, add_item, array, content, empty_map, grid_block, item, map, new_document};
use crate::scratch::SCRATCH;
use crate::{BlockId, Document, LoadError, PartId, Rejection, Rule};

fn rejected(node: &str, rule: Rule) -> LoadError {
    LoadError::Rejected(Rejection {
        node: node.into(),
        rule,
    })
}

#[test]
fn an_order_with_repeated_missing_or_late_ids_materialises_deterministically_fr_collab_003() {
    let mut document = new_document();
    let update = Client::join(&document, 10).edit(|txn, c| {
        add_item(txn, &c, "i_aaaaaa", "a");
        add_item(txn, &c, "i_bbbbbb", "b");
        add_item(txn, &c, "i_cccccc", "c");
        let order = array(txn, &map(txn, &c, "items"), "order");
        order.remove_range(txn, 0, 3);
        // b moved twice by two editors, a deleted record still ordered, c not ordered yet.
        for id in ["i_bbbbbb", "i_aaaaaa", "i_bbbbbb", "i_gone00"] {
            order.push_back(txn, id);
        }
    });
    document.apply(&PartId::Root, &update).unwrap();
    let text = content(&document);
    let ids: Vec<usize> = ["i_bbbbbb", "i_aaaaaa", "i_cccccc"]
        .iter()
        .map(|id| text.find(id).unwrap())
        .collect();
    assert!(ids[0] < ids[1] && ids[1] < ids[2], "{text}");
    assert!(!text.contains("i_gone00"), "{text}");
}

#[test]
fn an_ordered_collection_without_its_records_is_rejected_fr_collab_003() {
    let mut document = new_document();
    let update = Client::join(&document, 10).edit(|txn, c| {
        map(txn, &c, "items").remove(txn, "items");
    });
    assert_eq!(
        document.apply(&PartId::Root, &update).unwrap_err(),
        Rejection {
            node: "items/items".into(),
            rule: Rule::Missing
        }
    );
}

#[test]
fn a_cell_holding_a_container_is_rejected_fr_collab_003() {
    let mut document = super::with_blocks(&[0]);
    let update = Client::of(&document, &grid_block(0), 10).edit(|txn, cells| {
        cells.insert(txn, "0:0", empty_map());
    });
    assert_eq!(
        document.apply(&grid_block(0), &update).unwrap_err(),
        Rejection {
            node: "grid#0/0:0".into(),
            rule: Rule::WrongType
        }
    );
}

#[test]
fn the_last_partial_block_stops_at_the_last_row_fr_collab_003() {
    let mut document = super::with_blocks(&[15]);
    let update = Client::of(&document, &grid_block(15), 10).edit(|txn, cells| {
        cells.insert(txn, "62:0", "x");
    });
    assert_eq!(
        document.apply(&grid_block(15), &update).unwrap_err(),
        Rejection {
            node: "grid#15/62:0".into(),
            rule: Rule::OutOfRange
        }
    );
}

/// A root state with the header entries given, and a content map unless `content` is false.
fn root_state(entries: &[(&str, Any)], content: bool) -> Vec<u8> {
    let doc = Doc::with_client_id(5);
    {
        let mut txn = doc.transact_mut();
        if !entries.is_empty() {
            let meta = txn.get_or_insert_map("meta");
            for (key, value) in entries {
                meta.insert(&mut txn, *key, value.clone());
            }
        }
        if content {
            txn.get_or_insert_map("content").insert(&mut txn, "x", true);
        }
    }
    doc.transact()
        .encode_state_as_update_v1(&StateVector::default())
}

#[test]
fn a_shared_header_that_cannot_be_read_is_refused_nfr_mnt_006() {
    let kind = ("kind", Any::from("scratch"));
    let version = ("schema_version", Any::from(2.0));
    let cases = [
        (root_state(&[], true), rejected("meta", Rule::Missing)),
        (
            root_state(&[("kind", Any::from(3.0)), version.clone()], true),
            rejected("meta/kind", Rule::WrongType),
        ),
        (
            root_state(&[kind.clone(), ("schema_version", Any::from("2"))], true),
            rejected("meta/schema_version", Rule::WrongType),
        ),
        (
            root_state(&[kind.clone(), ("schema_version", Any::from(2.5))], true),
            rejected("meta/schema_version", Rule::WrongType),
        ),
        (
            root_state(&[kind.clone(), version.clone()], false),
            rejected("content", Rule::Missing),
        ),
    ];
    for (state, error) in cases {
        assert_eq!(Document::open(&SCRATCH, 2, &state, &[]).unwrap_err(), error);
    }
}

#[test]
fn content_with_bad_values_is_refused_on_load_fr_collab_003() {
    let load = |body| {
        Document::from_content(
            &SCRATCH,
            2,
            &json!({ "kind": "scratch", "schema_version": 2, "content": body }),
        )
        .unwrap_err()
    };
    assert_eq!(
        load(json!({ "items": [{ "id": "i_aaaaaa", "done": null }] })),
        rejected("items/i_aaaaaa/done", Rule::WrongType)
    );
    assert_eq!(
        load(json!({ "items": [{ "id": 3 }] })),
        rejected("items/0/id", Rule::WrongType)
    );
    assert_eq!(
        load(json!({ "grid": [[0, 8, "x"]] })),
        rejected("grid/0:8", Rule::OutOfRange)
    );
    assert_eq!(
        load(json!({ "grid": [[5_000_000_000_u64, 0, "x"]] })),
        rejected("grid/5000000000:0", Rule::OutOfRange)
    );
    assert_eq!(
        load(json!({ "settings": { "seed": -1 } })),
        rejected("settings/seed", Rule::OutOfRange)
    );
    let kind = Document::from_content(&SCRATCH, 2, &json!({ "kind": 3, "schema_version": 2 }))
        .unwrap_err();
    assert_eq!(kind, rejected("kind", Rule::WrongType));
}

#[test]
fn a_migration_sees_the_content_of_its_version_nfr_mnt_006() {
    let no_content = Document::from_content(
        &SCRATCH,
        2,
        &json!({ "kind": "scratch", "schema_version": 1 }),
    )
    .unwrap_err();
    assert_eq!(
        no_content,
        LoadError::Migration {
            from: 1,
            message: "the content is not an object".into()
        }
    );
    let odd = json!({ "kind": "scratch", "schema_version": 1, "content": { "items": [{ "id": "i_aaaaaa" }, 3] } });
    assert_eq!(
        Document::from_content(&SCRATCH, 2, &odd).unwrap_err(),
        rejected("items/1", Rule::WrongType)
    );
    let no_list = json!({ "kind": "scratch", "schema_version": 1, "content": { "items": {} } });
    assert_eq!(
        Document::from_content(&SCRATCH, 2, &no_list).unwrap_err(),
        rejected("items", Rule::WrongType)
    );
    let seeded = json!({ "kind": "scratch", "schema_version": 2, "content": { "settings": { "seed": 42 } } });
    assert!(
        content(&Document::from_content(&SCRATCH, 2, &seeded).unwrap())
            .contains(r#""settings":{"seed":42.0}"#)
    );
}

#[test]
fn a_block_path_must_name_a_blocks_node_fr_collab_003() {
    let mut document = new_document();
    let update = Client::of(&document, &grid_block(0), 10).edit(|txn, cells| {
        cells.insert(txn, "0:0", "x");
    });
    for path in [
        "items",
        "items/bad",
        "items/i_aaaaaa",
        "items/i_aaaaaa/props/colour",
        "settings",
        "grid/x",
    ] {
        let part = PartId::Block(BlockId {
            path: path.into(),
            index: 0,
        });
        assert_eq!(
            document.apply(&part, &update).unwrap_err().rule,
            Rule::UnknownPart,
            "{path}"
        );
    }
}

#[test]
fn a_document_and_its_errors_describe_themselves_fr_collab_003() {
    let mut document = new_document();
    let start = Client::join(&document, 10).edit(|txn, c| {
        add_item(txn, &c, "i_aaaaaa", "x");
        item(txn, &c, "i_aaaaaa").insert(txn, "done", true);
    });
    document.apply(&PartId::Root, &start).unwrap();
    assert_eq!(
        format!("{document:?}"),
        r#"Document { kind: "scratch", blocks: [], .. }"#
    );
    assert_eq!(Rule::NotLoaded.to_string(), "the part is not loaded");
    let block = BlockId {
        path: "grid".into(),
        index: 2,
    };
    assert_eq!(
        LoadError::BlockNotLoaded(block).to_string(),
        "block grid#2 must be loaded first"
    );
    assert_eq!(
        LoadError::from(Rejection {
            node: "x".into(),
            rule: Rule::Missing
        })
        .to_string(),
        "x: a required element is missing"
    );
    let _: &dyn std::error::Error = &LoadError::UnknownSchema { found: 0 };
    let _: &dyn std::error::Error = &Rejection {
        node: String::new(),
        rule: Rule::Header,
    };
}

#[test]
fn a_text_holds_only_plain_characters_fr_collab_003() {
    use yrs::Text;
    let mut document = new_document();
    let embed = Client::join(&document, 10).edit(|txn, c| {
        super::text(txn, &c, "title").insert_embed(txn, 0, Any::from("hidden"));
    });
    assert_eq!(
        document.apply(&PartId::Root, &embed).unwrap_err(),
        Rejection {
            node: "title".into(),
            rule: Rule::WrongType
        }
    );
    let formatted = Client::join(&document, 11).edit(|txn, c| {
        let attributes = yrs::types::Attrs::from([("bold".into(), Any::Bool(true))]);
        super::text(txn, &c, "title").insert_with_attributes(txn, 0, "hi", attributes);
    });
    assert_eq!(
        document.apply(&PartId::Root, &formatted).unwrap_err(),
        Rejection {
            node: "title".into(),
            rule: Rule::WrongType
        }
    );
    assert!(content(&document).contains(r#""title":"""#));
}

#[test]
fn the_ordering_replica_keeps_the_first_of_two_changes_that_together_exceed_a_bound_fr_collab_003()
{
    let mut service = new_document();
    let fill = Client::join(&service, 10).edit(|txn, c| {
        for n in 0..49 {
            add_item(txn, &c, &format!("i_{n:06}"), "x");
        }
    });
    service.apply(&PartId::Root, &fill).unwrap();
    let (a, b) = (Client::join(&service, 11), Client::join(&service, 12));
    let from_a = a.edit(|txn, c| {
        add_item(txn, &c, "i_aaaaaa", "a");
    });
    let from_b = b.edit(|txn, c| {
        add_item(txn, &c, "i_bbbbbb", "b");
    });
    service.apply(&PartId::Root, &from_a).unwrap();
    assert_eq!(
        service.apply(&PartId::Root, &from_b).unwrap_err().rule,
        Rule::TooMany { max: 50 }
    );
    // Every other replica applies only what the service accepted, and B resynchronises.
    let mut viewer =
        Document::open(&SCRATCH, 13, &service.encode(&PartId::Root).unwrap(), &[]).unwrap();
    viewer.apply(&PartId::Root, &from_a).unwrap();
    let resynced = Client::of(&service, &PartId::Root, 12);
    assert_eq!(content(&viewer), content(&service));
    assert_eq!(
        resynced.state(),
        Client::of(&service, &PartId::Root, 12).state()
    );
}
