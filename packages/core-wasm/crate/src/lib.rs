// SPDX-License-Identifier: AGPL-3.0-or-later
//! WebAssembly build of the DataLab Rust core, for the browser. The document functions are
//! those of `crates/dl-py/src/shared.rs`, which the Python extension also uses, so that every
//! runtime gives the native results (`FR-COLLAB-003`). `packages/core-wasm/src/index.ts` wraps
//! them with types.

use wasm_bindgen::prelude::*;

#[path = "../../../../crates/dl-py/src/shared.rs"]
mod shared;
#[path = "../../../../crates/dl-py/src/shared_expr.rs"]
mod shared_expr;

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

    /// The update that turns the stored root state into the document holding `content` (JSON
    /// bytes), written as the client id `client`.
    ///
    /// # Errors
    /// The kind is unknown, or the content or the state is refused.
    pub fn replace(&self, content: &[u8], client: u64) -> Result<Vec<u8>, Problem> {
        Ok(shared::replace(&self.kind, &self.root, content, client)?)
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

/// The differences between two materialised contents, as JSON bytes.
///
/// # Errors
/// The kind is unknown, or a content is refused.
#[wasm_bindgen]
pub fn diff(kind: &str, a: &[u8], b: &[u8]) -> Result<Vec<u8>, Problem> {
    Ok(shared::diff(kind, a, b)?)
}

/// Parses an expression of the language: JSON text with the tree, or the first error.
#[wasm_bindgen(js_name = parseExpression)]
#[must_use]
pub fn parse_expression(expression: &str) -> String {
    shared_expr::parse_expression(expression)
}

/// Type checks an expression against a schema (JSON text), in a context (`cell`, `row` or
/// `aggregate`): JSON text with the type and the diagnostics.
///
/// # Errors
/// The schema is not a schema, or the context is unknown: the error is the code.
#[wasm_bindgen(js_name = checkExpression)]
pub fn check_expression(
    expression: &str,
    schema: &str,
    context: &str,
    owner: Option<String>,
) -> Result<String, JsError> {
    let owner = owner.filter(|name| !name.is_empty());
    shared_expr::check_expression(expression, schema, context, owner.as_deref())
        .map_err(JsError::new)
}

/// The signatures of the function library: JSON text.
#[wasm_bindgen(js_name = functionSignatures)]
#[must_use]
pub fn function_signatures() -> String {
    shared_expr::function_signatures()
}

#[cfg(test)]
mod tests {
    //! The binding's glue, run natively on the cases of the cross-target fixture (#155,
    //! decision 6). The TypeScript suite runs the built module; these tests measure the glue's
    //! coverage and fail on a broken conversion (`FR-COLLAB-003`).

    use serde_json::{Value, json};

    use super::{Problem, Stored, create, diff, kinds};

    fn fixture() -> Value {
        let path = concat!(
            env!("CARGO_MANIFEST_DIR"),
            "/../../../crates/dl-py/tests/fixtures/cross_target.json"
        );
        serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap()
    }

    fn unhex(text: &str) -> Vec<u8> {
        (0..text.len())
            .step_by(2)
            .map(|at| u8::from_str_radix(&text[at..at + 2], 16).unwrap())
            .collect()
    }

    fn stored(kind: &str, state: &Value) -> Stored {
        let mut stored = Stored::new(kind.to_owned(), unhex(state["root"].as_str().unwrap()));
        for block in state["blocks"].as_array().unwrap() {
            stored.add_block(
                block["path"].as_str().unwrap().to_owned(),
                u32::try_from(block["index"].as_u64().unwrap()).unwrap(),
                unhex(block["state"].as_str().unwrap()),
            );
        }
        stored
    }

    fn as_json(problem: Option<&Problem>) -> Value {
        problem.map_or(
            Value::Null,
            |p| json!({ "code": p.code, "node": p.node, "limit": p.limit }),
        )
    }

    #[test]
    fn the_binding_gives_the_native_results_fr_collab_003() {
        let cases = fixture();
        let kind = cases["kind"].as_str().unwrap();
        let mut base = None;
        for document in cases["documents"].as_array().unwrap() {
            let stored = stored(kind, &document["stored"]);
            let content = stored.materialise().ok().unwrap();
            assert_eq!(
                content,
                document["materialised"].as_str().unwrap().as_bytes()
            );
            if document["name"] == cases["base"] {
                base = Some(stored);
            }
        }
        let base = base.unwrap();
        for update in cases["updates"].as_array().unwrap() {
            let block = &update["block"];
            let verdict = base
                .validate(
                    &unhex(update["update"].as_str().unwrap()),
                    block["path"].as_str().map(str::to_owned),
                    block["index"].as_u64().map(|i| u32::try_from(i).unwrap()),
                )
                .ok()
                .unwrap();
            assert_eq!(
                as_json(verdict.as_ref()),
                update["problem"],
                "{}",
                update["name"]
            );
        }
    }

    #[test]
    fn replace_and_diff_give_the_native_results_fr_ver_002() {
        let cases = fixture();
        let kind = cases["kind"].as_str().unwrap();
        for case in cases["replacements"].as_array().unwrap() {
            let from = cases["documents"]
                .as_array()
                .unwrap()
                .iter()
                .find(|document| document["name"] == case["from"])
                .unwrap();
            let result = stored(kind, &from["stored"]).replace(
                case["content"].as_str().unwrap().as_bytes(),
                case["client"].as_u64().unwrap(),
            );
            match result {
                Ok(update) => assert_eq!(update, unhex(case["update"].as_str().unwrap())),
                Err(problem) => assert_eq!(as_json(Some(&problem)), case["problem"]),
            }
        }
        for case in cases["diffs"].as_array().unwrap() {
            let result = diff(
                kind,
                case["a"].as_str().unwrap().as_bytes(),
                case["b"].as_str().unwrap().as_bytes(),
            );
            match result {
                Ok(changes) => assert_eq!(changes, case["changes"].as_str().unwrap().as_bytes()),
                Err(problem) => assert_eq!(as_json(Some(&problem)), case["problem"]),
            }
        }
    }

    #[test]
    fn a_refusal_is_returned_with_its_problem_fr_collab_003() {
        let cases = fixture();
        for refused in cases["refused"].as_array().unwrap() {
            let root = json!({ "root": refused["root"], "blocks": [] });
            let problem = stored(refused["kind"].as_str().unwrap(), &root)
                .materialise()
                .err()
                .unwrap();
            assert_eq!(
                as_json(Some(&problem)),
                refused["problem"],
                "{}",
                refused["name"]
            );
            // A document that cannot be opened refuses an update the same way; one whose
            // blocks are not given opens, and only its materialisation needs them.
            let verdict =
                stored(refused["kind"].as_str().unwrap(), &root).validate(&[0, 0], None, None);
            if problem.code == "block_not_loaded" {
                assert!(verdict.is_ok());
            } else {
                assert_eq!(
                    verdict.err().unwrap().code,
                    problem.code,
                    "{}",
                    refused["name"]
                );
            }
        }
        let created = create("scratch", 7).ok().unwrap();
        let empty = Stored::new("scratch".to_owned(), created)
            .materialise()
            .ok();
        assert!(empty.is_some());
        assert_eq!(create("nope", 7).err().unwrap().code, "unknown_kind");
        assert_eq!(kinds(), vec!["scratch".to_owned()]);
    }

    #[test]
    fn the_expression_functions_give_the_native_results_fr_expr_001() {
        let fixture = std::fs::read_to_string(concat!(
            env!("CARGO_MANIFEST_DIR"),
            "/../../../crates/dl-py/tests/fixtures/expression_parity.json"
        ))
        .unwrap();
        let fixture: Value = serde_json::from_str(&fixture).unwrap();
        assert_eq!(
            super::parse_expression("=SUM(A1:A3)*2"),
            super::shared_expr::parse_expression("=SUM(A1:A3)*2")
        );
        assert_eq!(
            super::function_signatures(),
            fixture["signatures"].as_str().unwrap()
        );
        let schema =
            r#"{"datasets":[{"name":"Sales","columns":[{"name":"Amount","type":"integer"}]}]}"#;
        let checked = super::check_expression("[Amout]", schema, "row", Some("Sales".to_owned()))
            .ok()
            .unwrap();
        assert!(checked.contains("\"suggestion\":\"Amount\""), "{checked}");
        // The refusal of the schema is `JsError`, which only the browser build can make.
    }

    #[test]
    fn crate_declares_the_project_licence_nfr_mnt_004() {
        assert_eq!(env!("CARGO_PKG_LICENSE"), "AGPL-3.0-or-later");
    }
}
