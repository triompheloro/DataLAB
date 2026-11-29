// SPDX-License-Identifier: AGPL-3.0-or-later
//! Tests of the document core on the test-only `scratch` kind. Written before the code
//! (test-strategy.md, "Tests first: the core").

mod anchors;
mod blocks;
mod convergence;
mod diffing;
mod edges;
mod fuzzing;
mod helpers;
mod portability;
mod replacing;
mod validation;
mod versioning;

use yrs::updates::decoder::Decode;
use yrs::{
    Any, Array, ArrayPrelim, ArrayRef, Doc, Map, MapPrelim, MapRef, Out, ReadTxn, StateVector,
    TextPrelim, TextRef, Transact, TransactionMut, Update, WriteTxn,
};

use crate::scratch::SCRATCH;
use crate::{BlockId, Document, PartId};

/// One editor: a plain yrs document that starts from a part's state and makes local changes,
/// as a browser does with Yjs.
pub struct Client {
    doc: Doc,
    root: &'static str,
}

impl Client {
    /// An editor of the document's root part.
    pub fn join(document: &Document, client: u64) -> Self {
        Self::of(document, &PartId::Root, client)
    }

    /// An editor of one part; a block that is not loaded yet starts empty.
    pub fn of(document: &Document, part: &PartId, client: u64) -> Self {
        let doc = Doc::with_client_id(client);
        if let Ok(state) = document.encode(part) {
            doc.transact_mut()
                .apply_update(Update::decode_v1(&state).unwrap())
                .unwrap();
        }
        let root = match part {
            PartId::Root => "content",
            PartId::Block(_) => "cells",
        };
        Self { doc, root }
    }

    /// Makes local changes and returns their update.
    pub fn edit(&self, change: impl FnOnce(&mut TransactionMut, MapRef)) -> Vec<u8> {
        let before = self.doc.transact().state_vector();
        {
            let mut txn = self.doc.transact_mut();
            let root = txn.get_or_insert_map(self.root);
            change(&mut txn, root);
        }
        self.doc.transact().encode_state_as_update_v1(&before)
    }

    /// Applies another editor's update.
    pub fn receive(&self, update: &[u8]) {
        self.doc
            .transact_mut()
            .apply_update(Update::decode_v1(update).unwrap())
            .unwrap();
    }

    /// An update that changes the header map, which no editor may do.
    pub fn edit_meta(&self, key: &str, value: Any) -> Vec<u8> {
        let before = self.doc.transact().state_vector();
        {
            let mut txn = self.doc.transact_mut();
            let meta = txn.get_or_insert_map("meta");
            meta.insert(&mut txn, key, value);
        }
        self.doc.transact().encode_state_as_update_v1(&before)
    }

    /// An update that creates a root type the schema does not declare.
    pub fn edit_root(&self, name: &str) -> Vec<u8> {
        let before = self.doc.transact().state_vector();
        {
            let mut txn = self.doc.transact_mut();
            let other = txn.get_or_insert_map(name);
            other.insert(&mut txn, "x", Any::Bool(true));
        }
        self.doc.transact().encode_state_as_update_v1(&before)
    }

    /// This editor's state vector, encoded.
    pub fn doc_state_vector(&self) -> Vec<u8> {
        use yrs::updates::encoder::Encode;
        self.doc.transact().state_vector().encode_v1()
    }

    /// Same as [`Client::doc_state_vector`], named for comparisons.
    pub fn state_vector_bytes(&self) -> Vec<u8> {
        self.doc_state_vector()
    }

    /// The full state of this editor's document.
    pub fn state(&self) -> Vec<u8> {
        self.doc
            .transact()
            .encode_state_as_update_v1(&StateVector::default())
    }
}

pub fn new_document() -> Document {
    Document::new(&SCRATCH, 1)
}

/// A new document whose grid index names `blocks`, which start empty and loaded.
pub fn with_blocks(blocks: &[u32]) -> Document {
    let mut document = new_document();
    let update = Client::join(&document, 9).edit(|txn, c| {
        for block in blocks {
            index_block(txn, &c, *block);
        }
    });
    document.apply(&PartId::Root, &update).unwrap();
    document
}

pub fn map(txn: &TransactionMut, parent: &MapRef, key: &str) -> MapRef {
    match parent.get(txn, key) {
        Some(Out::YMap(map)) => map,
        other => panic!("{key} is not a map: {other:?}"),
    }
}

pub fn text(txn: &TransactionMut, parent: &MapRef, key: &str) -> TextRef {
    match parent.get(txn, key) {
        Some(Out::YText(text)) => text,
        other => panic!("{key} is not a text: {other:?}"),
    }
}

pub fn array(txn: &TransactionMut, parent: &MapRef, key: &str) -> ArrayRef {
    match parent.get(txn, key) {
        Some(Out::YArray(array)) => array,
        other => panic!("{key} is not an array: {other:?}"),
    }
}

pub fn empty_map() -> MapPrelim {
    MapPrelim::from_iter(std::iter::empty::<(&str, Any)>())
}

/// Adds an item to the ordered `items` collection, as an editor does: the id in the order and a
/// record with its containers in the same transaction.
pub fn add_item(txn: &mut TransactionMut, content: &MapRef, id: &str, words: &str) -> MapRef {
    let items = map(txn, content, "items");
    array(txn, &items, "order").push_back(txn, Any::from(id));
    let entries = map(txn, &items, "items");
    let item = entries.insert(txn, id, empty_map());
    item.insert(txn, "text", TextPrelim::new(words));
    item.insert(txn, "props", empty_map());
    item
}

/// The record of an item.
pub fn item(txn: &TransactionMut, content: &MapRef, id: &str) -> MapRef {
    let items = map(txn, content, "items");
    map(txn, &map(txn, &items, "items"), id)
}

/// Deletes an item: from the order and from the records.
pub fn delete_item(txn: &mut TransactionMut, content: &MapRef, id: &str) {
    let items = map(txn, content, "items");
    let order = array(txn, &items, "order");
    let position = order
        .iter(txn)
        .position(|entry| matches!(entry, Out::Any(Any::String(s)) if &*s == id));
    if let Some(position) = position {
        order.remove(txn, u32::try_from(position).unwrap());
    }
    map(txn, &items, "items").remove(txn, id);
}

/// Marks block `index` of the grid as existing, in the root part.
pub fn index_block(txn: &mut TransactionMut, content: &MapRef, index: u32) {
    map(txn, content, "grid").insert(txn, index.to_string(), Any::Bool(true));
}

pub fn grid_block(index: u32) -> PartId {
    PartId::Block(BlockId {
        path: "grid".into(),
        index,
    })
}

/// The materialised bytes of a document, as a string for readable assertions.
pub fn content(document: &Document) -> String {
    String::from_utf8(document.materialise_bytes().unwrap()).unwrap()
}

pub fn empty_array() -> ArrayPrelim {
    ArrayPrelim::from(Vec::<Any>::new())
}
