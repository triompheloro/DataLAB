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
use crate::{Document, LoadError, PartId, Rejection, Rule, Schema};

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
    let exact = current.materialise_bytes()? == wanted_bytes;
    exact
        .then_some(update)
        .ok_or(LoadError::from(reject("", Rule::Malformed)))
}

fn write_changes(
    schema: &'static Schema,
    client: u64,
    state: &[u8],
    wanted: Option<&Value>,
) -> Result<Vec<u8>, LoadError> {
    // `state` was opened and validated by the caller, so it decodes and applies.
    let malformed = reject("", Rule::Malformed);
    let doc = Doc::with_client_id(client);
    let decoded = Update::decode_v1(state).ok().ok_or(malformed.clone())?;
    doc.transact_mut()
        .apply_update(decoded)
        .ok()
        .ok_or(malformed)?;
    let before = doc.transact().state_vector();
    if before.get(&yrs::block::ClientID::new(client)) > 0 {
        return Err(reject("", Rule::ClientUsed).into());
    }
    {
        let mut txn = doc.transact_mut();
        let root = txn.get_or_insert_map("content");
        record(&mut txn, schema.root, &root, wanted)?;
    }
    let update = doc.transact().encode_state_as_update_v1(&before);
    Ok(update)
}

fn record(
    txn: &mut TransactionMut,
    fields: &[Field],
    map: &MapRef,
    wanted: Option<&Value>,
) -> Result<(), Rejection> {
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
                        let any = any(kind, value).map_err(|rule| reject(field.name, rule))?;
                        map.insert(txn, field.name, any);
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
            (Node::Record(inner), Some(Out::YMap(child))) => record(txn, inner, &child, value)?,
            (Node::Collection(collection), Some(Out::YMap(child))) => {
                collection_of(txn, collection, &child, value)?;
            }
            // A blocks node holds nothing here (the call refused any), and a state was validated
            // when it was opened, so it has every container.
            _ => {}
        }
    }
    Ok(())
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
) -> Result<(), Rejection> {
    // The target's elements, each with its id and record, in order when the collection is
    // ordered (a validated target gives every element of an ordered collection its id).
    let records: Vec<(String, Value)> = if collection.ordered {
        wanted
            .and_then(Value::as_array)
            .into_iter()
            .flatten()
            .filter_map(|entry| Some((entry.get("id")?.as_str()?.to_owned(), entry.clone())))
            .collect()
    } else {
        wanted
            .and_then(Value::as_object)
            .into_iter()
            .flatten()
            .map(|(id, entry)| (id.clone(), entry.clone()))
            .collect()
    };
    let ids: Vec<String> = records.iter().map(|(id, _)| id.clone()).collect();
    let holder = if collection.ordered {
        let items = map
            .get(txn, "items")
            .and_then(|out| out.cast::<MapRef>().ok());
        items.ok_or_else(|| reject("items", Rule::Missing))?
    } else {
        map.clone()
    };
    let existing: Vec<String> = holder.keys(txn).map(str::to_owned).collect();
    for id in existing.iter().filter(|id| !ids.contains(id)) {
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
        record(txn, collection.item, &element, Some(value))?;
    }
    if let (true, Some(Out::YArray(order))) = (collection.ordered, map.get(txn, "order")) {
        edit_order(txn, &order, &ids)?;
    }
    Ok(())
}

/// Rewrites the part of the order between the common start and end of the current and wanted ids.
fn edit_order(
    txn: &mut TransactionMut,
    order: &impl Array,
    wanted: &[String],
) -> Result<(), Rejection> {
    // A state that was validated orders strings only.
    let current = order
        .iter(txn)
        .map(yrs::Out::cast::<String>)
        .collect::<Result<Vec<String>, _>>()
        .ok()
        .ok_or(reject("order", Rule::WrongType))?;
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
    Ok(())
}
