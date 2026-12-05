// SPDX-License-Identifier: AGPL-3.0-or-later
//! The native side of the expression parity test (WP-M2-05, acceptance criterion 4). It runs the
//! shared expression functions on the whole conformance corpus (`tests/conformance/expression/`:
//! the grammar examples, the typing cases and the reference suite of spike S3), records the JSON
//! text each gives, and checks that the committed fixture is exactly that. The Python and
//! WebAssembly tests replay the corpus through their binding and must give the same text,
//! character for character (`FR-EXPR-001`, `FR-EXPR-009`).
//!
//! `DL_UPDATE_FIXTURES=1 cargo test -p dl-py` rewrites the fixture.

use std::path::PathBuf;

use serde_json::{Map, Value};

use crate::shared_expr::{check_expression, function_signatures, parse_expression};

const FIXTURE: &str = "tests/fixtures/expression_parity.json";
const GRAMMAR: &str = include_str!("../../../tests/conformance/expression/grammar.json");
const TYPING: &str = include_str!("../../../tests/conformance/expression/typing.json");
const REFERENCE: &str = include_str!("../../../tests/conformance/expression/reference.json");

fn load(text: &str) -> Value {
    serde_json::from_str(text).unwrap()
}

fn items<'a>(value: &'a Value, key: &str) -> &'a Vec<Value> {
    value[key].as_array().unwrap()
}

fn owner_of(case: &Value) -> Option<&str> {
    case["owner"].as_str()
}

/// What native Rust gives for every case of the corpus: the parse of each grammar example and of
/// each reference expression, the check of each typing and reference case, the signatures.
fn results() -> Value {
    let (grammar, typing, reference) = (load(GRAMMAR), load(TYPING), load(REFERENCE));
    let mut parsed = Map::new();
    for case in items(&grammar, "trees")
        .iter()
        .chain(items(&grammar, "errors"))
    {
        let text = case["text"].as_str().unwrap();
        parsed.insert(
            case["id"].as_str().unwrap().to_owned(),
            Value::String(parse_expression(text)),
        );
    }
    for case in items(&reference, "cases") {
        let text = case["expression"].as_str().unwrap();
        parsed.insert(
            case["id"].as_str().unwrap().to_owned(),
            Value::String(parse_expression(text)),
        );
    }
    let mut checked = Map::new();
    let typing_schema = serde_json::to_string(&typing["schema"]).unwrap();
    for case in items(&typing, "cases") {
        let result = check_expression(
            case["text"].as_str().unwrap(),
            &typing_schema,
            case["context"].as_str().unwrap(),
            owner_of(case),
        )
        .unwrap();
        checked.insert(
            case["id"].as_str().unwrap().to_owned(),
            Value::String(result),
        );
    }
    let reference_schema = serde_json::to_string(&reference["schema"]).unwrap();
    for case in items(&reference, "cases") {
        let owner = (case["context"] == "row").then(|| case["dataset"].as_str().unwrap());
        let result = check_expression(
            case["expression"].as_str().unwrap(),
            &reference_schema,
            case["context"].as_str().unwrap(),
            owner,
        )
        .unwrap();
        checked.insert(
            case["id"].as_str().unwrap().to_owned(),
            Value::String(result),
        );
    }
    let mut out = Map::new();
    out.insert("parse".to_owned(), Value::Object(parsed));
    out.insert("check".to_owned(), Value::Object(checked));
    out.insert(
        "signatures".to_owned(),
        Value::String(function_signatures()),
    );
    Value::Object(out)
}

#[test]
fn native_results_are_the_committed_fixture_fr_expr_001() {
    let path = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join(FIXTURE);
    let generated = serde_json::to_string_pretty(&results()).unwrap() + "\n";
    if std::env::var_os("DL_UPDATE_FIXTURES").is_some() {
        std::fs::write(&path, &generated).unwrap();
    }
    let committed = std::fs::read_to_string(&path).unwrap();
    assert!(
        committed == generated,
        "{FIXTURE} differs from the native results; regenerate it with DL_UPDATE_FIXTURES=1"
    );
}

#[test]
fn the_fixture_covers_the_whole_corpus_fr_expr_001() {
    let results = results();
    assert!(results["parse"].as_object().unwrap().len() >= 380);
    assert!(results["check"].as_object().unwrap().len() >= 480);
    assert!(results["signatures"].as_str().unwrap().len() > 50_000);
}

#[test]
fn a_refused_call_has_a_code_fr_expr_009() {
    assert_eq!(
        check_expression("1", "{", "row", None),
        Err("invalid_schema")
    );
    assert_eq!(
        check_expression("1", "{\"datasets\":[{\"name\":\"S\"}]}", "row", None),
        Err("invalid_schema")
    );
    assert_eq!(
        check_expression("1", "{\"datasets\":3}", "row", None),
        Err("invalid_schema")
    );
    assert_eq!(
        check_expression(
            "1",
            "{\"measures\":[{\"name\":\"M\",\"type\":\"nope\"}]}",
            "row",
            None
        ),
        Err("invalid_schema")
    );
    assert_eq!(
        check_expression("1", "{}", "measure", None),
        Err("unknown_context")
    );
    let empty = check_expression("1+", "{}", "row", None).unwrap();
    let empty: Value = serde_json::from_str(&empty).unwrap();
    assert_eq!(empty["type"], Value::Null);
    assert_eq!(empty["diagnostics"][0]["code"], "unexpected_end");
    let named = check_expression(
        "Rate*2",
        "{\"names\":[{\"name\":\"Rate\",\"type\":\"number\"}]}",
        "row",
        None,
    )
    .unwrap();
    assert!(named.contains("\"type\":\"number\""), "{named}");
}

#[test]
fn a_tree_is_written_with_its_spans_and_its_kinds_fr_expr_001() {
    let every_kind = parse_expression(
        "IF(A1:B2#,Sheet2!$A$1,{1,\"a\";TRUE,-2},Orders[@Amount],Sales[Amount]%,-[x],Rate,(1)+2*3,)",
    );
    let tree: Value = serde_json::from_str(&every_kind).unwrap();
    assert_eq!(tree["ok"], true);
    for kind in [
        "call",
        "reference",
        "array",
        "table",
        "column",
        "percent",
        "unary",
        "name",
        "group",
        "chain",
        "number",
        "text",
        "boolean",
        "omitted",
    ] {
        assert!(
            every_kind.contains(&format!("\"kind\":\"{kind}\"")),
            "{kind}"
        );
    }
    let columns = parse_expression("A:C+1:2+Sheet2!A1:B2");
    for kind in ["columns", "rows", "range"] {
        assert!(columns.contains(&format!("\"kind\":\"{kind}\"")), "{kind}");
    }
}
