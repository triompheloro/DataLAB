// SPDX-License-Identifier: AGPL-3.0-or-later
//! Acceptance criteria 1 and 6 of WP-M2-05: every expression of the grammar parses to the
//! expected tree, every malformed one fails with the position of its first error, function names
//! are case-insensitive and column names keep their case.

mod common;

use common::{GRAMMAR, array, load, text};
use dl_expr::{Code, parse};

#[test]
fn every_grammar_example_parses_to_its_tree_fr_expr_001_fr_expr_003() {
    let corpus = load(GRAMMAR);
    let cases = array(&corpus, "trees");
    assert!(cases.len() >= 100, "the corpus lost cases: {}", cases.len());
    for case in cases {
        let source = text(case, "text");
        let parsed = parse(source)
            .unwrap_or_else(|error| panic!("{}: {source:?}: {error}", text(case, "id")));
        assert_eq!(
            parsed.tree().to_sexp(),
            text(case, "tree"),
            "{}: {source:?}",
            text(case, "id")
        );
    }
}

#[test]
fn every_malformed_expression_fails_at_its_first_error_fr_expr_009() {
    let corpus = load(GRAMMAR);
    let cases = array(&corpus, "errors");
    assert!(cases.len() >= 60, "the corpus lost cases: {}", cases.len());
    for case in cases {
        let source = text(case, "text");
        let expected = &case["error"];
        let id = text(case, "id");
        let error = match parse(source) {
            Ok(parsed) => panic!("{id}: {source:?} parsed as {}", parsed.tree().to_sexp()),
            Err(error) => error,
        };
        assert_eq!(
            error.code.as_str(),
            text(expected, "code"),
            "{id}: {source:?}"
        );
        let span = (
            expected["start"].as_u64().unwrap(),
            expected["end"].as_u64().unwrap(),
        );
        assert_eq!(
            (error.span.start as u64, error.span.end as u64),
            span,
            "{id}: {source:?}"
        );
    }
}

#[test]
fn the_canonical_text_parses_to_the_same_tree_fr_expr_001() {
    let corpus = load(GRAMMAR);
    for case in array(&corpus, "trees") {
        let source = text(case, "text");
        let parsed = parse(source).unwrap();
        let canonical = parsed.canonical();
        if let Some(expected) = case["canonical"].as_str() {
            assert_eq!(canonical, expected, "{source:?}");
        }
        let again = parse(&canonical).unwrap_or_else(|error| panic!("{canonical:?}: {error}"));
        assert_eq!(
            again.tree().to_sexp(),
            parsed.tree().to_sexp(),
            "{source:?} -> {canonical:?}"
        );
        assert_eq!(again.canonical(), canonical, "{source:?}");
    }
}

#[test]
fn the_text_is_kept_with_its_comments_and_spacing_fr_expr_001() {
    // Conformance, "Parser": the round trip text, tree, text preserves the text.
    for source in [
        "=SUM( A1 , /* total */ 2 ) // end",
        "1 +\n\t2",
        "  =  [Amount]   *  2  ",
        "/* a */ 1 /* b */",
        "\"say \"\"hi\"\"\" & 'x y'[a]]b]",
    ] {
        let parsed = parse(source).unwrap();
        assert_eq!(parsed.to_text(), source);
    }
}

#[test]
fn a_leading_equals_is_optional_and_ignored_fr_expr_001() {
    let with = parse("=1+2").unwrap();
    let without = parse("1+2").unwrap();
    assert!(with.has_equals() && !without.has_equals());
    assert_eq!(with.tree().to_sexp(), without.tree().to_sexp());
    // The spans are in the text as written, the equals sign included.
    assert_eq!(parse("=1+").unwrap_err().span.start, 3);
}

#[test]
fn function_names_and_booleans_are_case_insensitive_fr_expr_002() {
    for (lower, upper) in [
        ("sum(1,2)", "SUM(1,2)"),
        ("If(true,1,2)", "IF(TRUE,1,2)"),
        ("a1:b2", "A1:B2"),
        ("sheet2!a1", "sheet2!A1"),
    ] {
        let (lower, upper) = (parse(lower).unwrap(), parse(upper).unwrap());
        assert_eq!(lower.tree().to_sexp(), upper.tree().to_sexp());
    }
    // The stored form has the function names in upper case.
    assert_eq!(
        parse("round(sum(1),Sin(2))").unwrap().canonical(),
        "ROUND(SUM(1), SIN(2))"
    );
}

#[test]
fn column_and_dataset_names_keep_their_case_fr_expr_003() {
    let parsed = parse("sales[Amount]+[Net Price]").unwrap();
    assert_eq!(
        parsed.tree().to_sexp(),
        "(+ (col \"sales\" \"Amount\") (col \"Net Price\"))"
    );
    assert_eq!(parsed.canonical(), "sales[Amount]+[Net Price]");
    let quoted = parse("'Order lines'[Unit price]").unwrap();
    assert_eq!(quoted.canonical(), "'Order lines'[Unit price]");
}

#[test]
fn quoting_follows_the_lexical_rules_fr_expr_003() {
    // A quote inside a text, a dataset name, a sheet name or a column name is doubled.
    for source in ["\"a\"\"b\"", "'a''b'[c]", "'a''b'!A1", "[a]]b]"] {
        assert_eq!(parse(source).unwrap().canonical(), source);
    }
    // A name that is not an identifier is quoted when printed.
    assert_eq!(parse("'Q3 data'!A1").unwrap().canonical(), "'Q3 data'!A1");
    assert_eq!(
        parse("'Sales'[Amount]").unwrap().canonical(),
        "Sales[Amount]"
    );
}

#[test]
fn true_and_false_are_the_only_reserved_words_fr_expr_001() {
    assert_eq!(parse("TRUE").unwrap().tree().to_sexp(), "TRUE");
    assert_eq!(parse("TRUE()").unwrap().tree().to_sexp(), "(TRUE)");
    // Quoted, a reserved word is a dataset name.
    assert_eq!(
        parse("'TRUE'[x]").unwrap().tree().to_sexp(),
        "(col \"TRUE\" \"x\")"
    );
    assert_eq!(parse("TRUE[x]").unwrap_err().code, Code::UnexpectedToken);
}

#[test]
fn error_codes_are_stable_snake_case_names_fr_expr_009() {
    for (code, name) in [
        (Code::UnexpectedToken, "unexpected_token"),
        (Code::UnexpectedEnd, "unexpected_end"),
        (Code::UnexpectedCharacter, "unexpected_character"),
        (Code::UnterminatedText, "unterminated_text"),
        (Code::UnterminatedBracket, "unterminated_bracket"),
        (Code::UnterminatedQuote, "unterminated_quote"),
        (Code::UnterminatedComment, "unterminated_comment"),
        (Code::EmptyExpression, "empty_expression"),
        (Code::NumberOutOfRange, "number_out_of_range"),
        (Code::InvalidReference, "invalid_reference"),
        (Code::ArrayNotRectangular, "array_not_rectangular"),
        (Code::TooDeep, "too_deep"),
        (Code::TooLong, "too_long"),
        (Code::UnknownFunction, "unknown_function"),
        (Code::UnknownDataset, "unknown_dataset"),
        (Code::UnknownColumn, "unknown_column"),
        (Code::UnknownName, "unknown_name"),
        (Code::AmbiguousReference, "ambiguous_reference"),
        (Code::WrongArgumentCount, "wrong_argument_count"),
        (Code::TypeMismatch, "type_mismatch"),
        (Code::BranchTypeMismatch, "branch_type_mismatch"),
        (Code::InvalidArgument, "invalid_argument"),
        (Code::NotAvailableInContext, "not_available_in_context"),
        (Code::NotAllowedInContext, "not_allowed_in_context"),
        (Code::ColumnOutsideAggregation, "column_outside_aggregation"),
        (Code::AggregateInRowContext, "aggregate_in_row_context"),
        (Code::MeasureInRowContext, "measure_in_row_context"),
        (Code::ForeignColumnInRow, "foreign_column_in_row"),
        (Code::CalculateTooDeep, "calculate_too_deep"),
    ] {
        assert_eq!(code.as_str(), name);
    }
}

#[test]
fn hostile_sizes_are_refused_with_a_code_fr_expr_009() {
    let long = "1+".repeat(60_000) + "1";
    let error = parse(&long).unwrap_err();
    assert_eq!(error.code, Code::TooLong);
    let flat = "1+".repeat(5_000) + "1";
    // A flat chain is long but not nested: it parses, and a tree of any shape is walked without
    // overflowing the stack.
    assert!(parse(&flat).is_ok());
    let nested = "(".repeat(10_000);
    assert_eq!(parse(&nested).unwrap_err().code, Code::TooDeep);
}

#[test]
fn a_position_counts_characters_not_bytes_fr_expr_009() {
    // "é" is two bytes and one character; the emoji is four bytes and one character.
    let error = parse("\"é😀\" + ?").unwrap_err();
    assert_eq!(error.code, Code::UnexpectedCharacter);
    assert_eq!((error.span.start, error.span.end), (7, 8));
}
