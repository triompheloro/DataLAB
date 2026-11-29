// SPDX-License-Identifier: AGPL-3.0-or-later
//! Building a shared state from materialised content, checking it against the schema on the way.

use std::collections::{BTreeMap, BTreeSet};

use serde_json::{Map as Object, Value};
use yrs::{Any, Array, ArrayPrelim, Map, MapPrelim, MapRef, TextPrelim, TransactionMut};

use crate::error::{join, reject};
use crate::read::scalar;
use crate::schema::{Blocks, Collection, Field, Node, Scalar};
use crate::{BlockId, Rejection, Rule};

pub(crate) fn empty_map() -> MapPrelim {
    MapPrelim::from_iter(std::iter::empty::<(&str, Any)>())
}

fn empty_array() -> ArrayPrelim {
    ArrayPrelim::from(Vec::<Any>::new())
}

/// The shared form of a scalar's materialised value, checked.
pub(crate) fn any(kind: &Scalar, value: &Value) -> Result<Any, Rule> {
    let any = match value {
        Value::Bool(flag) => Any::Bool(*flag),
        Value::Number(n) => Any::from(n.as_f64().ok_or(Rule::OutOfRange)?),
        Value::String(text) => Any::from(text.as_str()),
        _ => return Err(Rule::WrongType),
    };
    scalar(kind, &any)?;
    Ok(any)
}

/// Creates the containers of an empty record.
pub(crate) fn create(txn: &mut TransactionMut, fields: &[Field], map: &MapRef) {
    for field in fields {
        match &field.node {
            Node::Scalar(_) => {}
            Node::Text { .. } => {
                map.insert(txn, field.name, TextPrelim::new(""));
            }
            Node::Record(inner) => {
                let record = map.insert(txn, field.name, empty_map());
                create(txn, inner, &record);
            }
            Node::Collection(collection) => {
                let records = map.insert(txn, field.name, empty_map());
                if collection.ordered {
                    records.insert(txn, "order", empty_array());
                    records.insert(txn, "items", empty_map());
                }
            }
            Node::Blocks(_) => {
                map.insert(txn, field.name, empty_map());
            }
        }
    }
}

/// Writes content into a fresh root part, collecting the cells of each block.
pub(crate) struct Writer<'a, 'doc> {
    pub txn: &'a mut TransactionMut<'doc>,
    pub cells: BTreeMap<BlockId, Vec<(String, Any)>>,
}

impl Writer<'_, '_> {
    /// Writes a record; an absent value is an empty record.
    pub fn record(
        &mut self,
        fields: &[Field],
        map: &MapRef,
        value: Option<&Value>,
        path: &str,
    ) -> Result<(), Rejection> {
        let empty = Object::new();
        let object = match value {
            None => &empty,
            Some(Value::Object(object)) => object,
            Some(_) => return Err(reject(path, Rule::WrongType)),
        };
        if let Some(other) = object
            .keys()
            .find(|k| !fields.iter().any(|f| f.name == k.as_str()))
        {
            return Err(reject(join(path, other), Rule::UnknownField));
        }
        for field in fields {
            let at = join(path, field.name);
            let value = object.get(field.name);
            match &field.node {
                Node::Scalar(kind) => {
                    if let Some(value) = value {
                        let any = any(kind, value).map_err(|rule| reject(&at, rule))?;
                        map.insert(self.txn, field.name, any);
                    }
                }
                Node::Text { max_chars } => {
                    let text = match value {
                        None => "",
                        Some(Value::String(text)) => text,
                        Some(_) => return Err(reject(at, Rule::WrongType)),
                    };
                    if text.chars().count() > *max_chars {
                        return Err(reject(at, Rule::TooLong { max: *max_chars }));
                    }
                    map.insert(self.txn, field.name, TextPrelim::new(text));
                }
                Node::Record(inner) => {
                    let record = map.insert(self.txn, field.name, empty_map());
                    self.record(inner, &record, value, &at)?;
                }
                Node::Collection(collection) => {
                    let records = map.insert(self.txn, field.name, empty_map());
                    self.collection(collection, &records, value, &at)?;
                }
                Node::Blocks(blocks) => {
                    let index = map.insert(self.txn, field.name, empty_map());
                    self.blocks(blocks, &index, value, &at)?;
                }
            }
        }
        Ok(())
    }

    fn element(
        &mut self,
        collection: &Collection,
        records: &MapRef,
        id: &str,
        value: &Value,
        at: &str,
    ) -> Result<(), Rejection> {
        if !collection.ids.accepts(id) {
            return Err(reject(at, Rule::BadIdentifier));
        }
        let record = records.insert(self.txn, id, empty_map());
        self.record(collection.item, &record, Some(value), at)
    }

    fn collection(
        &mut self,
        collection: &Collection,
        map: &MapRef,
        value: Option<&Value>,
        path: &str,
    ) -> Result<(), Rejection> {
        if !collection.ordered {
            let empty = Object::new();
            let object = match value {
                None => &empty,
                Some(Value::Object(object)) => object,
                Some(_) => return Err(reject(path, Rule::WrongType)),
            };
            if object.len() > collection.max_items {
                return Err(reject(
                    path,
                    Rule::TooMany {
                        max: collection.max_items,
                    },
                ));
            }
            for (id, record) in object {
                self.element(collection, map, id, record, &join(path, id))?;
            }
            return Ok(());
        }
        let list = match value {
            None => &[][..],
            Some(Value::Array(list)) => list.as_slice(),
            Some(_) => return Err(reject(path, Rule::WrongType)),
        };
        if list.len() > collection.max_items {
            return Err(reject(
                path,
                Rule::TooMany {
                    max: collection.max_items,
                },
            ));
        }
        let order = map.insert(self.txn, "order", empty_array());
        let records = map.insert(self.txn, "items", empty_map());
        let mut seen = BTreeSet::new();
        for (position, entry) in list.iter().enumerate() {
            let entry_at = join(path, &position.to_string());
            let Value::Object(object) = entry else {
                return Err(reject(entry_at, Rule::WrongType));
            };
            let id = match object.get("id") {
                Some(Value::String(id)) => id.as_str(),
                Some(_) => return Err(reject(join(&entry_at, "id"), Rule::WrongType)),
                None => return Err(reject(join(&entry_at, "id"), Rule::Missing)),
            };
            let at = join(path, id);
            if !seen.insert(id) {
                return Err(reject(at, Rule::Duplicate));
            }
            let mut rest = object.clone();
            rest.remove("id");
            order.push_back(self.txn, Any::from(id));
            self.element(collection, &records, id, &Value::Object(rest), &at)?;
        }
        Ok(())
    }

    fn blocks(
        &mut self,
        blocks: &Blocks,
        index: &MapRef,
        value: Option<&Value>,
        path: &str,
    ) -> Result<(), Rejection> {
        let list = match value {
            None => &[][..],
            Some(Value::Array(list)) => list.as_slice(),
            Some(_) => return Err(reject(path, Rule::WrongType)),
        };
        let mut seen = BTreeSet::new();
        for (position, entry) in list.iter().enumerate() {
            let entry_at = join(path, &position.to_string());
            let (row, column, value) = match entry.as_array().map(Vec::as_slice) {
                Some([row, column, value]) => match (row.as_u64(), column.as_u64()) {
                    (Some(row), Some(column)) => (row, column, value),
                    _ => return Err(reject(entry_at, Rule::WrongType)),
                },
                _ => return Err(reject(entry_at, Rule::WrongType)),
            };
            let key = format!("{row}:{column}");
            let at = join(path, &key);
            let (row, column) = match (u32::try_from(row), u32::try_from(column)) {
                (Ok(row), Ok(column)) if row < blocks.max_rows && column < blocks.max_columns => {
                    (row, column)
                }
                _ => return Err(reject(at, Rule::OutOfRange)),
            };
            let any = any(&blocks.cell, value).map_err(|rule| reject(&at, rule))?;
            if !seen.insert((row, column)) {
                return Err(reject(at, Rule::Duplicate));
            }
            let id = BlockId {
                path: path.to_owned(),
                index: row / blocks.rows_per_block,
            };
            self.cells.entry(id).or_default().push((key, any));
        }
        let numbers: Vec<u32> = self
            .cells
            .keys()
            .filter(|id| id.path == path)
            .map(|id| id.index)
            .collect();
        for number in numbers {
            index.insert(self.txn, number.to_string(), Any::Bool(true));
        }
        Ok(())
    }
}
