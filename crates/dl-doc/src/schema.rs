// SPDX-License-Identifier: AGPL-3.0-or-later
//! How a document kind declares its tree, its constraints, its version and its migrations.
//!
//! The CRDT layout follows from the declaration (collaboration.md, "Document structure"):
//! - a record is a map with fixed field names;
//! - a scalar is a last-writer-wins value in its record;
//! - a text is a collaborative text;
//! - a collection is a map from element id to record, plus, when ordered, an array of the ids;
//! - a large collection of cells is a set of blocks, each a separate part loaded on demand
//!   (spike S2), with an index of the existing blocks in the root part.
//!
//! Containers (texts, records, collections, block indexes) are created with their parent and never
//! replaced, so that two editors never create the same container concurrently. A new document
//! is created once, by the service, and every editor starts from its state.

use serde_json::Value;

/// A document kind: its current tree and the earlier versions it migrates from.
pub struct Schema {
    /// The kind's name, as in the file format's common header.
    pub kind: &'static str,
    /// The current schema version.
    pub version: u32,
    /// The fields of the document's content.
    pub root: &'static [Field],
    /// Every earlier version that can still be read, each with its upgrade to the next one.
    pub history: &'static [Past],
}

/// An earlier version of a kind's schema.
pub struct Past {
    /// The version.
    pub version: u32,
    /// The fields of the content at that version, to read a shared state written then.
    pub root: &'static [Field],
    /// Changes materialised content of this version into content of the next version.
    pub upgrade: fn(&mut Value) -> Result<(), String>,
}

/// A named field of a record.
pub struct Field {
    /// The field's name, which is also its key in the shared map and the materialised object.
    pub name: &'static str,
    /// What the field holds.
    pub node: Node,
}

/// What a field holds.
pub enum Node {
    /// One value, last writer wins; optional.
    Scalar(Scalar),
    /// A collaborative text, at most `max_chars` Unicode characters.
    Text {
        /// The limit on the text's length.
        max_chars: usize,
    },
    /// A record with fixed fields.
    Record(&'static [Field]),
    /// A collection of records keyed by element id.
    Collection(&'static Collection),
    /// A large collection of cells stored in blocks.
    Blocks(&'static Blocks),
}

/// A collection of records keyed by element id.
pub struct Collection {
    /// The rule element ids follow.
    pub ids: IdRule,
    /// The fields of each element.
    pub item: &'static [Field],
    /// The most elements the collection holds.
    pub max_items: usize,
    /// Whether the elements are kept in an order. The order may transiently hold an id twice
    /// after concurrent moves, so it may hold up to twice `max_items` entries.
    pub ordered: bool,
}

/// The form of an element id: a prefix, then lower-case letters and digits.
pub struct IdRule {
    /// The prefix, such as `s_` for steps.
    pub prefix: &'static str,
    /// The fewest characters after the prefix.
    pub min: usize,
    /// The most characters after the prefix.
    pub max: usize,
}

impl IdRule {
    /// Whether `id` follows the rule.
    #[must_use]
    pub fn accepts(&self, id: &str) -> bool {
        id.strip_prefix(self.prefix).is_some_and(|body| {
            (self.min..=self.max).contains(&body.len())
                && body
                    .bytes()
                    .all(|c| c.is_ascii_lowercase() || c.is_ascii_digit())
        })
    }
}

/// A scalar value's type and bounds.
pub enum Scalar {
    /// True or false.
    Bool,
    /// A finite number within bounds.
    Number {
        /// The smallest value allowed.
        min: f64,
        /// The largest value allowed.
        max: f64,
    },
    /// A string of at most `max_chars` Unicode characters.
    String {
        /// The limit on the string's length.
        max_chars: usize,
    },
    /// One of a fixed list of strings.
    Choice(&'static [&'static str]),
}

/// A large collection of cells keyed by row and column, stored in blocks of rows.
pub struct Blocks {
    /// The rows of one block (1,024 for sheets, collaboration.md).
    pub rows_per_block: u32,
    /// The number of addressable rows.
    pub max_rows: u32,
    /// The number of addressable columns.
    pub max_columns: u32,
    /// The type of a cell's value.
    pub cell: Scalar,
}

impl Blocks {
    /// The number of blocks the addressable rows make.
    #[must_use]
    pub fn block_count(&self) -> u32 {
        self.max_rows.div_ceil(self.rows_per_block)
    }
}

impl Schema {
    /// The earlier version `version`, if it can still be read.
    pub(crate) fn past(&self, version: u32) -> Option<&Past> {
        self.history.iter().find(|past| past.version == version)
    }
}

/// The blocks node at `path` (field names and element ids from the content's root).
pub(crate) fn blocks_at(fields: &'static [Field], path: &str) -> Option<&'static Blocks> {
    let mut fields = fields;
    let mut segments = path.split('/');
    while let Some(segment) = segments.next() {
        match &fields.iter().find(|field| field.name == segment)?.node {
            Node::Record(inner) => fields = inner,
            Node::Collection(collection) => {
                if !collection.ids.accepts(segments.next()?) {
                    return None;
                }
                fields = collection.item;
            }
            Node::Blocks(blocks) => return segments.next().is_none().then_some(*blocks),
            Node::Scalar(_) | Node::Text { .. } => return None,
        }
    }
    None
}
