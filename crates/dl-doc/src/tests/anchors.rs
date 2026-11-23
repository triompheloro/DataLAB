// SPDX-License-Identifier: AGPL-3.0-or-later
//! Element identifiers and anchors: comments, presence and history name an element by its path of
//! field names and element ids; the anchor resolves while the element exists.

use yrs::Map;

use super::{Client, add_item, delete_item, grid_block, index_block, new_document};
use crate::PartId;

#[test]
fn an_anchor_resolves_while_its_element_exists_fr_collab_003() {
    let mut document = new_document();
    let start = Client::join(&document, 10).edit(|txn, c| {
        add_item(txn, &c, "i_aaaaaa", "x");
        index_block(txn, &c, 0);
    });
    document.apply(&PartId::Root, &start).unwrap();
    let cell = Client::of(&document, &grid_block(0), 10).edit(|txn, cells| {
        cells.insert(txn, "2:3", "v");
    });
    document.apply(&grid_block(0), &cell).unwrap();
    for anchor in [
        "title",
        "items",
        "items/i_aaaaaa",
        "items/i_aaaaaa/text",
        "items/i_aaaaaa/props",
        "grid",
        "grid/2:3",
        "tags",
    ] {
        assert!(document.anchor_exists(anchor), "{anchor}");
    }
    for anchor in [
        "",
        "nothing",
        "items/i_bbbbbb",
        "items/i_aaaaaa/done",
        "items/i_aaaaaa/text/more",
        "items/i_aaaaaa/props/colour",
        "grid/2:4",
        "grid/9:0",
        "grid/x",
        "title/x",
        "tags/g_x",
        "items/order",
    ] {
        assert!(!document.anchor_exists(anchor), "{anchor}");
    }
    let deletion = Client::join(&document, 11).edit(|txn, c| delete_item(txn, &c, "i_aaaaaa"));
    document.apply(&PartId::Root, &deletion).unwrap();
    assert!(!document.anchor_exists("items/i_aaaaaa/text"));
}
