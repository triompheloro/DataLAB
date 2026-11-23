// SPDX-License-Identifier: AGPL-3.0-or-later
//! The fuzz target on update decoding and validation, run on generated and mutated input: it
//! never panics, and a refused input leaves the document as it was.

use proptest::prelude::*;

use super::{Client, add_item, grid_block, new_document};
use crate::fuzz::decode_and_validate;

/// A valid update to mutate, so that mutations reach the validation, not only the decoder.
fn valid_update() -> Vec<u8> {
    Client::join(&new_document(), 10).edit(|txn, c| {
        add_item(txn, &c, "i_aaaaaa", "x");
    })
}

#[test]
fn the_fuzz_target_accepts_a_valid_update_and_refuses_noise_fr_collab_003() {
    let mut input = vec![0];
    input.extend(valid_update());
    assert!(decode_and_validate(&input));
    assert!(!decode_and_validate(&[0, 0xff, 0xff]));
    assert!(!decode_and_validate(&[]));
    let block = Client::of(&new_document(), &grid_block(0), 10).edit(|txn, cells| {
        yrs::Map::insert(&cells, txn, "0:0", "v");
    });
    let mut input = vec![1];
    input.extend(block);
    assert!(decode_and_validate(&input));
    assert!(!decode_and_validate(&[2, b'{', b'}']));
    assert!(decode_and_validate(
        &[2].into_iter()
            .chain(
                br#"{"kind":"scratch","schema_version":2,"content":{}}"#
                    .iter()
                    .copied()
            )
            .collect::<Vec<_>>()
    ));
    assert!(!decode_and_validate(&[3, 9, 9]));
}

proptest! {
    #![proptest_config(ProptestConfig { cases: 512, ..ProptestConfig::default() })]

    #[test]
    fn random_bytes_never_break_decoding_or_validation_fr_collab_003(data in prop::collection::vec(any::<u8>(), 0..256)) {
        let _ = decode_and_validate(&data);
    }

    #[test]
    fn mutated_updates_never_break_decoding_or_validation_fr_collab_003(
        part in 0u8..4,
        flips in prop::collection::vec((any::<prop::sample::Index>(), any::<u8>()), 1..6),
    ) {
        let mut update = valid_update();
        for (at, value) in flips {
            let at = at.index(update.len());
            update[at] = value;
        }
        let mut input = vec![part];
        input.extend(update);
        let _ = decode_and_validate(&input);
    }
}
