// SPDX-License-Identifier: AGPL-3.0-or-later
//! DataLab documents: a shared (CRDT, yrs) structure per document kind, validated against the
//! kind's schema on every change, materialised to a plain, deterministic content value, and
//! migrated from earlier schema versions (collaboration.md, file-format.md).
//!
//! The crate reaches no file, clock or network; the host passes the client id and the stored
//! states. It builds for native and `wasm32` targets.

mod diff;
mod document;
mod error;
mod read;
mod replace;
mod schema;
mod write;

#[cfg(any(test, feature = "scratch"))]
pub mod fuzz;
#[cfg(any(test, feature = "scratch"))]
pub mod scratch;

pub use diff::{Change, ChangeKind, diff};
pub use document::{BlockId, Document, PartId, merge_updates};
pub use error::{LoadError, Rejection, Rule};
pub use replace::replace;
pub use schema::{Blocks, Collection, Field, IdRule, Node, Past, Scalar, Schema};
pub use serde_json::Value;

#[cfg(test)]
mod tests;
