// SPDX-License-Identifier: AGPL-3.0-or-later
//! The fuzz target on update decoding and validation (test-strategy.md, "Fuzz"), on the
//! `scratch` kind. The first byte chooses the entry point; the rest is the input. It returns
//! whether the input was accepted, and must never panic.

use serde_json::{Value, json};

use crate::scratch::SCRATCH;
use crate::{BlockId, Document, PartId};

/// Decodes and validates `data` through one of the document's entry points.
#[must_use]
pub fn decode_and_validate(data: &[u8]) -> bool {
    let Some((choice, input)) = data.split_first() else {
        return false;
    };
    let mut document = Document::new(&SCRATCH, 1);
    // A document whose grid block 0 is indexed and loaded, for updates to a block.
    let with_block =
        json!({ "kind": "scratch", "schema_version": 2, "content": { "grid": [[0, 0, "seed"]] } });
    match choice % 4 {
        0 => document.apply(&PartId::Root, input).is_ok(),
        1 => Document::from_content(&SCRATCH, 1, &with_block).is_ok_and(|mut document| {
            let block = BlockId {
                path: "grid".to_owned(),
                index: 0,
            };
            document.apply(&PartId::Block(block), input).is_ok()
        }),
        2 => serde_json::from_slice::<Value>(input)
            .is_ok_and(|content| Document::from_content(&SCRATCH, 1, &content).is_ok()),
        _ => Document::open(&SCRATCH, 1, input, &[]).is_ok(),
    }
}
