// SPDX-License-Identifier: AGPL-3.0-or-later
//! WebAssembly build of the DataLab Rust core, for the browser. The document functions are
//! those of `crates/dl-py/src/shared.rs`, which the Python extension also uses, so that every
//! runtime gives the native results (`FR-COLLAB-003`). `packages/core-wasm/src/index.ts` wraps
//! them with types.

use wasm_bindgen::prelude::*;

#[path = "../../../../crates/dl-py/src/shared.rs"]
mod shared;

/// Why a document call is refused: the code of the rule, the node it concerns and the limit of
/// a size rule.
#[wasm_bindgen(getter_with_clone)]
pub struct Problem {
    pub code: String,
    pub node: String,
    pub limit: Option<u32>,
}

impl From<shared::Problem> for Problem {
    fn from(problem: shared::Problem) -> Self {
        Self {
            code: problem.code.to_owned(),
            node: problem.node,
            limit: problem.limit,
        }
    }
}

/// A stored document: its kind, its root state and the states of its blocks.
#[wasm_bindgen]
pub struct Stored {
    kind: String,
    root: Vec<u8>,
    blocks: Vec<(String, u32, Vec<u8>)>,
}

#[wasm_bindgen]
impl Stored {
    #[wasm_bindgen(constructor)]
    #[must_use]
    pub fn new(kind: String, root: Vec<u8>) -> Self {
        Self {
            kind,
            root,
            blocks: Vec::new(),
        }
    }

    /// Adds the state of a stored block.
    #[wasm_bindgen(js_name = addBlock)]
    pub fn add_block(&mut self, path: String, index: u32, state: Vec<u8>) {
        self.blocks.push((path, index, state));
    }

    fn stored(&self) -> Vec<shared::StoredBlock<&[u8]>> {
        self.blocks
            .iter()
            .map(|(path, index, state)| shared::StoredBlock {
                path: path.clone(),
                index: *index,
                state: state.as_slice(),
            })
            .collect()
    }

    /// Whether `update` to the root, or to the block `path`/`index`, is accepted: nothing, or
    /// why not.
    ///
    /// # Errors
    /// The kind is unknown, or the stored document cannot be opened.
    pub fn validate(
        &self,
        update: &[u8],
        path: Option<String>,
        index: Option<u32>,
    ) -> Result<Option<Problem>, Problem> {
        let block = path.zip(index);
        let verdict = shared::validate(&self.kind, &self.root, self.stored(), block, update)?;
        Ok(verdict.map(Problem::from))
    }

    /// The materialised content as JSON bytes.
    ///
    /// # Errors
    /// The kind is unknown, or the document cannot be opened or materialised.
    pub fn materialise(&self) -> Result<Vec<u8>, Problem> {
        Ok(shared::materialise(&self.kind, &self.root, self.stored())?)
    }
}

/// The document kinds this build knows.
#[wasm_bindgen]
#[must_use]
pub fn kinds() -> Vec<String> {
    shared::kinds().into_iter().map(str::to_owned).collect()
}

/// The state of a new, empty document.
///
/// # Errors
/// The kind is unknown.
#[wasm_bindgen]
pub fn create(kind: &str, client: u64) -> Result<Vec<u8>, Problem> {
    Ok(shared::create(kind, client)?)
}

#[cfg(test)]
mod tests {
    #[test]
    fn crate_declares_the_project_licence_nfr_mnt_004() {
        assert_eq!(env!("CARGO_PKG_LICENSE"), "AGPL-3.0-or-later");
    }
}
