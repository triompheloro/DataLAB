// SPDX-License-Identifier: AGPL-3.0-or-later
//! The expression functions both bindings expose, in plain Rust: the Python extension (this
//! crate) and the WebAssembly build (`packages/core-wasm/crate`, which includes this file). One
//! implementation, so that parsing, type checking and the signature table give the same JSON
//! text in every runtime (`FR-EXPR-001`, `FR-EXPR-009`). It adds no behaviour to `dl-expr`: it
//! reads the schema from JSON and writes the results as JSON, whose keys are sorted.
//!
//! The functions and their JSON shapes are listed in `crates/dl-expr/README.md`.

use dl_expr::{
    ArgType, Availability, BinaryOp, Checked, Context, Diagnostic, Function, Kind, Node, NodeKind,
    ResultRule, Schema, Select, Target, Type, UnaryOp, check, functions, parse,
};
use serde_json::{Map, Value, json};

/// Why a call is refused before the expression is looked at: a stable code.
pub type Refusal = &'static str;

fn span(span: dl_expr::Span) -> Value {
    json!([span.start, span.end])
}

pub fn diagnostic(diagnostic: &Diagnostic) -> Value {
    let params: Map<String, Value> = diagnostic
        .params
        .iter()
        .map(|(key, value)| ((*key).to_owned(), Value::String(value.clone())))
        .collect();
    json!({
        "code": diagnostic.code.as_str(),
        "start": diagnostic.span.start,
        "end": diagnostic.span.end,
        "params": params,
        "message": diagnostic.to_string(),
    })
}

fn name(name: &dl_expr::Name) -> Value {
    json!({ "text": name.text, "span": span(name.span) })
}

fn cell(cell: dl_expr::CellPart) -> Value {
    json!({
        "column": cell.column,
        "column_absolute": cell.column_absolute,
        "row": cell.row,
        "row_absolute": cell.row_absolute,
    })
}

fn line(line: dl_expr::Line) -> Value {
    json!({ "index": line.index, "absolute": line.absolute })
}

fn target(target: Target) -> Value {
    match target {
        Target::Cell(a) => json!({ "kind": "cell", "cell": cell(a) }),
        Target::Range(a, b) => json!({ "kind": "range", "from": cell(a), "to": cell(b) }),
        Target::Columns(a, b) => json!({ "kind": "columns", "from": line(a), "to": line(b) }),
        Target::Rows(a, b) => json!({ "kind": "rows", "from": line(a), "to": line(b) }),
    }
}

fn operator(op: BinaryOp) -> &'static str {
    op.symbol()
}

/// A syntax node as JSON: its kind, its span in characters and what the kind carries.
fn node(node: &Node) -> Value {
    let mut out = Map::new();
    out.insert("span".to_owned(), span(node.span));
    let mut put = |key: &str, value: Value| {
        out.insert(key.to_owned(), value);
    };
    match &node.kind {
        NodeKind::Number { value, text } => {
            put("kind", json!("number"));
            put("text", json!(text));
            put(
                "value",
                serde_json::Number::from_f64(*value).map_or(Value::Null, Value::Number),
            );
        }
        NodeKind::Text(text) => {
            put("kind", json!("text"));
            put("value", json!(text));
        }
        NodeKind::Boolean(value) => {
            put("kind", json!("boolean"));
            put("value", json!(value));
        }
        NodeKind::Omitted => put("kind", json!("omitted")),
        NodeKind::Array(rows) => {
            put("kind", json!("array"));
            put(
                "rows",
                Value::Array(
                    rows.iter()
                        .map(|row| Value::Array(row.iter().map(self::node).collect()))
                        .collect(),
                ),
            );
        }
        NodeKind::Call {
            name,
            name_span,
            args,
        } => {
            put("kind", json!("call"));
            put("name", json!(name));
            put("name_span", span(*name_span));
            put("args", Value::Array(args.iter().map(self::node).collect()));
        }
        NodeKind::Column { dataset, field } => {
            put("kind", json!("column"));
            put("dataset", dataset.as_ref().map_or(Value::Null, self::name));
            put("field", self::name(field));
        }
        NodeKind::Table(table) => {
            put("kind", json!("table"));
            put("table", self::name(&table.table));
            put("special", json!(table.special));
            put("this_row", json!(table.this_row));
            put("field", json!(table.field));
        }
        NodeKind::Name(text) => {
            put("kind", json!("name"));
            put("name", json!(text));
        }
        NodeKind::Reference(reference) => {
            put("kind", json!("reference"));
            put(
                "sheet",
                reference.sheet.as_ref().map_or(Value::Null, self::name),
            );
            put("target", target(reference.target));
            put("spill", json!(reference.spill));
        }
        NodeKind::Unary { op, operand } => {
            put("kind", json!("unary"));
            put("op", json!(if *op == UnaryOp::Neg { "-" } else { "+" }));
            put("operand", self::node(operand));
        }
        NodeKind::Percent { operand, count } => {
            put("kind", json!("percent"));
            put("operand", self::node(operand));
            put("count", json!(count));
        }
        NodeKind::Chain { first, rest } => {
            put("kind", json!("chain"));
            put("first", self::node(first));
            put(
                "rest",
                Value::Array(rest.iter().map(|(op, operand)| json!({ "op": operator(*op), "operand": self::node(operand) })).collect()),
            );
        }
        NodeKind::Group(inner) => {
            put("kind", json!("group"));
            put("inner", self::node(inner));
        }
    }
    Value::Object(out)
}

pub fn text(value: &Value) -> String {
    // Writing a `Value` cannot fail: the keys are strings and the numbers are finite.
    serde_json::to_string(value).unwrap_or_default()
}

/// Parses an expression. The result is JSON text: `{"ok":true,"has_equals":…,"canonical":…,
/// "tree":…}`, or `{"ok":false,"error":{code,start,end,params,message}}` for the first error.
#[must_use]
pub fn parse_expression(expression: &str) -> String {
    text(&match parse(expression) {
        Ok(parsed) => json!({
            "ok": true,
            "has_equals": parsed.has_equals(),
            "canonical": parsed.canonical(),
            "sexp": parsed.tree().to_sexp(),
            "tree": node(parsed.tree()),
        }),
        Err(error) => json!({ "ok": false, "error": diagnostic(&error) }),
    })
}

fn read_type(value: &Value) -> Option<Type> {
    Type::from_name(value.as_str()?)
}

pub fn read_schema(schema: &str, owner: Option<&str>) -> Option<Schema> {
    let value: Value = serde_json::from_str(schema).ok()?;
    let list = |key: &str| {
        value
            .get(key)
            .map_or(Some(Vec::new()), |v| v.as_array().cloned())
    };
    let named = |item: &Value| {
        Some((
            item.get("name")?.as_str()?.to_owned(),
            read_type(item.get("type")?)?,
        ))
    };
    let mut datasets = Vec::new();
    for dataset in list("datasets")? {
        let mut columns = Vec::new();
        for column in dataset.get("columns")?.as_array()? {
            let (name, ty) = named(column)?;
            columns.push(dl_expr::ColumnSchema { name, ty });
        }
        datasets.push(dl_expr::DatasetSchema {
            name: dataset.get("name")?.as_str()?.to_owned(),
            columns,
        });
    }
    let mut measures = Vec::new();
    for measure in list("measures")? {
        let (name, ty) = named(&measure)?;
        measures.push(dl_expr::MeasureSchema { name, ty });
    }
    let mut ranges = Vec::new();
    for item in list("names")? {
        let (name, ty) = named(&item)?;
        ranges.push(dl_expr::NameSchema { name, ty });
    }
    // An empty name is no dataset: the browser build passes no owner as an empty string.
    let owner = owner.filter(|name| !name.is_empty()).map(str::to_owned);
    Some(Schema {
        datasets,
        measures,
        names: ranges,
        owner,
    })
}

/// Type checks an expression against a schema, in a context (`cell`, `row` or `aggregate`).
///
/// `schema` is JSON text: `{"datasets":[{"name":…,"columns":[{"name":…,"type":…}]}],
/// "measures":[{"name":…,"type":…}],"names":[{"name":…,"type":…}]}`, and `owner` the dataset
/// that owns the expression. The result is JSON text: `{"type":…,"diagnostics":[…]}`, the type
/// being null when the expression does not parse (its error is then the one diagnostic).
///
/// # Errors
/// `invalid_schema` when the schema is not what is described above; `unknown_context`.
pub fn check_expression(
    expression: &str,
    schema: &str,
    context: &str,
    owner: Option<&str>,
) -> Result<String, Refusal> {
    let context = Context::from_name(context).ok_or("unknown_context")?;
    let schema = read_schema(schema, owner).ok_or("invalid_schema")?;
    let result = match parse(expression) {
        Ok(parsed) => {
            let Checked { ty, diagnostics } = check(&parsed, &schema, context);
            json!({ "type": ty.as_str(), "diagnostics": diagnostics.iter().map(diagnostic).collect::<Vec<_>>() })
        }
        Err(error) => json!({ "type": null, "diagnostics": [diagnostic(&error)] }),
    };
    Ok(text(&result))
}

fn select(select: &Select) -> Value {
    match select {
        Select::All => json!("all"),
        Select::FromSecond => json!("from_second"),
        Select::Odd => json!("odd"),
        Select::Switch => json!("switch"),
        Select::These(list) => json!(list),
    }
}

fn result_rule(rule: &ResultRule) -> Value {
    match rule {
        ResultRule::Fixed(ty) => json!({ "rule": "fixed", "type": ty.as_str() }),
        ResultRule::Numeric(at) => json!({ "rule": "numeric", "argument": at }),
        ResultRule::DateOf(at) => json!({ "rule": "date_of", "argument": at }),
        ResultRule::Same(at) => json!({ "rule": "same", "argument": at }),
        ResultRule::Widest(chosen) => json!({ "rule": "widest", "select": select(chosen) }),
        ResultRule::Common(chosen) => json!({ "rule": "common", "select": select(chosen) }),
    }
}

fn signature(function: &Function) -> Value {
    let arity = function.arity();
    json!({
        "name": function.name,
        "params": function.params.iter().map(|p| json!({
            "name": p.name,
            "type": ArgType::as_str(p.ty),
            "optional": p.optional,
        })).collect::<Vec<_>>(),
        "group": function.group.map(|(start, len)| json!([start, len])),
        "arity": json!({ "min": arity.min, "max": arity.max, "step": arity.step, "slack": arity.slack }),
        "result": result_rule(&function.result),
        "availability": match function.availability {
            Availability::All => "all",
            Availability::Sheets => "sheets",
            Availability::Datasets => "datasets",
        },
        "aggregates": function.aggregates,
        "kind": match function.kind {
            Kind::Plain => "plain",
            Kind::Calculate => "calculate",
            Kind::Modifier => "modifier",
            Kind::Window => "window",
            Kind::Lookup => "lookup",
            Kind::Related => "related",
        },
    })
}

/// The signature table of the function library, as JSON text: an array sorted as the table is.
#[must_use]
pub fn function_signatures() -> String {
    text(&Value::Array(functions().iter().map(signature).collect()))
}
