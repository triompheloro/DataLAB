// SPDX-License-Identifier: AGPL-3.0-or-later
//! Large keyed collections as blocks loaded on demand (spike S2): each block is its own part,
//! loaded and validated alone.

use yrs::Map;

use super::{Client, content, grid_block, index_block, new_document};
use crate::scratch::SCRATCH;
use crate::{BlockId, Document, LoadError, PartId, Rule};

fn block(index: u32) -> BlockId {
    BlockId {
        path: "grid".into(),
        index,
    }
}

/// A document with cells in blocks 0 and 2, both indexed.
fn two_blocks() -> Document {
    let mut document = new_document();
    let index = Client::join(&document, 10).edit(|txn, c| {
        index_block(txn, &c, 0);
        index_block(txn, &c, 2);
    });
    document.apply(&PartId::Root, &index).unwrap();
    for (n, key) in [(0, "1:1"), (2, "9:0")] {
        let cell = Client::of(&document, &grid_block(n), 10).edit(|txn, cells| {
            cells.insert(txn, key, "v");
        });
        document.apply(&grid_block(n), &cell).unwrap();
    }
    document
}

#[test]
fn a_document_opens_with_only_the_blocks_it_needs_fr_collab_003() {
    let full = two_blocks();
    let root = full.encode(&PartId::Root).unwrap();
    let first = full.encode(&grid_block(0)).unwrap();
    let mut partial = Document::open(&SCRATCH, 2, &root, &[(block(0), first.as_slice())]).unwrap();
    assert_eq!(partial.indexed_blocks(), vec![block(0), block(2)]);
    let cell = Client::of(&partial, &grid_block(0), 11).edit(|txn, cells| {
        cells.insert(txn, "2:2", "w");
    });
    partial.apply(&grid_block(0), &cell).unwrap();
    assert_eq!(
        partial.materialise().unwrap_err(),
        LoadError::BlockNotLoaded(block(2))
    );
    assert_eq!(
        partial.encode(&grid_block(2)).unwrap_err().rule,
        Rule::NotLoaded
    );
    partial
        .load_block(block(2), &full.encode(&grid_block(2)).unwrap())
        .unwrap();
    assert!(content(&partial).contains(r#""grid":[[1,1,"v"],[2,2,"w"],[9,0,"v"]]"#));
}

#[test]
fn a_block_is_validated_when_it_is_loaded_fr_collab_003() {
    let mut document = new_document();
    let wrong = Client::of(&document, &grid_block(0), 10);
    wrong.edit(|txn, cells| {
        cells.insert(txn, "5:0", "x");
    });
    let error = document.load_block(block(0), &wrong.state()).unwrap_err();
    assert_eq!(
        error.to_string(),
        "grid#0/5:0: the element is outside its block"
    );
    assert_eq!(
        document.load_block(block(16), &wrong.state()).unwrap_err(),
        LoadError::Rejected(crate::Rejection {
            node: "grid#16".into(),
            rule: Rule::UnknownPart
        })
    );
    let error = document.load_block(block(0), &[1, 2, 3]).unwrap_err();
    assert_eq!(
        error,
        LoadError::Rejected(crate::Rejection {
            node: "grid#0".into(),
            rule: Rule::Malformed
        })
    );
}

#[test]
fn a_block_state_vector_and_difference_serve_a_late_editor_fr_collab_003() {
    let document = two_blocks();
    let late = Client::of(&new_document(), &grid_block(0), 20);
    let missing = document
        .diff(&grid_block(0), &late.doc_state_vector())
        .unwrap();
    late.receive(&missing);
    assert_eq!(
        late.state_vector_bytes(),
        document.state_vector(&grid_block(0)).unwrap()
    );
    assert_eq!(
        document.diff(&grid_block(0), &[0xff]).unwrap_err().rule,
        Rule::Malformed
    );
    assert_eq!(
        document.state_vector(&grid_block(1)).unwrap_err().rule,
        Rule::NotLoaded
    );
    assert_eq!(
        document
            .diff(&grid_block(1), &late.doc_state_vector())
            .unwrap_err()
            .rule,
        Rule::NotLoaded
    );
}

#[test]
fn a_block_is_changed_only_once_indexed_and_loaded_fr_collab_003() {
    let mut document = new_document();
    let cell = Client::of(&document, &grid_block(3), 10).edit(|txn, cells| {
        cells.insert(txn, "12:0", "v");
    });
    let refused = document.apply(&grid_block(3), &cell).unwrap_err();
    assert_eq!(refused.rule, Rule::NotIndexed);
    assert_eq!(refused.to_string(), "grid#3: the block is not in its index");
    let index = Client::join(&document, 10).edit(|txn, c| index_block(txn, &c, 3));
    document.apply(&PartId::Root, &index).unwrap();
    document.apply(&grid_block(3), &cell).unwrap();
    assert!(content(&document).contains(r#""grid":[[12,0,"v"]]"#));
    let stored =
        Document::open(&SCRATCH, 2, &document.encode(&PartId::Root).unwrap(), &[]).unwrap();
    let mut stored = stored;
    assert_eq!(
        stored.apply(&grid_block(3), &cell).unwrap_err().rule,
        Rule::NotLoaded
    );
}

#[test]
fn the_content_holds_only_indexed_blocks_whatever_is_loaded_fr_collab_003() {
    let mut document = two_blocks();
    let unindex = Client::join(&document, 12).edit(|txn, c| {
        super::map(txn, &c, "grid").remove(txn, "2");
    });
    let refused = document.apply(&PartId::Root, &unindex).unwrap_err();
    assert_eq!(
        refused,
        crate::Rejection {
            node: "grid/2".into(),
            rule: Rule::IndexRemoved
        }
    );
    assert_eq!(
        refused.to_string(),
        "grid/2: a block cannot leave its index"
    );
    let root = document.encode(&PartId::Root).unwrap();
    let first = document.encode(&grid_block(0)).unwrap();
    let mut partial = Document::open(&SCRATCH, 3, &root, &[(block(0), first.as_slice())]).unwrap();
    assert_eq!(
        partial.materialise().unwrap_err(),
        LoadError::BlockNotLoaded(block(2))
    );
    // A block loaded without being indexed does not change the content.
    let stray = Client::of(&new_document(), &grid_block(5), 13);
    stray.edit(|txn, cells| {
        cells.insert(txn, "20:0", "stray");
    });
    partial
        .load_block(block(2), &document.encode(&grid_block(2)).unwrap())
        .unwrap();
    partial.load_block(block(5), &stray.state()).unwrap();
    assert_eq!(content(&partial), content(&document));
}

#[test]
fn a_part_names_its_position_fr_collab_003() {
    assert_eq!(PartId::Root.to_string(), "");
    assert_eq!(grid_block(7).to_string(), "grid#7");
    assert_eq!(block(7).to_string(), "grid#7");
}
