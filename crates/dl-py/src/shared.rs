// SPDX-License-Identifier: AGPL-3.0-or-later
//! The document functions both bindings expose, in plain Rust: the Python extension (this crate)
//! and the WebAssembly build (`packages/core-wasm/crate`, which includes this file). One
//! implementation, so that a refusal has the same code, node and limit in every runtime
//! (`FR-COLLAB-003`). It adds no behaviour to `dl-doc`: it chooses a kind's schema by name and
//! turns `dl-doc`'s errors into one plain value.

use dl_doc::{BlockId, ChangeKind, Document, LoadError, PartId, Rejection, Rule, Schema};
use serde_json::{Value, json};

/// The client id of the documents the bindings open. They are read, never edited, so no change
/// carries it.
const READER: u64 = 0;

/// Why a call is refused: a stable code, the node it concerns (empty for the document) and the
/// limit of a size rule.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Problem {
    pub code: &'static str,
    pub node: String,
    pub limit: Option<u32>,
}

impl Problem {
    fn new(code: &'static str, node: impl Into<String>) -> Self {
        Self {
            code,
            node: node.into(),
            limit: None,
        }
    }
}

/// The schemas the bindings know. Real kinds join this list with their work packages; the
/// test-only `scratch` kind is present only in builds with the `scratch` feature.
#[cfg(any(test, feature = "scratch"))]
static SCHEMAS: &[&Schema] = &[&dl_doc::scratch::SCRATCH];
#[cfg(not(any(test, feature = "scratch")))]
static SCHEMAS: &[&Schema] = &[];

/// The names of the kinds the bindings know.
#[must_use]
pub fn kinds() -> Vec<&'static str> {
    SCHEMAS.iter().map(|schema| schema.kind).collect()
}

fn schema(kind: &str) -> Result<&'static Schema, Problem> {
    SCHEMAS
        .iter()
        .copied()
        .find(|schema| schema.kind == kind)
        .ok_or_else(|| Problem::new("unknown_kind", ""))
}

/// The stable code and the limit of a rule.
#[must_use]
pub fn rule_code(rule: Rule) -> (&'static str, Option<u32>) {
    let limit = |max: usize| Some(u32::try_from(max).unwrap_or(u32::MAX));
    match rule {
        Rule::Malformed => ("malformed", None),
        Rule::MissingDependencies => ("missing_dependencies", None),
        Rule::NotLoaded => ("not_loaded", None),
        Rule::NotIndexed => ("not_indexed", None),
        Rule::IndexRemoved => ("index_removed", None),
        Rule::UnknownPart => ("unknown_part", None),
        Rule::UnknownField => ("unknown_field", None),
        Rule::Missing => ("missing", None),
        Rule::WrongType => ("wrong_type", None),
        Rule::BadIdentifier => ("bad_identifier", None),
        Rule::Duplicate => ("duplicate", None),
        Rule::TooMany { max } => ("too_many", limit(max)),
        Rule::TooLong { max } => ("too_long", limit(max)),
        Rule::OutOfRange => ("out_of_range", None),
        Rule::NotFinite => ("not_finite", None),
        Rule::NotAllowed => ("not_allowed", None),
        Rule::OutsideBlock => ("outside_block", None),
        Rule::Header => ("header", None),
        Rule::ClientRange => ("client_range", None),
        Rule::ClientUsed => ("client_used", None),
    }
}

fn rejected(rejection: Rejection) -> Problem {
    let (code, limit) = rule_code(rejection.rule);
    Problem {
        code,
        node: rejection.node,
        limit,
    }
}

fn load_error(error: LoadError) -> Problem {
    match error {
        LoadError::Rejected(rejection) => rejected(rejection),
        LoadError::WrongKind { .. } => Problem::new("wrong_kind", ""),
        LoadError::NewerSchema { supported, .. } => Problem {
            limit: Some(supported),
            ..Problem::new("newer_schema", "")
        },
        LoadError::UnknownSchema { .. } => Problem::new("unknown_schema", ""),
        LoadError::Migration { from, .. } => Problem {
            limit: Some(from),
            ..Problem::new("migration", "")
        },
        LoadError::BlockNotLoaded(block) => Problem::new("block_not_loaded", block.to_string()),
    }
}

/// A stored block: the path of its node, its index and its state, owned or borrowed.
pub struct StoredBlock<S: AsRef<[u8]>> {
    pub path: String,
    pub index: u32,
    pub state: S,
}

fn open<S: AsRef<[u8]>>(
    kind: &str,
    root: &[u8],
    blocks: Vec<StoredBlock<S>>,
) -> Result<Document, Problem> {
    let schema = schema(kind)?;
    let ids: Vec<(BlockId, S)> = blocks
        .into_iter()
        .map(|block| {
            let id = BlockId {
                path: block.path,
                index: block.index,
            };
            (id, block.state)
        })
        .collect();
    let states: Vec<(BlockId, &[u8])> = ids
        .iter()
        .map(|(id, state)| (id.clone(), state.as_ref()))
        .collect();
    Document::open(schema, READER, root, &states).map_err(load_error)
}

/// The state of a new, empty document of `kind`, made with client id `client`.
///
/// # Errors
/// The kind is unknown.
pub fn create(kind: &str, client: u64) -> Result<Vec<u8>, Problem> {
    let document = Document::new(schema(kind)?, client);
    document.encode(&PartId::Root).map_err(rejected)
}

/// Whether `update`, sent to the part `block` (the root when `None`) of the stored document, is
/// accepted: `None` when it is, the reason when it is not.
///
/// # Errors
/// The kind is unknown, or the stored document cannot be opened.
pub fn validate<S: AsRef<[u8]>>(
    kind: &str,
    root: &[u8],
    blocks: Vec<StoredBlock<S>>,
    block: Option<(String, u32)>,
    update: &[u8],
) -> Result<Option<Problem>, Problem> {
    let mut document = open(kind, root, blocks)?;
    let part = match block {
        None => PartId::Root,
        Some((path, index)) => PartId::Block(BlockId { path, index }),
    };
    Ok(document.apply(&part, update).err().map(rejected))
}

/// The stored document's materialised content as JSON bytes, the same on every target.
///
/// # Errors
/// The kind is unknown, or the document cannot be opened or materialised.
pub fn materialise<S: AsRef<[u8]>>(
    kind: &str,
    root: &[u8],
    blocks: Vec<StoredBlock<S>>,
) -> Result<Vec<u8>, Problem> {
    open(kind, root, blocks)?
        .materialise_bytes()
        .map_err(load_error)
}

/// The JSON a call was given, or the `malformed` refusal.
fn parse(bytes: &[u8]) -> Result<Value, Problem> {
    serde_json::from_slice(bytes).map_err(|_| Problem::new("malformed", ""))
}

/// The update that turns the stored root state `root` into the document holding `content` (JSON
/// bytes, as `materialise` gives them), made with the client id `client`, which the state must
/// never have used (`FR-VER-002`).
///
/// # Errors
/// The kind is unknown, the content is not JSON or breaks the kind, or the state cannot be
/// replaced (it is of an older schema version or names blocks).
pub fn replace(kind: &str, root: &[u8], content: &[u8], client: u64) -> Result<Vec<u8>, Problem> {
    let schema = schema(kind)?;
    let content = parse(content)?;
    dl_doc::replace(schema, client, root, &content).map_err(load_error)
}

/// The differences between two documents' materialised contents (JSON bytes), as JSON bytes: a
/// list, sorted by anchor, of `{"path": ..., "change": "added" | "removed" | "changed"}`
/// (`FR-VER-002`).
///
/// # Errors
/// The kind is unknown, or a content is not JSON or breaks the kind.
pub fn diff(kind: &str, a: &[u8], b: &[u8]) -> Result<Vec<u8>, Problem> {
    let schema = schema(kind)?;
    let (a, b) = (parse(a)?, parse(b)?);
    let changes = dl_doc::diff(schema, &a, &b).map_err(load_error)?;
    let list: Vec<Value> = changes
        .into_iter()
        .map(|change| {
            let name = match change.kind {
                ChangeKind::Added => "added",
                ChangeKind::Removed => "removed",
                ChangeKind::Changed => "changed",
            };
            json!({ "path": change.path, "change": name })
        })
        .collect();
    Ok(Value::Array(list).to_string().into_bytes())
}
