// SPDX-License-Identifier: AGPL-3.0-or-later
//! Structured comparison of two documents (stub, tests first).

use serde_json::Value;

use crate::{LoadError, Schema};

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
    /// The anchor.
    pub path: String,
    /// The kind of difference.
    pub kind: ChangeKind,
}

/// # Errors
/// A document is invalid for the schema.
pub fn diff(_: &'static Schema, _: &Value, _: &Value) -> Result<Vec<Change>, LoadError> {
    Ok(Vec::new())
}
