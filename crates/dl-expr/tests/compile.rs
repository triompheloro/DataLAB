// SPDX-License-Identifier: AGPL-3.0-or-later
//! The relational compiler of the row context (WP-M2-06, `FR-EXPR-006`): what compiles, what is
//! refused and why, and that a type error found by the checker never reaches it. The values the
//! plans give are the business of `services/query/tests` (the oracle tests over `DuckDB`).

mod common;

use common::{TYPING, array, context, load, schema, text, ty};
use dl_expr::{
    Code, Context, MAX_PLAN_DEPTH, MAX_PLAN_NODES, PlanExpr, Type, check, compile, parse,
};

fn plan_of(source: &str) -> Result<dl_expr::Compiled, Vec<dl_expr::Diagnostic>> {
    let corpus = load(TYPING);
    let parsed = parse(source).unwrap_or_else(|error| panic!("{source}: {error}"));
    compile(&parsed, &schema(&corpus, Some("Sales")), Context::Row)
}

fn op(expr: &PlanExpr) -> &'static str {
    match expr {
        PlanExpr::Call { op, .. } => op,
        _ => "",
    }
}

fn args(expr: &PlanExpr) -> &[PlanExpr] {
    match expr {
        PlanExpr::Call { args, .. } => args,
        _ => &[],
    }
}

fn codes(result: Result<dl_expr::Compiled, Vec<dl_expr::Diagnostic>>) -> Vec<Code> {
    result
        .err()
        .unwrap_or_default()
        .iter()
        .map(|d| d.code)
        .collect()
}

#[test]
fn every_valid_row_expression_compiles_to_its_checked_type_or_is_refused_by_name_fr_expr_006() {
    let corpus = load(TYPING);
    let (mut compiled, mut refused) = (0, 0);
    for case in array(&corpus, "cases") {
        let (Some(expected), "row") = (case["type"].as_str(), text(case, "context")) else {
            continue;
        };
        let source = text(case, "text");
        let parsed = parse(source).unwrap();
        let owner = case["owner"].as_str();
        match compile(&parsed, &schema(&corpus, owner), context("row")) {
            Ok(done) => {
                assert_eq!(done.ty, ty(expected), "{source}");
                assert!(done.expr.size() <= MAX_PLAN_NODES && done.expr.depth() <= MAX_PLAN_DEPTH);
                compiled += 1;
            }
            Err(list) => {
                assert_eq!(list.len(), 1, "{source}");
                assert_eq!(list[0].code, Code::NotCompiled, "{source}: {:?}", list[0]);
                refused += 1;
            }
        }
    }
    assert!(
        compiled >= 40,
        "only {compiled} compile, {refused} are refused"
    );
}

#[test]
fn an_expression_the_checker_rejects_gives_its_diagnostics_and_no_plan_fr_expr_009() {
    let corpus = load(TYPING);
    let mut rejected = 0;
    for case in array(&corpus, "cases") {
        if case["errors"].is_null() || text(case, "context") != "row" {
            continue;
        }
        let source = text(case, "text");
        let parsed = parse(source).unwrap();
        let owner = case["owner"].as_str();
        let schema = schema(&corpus, owner);
        let checked = check(&parsed, &schema, context("row"));
        if checked.diagnostics.is_empty() {
            continue;
        }
        let result = compile(&parsed, &schema, context("row"));
        assert_eq!(result.err(), Some(checked.diagnostics), "{source}");
        rejected += 1;
    }
    assert!(rejected >= 20, "only {rejected} rejections were looked at");
}

#[test]
fn a_context_other_than_the_row_is_not_compiled_fr_expr_006() {
    let corpus = load(TYPING);
    let parsed = parse("SUM([Amount])").unwrap();
    let result = compile(&parsed, &schema(&corpus, Some("Sales")), Context::Aggregate);
    assert_eq!(codes(result), [Code::NotCompiled]);
    let parsed = parse("1 + 1").unwrap();
    let result = compile(&parsed, &schema(&corpus, Some("Sales")), Context::Cell);
    assert_eq!(codes(result), [Code::NotCompiled]);
}

#[test]
fn the_functions_of_the_other_work_packages_are_refused_by_name_fr_expr_006() {
    for (source, function) in [
        ("TEXT([Amount], \"0\")", "TEXT"),
        ("UPPER([Region])", "UPPER"),
        ("DATE(2024, 1, 1)", "DATE"),
        ("YEAR([OrderDate])", "YEAR"),
        ("TODATE([Region], \"yyyy\")", "TODATE"),
    ] {
        let result = plan_of(source);
        let list = result.err().unwrap_or_else(|| panic!("{source} compiled"));
        assert_eq!(list[0].code, Code::NotCompiled, "{source}");
        assert_eq!(list[0].param("function"), Some(function), "{source}");
    }
    for source in [
        "[OrderDate] + 1",
        "[Price] / [Price]",
        "CEILING([Price])",
        "MROUND([Price], 2)",
    ] {
        assert_eq!(codes(plan_of(source)), [Code::NotCompiled], "{source}");
    }
}

#[test]
fn the_functions_of_the_four_groups_compile_fr_expr_004() {
    // Every function of "Logical", "Information", "Math" (the row ones), "Conversion" and
    // "Current user" of the library; the sheet-only ones are refused by the checker.
    let calls = [
        "IF([Paid], 1, 2)",
        "IFS([Paid], 1, TRUE, 2)",
        "AND([Paid], [Paid])",
        "OR([Paid], FALSE)",
        "NOT([Paid])",
        "XOR([Paid], [Paid])",
        "SWITCH([Amount], 1, \"a\", \"b\")",
        "IFERROR([Amount] / 0, 1)",
        "IFNA(NA(), 1)",
        "COALESCE([Amount], 0)",
        "TRUE()",
        "FALSE()",
        "ISBLANK([Amount])",
        "ISNUMBER([Amount])",
        "ISTEXT([Region])",
        "ISLOGICAL([Paid])",
        "ISDATE([OrderDate])",
        "ISERROR([Amount])",
        "ISNA([Amount])",
        "ISEVEN([Amount])",
        "ISODD([Amount])",
        "NA()",
        "TYPE([Amount])",
        "ABS([Amount])",
        "SIGN([Amount])",
        "SQRT([Amount])",
        "POWER([Amount], 2)",
        "EXP([Amount])",
        "LN([Amount])",
        "LOG([Amount])",
        "LOG([Amount], 2)",
        "LOG10([Amount])",
        "MOD([Amount], 3)",
        "QUOTIENT([Amount], 3)",
        "DIVIDE([Amount], 3)",
        "DIVIDE([Amount], 3, 0)",
        "INT([Amount])",
        "TRUNC([Rate])",
        "TRUNC([Rate], 1)",
        "ROUND([Rate], 2)",
        "ROUNDUP([Rate], 2)",
        "ROUNDDOWN([Rate], 2)",
        "MROUND([Rate], 2)",
        "CEILING([Rate])",
        "CEILING([Rate], 2)",
        "FLOOR([Rate])",
        "FLOOR([Rate], 2)",
        "EVEN([Rate])",
        "ODD([Rate])",
        "PI()",
        "SIN([Rate])",
        "COS([Rate])",
        "TAN([Rate])",
        "ASIN([Rate])",
        "ACOS([Rate])",
        "ATAN([Rate])",
        "ATAN2([Rate], 1)",
        "DEGREES([Rate])",
        "RADIANS([Rate])",
        "GCD([Amount], 4, 6)",
        "LCM([Amount], 4)",
        "FACT([Amount])",
        "CLAMP([Amount], 1, 5)",
        "TONUMBER([Region])",
        "TOINTEGER([Region])",
        "TOTEXT([Amount])",
        "TODATE([Region])",
        "TODATETIME([Region])",
        "TOBOOLEAN([Region])",
        "VALUE([Region])",
        "NUMBERVALUE([Region])",
        "NUMBERVALUE([Region], \",\", \".\")",
        "DATEVALUE([Region])",
        "USEREMAIL()",
        "USERGROUPS()",
        "USERATTRIBUTE(\"a\")",
        "USERINGROUP(\"g\")",
    ];
    for source in calls {
        let result = plan_of(source);
        assert!(result.is_ok(), "{source}: {:?}", result.err());
    }
}

#[test]
fn a_literal_stays_a_value_and_a_name_stays_a_name_fr_expr_006() {
    // A hostile column name and text reach the plan unchanged: they are data of the tree.
    let corpus = load(TYPING);
    let hostile = "A'; DROP TABLE t; --\"";
    let mut schema = schema(&corpus, Some("Sales"));
    schema.datasets[0].columns.push(dl_expr::ColumnSchema {
        name: hostile.to_owned(),
        ty: Type::Text,
    });
    let source = format!("[{hostile}] = \"it's; DROP TABLE t; --\"");
    let done = compile(&parse(&source).unwrap(), &schema, Context::Row).unwrap();
    let list = args(&done.expr);
    assert_eq!(op(&done.expr), "eq");
    assert_eq!(list[0], PlanExpr::Column(hostile.to_owned()));
    assert_eq!(list[1], PlanExpr::Text("it's; DROP TABLE t; --".to_owned()));
}

#[test]
fn the_shape_of_the_plan_is_the_one_documented_fr_expr_006() {
    // IF without else has an empty else; IFS and SWITCH are flat lists of pairs; comparisons name
    // the type of their operands; the conversions the language implies are written out.
    let done = plan_of("IF([Paid], \"x\")").unwrap();
    assert_eq!(args(&done.expr)[2], PlanExpr::Null);
    let done = plan_of("IFS([Paid], 1, [Paid], 2, TRUE, 3)").unwrap();
    assert_eq!((op(&done.expr), args(&done.expr).len()), ("ifs", 6));
    let done = plan_of("SWITCH([Amount], 1, \"a\", 2, \"b\", \"c\")").unwrap();
    assert_eq!((op(&done.expr), args(&done.expr).len()), ("ifs", 6));
    let done = plan_of("[Amount] = 1").unwrap();
    let PlanExpr::Call { of, .. } = &done.expr else {
        panic!("a call")
    };
    assert_eq!(of.as_deref(), Some("integer"));
    let done = plan_of("[Amount] = \"1\"").unwrap();
    let PlanExpr::Call { of, .. } = &done.expr else {
        panic!("a call")
    };
    assert_eq!(of.as_deref(), Some("integer,text"));
    let done = plan_of("[Amount] / 2").unwrap();
    assert_eq!(done.ty, Type::Number);
    assert_eq!(op(&args(&done.expr)[0]), "convert");
    assert_eq!(args(&done.expr)[1], PlanExpr::Number(2.0));
    // A sign written before a number is part of the number.
    assert_eq!(plan_of("-5").unwrap().expr, PlanExpr::Int(-5));
    assert_eq!(plan_of("-2.5").unwrap().expr, PlanExpr::Number(-2.5));
    assert_eq!(plan_of("50%").unwrap().ty, Type::Number);
}

#[test]
fn an_expression_that_would_cost_too_much_is_refused_fr_expr_006() {
    // SWITCH reads its first argument once per case: a large one, repeated, is a large plan.
    let corpus = load(TYPING);
    let inner = vec!["[Amount]"; 100].join(" + ");
    let cases = (0..120).fold(String::new(), |text, k| text + &format!(", {k}, {k}"));
    let source = format!("SWITCH({inner}{cases})");
    let parsed = parse(&source).unwrap();
    let result = compile(&parsed, &schema(&corpus, Some("Sales")), Context::Row);
    let list = result.err().unwrap_or_else(|| panic!("compiled"));
    assert_eq!(list[0].code, Code::NotCompiled);
    assert_eq!(list[0].param("reason"), Some("too_large"));
    // A call with more arguments than the plan allows.
    let many = vec!["1"; 300].join(", ");
    let result = plan_of(&format!("COALESCE({many})"));
    assert_eq!(
        result.err().unwrap()[0].param("reason"),
        Some("too_many_arguments")
    );
}

#[test]
fn compiling_twice_gives_the_same_plan_fr_expr_006() {
    let source = "IFERROR(ROUND([Rate] * 100, 2) / ([Amount] - 3), -1)";
    assert_eq!(plan_of(source).unwrap(), plan_of(source).unwrap());
}
