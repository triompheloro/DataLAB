// SPDX-License-Identifier: AGPL-3.0-or-later
//! The Python module's glue, called through an embedded interpreter, on the cases of the
//! cross-target fixture (#155, decision 6). The Python suite (`tests/test_cross_target.py`) calls
//! the built extension. These tests run the same glue in `cargo test`, so that its coverage is
//! measured and a broken conversion fails here too (`FR-COLLAB-003`).

use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyModule};
use serde_json::Value;

fn fixture() -> Value {
    let path = concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/tests/fixtures/cross_target.json"
    );
    serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap()
}

fn unhex(text: &str) -> Vec<u8> {
    (0..text.len())
        .step_by(2)
        .map(|at| u8::from_str_radix(&text[at..at + 2], 16).unwrap())
        .collect()
}

fn module(py: Python<'_>) -> Bound<'_, PyModule> {
    let module = PyModule::new(py, "datalab_core").unwrap();
    crate::datalab_core(&module).unwrap();
    module
}

fn blocks(stored: &Value) -> Vec<(String, u32, Vec<u8>)> {
    stored["blocks"]
        .as_array()
        .unwrap()
        .iter()
        .map(|block| {
            (
                block["path"].as_str().unwrap().to_owned(),
                u32::try_from(block["index"].as_u64().unwrap()).unwrap(),
                unhex(block["state"].as_str().unwrap()),
            )
        })
        .collect()
}

fn as_json(problem: &Bound<'_, PyAny>) -> Value {
    if problem.is_none() {
        return Value::Null;
    }
    let code: String = problem.getattr("code").unwrap().extract().unwrap();
    let node: String = problem.getattr("node").unwrap().extract().unwrap();
    let limit: Option<u32> = problem.getattr("limit").unwrap().extract().unwrap();
    serde_json::json!({ "code": code, "node": node, "limit": limit })
}

#[test]
fn the_module_gives_the_native_results_fr_collab_003() {
    let cases = fixture();
    let kind = cases["kind"].as_str().unwrap();
    Python::attach(|py| {
        let core = module(py);
        for document in cases["documents"].as_array().unwrap() {
            let stored = &document["stored"];
            let root = PyBytes::new(py, &unhex(stored["root"].as_str().unwrap()));
            let content = core
                .getattr("materialise")
                .unwrap()
                .call1((kind, root, blocks(stored)))
                .unwrap();
            let content: Vec<u8> = content.extract().unwrap();
            assert_eq!(
                content,
                document["materialised"].as_str().unwrap().as_bytes()
            );
        }
        let base = cases["documents"]
            .as_array()
            .unwrap()
            .iter()
            .find(|document| document["name"] == cases["base"])
            .unwrap();
        let root = unhex(base["stored"]["root"].as_str().unwrap());
        for update in cases["updates"].as_array().unwrap() {
            let block = update["block"].as_object().map(|block| {
                let index = u32::try_from(block["index"].as_u64().unwrap()).unwrap();
                (block["path"].as_str().unwrap().to_owned(), index)
            });
            let bytes = PyBytes::new(py, &unhex(update["update"].as_str().unwrap()));
            let verdict = core
                .getattr("validate")
                .unwrap()
                .call1((
                    kind,
                    PyBytes::new(py, &root),
                    blocks(&base["stored"]),
                    bytes,
                    block,
                ))
                .unwrap();
            assert_eq!(as_json(&verdict), update["problem"], "{}", update["name"]);
        }
    });
}

#[test]
fn a_refusal_raises_document_error_with_its_problem_fr_collab_003() {
    let cases = fixture();
    Python::attach(|py| {
        let core = module(py);
        let error_type = core.getattr("DocumentError").unwrap();
        for refused in cases["refused"].as_array().unwrap() {
            let root = PyBytes::new(py, &unhex(refused["root"].as_str().unwrap()));
            let error = core
                .getattr("materialise")
                .unwrap()
                .call1((
                    refused["kind"].as_str().unwrap(),
                    root,
                    Vec::<(String, u32, Vec<u8>)>::new(),
                ))
                .unwrap_err();
            assert!(error.get_type(py).is(&error_type));
            let problem = error
                .value(py)
                .getattr("args")
                .unwrap()
                .get_item(0)
                .unwrap();
            assert_eq!(as_json(&problem), refused["problem"], "{}", refused["name"]);
            let shown: String = problem.repr().unwrap().extract().unwrap();
            assert!(shown.starts_with("Problem(code="), "{shown}");
        }
        let created = core
            .getattr("create")
            .unwrap()
            .call1(("scratch", 7))
            .unwrap();
        assert!(created.cast::<PyBytes>().is_ok());
        assert!(core.getattr("create").unwrap().call1(("nope", 7)).is_err());
        let kinds: Vec<String> = core
            .getattr("kinds")
            .unwrap()
            .call0()
            .unwrap()
            .extract()
            .unwrap();
        assert_eq!(kinds, vec!["scratch"]);
    });
}

#[test]
fn replace_and_diff_give_the_native_results_fr_ver_002() {
    let cases = fixture();
    let kind = cases["kind"].as_str().unwrap();
    let state = |name: &str| {
        let document = cases["documents"]
            .as_array()
            .unwrap()
            .iter()
            .find(|document| document["name"] == name)
            .unwrap();
        unhex(document["stored"]["root"].as_str().unwrap())
    };
    Python::attach(|py| {
        let core = module(py);
        for case in cases["replacements"].as_array().unwrap() {
            let call = core.getattr("replace").unwrap().call1((
                kind,
                PyBytes::new(py, &state(case["from"].as_str().unwrap())),
                PyBytes::new(py, case["content"].as_str().unwrap().as_bytes()),
                case["client"].as_u64().unwrap(),
            ));
            match call {
                Ok(update) => {
                    let update: Vec<u8> = update.extract().unwrap();
                    assert_eq!(
                        update,
                        unhex(case["update"].as_str().unwrap()),
                        "{}",
                        case["name"]
                    );
                }
                Err(error) => {
                    let problem = error
                        .value(py)
                        .getattr("args")
                        .unwrap()
                        .get_item(0)
                        .unwrap();
                    assert_eq!(as_json(&problem), case["problem"], "{}", case["name"]);
                }
            }
        }
        for case in cases["diffs"].as_array().unwrap() {
            let call = core.getattr("diff").unwrap().call1((
                kind,
                PyBytes::new(py, case["a"].as_str().unwrap().as_bytes()),
                PyBytes::new(py, case["b"].as_str().unwrap().as_bytes()),
            ));
            match call {
                Ok(changes) => {
                    let changes: Vec<u8> = changes.extract().unwrap();
                    assert_eq!(changes, case["changes"].as_str().unwrap().as_bytes());
                }
                Err(error) => {
                    let problem = error
                        .value(py)
                        .getattr("args")
                        .unwrap()
                        .get_item(0)
                        .unwrap();
                    assert_eq!(as_json(&problem), case["problem"], "{}", case["name"]);
                }
            }
        }
    });
}

#[test]
fn the_expression_functions_give_the_shared_results_fr_expr_001() {
    use crate::shared_expr;
    Python::attach(|py| {
        let core = module(py);
        let parsed: String = core
            .getattr("parse_expression")
            .unwrap()
            .call1(("=SUM(A1:A3)*2",))
            .unwrap()
            .extract()
            .unwrap();
        assert_eq!(parsed, shared_expr::parse_expression("=SUM(A1:A3)*2"));
        let schema =
            r#"{"datasets":[{"name":"Sales","columns":[{"name":"Amount","type":"integer"}]}]}"#;
        let checked: String = core
            .getattr("check_expression")
            .unwrap()
            .call1(("[Amout]", schema, "row", "Sales"))
            .unwrap()
            .extract()
            .unwrap();
        assert_eq!(
            checked,
            shared_expr::check_expression("[Amout]", schema, "row", Some("Sales")).unwrap()
        );
        let owner_less: String = core
            .getattr("check_expression")
            .unwrap()
            .call1(("1", "{}", "cell"))
            .unwrap()
            .extract()
            .unwrap();
        assert!(owner_less.contains("\"type\":\"integer\""));
        let refused = core
            .getattr("check_expression")
            .unwrap()
            .call1(("1", "{", "row"))
            .unwrap_err();
        assert!(refused.to_string().contains("invalid_schema"), "{refused}");
        let signatures: String = core
            .getattr("function_signatures")
            .unwrap()
            .call0()
            .unwrap()
            .extract()
            .unwrap();
        assert_eq!(signatures, shared_expr::function_signatures());
    });
}
