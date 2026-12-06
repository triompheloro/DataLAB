// SPDX-License-Identifier: AGPL-3.0-or-later
//! The fuzz target on the parser and the checker (test-strategy.md, "Fuzz"): the bytes are an
//! expression text, which is parsed and, when it parses, checked in the three contexts against a
//! small schema, and compiled to a plan in the row context. It returns whether the text was accepted, and must never panic, hang or grow
//! without bound. `tests/fuzz.rs` runs it on the corpus and on generated input.

use crate::check::check;
use crate::compile::{MAX_PLAN_DEPTH, MAX_PLAN_NODES, compile};
use crate::parser::parse;
use crate::schema::{ColumnSchema, Context, DatasetSchema, MeasureSchema, NameSchema, Schema};
use crate::types::Type;

fn schema() -> Schema {
    let column = |name: &str, ty| ColumnSchema {
        name: name.to_owned(),
        ty,
    };
    Schema {
        datasets: vec![DatasetSchema {
            name: "Sales".to_owned(),
            columns: vec![
                column("Amount", Type::Integer),
                column("Region", Type::Text),
                column("Date", Type::Date),
            ],
        }],
        measures: vec![MeasureSchema {
            name: "Total".to_owned(),
            ty: Type::Integer,
        }],
        names: vec![NameSchema {
            name: "Rate".to_owned(),
            ty: Type::Number,
        }],
        owner: Some("Sales".to_owned()),
    }
}

/// Parses and checks `data` as an expression; whether it parsed.
///
/// # Panics
/// When an invariant of the language breaks, which is what the fuzzer looks for: a tree whose
/// printed form does not parse back to the same tree, or an error whose span is outside the text.
#[must_use]
pub fn parse_and_check(data: &[u8]) -> bool {
    let Ok(text) = std::str::from_utf8(data) else {
        return false;
    };
    let Ok(parsed) = parse(text) else {
        return false;
    };
    let schema = schema();
    let length = parsed.len();
    // A printed tree parses to the same tree: a break is a finding, reported by a panic.
    let again = parse(&parsed.canonical()).map(|p| p.tree().to_sexp());
    assert_eq!(again.ok(), Some(parsed.tree().to_sexp()));
    for context in [Context::Cell, Context::Row, Context::Aggregate] {
        for diagnostic in check(&parsed, &schema, context).diagnostics {
            assert!(
                diagnostic.span.start <= diagnostic.span.end && diagnostic.span.end <= length,
                "span {:?} outside a text of {length} characters",
                diagnostic.span
            );
        }
    }
    // What compiles is what the checker accepted, and is bounded.
    if let Ok(done) = compile(&parsed, &schema, Context::Row) {
        assert_eq!(check(&parsed, &schema, Context::Row).diagnostics, vec![]);
        assert!(done.expr.size() <= MAX_PLAN_NODES && done.expr.depth() <= MAX_PLAN_DEPTH);
    }
    true
}
