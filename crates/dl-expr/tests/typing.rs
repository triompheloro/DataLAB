// SPDX-License-Identifier: AGPL-3.0-or-later
//! Acceptance criteria 2 and 3 of WP-M2-05: the type checker accepts and rejects expressions
//! against a schema as the specification says, and every message names the function or column at
//! fault and carries a span; unknown names get a suggestion.

mod common;

use common::{TYPING, array, context, load, schema, text, ty};
use dl_expr::{Checked, Code, Context, Diagnostic, Type, check, parse};
use serde_json::Value;

fn run(case: &Value, corpus: &Value) -> Checked {
    let source = text(case, "text");
    let owner = case["owner"].as_str();
    let parsed =
        parse(source).unwrap_or_else(|error| panic!("{}: {source:?}: {error}", text(case, "id")));
    check(
        &parsed,
        &schema(corpus, owner),
        context(text(case, "context")),
    )
}

fn fields(diagnostic: &Diagnostic) -> String {
    format!(
        "{} {}..{} {:?}",
        diagnostic.code.as_str(),
        diagnostic.span.start,
        diagnostic.span.end,
        diagnostic.params
    )
}

#[test]
fn the_checker_gives_the_type_of_every_valid_expression_fr_expr_001_fr_expr_002() {
    let corpus = load(TYPING);
    let mut checked = 0;
    for case in array(&corpus, "cases") {
        let Some(expected) = case["type"].as_str() else {
            continue;
        };
        let result = run(case, &corpus);
        let id = text(case, "id");
        let source = text(case, "text");
        assert!(
            result.diagnostics.is_empty(),
            "{id}: {source}: {:?}",
            result.diagnostics.iter().map(fields).collect::<Vec<_>>()
        );
        assert_eq!(result.ty, ty(expected), "{id}: {source}");
        checked += 1;
    }
    assert!(checked >= 150, "the corpus lost cases: {checked}");
}

#[test]
fn the_checker_rejects_every_invalid_expression_with_its_position_fr_expr_009() {
    let corpus = load(TYPING);
    let mut checked = 0;
    for case in array(&corpus, "cases") {
        let Some(expected) = case["errors"].as_array() else {
            continue;
        };
        let result = run(case, &corpus);
        let id = text(case, "id");
        let source = text(case, "text");
        let found: Vec<String> = result.diagnostics.iter().map(fields).collect();
        assert_eq!(
            result.diagnostics.len(),
            expected.len(),
            "{id}: {source}: {found:?}"
        );
        for (diagnostic, wanted) in result.diagnostics.iter().zip(expected) {
            let here = format!("{id}: {source}: {found:?}");
            assert_eq!(diagnostic.code.as_str(), text(wanted, "code"), "{here}");
            assert_eq!(
                diagnostic.span.start as u64,
                wanted["start"].as_u64().unwrap(),
                "{here}"
            );
            assert_eq!(
                diagnostic.span.end as u64,
                wanted["end"].as_u64().unwrap(),
                "{here}"
            );
            for (key, value) in wanted.as_object().unwrap() {
                if matches!(key.as_str(), "code" | "start" | "end") {
                    continue;
                }
                assert_eq!(diagnostic.param(key), value.as_str(), "{key}: {here}");
            }
        }
        checked += 1;
    }
    assert!(checked >= 80, "the corpus lost cases: {checked}");
}

#[test]
fn diagnostics_are_sorted_by_position_fr_expr_009() {
    let corpus = load(TYPING);
    let parsed = parse("[Zzz]+YEAR([Quantity])+NOSUCH(1)+[Amout]").unwrap();
    let result = check(&parsed, &schema(&corpus, Some("Sales")), Context::Row);
    let starts: Vec<usize> = result.diagnostics.iter().map(|d| d.span.start).collect();
    assert_eq!(
        starts.len(),
        4,
        "{:?}",
        result.diagnostics.iter().map(fields).collect::<Vec<_>>()
    );
    assert!(
        starts.windows(2).all(|pair| pair[0] <= pair[1]),
        "{starts:?}"
    );
}

#[test]
fn a_message_names_the_function_or_the_column_at_fault_fr_expr_009() {
    let corpus = load(TYPING);
    let sales = schema(&corpus, Some("Sales"));
    for (source, named) in [
        ("[Amout]", "Amout"),
        ("Sales[Amout]", "Amout"),
        ("Slaes[Amount]", "Slaes"),
        ("SUMM(1)", "SUMM"),
        ("ROUND(1)", "ROUND"),
        ("YEAR([Quantity])", "YEAR"),
        ("IF(TRUE,1,\"a\")", "IF"),
        ("SUM([Amount])", "SUM"),
        ("[Total revenue]*2", "Total revenue"),
    ] {
        let parsed = parse(source).unwrap();
        let result = check(&parsed, &sales, Context::Row);
        let first = result
            .diagnostics
            .first()
            .unwrap_or_else(|| panic!("{source} was accepted"));
        let message = first.to_string();
        assert!(message.contains(named), "{source}: {message}");
        assert!(first.span.end >= first.span.start, "{source}");
        assert!(first.span.end <= source.chars().count(), "{source}");
    }
}

#[test]
fn the_message_carries_the_suggestion_when_a_close_name_exists_fr_expr_009() {
    let corpus = load(TYPING);
    let sales = schema(&corpus, Some("Sales"));
    let close = check(&parse("[Amout]").unwrap(), &sales, Context::Row);
    assert_eq!(close.diagnostics[0].param("suggestion"), Some("Amount"));
    assert!(close.diagnostics[0].to_string().contains("Amount"));
    // A name far from every candidate gets none.
    let far = check(&parse("[Qwertyuiop]").unwrap(), &sales, Context::Row);
    assert_eq!(far.diagnostics[0].param("suggestion"), None);
    // The nearest candidate wins.
    let nearest = check(&parse("[Quantiy]").unwrap(), &sales, Context::Row);
    assert_eq!(nearest.diagnostics[0].param("suggestion"), Some("Quantity"));
}

#[test]
fn a_column_of_the_wrong_case_is_unknown_with_the_right_case_suggested_fr_expr_003() {
    let corpus = load(TYPING);
    let sales = schema(&corpus, Some("Sales"));
    let wrong = check(&parse("[quantity]").unwrap(), &sales, Context::Row);
    assert_eq!(wrong.diagnostics[0].code, Code::UnknownColumn);
    assert_eq!(wrong.diagnostics[0].param("suggestion"), Some("Quantity"));
    let right = check(&parse("[Quantity]").unwrap(), &sales, Context::Row);
    assert!(right.diagnostics.is_empty(), "{:?}", right.diagnostics);
}

#[test]
fn a_valid_expression_reports_nothing_and_a_broken_one_has_the_unknown_type_fr_expr_009() {
    let corpus = load(TYPING);
    let sales = schema(&corpus, Some("Sales"));
    let broken = check(&parse("[Nope]+1").unwrap(), &sales, Context::Row);
    assert_eq!(broken.ty, Type::Any);
    assert_eq!(broken.diagnostics.len(), 1);
}

#[test]
fn comparison_with_empty_is_typed_as_decided_fr_expr_002() {
    // Decided behaviours: a comparison with an empty argument is a boolean, in every operator.
    let corpus = load(TYPING);
    let sales = schema(&corpus, Some("Sales"));
    for source in [
        "[Quantity]=IF([Paid],1)",
        "IF([Paid],1)<[Quantity]",
        "[Region]<>IF([Paid],\"x\")",
        "[Quantity]>=IF([Paid],1)",
    ] {
        let result = check(&parse(source).unwrap(), &sales, Context::Row);
        assert!(result.diagnostics.is_empty(), "{source}");
        assert_eq!(result.ty, Type::Boolean, "{source}");
    }
}

#[test]
fn the_if_family_widens_without_loss_and_refuses_the_rest_fr_expr_002_fr_expr_009() {
    // Decided behaviours: integer, number and decimal widen; date and datetime widen; empty is
    // allowed in any branch; text with a number, a date or a boolean is a type error naming the
    // function and the branch.
    let corpus = load(TYPING);
    let sales = schema(&corpus, Some("Sales"));
    let widens = [
        ("IF(TRUE,[Quantity],[Rate])", Type::Number),
        ("IF(TRUE,[Quantity],[Price])", Type::Decimal),
        ("IF(TRUE,[Price],[Rate])", Type::Number),
        ("IF(TRUE,[OrderDate],[Ts])", Type::DateTime),
        ("IF(TRUE,[Region])", Type::Text),
        ("IFS(TRUE,1,FALSE,)", Type::Integer),
    ];
    for (source, expected) in widens {
        let result = check(&parse(source).unwrap(), &sales, Context::Row);
        assert!(result.diagnostics.is_empty(), "{source}");
        assert_eq!(result.ty, expected, "{source}");
    }
    for source in [
        "IF(TRUE,[Region],[Quantity])",
        "IF(TRUE,[Region],[OrderDate])",
        "IF(TRUE,[Region],[Paid])",
        "IF(TRUE,[Quantity],[OrderDate])",
        "IFS(TRUE,[Region],FALSE,[Quantity])",
        "SWITCH(1,1,[Region],2,[Paid])",
        "IFERROR([Quantity],[Region])",
    ] {
        let result = check(&parse(source).unwrap(), &sales, Context::Row);
        assert_eq!(result.diagnostics.len(), 1, "{source}");
        assert_eq!(
            result.diagnostics[0].code,
            Code::BranchTypeMismatch,
            "{source}"
        );
        assert!(
            result.diagnostics[0].param("function").is_some(),
            "{source}"
        );
        assert!(
            result.diagnostics[0].param("argument").is_some(),
            "{source}"
        );
    }
}

#[test]
fn sheet_formulas_are_checked_for_syntax_and_names_not_for_types_fr_expr_002() {
    // "Sheet formulas are checked for syntax and names; value types are dynamic."
    let corpus = load(TYPING);
    let none = schema(&corpus, None);
    for source in [
        "IF(TRUE,1,\"a\")",
        "YEAR(5)",
        "ABS(\"a\")",
        "AND(A1:B2)",
        "SUM(\"x\",TRUE)",
    ] {
        let result = check(&parse(source).unwrap(), &none, Context::Cell);
        assert!(
            result.diagnostics.is_empty(),
            "{source}: {:?}",
            result.diagnostics
        );
    }
    // The same expressions are errors in a dataset.
    let sales = schema(&corpus, Some("Sales"));
    for source in ["IF(TRUE,1,\"a\")", "YEAR(5)"] {
        let result = check(&parse(source).unwrap(), &sales, Context::Row);
        assert_eq!(result.diagnostics.len(), 1, "{source}");
    }
}

#[test]
fn a_table_reference_of_the_sheet_is_not_a_dataset_fr_expr_003() {
    let corpus = load(TYPING);
    let none = schema(&corpus, None);
    let result = check(
        &parse("Orders[@Amount]+Orders[#Totals]").unwrap(),
        &none,
        Context::Cell,
    );
    assert_eq!(result.diagnostics, Vec::new());
    let in_dataset = check(&parse("Orders[@Amount]").unwrap(), &none, Context::Row);
    assert_eq!(in_dataset.diagnostics[0].code, Code::NotAllowedInContext);
}

#[test]
fn a_quoted_dataset_name_is_matched_exactly_fr_expr_003() {
    let corpus = load(TYPING);
    let none = schema(&corpus, None);
    let result = check(
        &parse("SUM('Order lines'[Unit price])").unwrap(),
        &none,
        Context::Aggregate,
    );
    assert_eq!(result.diagnostics, Vec::new());
    assert_eq!(result.ty, Type::Decimal);
    let wrong = check(
        &parse("SUM('order lines'[Unit price])").unwrap(),
        &none,
        Context::Aggregate,
    );
    assert_eq!(wrong.diagnostics[0].code, Code::UnknownDataset);
    assert_eq!(
        wrong.diagnostics[0].param("suggestion"),
        Some("Order lines")
    );
}

#[test]
fn the_deepest_expression_is_checked_without_overflowing_the_stack_fr_expr_009() {
    let corpus = load(TYPING);
    let sales = schema(&corpus, Some("Sales"));
    let flat = "[Quantity]+".repeat(8_000) + "1";
    let result = check(&parse(&flat).unwrap(), &sales, Context::Row);
    assert_eq!(result.diagnostics, Vec::new());
    let nested = format!("{}1{}", "IF(TRUE,".repeat(30), ")".repeat(30));
    let result = check(&parse(&nested).unwrap(), &sales, Context::Row);
    assert!(
        result
            .diagnostics
            .iter()
            .all(|d| d.code == Code::WrongArgumentCount)
    );
}

#[test]
fn the_search_for_suggestions_is_bounded_fr_expr_009() {
    let corpus = load(TYPING);
    let sales = schema(&corpus, Some("Sales"));
    // 400 distinct names, each one letter from a column: only the first 50 are searched for.
    let source = (0..400)
        .map(|n| format!("[Amoun{n}]"))
        .collect::<Vec<_>>()
        .join("+");
    let result = check(&parse(&source).unwrap(), &sales, Context::Row);
    assert_eq!(result.diagnostics.len(), 400);
    let suggested = result
        .diagnostics
        .iter()
        .filter(|d| d.param("suggestion").is_some())
        .count();
    assert!(suggested <= 50, "{suggested}");
    // The same unknown name repeated is searched once and suggested every time.
    let repeated = vec!["[Amout]"; 200].join("+");
    let result = check(&parse(&repeated).unwrap(), &sales, Context::Row);
    assert!(
        result
            .diagnostics
            .iter()
            .all(|d| d.param("suggestion") == Some("Amount"))
    );
}
