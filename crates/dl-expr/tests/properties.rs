// SPDX-License-Identifier: AGPL-3.0-or-later
//! Property tests of the parser and the checker (test-strategy.md, "Property": a fixed budget on
//! every change, `PROPTEST_CASES` for the long nightly one; the generator is seeded by the
//! committed regression file, and the cases do not depend on the clock or the order).

mod common;

use common::{TYPING, load, parse_bounded, schema};
use dl_expr::{Context, check};
use proptest::prelude::*;
use proptest::test_runner::{Config, FileFailurePersistence};

/// The budget of a change is proptest's default (256 cases); `PROPTEST_CASES` sets the nightly one.
fn config() -> Config {
    Config {
        failure_persistence: Some(Box::new(FileFailurePersistence::WithSource(
            "proptest-regressions",
        ))),
        ..Config::default()
    }
}

/// A generated expression: a source text built from the grammar, so that it is valid.
fn expression() -> impl Strategy<Value = String> {
    let leaf = prop_oneof![
        (0u32..100_000).prop_map(|n| n.to_string()),
        (0u32..1000, 0u32..1000).prop_map(|(a, b)| format!("{a}.{b}")),
        (1u32..10, 0u32..5).prop_map(|(a, e)| format!("{a}e{e}")),
        "[a-zA-Z0-9 _éω€]{0,6}".prop_map(|s| format!("\"{}\"", s.replace('"', "\"\""))),
        Just("TRUE".to_owned()),
        Just("false".to_owned()),
        "[A-Z]{1,2}[1-9][0-9]{0,2}".prop_map(|s| s),
        "[A-Z]{1,2}[1-9][0-9]{0,2}:[A-Z]{1,2}[1-9][0-9]{0,2}".prop_map(|s| s),
        "[A-Za-z][A-Za-z0-9_]{0,6}"
            .prop_filter("not a cell", |s| !s.is_empty())
            .prop_map(|s| format!("[{s}]")),
        ("[A-Za-z][A-Za-z0-9_]{0,5}", "[A-Za-z ]{1,6}").prop_map(|(d, c)| format!("{d}[{c}]")),
        "[a-z ]{1,8}".prop_map(|s| format!("'{}'[x]", s.replace('\'', "''"))),
        Just("{1,2;3,4}".to_owned()),
    ];
    leaf.prop_recursive(5, 48, 4, |inner| {
        prop_oneof![
            (
                inner.clone(),
                prop::sample::select(vec![
                    "+", "-", "*", "/", "^", "&", "=", "<>", "<", "<=", ">", ">="
                ]),
                inner.clone()
            )
                .prop_map(|(a, op, b)| format!("{a}{op}{b}")),
            (
                inner.clone(),
                prop::sample::select(vec![" ", "\n", " /* c */ ", " // c\n"]),
                inner.clone()
            )
                .prop_map(|(a, gap, b)| format!("{a}{gap}+{gap}{b}")),
            inner.clone().prop_map(|a| format!("({a})")),
            inner.clone().prop_map(|a| format!("-{a}")),
            inner.clone().prop_map(|a| format!("{a}%")),
            (
                prop::sample::select(vec!["SUM", "if", "Round", "XLOOKUP", "F1"]),
                prop::collection::vec(prop_oneof![inner.clone(), Just(String::new())], 0..4)
            )
                .prop_map(|(f, args)| format!("{f}({})", args.join(","))),
        ]
    })
}

proptest! {
    #![proptest_config(config())]

    /// The text of a parsed expression is kept as written.
    #[test]
    fn the_text_round_trips_fr_expr_001(source in expression()) {
        let parsed = parse_bounded(&source).unwrap();
        prop_assert_eq!(parsed.to_text(), source);
    }

    /// Printing the tree and parsing it again gives the same tree, and printing is idempotent:
    /// the browser and the server (the same code) cannot parse an expression differently.
    #[test]
    fn the_canonical_form_is_a_fixed_point_fr_expr_001(source in expression()) {
        let parsed = parse_bounded(&source).unwrap();
        let canonical = parsed.canonical();
        let again = parse_bounded(&canonical).unwrap();
        prop_assert_eq!(again.tree().to_sexp(), parsed.tree().to_sexp());
        prop_assert_eq!(again.canonical(), canonical);
    }

    /// Every node's span is inside the text and inside its parent's.
    #[test]
    fn spans_are_inside_the_text_fr_expr_009(source in expression()) {
        let parsed = parse_bounded(&source).unwrap();
        let length = source.chars().count();
        let mut stack = vec![(parsed.tree(), 0, length)];
        while let Some((node, from, to)) = stack.pop() {
            prop_assert!(node.span.start >= from && node.span.end <= to && node.span.start <= node.span.end, "{:?} in {from}..{to}", node.span);
            for child in node.children() {
                // An omitted argument is an empty span between its separators.
                stack.push((child, node.span.start, node.span.end));
            }
        }
    }

    /// Whatever the text, parsing returns a tree or one error with a span inside the text; the
    /// checker never panics on a tree that parsed.
    #[test]
    fn any_text_gives_a_tree_or_a_positioned_error_fr_expr_009(source in "\\PC{0,60}") {
        let length = source.chars().count();
        match parse_bounded(&source) {
            Ok(parsed) => {
                let corpus = load(TYPING);
                for context in [Context::Cell, Context::Row, Context::Aggregate] {
                    let result = check(&parsed, &schema(&corpus, Some("Sales")), context);
                    for diagnostic in &result.diagnostics {
                        prop_assert!(diagnostic.span.start <= diagnostic.span.end && diagnostic.span.end <= length);
                    }
                }
            }
            Err(error) => prop_assert!(error.span.start <= error.span.end && error.span.end <= length),
        }
    }

    /// Mutating a valid expression (deleting, inserting or replacing a character) never panics,
    /// and the error is positioned inside the text.
    #[test]
    fn mutated_expressions_are_judged_not_crashed_fr_expr_009(
        source in expression(),
        at in any::<prop::sample::Index>(),
        replacement in prop::sample::select(vec!['(', ')', '"', '\'', '[', ']', '{', '}', ',', ';', '!', ':', '#', '$', '%', '/', '*', '€', '\n', '\0']),
        how in 0u8..3,
    ) {
        let mut chars: Vec<char> = source.chars().collect();
        let position = at.index(chars.len());
        match how {
            0 => { chars.remove(position); }
            1 => chars.insert(position, replacement),
            _ => chars[position] = replacement,
        }
        let mutated: String = chars.into_iter().collect();
        let length = mutated.chars().count();
        if let Err(error) = parse_bounded(&mutated) {
            prop_assert!(error.span.end <= length);
        }
    }

    /// A function name has the same meaning in any case.
    #[test]
    fn function_names_ignore_case_fr_expr_002(flips in prop::collection::vec(any::<bool>(), 3..4)) {
        let name: String = "SUM".chars().zip(flips).map(|(c, up)| if up { c } else { c.to_ascii_lowercase() }).collect();
        let parsed = parse_bounded(&format!("{name}(1)")).unwrap();
        prop_assert_eq!(parsed.canonical(), "SUM(1)");
    }
}
