// SPDX-License-Identifier: AGPL-3.0-or-later
//! Criteria 3 and 6: a change that breaks the schema is rejected whole, leaves the document
//! unchanged, and the rejection names the node and the rule.

use yrs::{Any, Array, Map, Text, TextPrelim};

use super::{
    Client, add_item, array, content, empty_array, empty_map, grid_block, item, map, new_document,
    text,
};
use crate::{BlockId, Document, PartId, Rejection, Rule};

/// Applies an update that must be refused, and checks that nothing changed.
fn refused(document: &mut Document, part: &PartId, update: &[u8]) -> Rejection {
    let before = content(document);
    let state = document.encode(part).ok();
    let rejection = document.apply(part, update).unwrap_err();
    assert_eq!(content(document), before);
    assert_eq!(document.encode(part).ok(), state);
    rejection
}

fn with_item() -> Document {
    let mut document = new_document();
    let start = Client::join(&document, 10).edit(|txn, c| {
        add_item(txn, &c, "i_aaaaaa", "x");
    });
    document.apply(&PartId::Root, &start).unwrap();
    document
}

fn rejection(node: &str, rule: Rule) -> Rejection {
    Rejection {
        node: node.into(),
        rule,
    }
}

#[test]
fn an_unknown_field_is_rejected_fr_collab_003() {
    let mut document = with_item();
    let update = Client::join(&document, 11).edit(|txn, c| {
        item(txn, &c, "i_aaaaaa").insert(txn, "colour", "red");
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &update),
        rejection("items/i_aaaaaa/colour", Rule::UnknownField)
    );
}

#[test]
fn a_value_of_the_wrong_type_is_rejected_fr_collab_003() {
    let mut document = with_item();
    let client = Client::join(&document, 11);
    let number_for_flag = client.edit(|txn, c| {
        item(txn, &c, "i_aaaaaa").insert(txn, "done", 1.0);
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &number_for_flag),
        rejection("items/i_aaaaaa/done", Rule::WrongType)
    );
    let flag_for_text = Client::join(&document, 12).edit(|txn, c| {
        item(txn, &c, "i_aaaaaa").insert(txn, "text", true);
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &flag_for_text),
        rejection("items/i_aaaaaa/text", Rule::WrongType)
    );
    let text_for_record = Client::join(&document, 13).edit(|txn, c| {
        item(txn, &c, "i_aaaaaa").insert(txn, "props", TextPrelim::new("x"));
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &text_for_record),
        rejection("items/i_aaaaaa/props", Rule::WrongType)
    );
    let flag_for_number = Client::join(&document, 14).edit(|txn, c| {
        item(txn, &c, "i_aaaaaa").insert(txn, "rank", true);
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &flag_for_number),
        rejection("items/i_aaaaaa/rank", Rule::WrongType)
    );
    let number_for_label = Client::join(&document, 15).edit(|txn, c| {
        item(txn, &c, "i_aaaaaa").insert(txn, "label", 3.0);
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &number_for_label),
        rejection("items/i_aaaaaa/label", Rule::WrongType)
    );
    let number_for_choice = Client::join(&document, 16).edit(|txn, c| {
        item(txn, &c, "i_aaaaaa").insert(txn, "status", 3.0);
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &number_for_choice),
        rejection("items/i_aaaaaa/status", Rule::WrongType)
    );
    let flag_for_item = Client::join(&document, 17).edit(|txn, c| {
        map(txn, &c, "tags").insert(txn, "g_one", true);
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &flag_for_item),
        rejection("tags/g_one", Rule::WrongType)
    );
    let flag_for_index = Client::join(&document, 18).edit(|txn, c| {
        c.insert(txn, "grid", true);
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &flag_for_index),
        rejection("grid", Rule::WrongType)
    );
}

#[test]
fn a_container_replaced_or_removed_is_rejected_fr_collab_003() {
    let mut document = with_item();
    let removed = Client::join(&document, 11).edit(|txn, c| {
        item(txn, &c, "i_aaaaaa").remove(txn, "text");
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &removed),
        rejection("items/i_aaaaaa/text", Rule::Missing)
    );
    let no_order = Client::join(&document, 12).edit(|txn, c| {
        map(txn, &c, "items").remove(txn, "order");
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &no_order),
        rejection("items/order", Rule::Missing)
    );
    let order_as_map = Client::join(&document, 13).edit(|txn, c| {
        map(txn, &c, "items").insert(txn, "order", empty_map());
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &order_as_map),
        rejection("items/order", Rule::WrongType)
    );
    let records_as_list = Client::join(&document, 14).edit(|txn, c| {
        map(txn, &c, "items").insert(txn, "items", empty_array());
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &records_as_list),
        rejection("items/items", Rule::WrongType)
    );
    let extra = Client::join(&document, 15).edit(|txn, c| {
        map(txn, &c, "items").insert(txn, "more", true);
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &extra),
        rejection("items/more", Rule::UnknownField)
    );
    let collection_as_text = Client::join(&document, 16).edit(|txn, c| {
        c.insert(txn, "items", TextPrelim::new(""));
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &collection_as_text),
        rejection("items", Rule::WrongType)
    );
}

#[test]
fn a_bad_element_identifier_is_rejected_fr_collab_003() {
    let mut document = new_document();
    for (n, id) in [
        "x_aaaaaa",
        "i_AAAAAA",
        "i_aa",
        "i_aaaaaaaaaaaaa",
        "i_aa-aaa",
    ]
    .into_iter()
    .enumerate()
    {
        let update = Client::join(&document, 10 + n as u64).edit(|txn, c| {
            add_item(txn, &c, id, "x");
        });
        let node = format!("items/{id}");
        let found = refused(&mut document, &PartId::Root, &update);
        assert!(
            found == rejection("items/order/0", Rule::BadIdentifier)
                || found == rejection(&node, Rule::BadIdentifier),
            "{found}"
        );
    }
    let tag = Client::join(&document, 20).edit(|txn, c| {
        map(txn, &c, "tags").insert(txn, "t_x", empty_map());
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &tag),
        rejection("tags/t_x", Rule::BadIdentifier)
    );
    let not_a_string = Client::join(&document, 21).edit(|txn, c| {
        array(txn, &map(txn, &c, "items"), "order").push_back(txn, 3.0);
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &not_a_string),
        rejection("items/order/0", Rule::WrongType)
    );
}

#[test]
fn values_out_of_their_bounds_are_rejected_fr_collab_003() {
    let mut document = with_item();
    let cases: [(&str, Any, Rule); 5] = [
        ("rank", Any::from(1e7), Rule::OutOfRange),
        ("rank", Any::from(f64::NAN), Rule::NotFinite),
        ("rank", Any::from(f64::INFINITY), Rule::NotFinite),
        (
            "label",
            Any::from("x".repeat(41)),
            Rule::TooLong { max: 40 },
        ),
        ("status", Any::from("lost"), Rule::NotAllowed),
    ];
    for (n, (field, value, rule)) in cases.into_iter().enumerate() {
        let update = Client::join(&document, 20 + n as u64).edit(|txn, c| {
            item(txn, &c, "i_aaaaaa").insert(txn, field, value);
        });
        assert_eq!(
            refused(&mut document, &PartId::Root, &update),
            rejection(&format!("items/i_aaaaaa/{field}"), rule)
        );
    }
    let long_text = Client::join(&document, 30)
        .edit(|txn, c| text(txn, &c, "title").insert(txn, 0, &"é".repeat(201)));
    assert_eq!(
        refused(&mut document, &PartId::Root, &long_text),
        rejection("title", Rule::TooLong { max: 200 })
    );
    let colour = Client::join(&document, 31).edit(|txn, c| {
        map(txn, &item(txn, &c, "i_aaaaaa"), "props").insert(txn, "colour", "x".repeat(21));
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &colour),
        rejection("items/i_aaaaaa/props/colour", Rule::TooLong { max: 20 })
    );
}

#[test]
fn values_within_their_bounds_are_accepted_fr_collab_003() {
    let mut document = with_item();
    let update = Client::join(&document, 11).edit(|txn, c| {
        let record = item(txn, &c, "i_aaaaaa");
        record.insert(txn, "rank", 1e6);
        record.insert(txn, "label", "x".repeat(40));
        record.insert(txn, "status", "closed");
        record.insert(txn, "done", false);
        map(txn, &record, "props").insert(txn, "colour", "blue");
        text(txn, &c, "title").insert(txn, 0, &"é".repeat(200));
        let tag = map(txn, &c, "tags").insert(txn, "g_x", empty_map());
        tag.insert(txn, "name", "urgent");
    });
    document.apply(&PartId::Root, &update).unwrap();
    let text = content(&document);
    assert!(
        text.contains(r#""rank":1000000.0"#)
            && text.contains(r#""tags":{"g_x":{"name":"urgent"}}"#),
        "{text}"
    );
}

#[test]
fn whole_numbers_from_another_runtime_count_as_numbers_fr_collab_003() {
    let mut document = with_item();
    let update = Client::join(&document, 11).edit(|txn, c| {
        item(txn, &c, "i_aaaaaa").insert(txn, "rank", Any::Number(yrs::any::Number::Int(12)));
    });
    document.apply(&PartId::Root, &update).unwrap();
    assert!(content(&document).contains(r#""rank":12.0"#));
    let huge = Client::join(&document, 12).edit(|txn, c| {
        item(txn, &c, "i_aaaaaa").insert(txn, "rank", Any::Number(yrs::any::Number::Int(i64::MAX)));
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &huge),
        rejection("items/i_aaaaaa/rank", Rule::OutOfRange)
    );
}

#[test]
fn too_many_elements_are_rejected_fr_collab_003() {
    let mut document = new_document();
    let fifty = Client::join(&document, 10).edit(|txn, c| {
        for n in 0..50 {
            add_item(txn, &c, &format!("i_{n:06}"), "x");
        }
    });
    document.apply(&PartId::Root, &fifty).unwrap();
    let one_more = Client::join(&document, 11).edit(|txn, c| {
        add_item(txn, &c, "i_000050", "x");
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &one_more),
        rejection("items", Rule::TooMany { max: 50 })
    );
    let long_order = Client::join(&document, 12).edit(|txn, c| {
        let order = array(txn, &map(txn, &c, "items"), "order");
        for _ in 0..51 {
            order.push_back(txn, "i_000000");
        }
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &long_order),
        rejection("items/order", Rule::TooMany { max: 100 })
    );
    let tags = Client::join(&document, 13).edit(|txn, c| {
        for n in 0..11 {
            let tag = map(txn, &c, "tags").insert(txn, format!("g_{n}"), empty_map());
            tag.insert(txn, "name", "x");
        }
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &tags),
        rejection("tags", Rule::TooMany { max: 10 })
    );
}

#[test]
fn an_update_with_one_bad_change_is_rejected_whole_fr_collab_003() {
    let mut document = new_document();
    let update = Client::join(&document, 10).edit(|txn, c| {
        add_item(txn, &c, "i_good00", "kept?");
        text(txn, &c, "title").insert(txn, 0, "changed?");
        add_item(txn, &c, "bad", "x");
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &update).rule,
        Rule::BadIdentifier
    );
    assert!(!content(&document).contains("i_good00"));
}

#[test]
fn a_valid_change_is_accepted_after_a_rejected_one_fr_collab_003() {
    let mut document = with_item();
    let bad = Client::join(&document, 11).edit(|txn, c| {
        item(txn, &c, "i_aaaaaa").insert(txn, "colour", "red");
    });
    refused(&mut document, &PartId::Root, &bad);
    let good = Client::join(&document, 12).edit(|txn, c| {
        item(txn, &c, "i_aaaaaa").insert(txn, "done", true);
    });
    document.apply(&PartId::Root, &good).unwrap();
    assert!(content(&document).contains(r#""done":true"#));
}

#[test]
fn the_header_cannot_be_changed_by_an_update_nfr_mnt_006() {
    let mut document = new_document();
    let cases = [
        ("schema_version", Any::from(3.0), "meta/schema_version"),
        ("kind", Any::from("recipe"), "meta/kind"),
        ("owner", Any::from("me"), "meta/owner"),
    ];
    for (n, (key, value, node)) in cases.into_iter().enumerate() {
        let update = Client::join(&document, 10 + n as u64).edit_meta(key, value);
        assert_eq!(
            refused(&mut document, &PartId::Root, &update),
            rejection(node, Rule::Header)
        );
    }
}

#[test]
fn a_root_type_the_schema_does_not_declare_is_rejected_fr_collab_003() {
    let mut document = super::with_blocks(&[0]);
    let update = Client::join(&document, 10).edit_root("extra");
    assert_eq!(
        refused(&mut document, &PartId::Root, &update),
        rejection("extra", Rule::UnknownField)
    );
    let in_block = Client::of(&document, &grid_block(0), 11).edit_root("extra");
    assert_eq!(
        refused(&mut document, &grid_block(0), &in_block),
        rejection("grid#0/extra", Rule::UnknownField)
    );
}

#[test]
fn bytes_that_are_not_an_update_are_rejected_fr_collab_003() {
    let mut document = new_document();
    assert_eq!(
        refused(&mut document, &PartId::Root, &[0xff, 0xff, 0xff]),
        rejection("", Rule::Malformed)
    );
}

#[test]
fn an_update_whose_earlier_changes_are_missing_is_rejected_fr_collab_003() {
    let mut document = new_document();
    let client = Client::join(&document, 10);
    let _first = client.edit(|txn, c| {
        add_item(txn, &c, "i_aaaaaa", "x");
    });
    let second = client.edit(|txn, c| {
        item(txn, &c, "i_aaaaaa").insert(txn, "done", true);
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &second),
        rejection("", Rule::MissingDependencies)
    );
}

#[test]
fn cells_outside_their_block_or_the_grid_are_rejected_fr_collab_003() {
    let mut document = super::with_blocks(&[0, 15]);
    let cases: [(&str, Any, Rule); 7] = [
        ("4:0", Any::from("x"), Rule::OutsideBlock),
        ("0:8", Any::from("x"), Rule::OutOfRange),
        ("00:1", Any::from("x"), Rule::BadIdentifier),
        ("a:1", Any::from("x"), Rule::BadIdentifier),
        ("1", Any::from("x"), Rule::BadIdentifier),
        ("0:0", Any::from(1.0), Rule::WrongType),
        ("0:1", Any::from("x".repeat(51)), Rule::TooLong { max: 50 }),
    ];
    for (n, (key, value, rule)) in cases.into_iter().enumerate() {
        let update = Client::of(&document, &grid_block(0), 10 + n as u64).edit(|txn, cells| {
            cells.insert(txn, key, value);
        });
        assert_eq!(
            refused(&mut document, &grid_block(0), &update),
            rejection(&format!("grid#0/{key}"), rule)
        );
    }
    let last = Client::of(&document, &grid_block(15), 30).edit(|txn, cells| {
        cells.insert(txn, "64:0", "x");
    });
    assert_eq!(
        refused(&mut document, &grid_block(15), &last),
        rejection("grid#15/64:0", Rule::OutsideBlock)
    );
    let in_range = Client::of(&document, &grid_block(15), 31).edit(|txn, cells| {
        cells.insert(txn, "61:7", "x");
    });
    document.apply(&grid_block(15), &in_range).unwrap();
}

#[test]
fn a_part_the_schema_does_not_declare_is_rejected_fr_collab_003() {
    let mut document = new_document();
    let update = Client::of(&document, &grid_block(0), 10).edit(|txn, cells| {
        cells.insert(txn, "0:0", "x");
    });
    for (path, index) in [
        ("title", 0),
        ("grid", 16),
        ("nothing", 0),
        ("items/i_aaaaaa/text", 0),
    ] {
        let part = PartId::Block(BlockId {
            path: path.into(),
            index,
        });
        assert_eq!(
            refused(&mut document, &part, &update),
            rejection(&part.to_string(), Rule::UnknownPart)
        );
    }
    let index = Client::join(&document, 11).edit(|txn, c| {
        map(txn, &c, "grid").insert(txn, "16", true);
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &index),
        rejection("grid/16", Rule::OutOfRange)
    );
    let index = Client::join(&document, 12).edit(|txn, c| {
        map(txn, &c, "grid").insert(txn, "x", true);
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &index),
        rejection("grid/x", Rule::BadIdentifier)
    );
    let index = Client::join(&document, 13).edit(|txn, c| {
        map(txn, &c, "grid").insert(txn, "1", false);
    });
    assert_eq!(
        refused(&mut document, &PartId::Root, &index),
        rejection("grid/1", Rule::WrongType)
    );
}

#[test]
fn a_rejection_names_the_node_and_the_rule_fr_collab_003() {
    let shown = [
        (
            rejection("items/i_aaaaaa/rank", Rule::OutOfRange),
            "items/i_aaaaaa/rank: the value is out of its range",
        ),
        (
            rejection("", Rule::Malformed),
            "the document: the bytes are not a valid update",
        ),
        (
            rejection("items", Rule::TooMany { max: 50 }),
            "items: more than 50 elements",
        ),
        (
            rejection("title", Rule::TooLong { max: 200 }),
            "title: longer than 200 characters",
        ),
    ];
    for (rejection, text) in shown {
        assert_eq!(rejection.to_string(), text);
    }
    for rule in [
        Rule::MissingDependencies,
        Rule::UnknownPart,
        Rule::UnknownField,
        Rule::Missing,
        Rule::WrongType,
        Rule::BadIdentifier,
        Rule::Duplicate,
        Rule::NotFinite,
        Rule::NotAllowed,
        Rule::OutsideBlock,
        Rule::Header,
        Rule::ClientRange,
        Rule::ClientUsed,
    ] {
        assert!(rule.to_string().len() > 10, "{rule}");
    }
}
