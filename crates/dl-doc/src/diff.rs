// SPDX-License-Identifier: AGPL-3.0-or-later
//! Structured comparison of two documents, by element identifier (`FR-VER-002`).
//!
//! # Identifiers
//!
//! An element is named by its **anchor**, the path `anchor_exists` resolves: field names and
//! element ids from the content's root, joined by `/`. For example `title`, `settings/seed`,
//! `items/i_abc123` (an element of a collection), `items/i_abc123/text` (one of its fields) and
//! `grid/12:3` (the cell of row 12, column 3).
//!
//! - **Added** and **removed** name an element of a collection, or a cell, that only one
//!   document has. Its fields are not listed again.
//! - **Changed** names a value (a scalar, a text or a cell) that differs, appears or disappears;
//!   and an element of an ordered collection whose predecessor among the elements both
//!   documents have differs, that is, one that moved or has a moved neighbour. The rule uses only
//!   what both lists hold, so `diff(a, b)` is `diff(b, a)` with added and removed swapped.
//!
//! Both documents are first read in their normal form (migrated, containers filled), so two
//! documents that materialise alike have no difference. The list is sorted by anchor.

use std::collections::{BTreeMap, BTreeSet};

use serde_json::Value;

use crate::error::join;
use crate::schema::{Collection, Field, Node};
use crate::{Document, LoadError, Schema};

/// How an element differs between two documents.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub enum ChangeKind {
    /// Only in the second document.
    Added,
    /// Only in the first document.
    Removed,
    /// In both, with another value or place.
    Changed,
}

/// One difference: the anchor of the element and how it differs.
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub struct Change {
    /// The anchor of the element.
    pub path: String,
    /// How it differs.
    pub kind: ChangeKind,
}

/// The differences from `a` to `b`, two materialised documents of the kind (older schema versions
/// are migrated), sorted by anchor.
///
/// # Errors
/// A document is of another kind, newer than this release, or breaks the schema.
pub fn diff(schema: &'static Schema, a: &Value, b: &Value) -> Result<Vec<Change>, LoadError> {
    let a = Document::from_content(schema, 0, a)?.materialise()?;
    let b = Document::from_content(schema, 0, b)?.materialise()?;
    let mut changes = Vec::new();
    record(
        schema.root,
        a.get("content"),
        b.get("content"),
        "",
        &mut changes,
    );
    changes.sort();
    Ok(changes)
}

/// Whether two materialised values are the same, exactly: numbers by their bits, so that `-0.0`
/// and `0.0` differ, as their materialised bytes do.
pub(crate) fn same(a: Option<&Value>, b: Option<&Value>) -> bool {
    match (a, b) {
        (Some(Value::Number(x)), Some(Value::Number(y))) => {
            x.as_f64().map(f64::to_bits) == y.as_f64().map(f64::to_bits)
        }
        _ => a == b,
    }
}

fn push(changes: &mut Vec<Change>, path: &str, kind: ChangeKind) {
    changes.push(Change {
        path: path.to_owned(),
        kind,
    });
}

fn record(
    fields: &[Field],
    a: Option<&Value>,
    b: Option<&Value>,
    path: &str,
    changes: &mut Vec<Change>,
) {
    for field in fields {
        let at = join(path, field.name);
        let (a, b) = (
            a.and_then(|a| a.get(field.name)),
            b.and_then(|b| b.get(field.name)),
        );
        match &field.node {
            Node::Scalar(_) | Node::Text { .. } => {
                if !same(a, b) {
                    push(changes, &at, ChangeKind::Changed);
                }
            }
            Node::Record(inner) => record(inner, a, b, &at, changes),
            Node::Collection(collection) => elements(collection, a, b, &at, changes),
            Node::Blocks(_) => cells(a, b, &at, changes),
        }
    }
}

/// The elements of a collection's materialised value by id, and their ids in order.
fn by_id(collection: &Collection, value: Option<&Value>) -> (BTreeMap<String, Value>, Vec<String>) {
    let mut records = BTreeMap::new();
    let mut order = Vec::new();
    if collection.ordered {
        // A validated document gives every element of an ordered collection its id.
        let entries = value
            .and_then(Value::as_array)
            .into_iter()
            .flatten()
            .filter_map(|entry| {
                let mut record = entry.clone();
                let id = record.as_object_mut()?.remove("id")?.as_str()?.to_owned();
                Some((id, record))
            });
        for (id, record) in entries {
            order.push(id.clone());
            records.insert(id, record);
        }
    } else {
        for (id, record) in value.and_then(Value::as_object).into_iter().flatten() {
            records.insert(id.clone(), record.clone());
        }
    }
    (records, order)
}

fn elements(
    collection: &Collection,
    a: Option<&Value>,
    b: Option<&Value>,
    path: &str,
    changes: &mut Vec<Change>,
) {
    let ((before, before_order), (after, after_order)) =
        (by_id(collection, a), by_id(collection, b));
    for (id, old) in &before {
        let at = join(path, id);
        match after.get(id) {
            None => push(changes, &at, ChangeKind::Removed),
            Some(new) => record(collection.item, Some(old), Some(new), &at, changes),
        }
    }
    for id in after.keys().filter(|id| !before.contains_key(*id)) {
        push(changes, &join(path, id), ChangeKind::Added);
    }
    if collection.ordered {
        let common = |order: &[String], other: &BTreeMap<String, Value>| -> Vec<String> {
            order
                .iter()
                .filter(|id| other.contains_key(*id))
                .cloned()
                .collect()
        };
        let (old, new) = (common(&before_order, &after), common(&after_order, &before));
        for id in predecessors_differ(&old, &new) {
            push(changes, &join(path, &id), ChangeKind::Changed);
        }
    }
}

/// The ids whose predecessor in `old` is not their predecessor in `new`.
fn predecessors_differ(old: &[String], new: &[String]) -> BTreeSet<String> {
    let before = |list: &[String]| -> BTreeMap<String, Option<String>> {
        list.iter()
            .enumerate()
            .map(|(at, id)| (id.clone(), at.checked_sub(1).map(|p| list[p].clone())))
            .collect()
    };
    let (old, new) = (before(old), before(new));
    old.into_iter()
        .filter(|(id, predecessor)| new.get(id) != Some(predecessor))
        .map(|(id, _)| id)
        .collect()
}

/// The cells of a blocks node by `row:column`.
fn cell_map(value: Option<&Value>) -> BTreeMap<String, &Value> {
    let mut cells = BTreeMap::new();
    let entries = value
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .filter_map(|cell| {
            let [row, column, value]: &[Value; 3] = cell.as_array()?.as_slice().try_into().ok()?;
            Some((format!("{row}:{column}"), value))
        });
    cells.extend(entries);
    cells
}

fn cells(a: Option<&Value>, b: Option<&Value>, path: &str, changes: &mut Vec<Change>) {
    let (before, after) = (cell_map(a), cell_map(b));
    for (key, old) in &before {
        let at = join(path, key);
        match after.get(key) {
            None => push(changes, &at, ChangeKind::Removed),
            Some(new) if !same(Some(new), Some(old)) => push(changes, &at, ChangeKind::Changed),
            Some(_) => {}
        }
    }
    for key in after.keys().filter(|key| !before.contains_key(*key)) {
        push(changes, &join(path, key), ChangeKind::Added);
    }
}
