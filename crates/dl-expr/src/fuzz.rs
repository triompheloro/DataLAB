// SPDX-License-Identifier: AGPL-3.0-or-later
//! The fuzz target on the parser and the checker (test-strategy.md, "Fuzz"): the bytes are an
//! expression text, which is parsed and, when it parses, checked in the three contexts against a
//! small schema. It returns whether the text was accepted, and must never panic, hang or grow
//! without bound. `tests/fuzz.rs` runs it on the corpus and on generated input.

use crate::check::check;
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
#[must_use]
pub fn parse_and_check(data: &[u8]) -> bool {
    let Ok(text) = std::str::from_utf8(data) else {
        return false;
    };
    let Ok(parsed) = parse(text) else {
        return false;
    };
    let schema = schema();
    for context in [Context::Cell, Context::Row, Context::Aggregate] {
        let checked = check(&parsed, &schema, context);
        let length = parsed.len();
        for diagnostic in &checked.diagnostics {
            if diagnostic.span.end > length || diagnostic.span.start > diagnostic.span.end {
                return false;
            }
        }
        // A printed tree parses to the same tree.
        let again = parse(&parsed.canonical());
        if again.map(|p| p.tree().to_sexp()).ok() != Some(parsed.tree().to_sexp()) {
            return false;
        }
    }
    true
}
