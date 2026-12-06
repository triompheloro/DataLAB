// SPDX-License-Identifier: AGPL-3.0-or-later
//! The relational compiler of `dl-expr` as JSON (WP-M2-06, `FR-EXPR-006`): an expression of a
//! row context to the plan expression the query service generates engine expressions from.
//! Python only: the browser evaluates sheet formulas, not dataset plans.
//!
//! The shape of the result is documented in `services/query/datalab_query/planner/README.md`.

use dl_expr::{Context, PlanExpr, compile, parse};
use serde_json::{Value, json};

use crate::shared_expr::{Refusal, diagnostic, read_schema, text};

fn plan(expr: &PlanExpr) -> Value {
    match expr {
        PlanExpr::Null => json!({ "kind": "literal", "value": null }),
        PlanExpr::Bool(value) => json!({ "kind": "literal", "value": value }),
        PlanExpr::Int(value) => json!({ "kind": "literal", "value": value }),
        // The lexer refuses a number that is not finite, so the conversion cannot fail.
        PlanExpr::Number(value) => json!({
            "kind": "literal",
            "value": serde_json::Number::from_f64(*value).map_or(Value::Null, Value::Number),
        }),
        PlanExpr::Text(value) => json!({ "kind": "literal", "value": value }),
        PlanExpr::Column(name) => json!({ "kind": "column", "name": name }),
        PlanExpr::Call {
            op, ty, of, args, ..
        } => json!({
            "kind": "call",
            "op": op,
            "type": ty.as_str(),
            "of": of,
            "args": args.iter().map(plan).collect::<Vec<_>>(),
        }),
    }
}

/// Compiles an expression of a calculated column, a filter or a rule, against a schema. The
/// result is JSON text: `{"ok":true,"type":…,"plan":…}`, or `{"ok":false,"diagnostics":[…]}`
/// with the diagnostics of the checker (nothing is compiled then) or one `not_compiled`.
///
/// # Errors
/// `invalid_schema` when the schema is not what `check_expression` describes.
pub fn compile_expression(
    expression: &str,
    schema: &str,
    owner: Option<&str>,
) -> Result<String, Refusal> {
    let schema = read_schema(schema, owner).ok_or("invalid_schema")?;
    let result = match parse(expression) {
        Err(error) => json!({ "ok": false, "diagnostics": [diagnostic(&error)] }),
        Ok(parsed) => match compile(&parsed, &schema, Context::Row) {
            Ok(done) => json!({ "ok": true, "type": done.ty.as_str(), "plan": plan(&done.expr) }),
            Err(list) => json!({
                "ok": false,
                "diagnostics": list.iter().map(diagnostic).collect::<Vec<_>>(),
            }),
        },
    };
    Ok(text(&result))
}

#[cfg(test)]
mod tests {
    use super::compile_expression;
    use serde_json::Value;

    const SCHEMA: &str = r#"{"datasets":[{"name":"T","columns":[{"name":"a","type":"integer"},{"name":"s","type":"text"}]}]}"#;

    fn run(expression: &str) -> Value {
        serde_json::from_str(&compile_expression(expression, SCHEMA, Some("T")).unwrap()).unwrap()
    }

    #[test]
    fn a_checked_expression_is_a_plan_with_sorted_keys_fr_expr_006() {
        let text = compile_expression("[a] + 1", SCHEMA, Some("T")).unwrap();
        assert_eq!(
            text,
            r#"{"ok":true,"plan":{"args":[{"kind":"column","name":"a"},{"kind":"literal","value":1}],"kind":"call","of":null,"op":"add","type":"integer"},"type":"integer"}"#
        );
        let hostile = run(r#"[s] = "'; DROP TABLE t; --""#);
        assert_eq!(
            hostile["plan"]["args"][1],
            serde_json::json!({"kind": "literal", "value": "'; DROP TABLE t; --"})
        );
    }

    #[test]
    fn a_rejected_expression_has_diagnostics_and_no_plan_fr_expr_009() {
        for text in [
            "[a] +",
            "[nope]",
            "IF([a])",
            "[a] + \"x\" + SUM([a])",
            "TEXT([s], \"0\")",
        ] {
            let result = run(text);
            assert_eq!(result["ok"], false, "{text}");
            assert!(result.get("plan").is_none(), "{text}");
            assert!(
                !result["diagnostics"].as_array().unwrap().is_empty(),
                "{text}"
            );
        }
        assert_eq!(
            run("TEXT([s], \"0\")")["diagnostics"][0]["code"],
            "not_compiled"
        );
        assert_eq!(compile_expression("1", "{", None), Err("invalid_schema"));
    }
}
