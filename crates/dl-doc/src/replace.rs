// SPDX-License-Identifier: AGPL-3.0-or-later
//! Replacing a document's content (`FR-VER-002`, `FR-VER-003`): the update that turns a stored
//! state into exactly the target content, which is how a restore or a discard of changes reaches
//! the live draft.
//!
//! The update is made on the same root: the stored state is opened, and the differences with the
//! target are written as ordinary changes of that state (a text edited by its changed middle, a
//! scalar set or removed, an element added or removed, an order rewritten where it differs).
//! Nothing is rebuilt, so a client that has the state converges by applying the update, and
//! changes other clients made meanwhile merge as any concurrent changes do. What the target
//! removes concurrently with another client's edit of the same element is removed (the element's
//! record goes; a text edit inside it goes with it).
//!
//! `client` must be a client id the state has never used, as every writer of a state needs, and
//! at most 2^53 - 1; otherwise the call is refused (`client_used`, `client_range`).
//! Blocks are not replaced: a target with cells, or a state that names a block, is refused with
//! `not_loaded` until a work package gives replacement the block parts (M4).

use serde_json::Value;
use yrs::types::GetString;
use yrs::updates::decoder::Decode;
use yrs::{
    Any, Array, Doc, Map, MapRef, Out, ReadTxn, Text, Transact, TransactionMut, Update, WriteTxn,
};

use crate::diff::same;
use crate::error::reject;
use crate::read::scalar;
use crate::schema::{Collection, Field, Node};
use crate::write::{any, create, empty_map};
use crate::{Document, LoadError, PartId, Rule, Schema};

/// The widest client id Yjs clients can take (2^53 - 1).
const MAX_CLIENT: u64 = (1 << 53) - 1;

/// The update that turns `state`, the root state of a document of `schema`, into the document
/// holding `content`. It is empty of changes when they already are the same.
///
/// # Errors
/// The content or the state is of another kind, newer than this release, or breaks the schema;
/// the state is of an older schema version (migrate and store it first) or names a block, or the
/// content has cells.
pub fn replace(
    schema: &'static Schema,
    client: u64,
    state: &[u8],
    content: &Value,
) -> Result<Vec<u8>, LoadError> {
    if client > MAX_CLIENT {
        return Err(reject("", Rule::ClientRange).into());
    }
    let target = Document::from_content(schema, client, content)?;
    if let Some(block) = target.indexed_blocks().first() {
        return Err(reject(&block.path, Rule::NotLoaded).into());
    }
    let wanted = target.materialise()?;
    let wanted_bytes = target.materialise_bytes()?;
    let mut current = Document::open(schema, client, state, &[])?;
    if current.migrated_from().is_some() {
        return Err(reject("meta/schema_version", Rule::Header).into());
    }
    if let Some(block) = current.indexed_blocks().first() {
        return Err(reject(&block.path, Rule::NotLoaded).into());
    }
    let update = write_changes(schema, client, state, wanted.get("content"))?;
    // What was written must be accepted as any update is, and give exactly the target.
    current.apply(&PartId::Root, &update)?;
    // Compared as bytes, as versions are stored and compared: a value that only compares equal
    // (`-0.0` and `0.0`) is not the content.
    if current.materialise_bytes()? != wanted_bytes {
        return Err(reject("", Rule::Malformed).into());
    }
    Ok(update)
}

fn write_changes(
    schema: &'static Schema,
    client: u64,
    state: &[u8],
    wanted: Option<&Value>,
) -> Result<Vec<u8>, LoadError> {
    let malformed = || reject("", Rule::Malformed);
    let doc = Doc::with_client_id(client);
    let decoded = Update::decode_v1(state).map_err(|_| malformed())?;
    doc.transact_mut()
        .apply_update(decoded)
        .map_err(|_| malformed())?;
    let before = doc.transact().state_vector();
    if before.get(&yrs::block::ClientID::new(client)) > 0 {
        return Err(reject("", Rule::ClientUsed).into());
    }
    {
        let mut txn = doc.transact_mut();
        let root = txn.get_or_insert_map("content");
        record(&mut txn, schema.root, &root, wanted);
    }
    let update = doc.transact().encode_state_as_update_v1(&before);
    Ok(update)
}

fn record(txn: &mut TransactionMut, fields: &[Field], map: &MapRef, wanted: Option<&Value>) {
    for field in fields {
        let value = wanted.and_then(|wanted| wanted.get(field.name));
        let child = map.get(txn, field.name);
        match (&field.node, child) {
            (Node::Scalar(kind), current) => {
                let current = match current {
                    Some(Out::Any(any)) => scalar(kind, &any).ok(),
                    _ => None,
                };
                match value {
                    Some(value) if !same(current.as_ref(), Some(value)) => {
                        if let Ok(any) = any(kind, value) {
                            map.insert(txn, field.name, any);
                        }
                    }
                    None if current.is_some() => {
                        map.remove(txn, field.name);
                    }
                    _ => {}
                }
            }
            (Node::Text { .. }, Some(Out::YText(text))) => {
                let (old, new) = (text.get_string(txn), value.and_then(Value::as_str));
                edit_text(txn, &text, &old, new.unwrap_or(""));
            }
            (Node::Record(inner), Some(Out::YMap(child))) => record(txn, inner, &child, value),
            (Node::Collection(collection), Some(Out::YMap(child))) => {
                collection_of(txn, collection, &child, value);
            }
            // A blocks node holds nothing here (the call refused any), and a state was validated
            // when it was opened, so it has every container.
            _ => {}
        }
    }
}

/// Turns `old` into `new` by deleting and inserting what lies between their common start and end.
fn edit_text(txn: &mut TransactionMut, text: &impl Text, old: &str, new: &str) {
    let start = old
        .chars()
        .zip(new.chars())
        .take_while(|(a, b)| a == b)
        .map(|(a, _)| a.len_utf8())
        .sum::<usize>();
    let (rest_old, rest_new) = (&old[start..], &new[start..]);
    let end = rest_old
        .chars()
        .rev()
        .zip(rest_new.chars().rev())
        .take_while(|(a, b)| a == b)
        .map(|(a, _)| a.len_utf8())
        .sum::<usize>();
    let removed = &rest_old[..rest_old.len() - end];
    let added = &rest_new[..rest_new.len() - end];
    // Offsets are in bytes (yrs's default), which the lengths above are.
    let at = u32::try_from(start).unwrap_or(u32::MAX);
    if !removed.is_empty() {
        text.remove_range(txn, at, u32::try_from(removed.len()).unwrap_or(u32::MAX));
    }
    if !added.is_empty() {
        text.insert(txn, at, added);
    }
}

fn collection_of(
    txn: &mut TransactionMut,
    collection: &Collection,
    map: &MapRef,
    wanted: Option<&Value>,
) {
    // The target's elements in order, each with its id, and their records.
    let mut ids: Vec<String> = Vec::new();
    let mut records: Vec<(String, Value)> = Vec::new();
    if collection.ordered {
        for entry in wanted.and_then(Value::as_array).into_iter().flatten() {
            if let Some(id) = entry.get("id").and_then(Value::as_str) {
                ids.push(id.to_owned());
                records.push((id.to_owned(), entry.clone()));
            }
        }
    } else {
        for (id, entry) in wanted.and_then(Value::as_object).into_iter().flatten() {
            records.push((id.clone(), entry.clone()));
        }
    }
    let holder = if collection.ordered {
        match map.get(txn, "items") {
            Some(Out::YMap(items)) => items,
            _ => return,
        }
    } else {
        map.clone()
    };
    let existing: Vec<String> = holder.keys(txn).map(str::to_owned).collect();
    for id in existing
        .iter()
        .filter(|id| !records.iter().any(|(wanted, _)| wanted == *id))
    {
        holder.remove(txn, id);
    }
    for (id, value) in &records {
        let element = if let Some(Out::YMap(element)) = holder.get(txn, id) {
            element
        } else {
            let element = holder.insert(txn, id.as_str(), empty_map());
            create(txn, collection.item, &element);
            element
        };
        record(txn, collection.item, &element, Some(value));
    }
    if let (true, Some(Out::YArray(order))) = (collection.ordered, map.get(txn, "order")) {
        edit_order(txn, &order, &ids);
    }
}

/// Rewrites the part of the order between the common start and end of the current and wanted ids.
fn edit_order(txn: &mut TransactionMut, order: &impl Array, wanted: &[String]) {
    let current: Vec<String> = order
        .iter(txn)
        .map(|entry| match entry {
            Out::Any(Any::String(id)) => id.to_string(),
            _ => String::new(),
        })
        .collect();
    let start = current
        .iter()
        .zip(wanted)
        .take_while(|(a, b)| a == b)
        .count();
    let end = current[start..]
        .iter()
        .rev()
        .zip(wanted[start..].iter().rev())
        .take_while(|(a, b)| a == b)
        .count();
    let removed = current.len() - start - end;
    let at = u32::try_from(start).unwrap_or(u32::MAX);
    if removed > 0 {
        order.remove_range(txn, at, u32::try_from(removed).unwrap_or(u32::MAX));
    }
    let added: Vec<Any> = wanted[start..wanted.len() - end]
        .iter()
        .map(|id| Any::from(id.as_str()))
        .collect();
    if !added.is_empty() {
        order.insert_range(txn, at, added);
    }
}
