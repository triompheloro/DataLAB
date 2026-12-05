// SPDX-License-Identifier: AGPL-3.0-or-later
//! The function signature table (WP-M2-05, scope): the whole R1 library, as data, agrees with the
//! function tables of expression-language.md.

mod common;

use std::collections::BTreeMap;

use common::SPECIFICATION;
use dl_expr::{Availability, function, functions};

/// `(name, availability letter, minimum, maximum)` of each entry of the specification's tables.
fn specified() -> BTreeMap<String, (char, usize, Option<usize>)> {
    let section = SPECIFICATION
        .split("## Function library (R1)")
        .nth(1)
        .unwrap_or_else(|| panic!("the library section"));
    let section = section
        .split("## Conformance")
        .next()
        .unwrap_or_else(|| panic!("the end of the library"));
    let mut found = BTreeMap::new();
    for line in section.lines().filter(|line| line.starts_with("| `")) {
        let cells: Vec<&str> = line.split('|').map(str::trim).collect();
        // | `F(...)` | A | `G(...)` | A |
        for pair in cells[1..cells.len() - 1].chunks(2) {
            let [signature, letter] = pair else { continue };
            let Some(signature) = signature
                .strip_prefix('`')
                .and_then(|s| s.strip_suffix('`'))
            else {
                continue;
            };
            let (name, arguments) = signature
                .split_once('(')
                .unwrap_or_else(|| panic!("{signature} is not a call"));
            let arguments = arguments.trim_end_matches(')');
            let mut required = 0;
            let mut optional = 0;
            let mut variadic = false;
            let mut depth_optional = false;
            for argument in arguments
                .split(',')
                .map(str::trim)
                .filter(|a| !a.is_empty())
            {
                if argument == "…" || argument.ends_with('…') {
                    variadic = true;
                } else if argument.starts_with('[') || depth_optional {
                    optional += 1;
                    depth_optional = !argument.ends_with(']');
                } else {
                    required += 1;
                }
            }
            let max = if variadic {
                None
            } else {
                Some(required + optional)
            };
            let letter = letter
                .chars()
                .next()
                .unwrap_or_else(|| panic!("{name} has no availability"));
            assert!(
                found
                    .insert(name.to_owned(), (letter, required, max))
                    .is_none(),
                "{name} is listed twice"
            );
        }
    }
    found
}

#[test]
fn the_table_has_every_function_of_the_specification_fr_expr_004() {
    let specified = specified();
    assert!(
        specified.len() >= 200,
        "the specification lists {} functions",
        specified.len()
    );
    let table: Vec<&str> = functions().iter().map(|f| f.name).collect();
    let listed: Vec<&str> = specified.keys().map(String::as_str).collect();
    let mut sorted = table.clone();
    sorted.sort_unstable();
    assert_eq!(sorted, listed, "the table and the specification differ");
    assert!(
        table.len() >= 150,
        "FR-EXPR-004 asks for at least 150 functions"
    );
}

#[test]
fn names_are_upper_case_and_unique_fr_expr_002() {
    let mut seen = std::collections::BTreeSet::new();
    for f in functions() {
        assert_eq!(f.name, f.name.to_uppercase());
        assert!(seen.insert(f.name), "{} twice", f.name);
        assert!(
            function(&f.name.to_lowercase()).is_some(),
            "{} is not found in lower case",
            f.name
        );
    }
    assert!(function("NOSUCHFN").is_none());
}

#[test]
fn availability_is_the_one_of_the_specification_fr_expr_004() {
    for (name, (letter, ..)) in specified() {
        let f = function(&name).unwrap_or_else(|| panic!("{name} is missing"));
        let expected = match letter {
            'A' => Availability::All,
            'S' => Availability::Sheets,
            'D' => Availability::Datasets,
            other => panic!("{name}: availability {other}"),
        };
        assert_eq!(f.availability, expected, "{name}");
    }
}

#[test]
fn arity_is_the_one_of_the_specification_fr_expr_009() {
    for (name, (_, required, max)) in specified() {
        let f = function(&name).unwrap();
        let arity = f.arity();
        assert_eq!(arity.min, required, "{name}: minimum");
        match max {
            Some(max) => assert_eq!(arity.max, Some(max), "{name}: maximum"),
            None => assert_eq!(arity.max, None, "{name}: maximum"),
        }
        assert!(
            arity.accepts(arity.min) || arity.step > 1 || arity.min == 0,
            "{name}"
        );
        assert!(
            !arity.accepts(arity.min.wrapping_sub(1)) || arity.min == 0,
            "{name}"
        );
        if let Some(max) = arity.max {
            assert!(!arity.accepts(max + 1), "{name}");
        }
    }
}

#[test]
fn every_parameter_has_a_name_fr_expr_010() {
    for f in functions() {
        for param in &f.params {
            assert!(!param.name.is_empty(), "{}", f.name);
        }
        assert!(
            f.params.len() >= usize::from(f.arity().max != Some(0)),
            "{}",
            f.name
        );
    }
}

#[test]
fn the_pairs_of_the_if_family_are_arity_checked_fr_expr_009() {
    let ifs = function("IFS").unwrap().arity();
    assert!(ifs.accepts(2) && ifs.accepts(4) && !ifs.accepts(3) && !ifs.accepts(0));
    let switch = function("SWITCH").unwrap().arity();
    assert!(
        !switch.accepts(2)
            && switch.accepts(3)
            && switch.accepts(4)
            && switch.accepts(5)
            && switch.accepts(6)
    );
    let sumifs = function("SUMIFS").unwrap().arity();
    assert!(!sumifs.accepts(2) && sumifs.accepts(3) && !sumifs.accepts(4) && sumifs.accepts(5));
}

#[test]
fn the_functions_that_aggregate_are_marked_fr_expr_004() {
    for name in [
        "SUM",
        "AVERAGE",
        "COUNT",
        "COUNTROWS",
        "DISTINCTCOUNT",
        "SUMIFS",
        "TEXTJOIN",
        "FIRST",
        "MEDIAN",
    ] {
        assert!(function(name).unwrap().aggregates, "{name}");
    }
    for name in ["IF", "ROUND", "UPPER", "XLOOKUP", "CALCULATE"] {
        assert!(!function(name).unwrap().aggregates, "{name}");
    }
}

#[test]
fn every_line_of_the_table_is_read_fr_expr_004() {
    assert!(
        dl_expr::broken_lines().is_empty(),
        "{:?}",
        dl_expr::broken_lines()
    );
}
