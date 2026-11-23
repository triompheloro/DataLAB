// SPDX-License-Identifier: AGPL-3.0-or-later
//! A document: its root part and the blocks loaded so far, each a CRDT document (yrs).

use std::collections::BTreeMap;
use std::fmt;
use std::panic::{AssertUnwindSafe, catch_unwind};

use serde_json::{Value, json};
use yrs::updates::decoder::Decode;
use yrs::updates::encoder::Encode;
use yrs::{Any, Doc, Map, Out, ReadTxn, StateVector, Transact, Transaction, Update, WriteTxn};

use crate::error::{join, reject};
use crate::read::{self, Failure, Reader};
use crate::schema::{self, Field, Node, Schema};
use crate::write::{self, Writer};
use crate::{LoadError, Rejection, Rule};

/// A block of a large collection: the path of its blocks node and its number.
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct BlockId {
    /// The path of the blocks node: field names and element ids from the content's root.
    pub path: String,
    /// The block's number: its first row divided by the rows per block.
    pub index: u32,
}

impl fmt::Display for BlockId {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}#{}", self.path, self.index)
    }
}

/// One part of a document, with its own state vector and updates.
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum PartId {
    /// Everything but the cells of large collections.
    Root,
    /// One block of a large collection.
    Block(BlockId),
}

impl fmt::Display for PartId {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Root => Ok(()),
            Self::Block(block) => block.fmt(f),
        }
    }
}

/// A part's accepted state, and a candidate copy where an update is tried before it is accepted.
struct Replica {
    client: u64,
    doc: Doc,
    candidate: Doc,
}

/// Runs a yrs call on input from outside. yrs 0.28.1 panics on some malformed input (an
/// identifier wider than 53 bits fails an assertion while decoding), so a panic is a malformed
/// input, never a crash of the host.
fn guarded<R>(call: impl FnOnce() -> Option<R>) -> Option<R> {
    catch_unwind(AssertUnwindSafe(call)).ok().flatten()
}

fn whole<T: ReadTxn>(txn: &T) -> Vec<u8> {
    txn.encode_state_as_update_v1(&StateVector::default())
}

fn pending<T: ReadTxn>(txn: &T) -> bool {
    txn.store().pending_update().is_some() || txn.store().pending_ds().is_some()
}

impl Replica {
    fn new(client: u64, doc: Doc) -> Self {
        let mut replica = Self {
            client,
            doc,
            candidate: Doc::with_client_id(client),
        };
        replica.reset_candidate();
        replica
    }

    fn from_state(client: u64, state: &[u8]) -> Result<Self, Rule> {
        let doc = Doc::with_client_id(client);
        guarded(|| {
            let update = Update::decode_v1(state).ok()?;
            doc.transact_mut().apply_update(update).ok()
        })
        .ok_or(Rule::Malformed)?;
        if pending(&doc.transact()) {
            return Err(Rule::MissingDependencies);
        }
        Ok(Self::new(client, doc))
    }

    fn encode(&self) -> Vec<u8> {
        whole(&self.doc.transact())
    }

    /// Makes the candidate equal to the accepted state again.
    fn reset_candidate(&mut self) {
        self.candidate = Doc::with_client_id(self.client);
        let candidate = &self.candidate;
        // The accepted state was produced by yrs from accepted updates, so it decodes and applies.
        let _ = Update::decode_v1(&self.encode())
            .map(|update| candidate.transact_mut().apply_update(update));
    }

    /// Tries an update on the candidate; accepts it only if `check` accepts the result.
    fn apply(
        &mut self,
        update: &[u8],
        part: &str,
        check: impl Fn(&Transaction) -> Result<(), Rejection>,
    ) -> Result<(), Rejection> {
        let candidate = &self.candidate;
        let applied = guarded(|| {
            let decoded = Update::decode_v1(update).ok()?;
            candidate.transact_mut().apply_update(decoded).ok()
        })
        .is_some();
        let verdict = {
            let txn = self.candidate.transact();
            if !applied {
                Err(reject(part, Rule::Malformed))
            } else if pending(&txn) {
                Err(reject(part, Rule::MissingDependencies))
            } else {
                check(&txn)
            }
        };
        match verdict {
            Ok(()) => {
                let doc = &self.doc;
                // The same bytes decoded and applied on the candidate, so they apply here.
                let _ =
                    Update::decode_v1(update).map(|update| doc.transact_mut().apply_update(update));
                Ok(())
            }
            Err(rejection) => {
                self.reset_candidate();
                Err(rejection)
            }
        }
    }
}

/// A DataLab document of one kind, holding its root part and the blocks loaded so far.
///
/// Every change arrives as an update to one part and is validated against the kind's schema
/// before it is accepted.
///
/// Bounds are checked on the merged state. Two changes that are valid alone can together exceed
/// a bound (two editors adding the last allowed item at once): the replica that orders and
/// accepts updates, the sync service, accepts the first it receives and rejects the second, whose
/// sender resynchronises. Replicas converge because they apply only the updates it accepted
/// (#140). The host gives the client id used for the changes this crate writes,
/// and loads every stored block of a part before applying updates to it.
pub struct Document {
    schema: &'static Schema,
    client: u64,
    root: Replica,
    blocks: BTreeMap<BlockId, Replica>,
    migrated_from: Option<u32>,
}

impl fmt::Debug for Document {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("Document")
            .field("kind", &self.schema.kind)
            .field("blocks", &self.blocks.keys().collect::<Vec<_>>())
            .finish_non_exhaustive()
    }
}

fn validate_root(
    schema: &Schema,
    fields: &[Field],
    version: u32,
    before: &[BlockId],
    txn: &Transaction,
) -> Result<(), Rejection> {
    let mut reader = Reader {
        txn,
        cells: None,
        indexed: Vec::new(),
        nodes: Vec::new(),
    };
    match reader.root(fields) {
        Ok(_) => {
            // An index only grows while its node exists: a block that left it and came back
            // would start empty on a replica that did not load it, and hide or overwrite the
            // stored cells.
            let removed = before.iter().find(|block| {
                reader.nodes.contains(&block.path) && !reader.indexed.contains(block)
            });
            if let Some(block) = removed {
                return Err(reject(
                    join(&block.path, &block.index.to_string()),
                    Rule::IndexRemoved,
                ));
            }
            read::check_meta(txn, schema.kind, version)
        }
        Err(Failure::Rejected(rejection)) => Err(rejection),
        Err(Failure::NotLoaded(block)) => Err(reject(block.to_string(), Rule::NotLoaded)),
    }
}

impl Document {
    /// A new, empty document. It is created once, by the service, and every editor starts from
    /// its state.
    #[must_use]
    pub fn new(schema: &'static Schema, client: u64) -> Self {
        let doc = Doc::with_client_id(client);
        {
            let mut txn = doc.transact_mut();
            let meta = txn.get_or_insert_map("meta");
            meta.insert(&mut txn, "kind", schema.kind);
            meta.insert(
                &mut txn,
                "schema_version",
                Any::from(f64::from(schema.version)),
            );
            let content = txn.get_or_insert_map("content");
            write::create(&mut txn, schema.root, &content);
        }
        Self {
            schema,
            client,
            root: Replica::new(client, doc),
            blocks: BTreeMap::new(),
            migrated_from: None,
        }
    }

    /// Opens a stored document from its root state and the states of the blocks given. A
    /// document at an older schema version is migrated, which needs all its blocks; the result
    /// is then a new state, to be stored in place of the old one.
    ///
    /// # Errors
    /// The state cannot be read, is of another kind, is newer than this release, has no
    /// migration, or breaks the schema.
    pub fn open(
        schema: &'static Schema,
        client: u64,
        root: &[u8],
        blocks: &[(BlockId, &[u8])],
    ) -> Result<Self, LoadError> {
        let replica = Replica::from_state(client, root).map_err(|rule| reject("", rule))?;
        let (kind, version) = read::meta(&replica.doc.transact())?;
        if kind != schema.kind {
            return Err(LoadError::WrongKind {
                found: kind,
                expected: schema.kind,
            });
        }
        if version > schema.version {
            return Err(LoadError::NewerSchema {
                found: version,
                supported: schema.version,
            });
        }
        let fields = if version == schema.version {
            schema.root
        } else {
            schema
                .past(version)
                .ok_or(LoadError::UnknownSchema { found: version })?
                .root
        };
        let mut document = Self {
            schema,
            client,
            root: replica,
            blocks: BTreeMap::new(),
            migrated_from: None,
        };
        for (block, state) in blocks {
            document.load_block_of(fields, block.clone(), state)?;
        }
        validate_root(schema, fields, version, &[], &document.root.doc.transact())?;
        if version == schema.version {
            return Ok(document);
        }
        let content = document.read(fields, version)?;
        Self::from_content(schema, client, &content)
    }

    /// Builds a document from materialised content, migrating it if it is at an older version.
    /// An absent container is an empty one.
    ///
    /// # Errors
    /// The content is of another kind, newer than this release, has no migration, or breaks
    /// the schema.
    pub fn from_content(
        schema: &'static Schema,
        client: u64,
        content: &Value,
    ) -> Result<Self, LoadError> {
        let Value::Object(top) = content else {
            return Err(reject("", Rule::WrongType).into());
        };
        if let Some(other) = top
            .keys()
            .find(|k| !["kind", "schema_version", "content"].contains(&k.as_str()))
        {
            return Err(reject(other.as_str(), Rule::UnknownField).into());
        }
        match top.get("kind") {
            Some(Value::String(kind)) if kind == schema.kind => {}
            Some(Value::String(kind)) => {
                return Err(LoadError::WrongKind {
                    found: kind.clone(),
                    expected: schema.kind,
                });
            }
            Some(_) => return Err(reject("kind", Rule::WrongType).into()),
            None => return Err(reject("kind", Rule::Missing).into()),
        }
        let version = match top.get("schema_version") {
            Some(version) => version
                .as_u64()
                .and_then(|v| u32::try_from(v).ok())
                .ok_or_else(|| reject("schema_version", Rule::WrongType))?,
            None => return Err(reject("schema_version", Rule::Missing).into()),
        };
        if version > schema.version {
            return Err(LoadError::NewerSchema {
                found: version,
                supported: schema.version,
            });
        }
        let mut content = content.clone();
        for from in version..schema.version {
            let past = schema
                .past(from)
                .ok_or(LoadError::UnknownSchema { found: from })?;
            (past.upgrade)(&mut content)
                .map_err(|message| LoadError::Migration { from, message })?;
            content["schema_version"] = json!(from + 1);
        }
        let body = match content.get("content") {
            None | Some(Value::Object(_)) => content.get("content"),
            Some(_) => return Err(reject("content", Rule::WrongType).into()),
        };
        let doc = Doc::with_client_id(client);
        let cells = {
            let mut txn = doc.transact_mut();
            let meta = txn.get_or_insert_map("meta");
            meta.insert(&mut txn, "kind", schema.kind);
            meta.insert(
                &mut txn,
                "schema_version",
                Any::from(f64::from(schema.version)),
            );
            let root = txn.get_or_insert_map("content");
            let mut writer = Writer {
                txn: &mut txn,
                cells: BTreeMap::new(),
            };
            writer.record(schema.root, &root, body, "")?;
            writer.cells
        };
        let mut blocks = BTreeMap::new();
        for (block, entries) in cells {
            let part = Doc::with_client_id(client);
            {
                let mut txn = part.transact_mut();
                let map = txn.get_or_insert_map("cells");
                for (key, value) in entries {
                    map.insert(&mut txn, key, value);
                }
            }
            blocks.insert(block, Replica::new(client, part));
        }
        Ok(Self {
            schema,
            client,
            root: Replica::new(client, doc),
            blocks,
            migrated_from: (version < schema.version).then_some(version),
        })
    }

    /// The schema version the document was migrated from when it was loaded, if it was.
    #[must_use]
    pub fn migrated_from(&self) -> Option<u32> {
        self.migrated_from
    }

    fn load_block_of(
        &mut self,
        fields: &'static [Field],
        block: BlockId,
        state: &[u8],
    ) -> Result<(), LoadError> {
        let name = block.to_string();
        let blocks = schema::blocks_at(fields, &block.path)
            .filter(|blocks| block.index < blocks.block_count())
            .ok_or_else(|| reject(&name, Rule::UnknownPart))?;
        let replica =
            Replica::from_state(self.client, state).map_err(|rule| reject(&name, rule))?;
        read::block(&replica.doc.transact(), blocks, &block)?;
        self.blocks.insert(block, replica);
        Ok(())
    }

    /// Loads a stored block, validating it.
    ///
    /// # Errors
    /// The schema has no such block, or the state cannot be read or breaks the schema.
    pub fn load_block(&mut self, block: BlockId, state: &[u8]) -> Result<(), LoadError> {
        self.load_block_of(self.schema.root, block, state)
    }

    /// The blocks the document's indexes name, whether loaded or not.
    #[must_use]
    pub fn indexed_blocks(&self) -> Vec<BlockId> {
        let txn = self.root.doc.transact();
        let mut reader = Reader {
            txn: &txn,
            cells: None,
            indexed: Vec::new(),
            nodes: Vec::new(),
        };
        // The root part was validated when it was accepted, so the walk completes.
        let _ = reader.root(self.schema.root);
        reader.indexed
    }

    /// Validates an update to one part and accepts it, or rejects it whole and leaves the
    /// document unchanged. A block is changed only once it is named in its index and loaded:
    /// a block an accepted root update adds to an index starts empty and loaded, and the host loads
    /// every stored block before applying updates to it.
    ///
    /// # Errors
    /// The rejection names the node and the rule the update breaks.
    pub fn apply(&mut self, part: &PartId, update: &[u8]) -> Result<(), Rejection> {
        let schema = self.schema;
        match part {
            PartId::Root => {
                let before = self.indexed_blocks();
                self.root.apply(update, "", |txn| {
                    validate_root(schema, schema.root, schema.version, &before, txn)
                })?;
                // A block the update adds to an index is new: it starts empty and loaded.
                for block in self.indexed_blocks() {
                    if !before.contains(&block) && !self.blocks.contains_key(&block) {
                        let replica = Replica::new(self.client, Doc::with_client_id(self.client));
                        self.blocks.insert(block, replica);
                    }
                }
                Ok(())
            }
            PartId::Block(block) => {
                let blocks = schema::blocks_at(schema.root, &block.path)
                    .filter(|blocks| block.index < blocks.block_count())
                    .ok_or_else(|| reject(part.to_string(), Rule::UnknownPart))?;
                // A stored block must be loaded before it is changed, and a new block is named in
                // its index first, so that no update lands on an empty copy of a stored block.
                let indexed = self.indexed_blocks().contains(block);
                let Some(replica) = self.blocks.get_mut(block) else {
                    let rule = if indexed {
                        Rule::NotLoaded
                    } else {
                        Rule::NotIndexed
                    };
                    return Err(reject(part.to_string(), rule));
                };
                replica.apply(update, &part.to_string(), |txn| {
                    read::block(txn, blocks, block).map(drop)
                })
            }
        }
    }

    fn replica(&self, part: &PartId) -> Result<&Replica, Rejection> {
        match part {
            PartId::Root => Ok(&self.root),
            PartId::Block(block) => self
                .blocks
                .get(block)
                .ok_or_else(|| reject(part.to_string(), Rule::NotLoaded)),
        }
    }

    /// A part's whole state as one update, compacted: deleted content is not kept.
    ///
    /// # Errors
    /// The block is not loaded.
    pub fn encode(&self, part: &PartId) -> Result<Vec<u8>, Rejection> {
        Ok(self.replica(part)?.encode())
    }

    /// A part's state vector, encoded.
    ///
    /// # Errors
    /// The block is not loaded.
    pub fn state_vector(&self, part: &PartId) -> Result<Vec<u8>, Rejection> {
        Ok(self
            .replica(part)?
            .doc
            .transact()
            .state_vector()
            .encode_v1())
    }

    /// The changes of a part that a peer with state vector `peer` lacks.
    ///
    /// # Errors
    /// The block is not loaded, or the state vector cannot be read.
    pub fn diff(&self, part: &PartId, peer: &[u8]) -> Result<Vec<u8>, Rejection> {
        let replica = self.replica(part)?;
        let peer = guarded(|| StateVector::decode_v1(peer).ok())
            .ok_or_else(|| reject(part.to_string(), Rule::Malformed))?;
        Ok(replica.doc.transact().encode_state_as_update_v1(&peer))
    }

    fn read(&self, fields: &'static [Field], version: u32) -> Result<Value, LoadError> {
        let mut cells = BTreeMap::new();
        // Every loaded block was checked against `fields` when it was loaded.
        let loaded = self.blocks.iter().filter_map(|(block, replica)| {
            Some((block, replica, schema::blocks_at(fields, &block.path)?))
        });
        for (block, replica, blocks) in loaded {
            cells.insert(
                block.clone(),
                read::block(&replica.doc.transact(), blocks, block)?,
            );
        }
        let txn = self.root.doc.transact();
        let mut reader = Reader {
            txn: &txn,
            cells: Some(&cells),
            indexed: Vec::new(),
            nodes: Vec::new(),
        };
        let content = match reader.root(fields) {
            Ok(content) => content,
            Err(Failure::Rejected(rejection)) => return Err(rejection.into()),
            Err(Failure::NotLoaded(block)) => return Err(LoadError::BlockNotLoaded(block)),
        };
        Ok(json!({ "kind": self.schema.kind, "schema_version": version, "content": content }))
    }

    /// The document's plain content: the form versions, readers and file export use. It needs
    /// every indexed block loaded.
    ///
    /// # Errors
    /// An indexed block is not loaded.
    pub fn materialise(&self) -> Result<Value, LoadError> {
        self.read(self.schema.root, self.schema.version)
    }

    /// The materialised content as JSON bytes: keys sorted, no spaces, so the same document
    /// state gives the same bytes on every replica and target.
    ///
    /// # Errors
    /// An indexed block is not loaded.
    pub fn materialise_bytes(&self) -> Result<Vec<u8>, LoadError> {
        Ok(self.materialise()?.to_string().into_bytes())
    }

    /// Whether `anchor` names an element that exists. An anchor is a path of field names and
    /// element ids from the content's root, such as `items/i_abc123/text` or `grid/12:3` for a
    /// cell. Element ids are never reused, so an anchor whose element was deleted never resolves
    /// again. A cell in a block that is not loaded does not resolve.
    #[must_use]
    pub fn anchor_exists(&self, anchor: &str) -> bool {
        let txn = self.root.doc.transact();
        let Some(mut map) = txn.get_map("content") else {
            return false;
        };
        let mut fields = self.schema.root;
        let mut path = String::new();
        let mut segments = anchor.split('/').peekable();
        while let Some(segment) = segments.next() {
            let Some(field) = fields.iter().find(|field| field.name == segment) else {
                return false;
            };
            let Some(out) = map.get(&txn, segment) else {
                return false;
            };
            path = join(&path, segment);
            match (&field.node, out) {
                (Node::Record(inner), Out::YMap(record)) => {
                    fields = inner;
                    map = record;
                }
                (Node::Collection(collection), Out::YMap(records)) => {
                    let Some(id) = segments.next() else {
                        return true;
                    };
                    let records = if collection.ordered {
                        match records.get(&txn, "items") {
                            Some(Out::YMap(records)) => records,
                            _ => return false,
                        }
                    } else {
                        records
                    };
                    let Some(Out::YMap(record)) = records.get(&txn, id) else {
                        return false;
                    };
                    path = join(&path, id);
                    fields = collection.item;
                    map = record;
                }
                (Node::Blocks(blocks), _) => {
                    let Some(key) = segments.next() else {
                        return true;
                    };
                    let row = key
                        .split_once(':')
                        .and_then(|(row, _)| row.parse::<u32>().ok());
                    let (Some(row), None) = (row, segments.next()) else {
                        return false;
                    };
                    let block = BlockId {
                        path,
                        index: row / blocks.rows_per_block,
                    };
                    return self.blocks.get(&block).is_some_and(|replica| {
                        let txn = replica.doc.transact();
                        txn.get_map("cells")
                            .is_some_and(|cells| cells.get(&txn, key).is_some())
                    });
                }
                _ => return segments.peek().is_none(),
            }
        }
        true
    }
}

/// Merges several updates of one part into one.
///
/// # Errors
/// An update cannot be read.
pub fn merge_updates(updates: &[&[u8]]) -> Result<Vec<u8>, Rejection> {
    guarded(|| yrs::merge_updates_v1(updates.iter().copied()).ok())
        .ok_or_else(|| reject("", Rule::Malformed))
}
