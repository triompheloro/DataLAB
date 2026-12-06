// SPDX-License-Identifier: AGPL-3.0-or-later
//! The small public surface of the crate: codes and their rendering, spans, types and their
//! conversions, contexts, suggestions, the stored form of the tree.

use dl_expr::{Code, Context, Diagnostic, Span, Type, closest, column_letters, parse};

#[test]
fn every_code_has_a_unique_name_and_a_rendering_fr_expr_009() {
    let mut names = std::collections::BTreeSet::new();
    for code in Code::ALL {
        assert!(names.insert(code.as_str()), "{code:?}");
        let bare = Diagnostic::new(*code, Span::new(2, 5));
        assert!(bare.to_string().ends_with("(at 2..5)"), "{bare}");
        let full = bare
            .clone()
            .with("function", "F")
            .with("column", "C")
            .with("dataset", "D")
            .with("name", "N")
            .with("argument", "2")
            .with("expected", "text")
            .with("found", "date")
            .with("operator", "+")
            .with("min", "1")
            .with("max", "3")
            .with("got", "0")
            .with("suggestion", "S");
        assert!(full.to_string().contains("did you mean S?"), "{full}");
    }
}

#[test]
fn the_rendering_names_what_the_code_concerns_fr_expr_009() {
    let at = Span::new(0, 1);
    let render = |code, params: &[(&'static str, &str)]| {
        let mut diagnostic = Diagnostic::new(code, at);
        for (key, value) in params {
            diagnostic = diagnostic.with(key, *value);
        }
        diagnostic.to_string()
    };
    assert!(render(Code::UnknownColumn, &[("column", "A"), ("dataset", "S")]).contains("S[A]"));
    assert!(render(Code::UnknownColumn, &[("column", "A")]).contains("[A]"));
    assert!(
        render(
            Code::WrongArgumentCount,
            &[("function", "F"), ("min", "2"), ("max", "2"), ("got", "1")]
        )
        .contains("takes 2 arguments")
    );
    assert!(
        render(
            Code::WrongArgumentCount,
            &[("function", "F"), ("min", "1"), ("max", "3"), ("got", "0")]
        )
        .contains("1 to 3")
    );
    assert!(
        render(
            Code::WrongArgumentCount,
            &[("function", "F"), ("min", "1"), ("got", "0")]
        )
        .contains("1 or more")
    );
    assert!(
        render(Code::TypeMismatch, &[("function", "F"), ("argument", "2")])
            .contains("argument 2 of F")
    );
    assert!(render(Code::TypeMismatch, &[("operator", "*")]).contains("operator *"));
    assert!(
        render(
            Code::InvalidArgument,
            &[("function", "F"), ("argument", "1"), ("expected", "column")]
        )
        .contains("of F")
    );
    assert!(render(Code::InvalidArgument, &[]).contains("dataset name"));
    assert!(render(Code::NotAllowedInContext, &[("function", "F")]).contains("F is not allowed"));
    assert!(render(Code::NotAllowedInContext, &[]).contains("not allowed here"));
    assert!(
        render(
            Code::ForeignColumnInRow,
            &[("dataset", "D"), ("column", "C")]
        )
        .contains("D[C] needs RELATED")
    );
    assert_eq!(
        Diagnostic::new(Code::UnknownDataset, at)
            .with("dataset", "D")
            .subject(),
        Some("D")
    );
    assert_eq!(
        Diagnostic::new(Code::UnknownColumn, at)
            .with("column", "C")
            .subject(),
        Some("C")
    );
    assert_eq!(Diagnostic::new(Code::TooDeep, at).subject(), None);
    assert!(
        Diagnostic::new(Code::TooDeep, at)
            .to_string()
            .starts_with("too deep")
    );
    // A diagnostic is an error value.
    let boxed: Box<dyn std::error::Error> = Box::new(Diagnostic::new(Code::TooLong, at));
    assert!(boxed.to_string().contains("too long"));
}

#[test]
fn types_are_named_and_found_by_name_fr_expr_001() {
    for ty in [
        Type::Integer,
        Type::Number,
        Type::Decimal,
        Type::Text,
        Type::Boolean,
        Type::Date,
        Type::DateTime,
        Type::Time,
        Type::Duration,
        Type::Empty,
        Type::Error,
        Type::Array,
        Type::Filter,
        Type::Dataset,
        Type::Any,
    ] {
        assert_eq!(Type::from_name(ty.as_str()), Some(ty));
    }
    assert_eq!(Type::from_name("float"), None);
}

#[test]
fn conversions_are_those_of_the_specification_fr_expr_002() {
    use Type::{Boolean, Date, DateTime, Decimal, Empty, Integer, Number, Text, Time};
    // Text that looks like a number becomes a number; a number becomes text; TRUE is 1; empty is
    // 0, "" or FALSE.
    for from in [Integer, Number, Decimal, Boolean, Text, Empty] {
        assert!(from.converts_to(Number), "{from:?}");
    }
    assert!(Number.converts_to(Text) && Date.converts_to(Text) && Boolean.converts_to(Text));
    assert!(Number.converts_to(Boolean) && Text.converts_to(Boolean) && Empty.converts_to(Boolean));
    assert!(Text.converts_to(Date) && DateTime.converts_to(Date) && Date.converts_to(DateTime));
    assert!(DateTime.converts_to(Time) && Text.converts_to(Time));
    // And these are impossible conversions.
    assert!(!Date.converts_to(Number) && !Number.converts_to(Date) && !Boolean.converts_to(Date));
    assert!(!Date.converts_to(Boolean) && !Date.converts_to(Time) && !Time.converts_to(Date));
    assert!(!Type::Array.converts_to(Number) && !Type::Filter.converts_to(Text));
    assert!(!Number.converts_to(Type::Array) && !Number.converts_to(Type::Duration));
    assert!(Type::Any.converts_to(Date) && Date.converts_to(Type::Any));
}

#[test]
fn types_unify_without_loss_fr_expr_002() {
    use Type::{Any, Date, DateTime, Decimal, Empty, Integer, Number, Text};
    assert_eq!(Integer.unify(Number), Some(Number));
    assert_eq!(Number.unify(Integer), Some(Number));
    assert_eq!(Integer.unify(Decimal), Some(Decimal));
    assert_eq!(Decimal.unify(Integer), Some(Decimal));
    assert_eq!(Decimal.unify(Number), Some(Number));
    assert_eq!(Date.unify(DateTime), Some(DateTime));
    assert_eq!(DateTime.unify(Date), Some(DateTime));
    assert_eq!(Text.unify(Text), Some(Text));
    assert_eq!(Empty.unify(Text), Some(Text));
    assert_eq!(Text.unify(Empty), Some(Text));
    assert_eq!(Any.unify(Text), Some(Any));
    assert_eq!(Text.unify(Any), Some(Any));
    for other in [Integer, Number, Decimal, Date, DateTime, Type::Boolean] {
        assert_eq!(Text.unify(other), None, "{other:?}");
    }
    assert_eq!(Type::Boolean.unify(Integer), None);
    assert_eq!(Date.unify(Integer), None);
}

#[test]
fn a_context_is_found_by_name_fr_expr_001() {
    assert_eq!(Context::from_name("cell"), Some(Context::Cell));
    assert_eq!(Context::from_name("row"), Some(Context::Row));
    assert_eq!(Context::from_name("aggregate"), Some(Context::Aggregate));
    assert_eq!(Context::from_name("measure"), None);
}

#[test]
fn spans_join_fr_expr_009() {
    assert_eq!(Span::new(3, 5).to(Span::new(1, 4)), Span::new(1, 5));
}

#[test]
fn suggestions_are_close_names_only_fr_expr_009() {
    assert_eq!(closest("Amout", ["Region", "Amount"]), Some("Amount"));
    assert_eq!(closest("amount", ["Amount"]), Some("Amount"));
    assert_eq!(closest("Amoun", ["Amount", "Amounts"]), Some("Amount"));
    assert_eq!(closest("abc", ["abd"]), None);
    assert_eq!(closest("Sales", Vec::<&str>::new()), None);
    assert_eq!(closest("Qwertyuiop", ["Amount"]), None);
    // Names too long to be real are not compared.
    let long = "x".repeat(65);
    assert_eq!(closest(&long, [long.as_str()]), None);
    assert_eq!(closest("xxxxxx", [long.as_str()]), None);
}

#[test]
fn column_letters_follow_the_sheet_convention_fr_expr_003() {
    assert_eq!(column_letters(1), "A");
    assert_eq!(column_letters(26), "Z");
    assert_eq!(column_letters(27), "AA");
    assert_eq!(column_letters(16_384), "XFD");
    assert_eq!(column_letters(0), "");
}

#[test]
fn a_parsed_expression_knows_its_length_fr_expr_001() {
    let parsed = parse("=1 + 2 // end").unwrap();
    assert_eq!(parsed.len(), 13);
    assert!(!parsed.is_empty());
}

#[test]
fn the_children_of_a_node_are_its_operands_in_order_fr_expr_001() {
    let parsed = parse("IF(A1,{1,2;3,4},-(B1)%+C1)").unwrap();
    let tree = parsed.tree();
    assert_eq!(tree.children().len(), 3);
    assert_eq!(tree.children()[1].children().len(), 4);
    assert_eq!(tree.children()[2].children().len(), 2);
    assert_eq!(parse("1").unwrap().tree().children().len(), 0);
}
