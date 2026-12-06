// SPDX-License-Identifier: AGPL-3.0-or-later
//! Shared by the integration tests: the conformance corpus under `tests/conformance/expression/`
//! and the reading of its schema.

#![allow(dead_code)]

use dl_expr::{ColumnSchema, Context, DatasetSchema, MeasureSchema, NameSchema, Schema, Type};
use std::sync::mpsc;
use std::thread;
use std::time::Duration;

use serde_json::Value;

pub const GRAMMAR: &str = include_str!("../../../../tests/conformance/expression/grammar.json");
pub const TYPING: &str = include_str!("../../../../tests/conformance/expression/typing.json");
pub const REFERENCE: &str = include_str!("../../../../tests/conformance/expression/reference.json");
pub const SPECIFICATION: &str = include_str!("../../../../docs/05-api/expression-language.md");

pub fn load(text: &str) -> Value {
    serde_json::from_str(text).unwrap_or_else(|error| panic!("the corpus is valid JSON: {error}"))
}

pub fn text<'a>(value: &'a Value, key: &str) -> &'a str {
    value[key]
        .as_str()
        .unwrap_or_else(|| panic!("no string {key} in {value}"))
}

pub fn ty(name: &str) -> Type {
    Type::from_name(name).unwrap_or_else(|| panic!("unknown type {name}"))
}

pub fn array<'a>(value: &'a Value, key: &str) -> &'a Vec<Value> {
    value[key]
        .as_array()
        .unwrap_or_else(|| panic!("no array {key}"))
}

/// The schema of the corpus; the owner dataset is set by the caller.
pub fn schema(corpus: &Value, owner: Option<&str>) -> Schema {
    let schema = &corpus["schema"];
    Schema {
        datasets: array(schema, "datasets")
            .iter()
            .map(|dataset| DatasetSchema {
                name: text(dataset, "name").to_owned(),
                columns: array(dataset, "columns")
                    .iter()
                    .map(|column| ColumnSchema {
                        name: text(column, "name").to_owned(),
                        ty: ty(text(column, "type")),
                    })
                    .collect(),
            })
            .collect(),
        measures: array(schema, "measures")
            .iter()
            .map(|measure| MeasureSchema {
                name: text(measure, "name").to_owned(),
                ty: ty(text(measure, "type")),
            })
            .collect(),
        names: array(schema, "names")
            .iter()
            .map(|name| NameSchema {
                name: text(name, "name").to_owned(),
                ty: ty(text(name, "type")),
            })
            .collect(),
        owner: owner.map(str::to_owned),
    }
}

pub fn context(name: &str) -> Context {
    match name {
        "cell" => Context::Cell,
        "row" => Context::Row,
        "aggregate" => Context::Aggregate,
        other => panic!("unknown context {other}"),
    }
}

/// Runs `work` and fails when it does not return within five seconds: a hang is a failure, not a
/// test that never ends.
pub fn watchdog<T: Send + 'static>(work: impl FnOnce() -> T + Send + 'static) -> T {
    let (sender, receiver) = mpsc::channel();
    thread::spawn(move || {
        let _ = sender.send(work());
    });
    receiver
        .recv_timeout(Duration::from_secs(5))
        .unwrap_or_else(|error| panic!("no answer within five seconds: {error}"))
}

/// `parse`, under the watchdog.
pub fn parse_bounded(text: &str) -> Result<dl_expr::Parsed, dl_expr::Diagnostic> {
    let owned = text.to_owned();
    watchdog(move || dl_expr::parse(&owned))
}
