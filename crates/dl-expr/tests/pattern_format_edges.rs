// SPDX-License-Identifier: AGPL-3.0-or-later
//! The edges of the check of a constant pattern and of a format (WP-M2-07, `FR-EXPR-004`): every
//! way a pattern or a format can be refused, with its reason and its place, and the rare forms
//! that are accepted. The ordinary cases are in `functions_text_date.rs`.

mod common;

use common::{TYPING, load, schema};
use dl_expr::{Code, ColumnSchema, Context, Diagnostic, Type, compile, parse};

fn compiled(source: &str) -> Result<dl_expr::Compiled, Vec<Diagnostic>> {
    let corpus = load(TYPING);
    let mut schema = schema(&corpus, Some("Sales"));
    for (name, ty) in [("Label", Type::Text), ("Clock", Type::Time)] {
        schema.datasets[0].columns.push(ColumnSchema {
            name: name.to_owned(),
            ty,
        });
    }
    let parsed = parse(source).unwrap_or_else(|error| panic!("{source}: {error}"));
    compile(&parsed, &schema, Context::Row)
}

/// The reason and the offset of the diagnostic a pattern gives (`REGEXTEST`).
fn pattern_error(pattern: &str) -> (String, usize) {
    let source = format!("REGEXTEST([Label], \"{}\")", pattern.replace('"', "\"\""));
    let list = compiled(&source)
        .err()
        .unwrap_or_else(|| panic!("{pattern:?} was accepted"));
    assert_eq!(list[0].code, Code::InvalidPattern, "{pattern:?}");
    (
        list[0].param("reason").unwrap_or_default().to_owned(),
        list[0]
            .param("offset")
            .and_then(|offset| offset.parse().ok())
            .unwrap_or(usize::MAX),
    )
}

fn format_error(template: &str, format: &str) -> (String, usize) {
    let source = template.replace("{}", &format.replace('"', "\"\""));
    let list = compiled(&source)
        .err()
        .unwrap_or_else(|| panic!("{format:?} was accepted"));
    assert_eq!(list[0].code, Code::InvalidFormat, "{format:?}");
    (
        list[0].param("reason").unwrap_or_default().to_owned(),
        list[0]
            .param("offset")
            .and_then(|offset| offset.parse().ok())
            .unwrap_or(usize::MAX),
    )
}

#[test]
fn every_way_a_pattern_is_refused_has_its_reason_and_place_fr_expr_004() {
    let long = "a".repeat(2_001);
    let deep = format!("{}a{}", "(".repeat(70), ")".repeat(70));
    for (pattern, reason, offset) in [
        (long.as_str(), "too_long", 2_000),
        (deep.as_str(), "too_deep", 65),
        ("\\pL{50}", "too_large", 7),
        ("\\pL{30}|\\pL{30}", "too_large", 0),
        ("a{1,1001}", "bad_repetition_size", 1),
        ("a{1001,}", "bad_repetition_size", 1),
        ("(a{500}){3}", "bad_repetition_size", 8),
        ("{2}a", "missing_argument", 0),
        ("(?i)*", "missing_argument", 4),
        ("(a|b", "missing_paren", 0),
        ("a)", "unmatched_paren", 1),
        ("(?P<n", "bad_group_name", 0),
        ("(?P<>x)", "bad_group_name", 0),
        ("(?P<1x>x)", "bad_group_name", 0),
        ("(?P<é>x)", "bad_group_name", 0),
        ("(?P<a>x)(?P<a>y)", "bad_group_name", 8),
        ("(?P>x)", "backreference", 0),
        ("(?Px)", "bad_group", 0),
        ("(?>x)", "atomic_group", 0),
        ("(?q)", "bad_group", 0),
        ("(?--i)", "bad_flags", 0),
        ("(?i-)", "bad_flags", 0),
        ("(?)", "bad_group", 0),
        ("(?is-m", "bad_flags", 0),
        ("\\Qa\\b", "bad_quote", 0),
        ("\\k", "bad_escape", 0),
        ("\\C", "bad_escape", 0),
        ("\\08", "ok", 0),
        ("\\é", "bad_escape", 0),
        ("\\x{}", "bad_escape", 0),
        ("\\x{110000}", "bad_escape", 0),
        ("\\x{41", "bad_escape", 0),
        ("\\xZ1", "bad_escape", 0),
        ("\\p{L", "bad_class_name", 0),
        ("\\p", "bad_class_name", 0),
        ("[a-\\d]", "bad_range", 3),
        ("[a-", "missing_bracket", 0),
        ("[\\d", "missing_bracket", 0),
        ("[\\b]", "bad_escape", 1),
        ("[[:nope:]]", "bad_class_name", 1),
        ("[\\x41-\\x40]", "bad_range", 1),
    ] {
        if reason == "ok" {
            continue;
        }
        assert_eq!(
            pattern_error(pattern),
            (reason.to_owned(), offset),
            "{pattern:?}"
        );
    }
}

#[test]
fn the_rare_forms_that_re2_accepts_are_accepted_fr_expr_004() {
    for pattern in [
        "a{0}",
        "(a{0}){1000}",
        "(?i-s:a)",
        "(?U)a+",
        "(?P<n_1>a)",
        "\\Qa.b\\E+",
        "\\Q",
        "\\08",
        "\\0",
        "\\012",
        "\\x{10FFFF}",
        "\\x{0}",
        "\\_",
        "\\ ",
        "[[:alpha:]]",
        "[[:^alpha:]]",
        "[[:alpha]",
        "[\\x41-\\x5a]",
        "[\\n-\\r]",
        "[\\--a]",
        "[a-z-9]",
        "[]a]",
        "[^]a]",
        "[\\pL\\p{Nd}]",
        "\\p{^Greek}",
        "\\PL",
        "\\p{Any}",
        "{",
        "a{",
        "a{1",
        "a{,3}",
        "x{1,2,3}",
        "\\z\\A\\b\\B",
        "$^",
        "^*",
    ] {
        let source = format!("REGEXTEST([Label], \"{pattern}\")");
        assert!(
            compiled(&source).is_ok(),
            "{pattern}: {:?}",
            compiled(&source).err()
        );
    }
    // 2,000 characters and 64 levels are the limits.
    let longest = "a".repeat(2_000);
    assert!(compiled(&format!("REGEXTEST([Label], \"{longest}\")")).is_ok());
    let nested = format!("{}a{}", "(".repeat(64), ")".repeat(64));
    assert!(compiled(&format!("REGEXTEST([Label], \"{nested}\")")).is_ok());
}

#[test]
fn every_way_a_number_format_is_refused_has_its_reason_and_place_fr_expr_004() {
    let template = "TEXT([Amount], \"{}\")";
    for (format, reason, offset) in [
        ("", "empty", 0),
        ("\"abc", "unterminated_quote", 0),
        ("0\\", "trailing_backslash", 1),
        ("abc", "digits", 0),
        ("0000000000000000", "too_many_digits", 0),
        ("0.", "decimals", 1),
        ("0.0000000000000000", "too_many_digits", 2),
        ("0;0", "unexpected_character", 1),
        ("0 %", "unexpected_character", 2),
        ("0.0.0", "unexpected_character", 3),
    ] {
        assert_eq!(
            format_error(template, format),
            (reason.to_owned(), offset),
            "{format:?}"
        );
    }
    // A control character in a literal is written in the specification as an escape.
    let done = compiled("TEXT([Amount], \"\"\"a\nb\"\"0\")").unwrap_or_else(|e| panic!("{e:?}"));
    let dl_expr::PlanExpr::Call { args, .. } = &done.expr else {
        panic!("a call")
    };
    assert_eq!(
        args[1],
        dl_expr::PlanExpr::Text("[\"a\\u000ab\",1,false,0,false,\"\"]".to_owned())
    );
}

#[test]
fn every_way_a_date_format_is_refused_has_its_reason_and_place_fr_expr_004() {
    for (template, format, reason, offset) in [
        ("TEXT([OrderDate], \"{}\")", "", "empty", 0),
        (
            "TEXT([OrderDate], \"{}\")",
            "yyyy\"",
            "unterminated_quote",
            4,
        ),
        (
            "TEXT([OrderDate], \"{}\")",
            "yyyy\\",
            "trailing_backslash",
            4,
        ),
        ("TEXT([OrderDate], \"{}\")", "yyy", "bad_token", 0),
        ("TEXT([OrderDate], \"{}\")", "mmmmm", "bad_token", 0),
        ("TEXT([OrderDate], \"{}\")", "hhh", "bad_token", 0),
        ("TEXT([OrderDate], \"{}\")", "A", "unknown_character", 0),
        ("TEXT([OrderDate], \"{}\")", "AM", "unknown_character", 0),
        ("TEXT([OrderDate], \"{}\")", "am/pm", "unknown_character", 0),
        ("TEXT([Clock], \"{}\")", "yy", "date_part_in_time", 0),
    ] {
        assert_eq!(
            format_error(template, format),
            (reason.to_owned(), offset),
            "{format:?}"
        );
    }
}

#[test]
fn every_way_a_reading_format_is_refused_has_its_reason_and_place_fr_expr_004() {
    for (template, format, reason, offset) in [
        (
            "TODATE([Label], \"{}\")",
            "yyyy-mm-dd hh",
            "time_in_date",
            11,
        ),
        (
            "TODATE([Label], \"{}\")",
            "yyyy-mm-dd ss",
            "time_in_date",
            11,
        ),
        (
            "TODATE([Label], \"{}\")",
            "yyyy-mm-dd AM/PM",
            "time_in_date",
            11,
        ),
        (
            "TODATE([Label], \"{}\")",
            "yyyy yyyy mm dd",
            "duplicate_token",
            5,
        ),
        (
            "TODATE([Label], \"{}\")",
            "yyyy mm dd dd",
            "duplicate_token",
            11,
        ),
        (
            "TODATE([Label], \"{}\")",
            "yy mm dd",
            "unsupported_token",
            0,
        ),
        (
            "TODATE([Label], \"{}\")",
            "ddd yyyy mm dd",
            "unsupported_token",
            0,
        ),
        (
            "TODATE([Label], \"{}\")",
            "mm dd",
            "needs_year_month_day",
            0,
        ),
        (
            "TODATETIME([Label], \"{}\")",
            "yyyy-mm-dd AM/PM",
            "needs_hours",
            0,
        ),
        (
            "TODATETIME([Label], \"{}\")",
            "yyyy-mm-dd ss",
            "needs_hours",
            0,
        ),
        (
            "TODATETIME([Label], \"{}\")",
            "yyyy-mm-dd hh hh",
            "duplicate_token",
            14,
        ),
    ] {
        assert_eq!(
            format_error(template, format),
            (reason.to_owned(), offset),
            "{format:?}"
        );
    }
    // Every token of the reading formats.
    for format in [
        "yyyy-mm-dd hh:mm:ss",
        "yyyy-mm-dd h:m:s",
        "dd/mm/yyyy hh:mm AM/PM",
        "mmm d, yyyy",
        "mmmm d yyyy h AM/PM",
    ] {
        let source = format!("TODATETIME([Label], \"{format}\")");
        assert!(
            compiled(&source).is_ok(),
            "{format}: {:?}",
            compiled(&source).err()
        );
    }
}
