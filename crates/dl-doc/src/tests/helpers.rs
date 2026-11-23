// SPDX-License-Identifier: AGPL-3.0-or-later
//! State vectors, update encoding, merge and compaction helpers.

use super::{Client, add_item, content, delete_item, new_document, text};
use crate::scratch::SCRATCH;
use crate::{Document, PartId, Rule, merge_updates};
use yrs::Text;

#[test]
fn merged_updates_have_the_effect_of_each_one_fr_collab_003() {
    let mut one = new_document();
    let mut two = Document::open(&SCRATCH, 2, &one.encode(&PartId::Root).unwrap(), &[]).unwrap();
    let client = Client::join(&one, 10);
    let first = client.edit(|txn, c| {
        add_item(txn, &c, "i_aaaaaa", "x");
    });
    let second = client.edit(|txn, c| text(txn, &c, "title").insert(txn, 0, "T"));
    one.apply(&PartId::Root, &first).unwrap();
    one.apply(&PartId::Root, &second).unwrap();
    two.apply(&PartId::Root, &merge_updates(&[&first, &second]).unwrap())
        .unwrap();
    assert_eq!(content(&one), content(&two));
    assert_eq!(merge_updates(&[&[0xff]]).unwrap_err().rule, Rule::Malformed);
}

#[test]
fn a_compacted_state_keeps_the_content_and_drops_deleted_text_fr_collab_003() {
    let mut document = new_document();
    let client = Client::join(&document, 10);
    for n in 0..20 {
        let id = format!("i_{n:06}");
        let add = client.edit(|txn, c| {
            add_item(txn, &c, &id, &"long words ".repeat(20));
        });
        let remove = client.edit(|txn, c| delete_item(txn, &c, &id));
        document.apply(&PartId::Root, &add).unwrap();
        document.apply(&PartId::Root, &remove).unwrap();
    }
    let compacted = document.encode(&PartId::Root).unwrap();
    assert!(compacted.len() < 2_000, "{}", compacted.len());
    let reopened = Document::open(&SCRATCH, 3, &compacted, &[]).unwrap();
    assert_eq!(content(&reopened), content(&document));
    assert_eq!(
        reopened.state_vector(&PartId::Root).unwrap(),
        document.state_vector(&PartId::Root).unwrap()
    );
    let nothing = document
        .diff(
            &PartId::Root,
            &document.state_vector(&PartId::Root).unwrap(),
        )
        .unwrap();
    let mut copy = Document::open(&SCRATCH, 4, &compacted, &[]).unwrap();
    copy.apply(&PartId::Root, &nothing).unwrap();
    assert_eq!(content(&copy), content(&document));
}
