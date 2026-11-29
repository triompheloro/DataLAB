// SPDX-License-Identifier: AGPL-3.0-or-later
//! Why a change or a document is refused.

use std::fmt;

use crate::BlockId;

/// A refused change or content: the node it concerns and the rule it breaks.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Rejection {
    /// The node's path: field names and element ids from the content's root, `#n` for block `n`;
    /// empty for the document as a whole.
    pub node: String,
    /// The rule broken.
    pub rule: Rule,
}

/// A rule of the document structure.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Rule {
    /// The bytes are not a valid update or state.
    Malformed,
    /// The update depends on changes not received yet.
    MissingDependencies,
    /// The part is not loaded.
    NotLoaded,
    /// The block is not in its index: the root part must name it first.
    NotIndexed,
    /// An update removes a block from its index, which only grows.
    IndexRemoved,
    /// The schema declares no such part.
    UnknownPart,
    /// The schema declares no such field.
    UnknownField,
    /// A required element is absent.
    Missing,
    /// The value has the wrong type.
    WrongType,
    /// An element id does not follow its rule.
    BadIdentifier,
    /// An element appears twice.
    Duplicate,
    /// More elements than the schema allows.
    TooMany {
        /// The limit.
        max: usize,
    },
    /// A longer text than the schema allows.
    TooLong {
        /// The limit, in Unicode characters.
        max: usize,
    },
    /// A value outside its range.
    OutOfRange,
    /// A number that is not finite.
    NotFinite,
    /// A value that is not one of the allowed values.
    NotAllowed,
    /// A cell outside the block it was sent to.
    OutsideBlock,
    /// A change to the document's header (kind and schema version).
    Header,
    /// A client id wider than 53 bits, which Yjs clients cannot take.
    ClientRange,
    /// A client id the state already holds changes of.
    ClientUsed,
}

impl fmt::Display for Rule {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Malformed => f.write_str("the bytes are not a valid update"),
            Self::MissingDependencies => {
                f.write_str("the update depends on changes that have not been received")
            }
            Self::NotLoaded => f.write_str("the part is not loaded"),
            Self::NotIndexed => f.write_str("the block is not in its index"),
            Self::IndexRemoved => f.write_str("a block cannot leave its index"),
            Self::UnknownPart => f.write_str("the schema declares no such part"),
            Self::UnknownField => f.write_str("the schema declares no such field"),
            Self::Missing => f.write_str("a required element is missing"),
            Self::WrongType => f.write_str("the value has the wrong type"),
            Self::BadIdentifier => f.write_str("the identifier does not follow its rule"),
            Self::Duplicate => f.write_str("the element appears twice"),
            Self::TooMany { max } => write!(f, "more than {max} elements"),
            Self::TooLong { max } => write!(f, "longer than {max} characters"),
            Self::OutOfRange => f.write_str("the value is out of its range"),
            Self::NotFinite => f.write_str("the number is not finite"),
            Self::NotAllowed => f.write_str("the value is not one of the allowed values"),
            Self::OutsideBlock => f.write_str("the element is outside its block"),
            Self::Header => f.write_str("the header cannot be changed"),
            Self::ClientRange => f.write_str("the client id is wider than 53 bits"),
            Self::ClientUsed => f.write_str("the client id has already written to the state"),
        }
    }
}

impl fmt::Display for Rejection {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        if self.node.is_empty() {
            write!(f, "the document: {}", self.rule)
        } else {
            write!(f, "{}: {}", self.node, self.rule)
        }
    }
}

impl std::error::Error for Rejection {}

/// Why a document could not be loaded or materialised.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum LoadError {
    /// The state or content breaks the schema.
    Rejected(Rejection),
    /// The document is of another kind.
    WrongKind {
        /// The kind found.
        found: String,
        /// The kind expected.
        expected: &'static str,
    },
    /// The document was written by a newer release.
    NewerSchema {
        /// The version found.
        found: u32,
        /// The newest version this release reads.
        supported: u32,
    },
    /// The version is older than every migration this release has.
    UnknownSchema {
        /// The version found.
        found: u32,
    },
    /// A migration refused the content.
    Migration {
        /// The version migrated from.
        from: u32,
        /// The migration's explanation.
        message: String,
    },
    /// The operation needs a block that is not loaded.
    BlockNotLoaded(BlockId),
}

impl fmt::Display for LoadError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Rejected(rejection) => rejection.fmt(f),
            Self::WrongKind { found, expected } => {
                write!(f, "the document is a {found}, not a {expected}")
            }
            Self::NewerSchema { found, supported } => write!(
                f,
                "the document was written with schema version {found} of its kind; this release reads up to version {supported}"
            ),
            Self::UnknownSchema { found } => {
                write!(
                    f,
                    "schema version {found} of this kind is not known to this release"
                )
            }
            Self::Migration { from, message } => {
                write!(
                    f,
                    "the migration from schema version {from} failed: {message}"
                )
            }
            Self::BlockNotLoaded(block) => write!(f, "block {block} must be loaded first"),
        }
    }
}

impl std::error::Error for LoadError {}

impl From<Rejection> for LoadError {
    fn from(rejection: Rejection) -> Self {
        Self::Rejected(rejection)
    }
}

/// A rejection of `node` for `rule`.
pub(crate) fn reject(node: impl Into<String>, rule: Rule) -> Rejection {
    Rejection {
        node: node.into(),
        rule,
    }
}

/// `segment` under `path`.
pub(crate) fn join(path: &str, segment: &str) -> String {
    if path.is_empty() {
        segment.to_owned()
    } else {
        format!("{path}/{segment}")
    }
}
