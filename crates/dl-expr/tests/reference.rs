// SPDX-License-Identifier: AGPL-3.0-or-later
//! The reference suite of spike S3 (200 expressions) as the starting conformance corpus of
//! parsing and typing (WP-M2-05, scope): every expression parses, every valid one is accepted in
//! its context and the rejections of the suite are rejected with the expected code. The values the
//! suite expects belong to the evaluation (WP-M2-06 and -07), not to this crate.

mod common;

use common::{REFERENCE, array, context, load, schema, text};
use dl_expr::{check, parse};

#[test]
fn every_expression_of_the_s3_suite_parses_fr_expr_001() {
    let corpus = load(REFERENCE);
    let cases = array(&corpus, "cases");
    assert_eq!(cases.len(), 200);
    for case in cases {
        let source = text(case, "expression");
        let id = text(case, "id");
        match parse(source) {
            Ok(_) => {}
            // The suite has one malformed expression, on purpose (E-006).
            Err(error) => assert_eq!(id, "E-006", "{id}: {source}: {error}"),
        }
    }
}

#[test]
fn the_s3_suite_is_typed_as_the_specification_says_fr_expr_001_fr_expr_009() {
    let corpus = load(REFERENCE);
    let mut accepted = 0;
    let mut rejected = 0;
    let mut deferred = Vec::new();
    for case in array(&corpus, "cases") {
        let id = text(case, "id");
        let source = text(case, "expression");
        let expect = &case["expect"];
        if expect.get("deferred").is_some() {
            deferred.push(id.to_owned());
            continue;
        }
        let owner = (text(case, "context") == "row").then(|| text(case, "dataset"));
        let schema = schema(&corpus, owner);
        let found = match parse(source) {
            Err(error) => vec![error.code.as_str().to_owned()],
            Ok(parsed) => check(&parsed, &schema, context(text(case, "context")))
                .diagnostics
                .iter()
                .map(|d| d.code.as_str().to_owned())
                .collect(),
        };
        if expect == "ok" {
            assert!(found.is_empty(), "{id}: {source}: {found:?}");
            accepted += 1;
        } else {
            assert_eq!(
                found.first().map(String::as_str),
                expect["code"].as_str(),
                "{id}: {source}: {found:?}"
            );
            rejected += 1;
        }
    }
    assert_eq!(accepted, 180);
    assert_eq!(rejected, 15);
    assert_eq!(deferred.len(), 5, "{deferred:?}");
}

#[test]
fn the_cases_left_to_later_work_packages_are_listed_with_their_reason_fr_expr_009() {
    let corpus = load(REFERENCE);
    for case in array(&corpus, "cases") {
        if let Some(reason) = case["expect"]["deferred"].as_str() {
            assert!(reason.contains("M3"), "{}: {reason}", text(case, "id"));
        }
    }
}
