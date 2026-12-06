// SPDX-License-Identifier: AGPL-3.0-or-later
//! DataLab expression language: the lexer, the parser, the types and the type checker, and the
//! signature table of the function library. One implementation for the browser and the server
//! (`FR-EXPR-001`); the evaluators and the SQL compiler build on it (WP-M2-06 and -07).
//!
//! The crate has no clock, file or network access, and builds for native and `wasm32`.

mod check;
mod compile;
mod compile_text;
mod error;
mod format;
mod functions;
pub mod fuzz;
mod lexer;
mod parser;
mod pattern;
mod schema;
mod suggest;
mod syntax;
mod types;

pub use check::{Checked, MAX_CALCULATE_DEPTH, check};
pub use compile::{Compiled, MAX_CALL_ARGS, MAX_PLAN_DEPTH, MAX_PLAN_NODES, PlanExpr, compile};
pub use error::{Code, Diagnostic, Span};
pub use functions::{
    ArgType, Arity, Availability, Function, Kind, Param, ResultRule, Select, broken_lines,
    function, functions,
};
pub use parser::{MAX_LEN, MAX_NEST, Parsed, parse};
pub use schema::{ColumnSchema, Context, DatasetSchema, MeasureSchema, NameSchema, Schema};
pub use suggest::closest;
pub use syntax::{
    BinaryOp, CellPart, Line, Name, Node, NodeKind, Reference, TableRef, Target, UnaryOp,
    column_letters,
};
pub use types::Type;
