// SPDX-License-Identifier: AGPL-3.0-or-later
//! What an expression is checked against: the columns and types of the datasets, the measures,
//! the names, and the context the expression is written in.

use crate::types::Type;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ColumnSchema {
    pub name: String,
    pub ty: Type,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct DatasetSchema {
    pub name: String,
    pub columns: Vec<ColumnSchema>,
}

/// A measure of the model, with the type of its result.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct MeasureSchema {
    pub name: String,
    pub ty: Type,
}

/// A named range of a workbook or a recipe parameter, with its type.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct NameSchema {
    pub name: String,
    pub ty: Type,
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Schema {
    pub datasets: Vec<DatasetSchema>,
    pub measures: Vec<MeasureSchema>,
    pub names: Vec<NameSchema>,
    /// The dataset that owns the expression: what `[Column]` refers to in a row expression.
    pub owner: Option<String>,
}

/// Where the expression is evaluated (expression-language.md, "Where expressions are used").
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Context {
    /// A sheet cell: syntax and names are checked, value types are dynamic.
    Cell,
    /// A calculated column, a filter, a row-level security rule: one value per row.
    Row,
    /// A measure, a visual value: one value per group.
    Aggregate,
}

impl Context {
    #[must_use]
    pub fn from_name(name: &str) -> Option<Context> {
        match name {
            "cell" => Some(Context::Cell),
            "row" => Some(Context::Row),
            "aggregate" => Some(Context::Aggregate),
            _ => None,
        }
    }
}
