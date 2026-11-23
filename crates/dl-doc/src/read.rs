// SPDX-License-Identifier: AGPL-3.0-or-later
//! Reading a part against its schema: the same walk validates a candidate state and materialises
//! an accepted one, so what is accepted is exactly what can be materialised.

use std::collections::{BTreeMap, BTreeSet};

use serde_json::{Map as Object, Value};
use yrs::types::GetString;
use yrs::types::text::YChange;
use yrs::{Any, Array, Map, MapRef, Out, ReadTxn, Text};

use crate::error::{join, reject};
use crate::schema::{Blocks, Collection, Field, Node, Scalar};
use crate::{BlockId, Rejection, Rule};

/// The cells of one block, as (row, column, value).
pub(crate) type Cells = Vec<(u32, u32, Value)>;

/// Why a read stopped.
pub(crate) enum Failure {
    Rejected(Rejection),
    NotLoaded(BlockId),
}

impl From<Rejection> for Failure {
    fn from(rejection: Rejection) -> Self {
        Self::Rejected(rejection)
    }
}

/// A walk of the root part.
pub(crate) struct Reader<'a, T> {
    pub txn: &'a T,
    /// The cells of the loaded blocks when materialising; `None` when only validating.
    pub cells: Option<&'a BTreeMap<BlockId, Cells>>,
    /// The blocks the indexes name, in order.
    pub indexed: Vec<BlockId>,
    /// The paths of the blocks nodes the walk met.
    pub nodes: Vec<String>,
}

/// The names of a part's root types or of a map's keys, sorted so that the first violation
/// reported is the same on every replica.
fn sorted<'t>(keys: impl Iterator<Item = &'t str>) -> Vec<String> {
    let mut keys: Vec<String> = keys.map(str::to_owned).collect();
    keys.sort();
    keys
}

/// A decimal number written without sign or leading zeros.
fn number(text: &str) -> Option<u32> {
    text.parse::<u32>().ok().filter(|n| n.to_string() == text)
}

/// Checks a scalar and returns its materialised value.
pub(crate) fn scalar(kind: &Scalar, value: &Any) -> Result<Value, Rule> {
    match (kind, value) {
        (Scalar::Bool, Any::Bool(flag)) => Ok(Value::Bool(*flag)),
        (Scalar::Number { min, max }, Any::Number(n)) => {
            let n = n.as_f64().ok_or(Rule::OutOfRange)?;
            // JSON has no NaN or infinity: `from_f64` refuses them.
            let number = serde_json::Number::from_f64(n).ok_or(Rule::NotFinite)?;
            if n < *min || n > *max {
                return Err(Rule::OutOfRange);
            }
            Ok(Value::Number(number))
        }
        (Scalar::String { max_chars }, Any::String(text)) => {
            if text.chars().count() > *max_chars {
                return Err(Rule::TooLong { max: *max_chars });
            }
            Ok(Value::String(text.to_string()))
        }
        (Scalar::Choice(allowed), Any::String(text)) => {
            if allowed.contains(&&**text) {
                Ok(Value::String(text.to_string()))
            } else {
                Err(Rule::NotAllowed)
            }
        }
        _ => Err(Rule::WrongType),
    }
}

/// Checks the header of a root part: exactly the kind and the schema version given.
pub(crate) fn check_meta<T: ReadTxn>(txn: &T, kind: &str, version: u32) -> Result<(), Rejection> {
    // The root part always has its header: `Document` writes it and an update cannot remove a
    // root type.
    let meta = txn.get_map("meta");
    let get = |key: &str| meta.as_ref().and_then(|meta| meta.get(txn, key));
    let keys = meta.as_ref().map_or_default(|meta| sorted(meta.keys(txn)));
    if let Some(other) = keys.iter().find(|k| *k != "kind" && *k != "schema_version") {
        return Err(reject(join("meta", other), Rule::Header));
    }
    if get("kind") != Some(Out::Any(Any::from(kind))) {
        return Err(reject("meta/kind", Rule::Header));
    }
    if get("schema_version") != Some(Out::Any(Any::from(f64::from(version)))) {
        return Err(reject("meta/schema_version", Rule::Header));
    }
    Ok(())
}

/// Reads the header of a root part: its kind and its schema version.
pub(crate) fn meta<T: ReadTxn>(txn: &T) -> Result<(String, u32), Rejection> {
    let meta = txn
        .get_map("meta")
        .ok_or_else(|| reject("meta", Rule::Missing))?;
    let kind = match meta.get(txn, "kind") {
        Some(Out::Any(Any::String(kind))) => kind.to_string(),
        Some(_) => return Err(reject("meta/kind", Rule::WrongType)),
        None => return Err(reject("meta/kind", Rule::Missing)),
    };
    let version = match meta.get(txn, "schema_version") {
        Some(Out::Any(Any::Number(n))) => n
            .as_i64()
            .and_then(|v| u32::try_from(v).ok())
            .ok_or_else(|| reject("meta/schema_version", Rule::WrongType))?,
        Some(_) => return Err(reject("meta/schema_version", Rule::WrongType)),
        None => return Err(reject("meta/schema_version", Rule::Missing)),
    };
    Ok((kind, version))
}

/// Reads a block part: its cells, checked against the blocks node.
pub(crate) fn block<T: ReadTxn>(
    txn: &T,
    blocks: &Blocks,
    id: &BlockId,
) -> Result<Cells, Rejection> {
    let base = id.to_string();
    let names = sorted(txn.root_refs().map(|(name, _)| name));
    if let Some(other) = names.iter().find(|name| *name != "cells") {
        return Err(reject(join(&base, other), Rule::UnknownField));
    }
    let Some(map) = txn.get_map("cells") else {
        return Ok(Vec::new());
    };
    let mut cells = Vec::new();
    for key in sorted(map.keys(txn)) {
        let at = join(&base, &key);
        let (row, column) = key
            .split_once(':')
            .and_then(|(r, c)| Some((number(r)?, number(c)?)))
            .ok_or_else(|| reject(&at, Rule::BadIdentifier))?;
        if row / blocks.rows_per_block != id.index {
            return Err(reject(at, Rule::OutsideBlock));
        }
        if row >= blocks.max_rows || column >= blocks.max_columns {
            return Err(reject(at, Rule::OutOfRange));
        }
        let value = match map.get(txn, &key) {
            Some(Out::Any(value)) => {
                scalar(&blocks.cell, &value).map_err(|rule| reject(&at, rule))?
            }
            _ => return Err(reject(at, Rule::WrongType)),
        };
        cells.push((row, column, value));
    }
    Ok(cells)
}

impl<T: ReadTxn> Reader<'_, T> {
    /// Reads the root part: no root type but the header and the content, then the content.
    pub fn root(&mut self, fields: &[Field]) -> Result<Value, Failure> {
        let names = sorted(self.txn.root_refs().map(|(name, _)| name));
        if let Some(other) = names
            .iter()
            .find(|name| *name != "meta" && *name != "content")
        {
            return Err(reject(other.as_str(), Rule::UnknownField).into());
        }
        let content = self
            .txn
            .get_map("content")
            .ok_or_else(|| reject("content", Rule::Missing))?;
        self.record(fields, &content, "")
    }

    fn node(&mut self, node: &Node, out: Out, path: &str) -> Result<Value, Failure> {
        match (node, out) {
            (Node::Scalar(kind), Out::Any(value)) => {
                Ok(scalar(kind, &value).map_err(|rule| reject(path, rule))?)
            }
            (Node::Text { max_chars }, Out::YText(text)) => {
                // Only plain characters: an embedded value or a formatting attribute would be
                // stored without appearing in the materialised string.
                let mut plain = String::new();
                for chunk in text.diff(self.txn, YChange::identity) {
                    match (chunk.insert, chunk.attributes) {
                        (Out::Any(Any::String(part)), None) => plain.push_str(&part),
                        _ => return Err(reject(path, Rule::WrongType).into()),
                    }
                }
                // An embedded string shows in the chunks but not in the text an editor displays.
                let text = text.get_string(self.txn);
                if text != plain {
                    return Err(reject(path, Rule::WrongType).into());
                }
                if text.chars().count() > *max_chars {
                    return Err(reject(path, Rule::TooLong { max: *max_chars }).into());
                }
                Ok(Value::String(text))
            }
            (Node::Record(fields), Out::YMap(map)) => self.record(fields, &map, path),
            (Node::Collection(collection), Out::YMap(map)) => {
                self.collection(collection, &map, path)
            }
            (Node::Blocks(blocks), Out::YMap(map)) => self.blocks(blocks, &map, path),
            _ => Err(reject(path, Rule::WrongType).into()),
        }
    }

    fn record(&mut self, fields: &[Field], map: &MapRef, path: &str) -> Result<Value, Failure> {
        self.fields(fields, map, path).map(Value::Object)
    }

    fn fields(
        &mut self,
        fields: &[Field],
        map: &MapRef,
        path: &str,
    ) -> Result<Object<String, Value>, Failure> {
        let keys = sorted(map.keys(self.txn));
        if let Some(other) = keys
            .iter()
            .find(|k| !fields.iter().any(|f| f.name == k.as_str()))
        {
            return Err(reject(join(path, other), Rule::UnknownField).into());
        }
        let mut object = Object::new();
        for field in fields {
            let at = join(path, field.name);
            match map.get(self.txn, field.name) {
                Some(out) => {
                    object.insert(field.name.to_owned(), self.node(&field.node, out, &at)?);
                }
                None if matches!(field.node, Node::Scalar(_)) => {}
                None => return Err(reject(at, Rule::Missing).into()),
            }
        }
        Ok(object)
    }

    /// The element records of a collection, by id.
    fn records(
        &mut self,
        collection: &Collection,
        map: &MapRef,
        path: &str,
    ) -> Result<BTreeMap<String, Object<String, Value>>, Failure> {
        if map.len(self.txn) as usize > collection.max_items {
            return Err(reject(
                path,
                Rule::TooMany {
                    max: collection.max_items,
                },
            )
            .into());
        }
        let mut records = BTreeMap::new();
        for id in sorted(map.keys(self.txn)) {
            let at = join(path, &id);
            if !collection.ids.accepts(&id) {
                return Err(reject(at, Rule::BadIdentifier).into());
            }
            let record = match map.get(self.txn, &id) {
                Some(Out::YMap(record)) => self.fields(collection.item, &record, &at)?,
                _ => return Err(reject(at, Rule::WrongType).into()),
            };
            records.insert(id, record);
        }
        Ok(records)
    }

    fn collection(
        &mut self,
        collection: &Collection,
        map: &MapRef,
        path: &str,
    ) -> Result<Value, Failure> {
        if !collection.ordered {
            let records = self.records(collection, map, path)?;
            return Ok(Value::Object(
                records
                    .into_iter()
                    .map(|(id, record)| (id, Value::Object(record)))
                    .collect(),
            ));
        }
        let keys = sorted(map.keys(self.txn));
        if let Some(other) = keys.iter().find(|k| *k != "order" && *k != "items") {
            return Err(reject(join(path, other), Rule::UnknownField).into());
        }
        let records = match map.get(self.txn, "items") {
            Some(Out::YMap(records)) => records,
            Some(_) => return Err(reject(join(path, "items"), Rule::WrongType).into()),
            None => return Err(reject(join(path, "items"), Rule::Missing).into()),
        };
        let order = match map.get(self.txn, "order") {
            Some(Out::YArray(order)) => order,
            Some(_) => return Err(reject(join(path, "order"), Rule::WrongType).into()),
            None => return Err(reject(join(path, "order"), Rule::Missing).into()),
        };
        let mut records = self.records(collection, &records, path)?;
        let at = join(path, "order");
        if order.len(self.txn) as usize > 2 * collection.max_items {
            return Err(reject(
                at,
                Rule::TooMany {
                    max: 2 * collection.max_items,
                },
            )
            .into());
        }
        let mut list = Vec::with_capacity(records.len());
        for (position, entry) in order.iter(self.txn).enumerate() {
            let entry_at = join(&at, &position.to_string());
            let Out::Any(Any::String(id)) = entry else {
                return Err(reject(entry_at, Rule::WrongType).into());
            };
            if !collection.ids.accepts(&id) {
                return Err(reject(entry_at, Rule::BadIdentifier).into());
            }
            // An id ordered twice after concurrent moves keeps its first place; an id whose
            // record was deleted is skipped.
            if let Some(record) = records.remove(&*id) {
                list.push(with_id(record, &id));
            }
        }
        // A record whose id is not ordered yet (its order entry arrives later) comes last, by id.
        list.extend(records.into_iter().map(|(id, record)| with_id(record, &id)));
        Ok(Value::Array(list))
    }

    fn blocks(&mut self, blocks: &Blocks, index: &MapRef, path: &str) -> Result<Value, Failure> {
        let mut numbers = BTreeSet::new();
        for key in sorted(index.keys(self.txn)) {
            let at = join(path, &key);
            let n = number(&key).ok_or_else(|| reject(&at, Rule::BadIdentifier))?;
            if n >= blocks.block_count() {
                return Err(reject(at, Rule::OutOfRange).into());
            }
            if index.get(self.txn, &key) != Some(Out::Any(Any::Bool(true))) {
                return Err(reject(at, Rule::WrongType).into());
            }
            numbers.insert(n);
        }
        let ids: Vec<BlockId> = numbers
            .into_iter()
            .map(|index| BlockId {
                path: path.to_owned(),
                index,
            })
            .collect();
        self.nodes.push(path.to_owned());
        self.indexed.extend(ids.iter().cloned());
        let Some(cells) = self.cells else {
            return Ok(Value::Null);
        };
        // Only the indexed blocks make the content, so that it depends on the document's state,
        // not on which blocks the host loaded.
        let mut all: Vec<&(u32, u32, Value)> = Vec::new();
        for id in ids {
            all.extend(cells.get(&id).ok_or(Failure::NotLoaded(id))?);
        }
        all.sort_by_key(|(row, column, _)| (*row, *column));
        Ok(Value::Array(
            all.into_iter()
                .map(|(row, column, value)| {
                    Value::Array(vec![(*row).into(), (*column).into(), value.clone()])
                })
                .collect(),
        ))
    }
}

/// An element of an ordered collection: its record with its id.
fn with_id(mut record: Object<String, Value>, id: &str) -> Value {
    record.insert("id".to_owned(), Value::String(id.to_owned()));
    Value::Object(record)
}
