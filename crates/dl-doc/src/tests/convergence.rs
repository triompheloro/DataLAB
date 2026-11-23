// SPDX-License-Identifier: AGPL-3.0-or-later
//! Criteria 1, 2 and 4: concurrent changes converge to the same materialised content, a scalar
//! resolves to one value, and the output does not depend on the order changes arrive in.

use proptest::prelude::*;
use yrs::{Any, Map, Text};

use super::{
    Client, add_item, content, delete_item, grid_block, index_block, item, new_document, text,
};
use crate::scratch::SCRATCH;
use crate::{BlockId, Document, PartId};

#[test]
fn a_new_document_materialises_its_empty_content_fr_collab_003() {
    assert_eq!(
        content(&new_document()),
        r#"{"content":{"grid":[],"items":[],"settings":{},"tags":{},"title":""},"kind":"scratch","schema_version":2}"#
    );
}

#[test]
fn items_added_at_once_by_two_editors_are_both_kept_fr_collab_003() {
    let mut document = new_document();
    let (a, b) = (Client::join(&document, 10), Client::join(&document, 11));
    let from_a = a.edit(|txn, c| {
        add_item(txn, &c, "i_aaaaaa", "first");
    });
    let from_b = b.edit(|txn, c| {
        add_item(txn, &c, "i_bbbbbb", "second");
    });
    document.apply(&PartId::Root, &from_b).unwrap();
    document.apply(&PartId::Root, &from_a).unwrap();
    let text = content(&document);
    assert!(
        text.contains(r#""id":"i_aaaaaa""#) && text.contains(r#""id":"i_bbbbbb""#),
        "{text}"
    );
}

#[test]
fn two_editors_typing_in_one_text_lose_nothing_fr_collab_003() {
    let mut document = new_document();
    let start = Client::join(&document, 10).edit(|txn, c| {
        add_item(txn, &c, "i_aaaaaa", "ac");
    });
    document.apply(&PartId::Root, &start).unwrap();
    let (a, b) = (Client::join(&document, 10), Client::join(&document, 11));
    let from_a = a.edit(|txn, c| {
        let t = text(txn, &item(txn, &c, "i_aaaaaa"), "text");
        t.insert(txn, 1, "b");
    });
    let from_b = b.edit(|txn, c| {
        let t = text(txn, &item(txn, &c, "i_aaaaaa"), "text");
        t.insert(txn, 2, "d");
    });
    document.apply(&PartId::Root, &from_a).unwrap();
    document.apply(&PartId::Root, &from_b).unwrap();
    assert!(content(&document).contains(r#""text":"abcd""#));
}

#[test]
fn two_values_set_at_once_resolve_to_one_on_every_replica_fr_collab_003() {
    let base = new_document();
    let start = Client::join(&base, 10).edit(|txn, c| {
        add_item(txn, &c, "i_aaaaaa", "x");
    });
    let mut first = Document::open(&SCRATCH, 2, &base.encode(&PartId::Root).unwrap(), &[]).unwrap();
    first.apply(&PartId::Root, &start).unwrap();
    let mut second =
        Document::open(&SCRATCH, 3, &first.encode(&PartId::Root).unwrap(), &[]).unwrap();
    let (a, b) = (Client::join(&first, 10), Client::join(&first, 11));
    let from_a = a.edit(|txn, c| {
        item(txn, &c, "i_aaaaaa").insert(txn, "label", "from a");
    });
    let from_b = b.edit(|txn, c| {
        item(txn, &c, "i_aaaaaa").insert(txn, "label", "from b");
    });
    first.apply(&PartId::Root, &from_a).unwrap();
    first.apply(&PartId::Root, &from_b).unwrap();
    second.apply(&PartId::Root, &from_b).unwrap();
    second.apply(&PartId::Root, &from_a).unwrap();
    let (one, two) = (content(&first), content(&second));
    assert_eq!(one, two);
    assert_ne!(
        one.contains(r#""label":"from a""#),
        one.contains(r#""label":"from b""#)
    );
}

#[test]
fn a_deleted_item_stays_deleted_while_another_editor_changes_it_fr_collab_003() {
    let mut document = new_document();
    let start = Client::join(&document, 10).edit(|txn, c| {
        add_item(txn, &c, "i_aaaaaa", "x");
    });
    document.apply(&PartId::Root, &start).unwrap();
    let (a, b) = (Client::join(&document, 10), Client::join(&document, 11));
    let deletion = a.edit(|txn, c| delete_item(txn, &c, "i_aaaaaa"));
    let change = b.edit(|txn, c| {
        item(txn, &c, "i_aaaaaa").insert(txn, "done", true);
    });
    document.apply(&PartId::Root, &change).unwrap();
    document.apply(&PartId::Root, &deletion).unwrap();
    assert!(content(&document).contains(r#""items":[]"#));
}

#[test]
fn cells_typed_at_once_in_one_block_are_both_kept_fr_collab_003() {
    let mut document = new_document();
    let index = Client::join(&document, 10).edit(|txn, c| index_block(txn, &c, 0));
    document.apply(&PartId::Root, &index).unwrap();
    let (a, b) = (
        Client::of(&document, &grid_block(0), 10),
        Client::of(&document, &grid_block(0), 11),
    );
    let from_a = a.edit(|txn, cells| {
        cells.insert(txn, "0:0", "a");
    });
    let from_b = b.edit(|txn, cells| {
        cells.insert(txn, "3:7", "b");
    });
    document.apply(&grid_block(0), &from_a).unwrap();
    document.apply(&grid_block(0), &from_b).unwrap();
    assert!(content(&document).contains(r#""grid":[[0,0,"a"],[3,7,"b"]]"#));
}

/// One editor's change, made on its own copy of the shared starting state.
#[derive(Clone, Debug)]
enum Change {
    Add,
    Delete(u8),
    Type(u8, u8),
    Done(u8, bool),
    Rank(u8, i16),
    Title(u8),
    Cell(u8, u8, u8),
}

fn change() -> impl Strategy<Value = Change> {
    prop_oneof![
        Just(Change::Add),
        any::<u8>().prop_map(Change::Delete),
        (any::<u8>(), any::<u8>()).prop_map(|(i, p)| Change::Type(i, p)),
        (any::<u8>(), any::<bool>()).prop_map(|(i, d)| Change::Done(i, d)),
        (any::<u8>(), any::<i16>()).prop_map(|(i, r)| Change::Rank(i, r)),
        any::<u8>().prop_map(Change::Title),
        (any::<u8>(), any::<u8>(), any::<u8>()).prop_map(|(r, c, v)| Change::Cell(r, c, v)),
    ]
}

/// The items every editor starts with, so that concurrent changes meet on the same elements.
const SHARED: [&str; 3] = ["i_shared0", "i_shared1", "i_shared2"];

/// Each editor's updates, in the order it made them, for the root part and for grid block 0.
fn run(base: &Document, editors: &[Vec<Change>]) -> Vec<Vec<(PartId, Vec<u8>)>> {
    editors
        .iter()
        .enumerate()
        .map(|(n, changes)| {
            let client = 100 + n as u64;
            let root = Client::join(base, client);
            let block = Client::of(base, &grid_block(0), client);
            let mut ids: Vec<String> = SHARED.iter().map(ToString::to_string).collect();
            let mut updates = Vec::new();
            for (k, change) in changes.iter().enumerate() {
                let pick = |i: u8| ids[usize::from(i) % ids.len()].clone();
                let (part, update) = match change {
                    Change::Add => {
                        let id = format!("i_e{n}k{k:03}");
                        ids.push(id.clone());
                        (
                            PartId::Root,
                            root.edit(|txn, c| {
                                add_item(txn, &c, &id, "new");
                            }),
                        )
                    }
                    Change::Delete(i) => {
                        let id = pick(*i);
                        (PartId::Root, root.edit(|txn, c| delete_item(txn, &c, &id)))
                    }
                    Change::Type(i, at) => {
                        let id = pick(*i);
                        (
                            PartId::Root,
                            root.edit(|txn, c| {
                                let records =
                                    super::map(txn, &super::map(txn, &c, "items"), "items");
                                if let Some(yrs::Out::YMap(record)) = records.get(txn, &id) {
                                    let t = text(txn, &record, "text");
                                    let at = u32::from(*at) % (t.len(txn) + 1);
                                    t.insert(txn, at, "z");
                                }
                            }),
                        )
                    }
                    Change::Done(i, done) => {
                        let id = pick(*i);
                        (
                            PartId::Root,
                            root.edit(|txn, c| {
                                let records =
                                    super::map(txn, &super::map(txn, &c, "items"), "items");
                                if let Some(yrs::Out::YMap(record)) = records.get(txn, &id) {
                                    record.insert(txn, "done", *done);
                                }
                            }),
                        )
                    }
                    Change::Rank(i, rank) => {
                        let id = pick(*i);
                        (
                            PartId::Root,
                            root.edit(|txn, c| {
                                let records =
                                    super::map(txn, &super::map(txn, &c, "items"), "items");
                                if let Some(yrs::Out::YMap(record)) = records.get(txn, &id) {
                                    record.insert(txn, "rank", f64::from(*rank) / 4.0);
                                }
                            }),
                        )
                    }
                    Change::Title(at) => (
                        PartId::Root,
                        root.edit(|txn, c| {
                            let t = text(txn, &c, "title");
                            let at = u32::from(*at) % (t.len(txn) + 1);
                            t.insert(txn, at, "t");
                        }),
                    ),
                    Change::Cell(r, col, v) => {
                        let key = format!("{}:{}", r % 4, col % 8);
                        (
                            grid_block(0),
                            block.edit(|txn, cells| {
                                cells.insert(txn, key, Any::from(format!("v{v}")));
                            }),
                        )
                    }
                };
                updates.push((part, update));
            }
            updates
        })
        .collect()
}

/// A starting document with three shared items and grid block 0 indexed.
fn base() -> Document {
    let mut base = new_document();
    let start = Client::join(&base, 99).edit(|txn, c| {
        for id in SHARED {
            add_item(txn, &c, id, "shared");
        }
        index_block(txn, &c, 0);
    });
    base.apply(&PartId::Root, &start).unwrap();
    let empty = Client::of(&base, &grid_block(0), 98).state();
    base.load_block(block_zero(), &empty).unwrap();
    base
}

fn block_zero() -> BlockId {
    BlockId {
        path: "grid".into(),
        index: 0,
    }
}

/// Delivers every editor's updates to a fresh replica, interleaved as `choices` says, each
/// editor's own updates staying in order as the sync service keeps them.
fn deliver(
    base: &Document,
    updates: &[Vec<(PartId, Vec<u8>)>],
    choices: &[u8],
    client: u64,
) -> Document {
    let block = base.encode(&grid_block(0)).unwrap();
    let mut replica = Document::open(
        &SCRATCH,
        client,
        &base.encode(&PartId::Root).unwrap(),
        &[(block_zero(), block.as_slice())],
    )
    .unwrap();
    let mut next = vec![0usize; updates.len()];
    let mut choice = choices.iter().cycle();
    while next.iter().zip(updates).any(|(n, u)| *n < u.len()) {
        let waiting: Vec<usize> = (0..updates.len())
            .filter(|e| next[*e] < updates[*e].len())
            .collect();
        let editor = waiting[usize::from(*choice.next().unwrap_or(&0)) % waiting.len()];
        let (part, update) = &updates[editor][next[editor]];
        replica.apply(part, update).unwrap();
        next[editor] += 1;
    }
    replica
}

proptest! {
    #![proptest_config(ProptestConfig { cases: 64, ..ProptestConfig::default() })]

    #[test]
    fn concurrent_changes_in_any_order_give_the_same_content_fr_collab_003(
        editors in prop::collection::vec(prop::collection::vec(change(), 0..12), 1..5),
        first in prop::collection::vec(any::<u8>(), 1..40),
        second in prop::collection::vec(any::<u8>(), 1..40),
    ) {
        let base = base();
        let updates = run(&base, &editors);
        let one = deliver(&base, &updates, &first, 2);
        let two = deliver(&base, &updates, &second, 3);
        prop_assert_eq!(content(&one), content(&two));
    }

    #[test]
    fn a_scalar_set_by_several_editors_ends_with_one_of_their_values_fr_collab_003(
        values in prop::collection::vec(any::<bool>(), 2..6),
        order in prop::collection::vec(any::<u8>(), 1..10),
    ) {
        let base = base();
        let editors: Vec<Vec<Change>> = values.iter().map(|v| vec![Change::Done(0, *v)]).collect();
        let updates = run(&base, &editors);
        let one = content(&deliver(&base, &updates, &order, 2));
        let two = content(&deliver(&base, &updates, &order.iter().rev().copied().collect::<Vec<_>>(), 3));
        prop_assert_eq!(&one, &two);
        let done = values.iter().any(|v| one.contains(&format!(r#""done":{v},"id":"i_shared0""#)));
        prop_assert!(done, "{}", one);
    }

    #[test]
    fn materialised_content_loads_back_to_an_equivalent_document_fr_collab_003(
        editors in prop::collection::vec(prop::collection::vec(change(), 0..12), 1..4),
        order in prop::collection::vec(any::<u8>(), 1..40),
    ) {
        let base = base();
        let updates = run(&base, &editors);
        let document = deliver(&base, &updates, &order, 2);
        let value = document.materialise().unwrap();
        let loaded = Document::from_content(&SCRATCH, 4, &value).unwrap();
        prop_assert_eq!(content(&loaded), content(&document));
        prop_assert_eq!(loaded.materialise_bytes().unwrap(), document.materialise_bytes().unwrap());
    }
}
