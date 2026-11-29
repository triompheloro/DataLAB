// SPDX-License-Identifier: AGPL-3.0-or-later
//! Replacing a document's content (stub, tests first).

use serde_json::Value;

use crate::error::reject;
use crate::{LoadError, Rule, Schema};

/// # Errors
/// The content or the state is refused.
pub fn replace(_: &'static Schema, _: u64, _: &[u8], _: &Value) -> Result<Vec<u8>, LoadError> {
    Err(reject("", Rule::Malformed).into())
}
