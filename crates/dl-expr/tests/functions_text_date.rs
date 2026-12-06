// SPDX-License-Identifier: AGPL-3.0-or-later
//! The text, date and time functions of the row context (WP-M2-07, `FR-EXPR-004`): what compiles
//! and to which operation, what is refused and why, the diagnostics of a constant pattern or
//! format with their position, and the bounds on the size of the plan. The values the plans give
//! are the business of `services/query/tests` (the oracle tests over `DuckDB`).

mod common;

use common::{TYPING, load, schema};
use dl_expr::{
    Code, ColumnSchema, Compiled, Context, Diagnostic, MAX_PLAN_DEPTH, MAX_PLAN_NODES, PlanExpr,
    Type, compile, parse,
};
use proptest::prelude::*;

fn plan(source: &str) -> Result<Compiled, Vec<Diagnostic>> {
    let corpus = load(TYPING);
    let mut schema = schema(&corpus, Some("Sales"));
    for (name, ty) in [
        ("Clock", Type::Time),
        ("Other", Type::Date),
        ("Label", Type::Text),
        ("Count", Type::Integer),
    ] {
        schema.datasets[0].columns.push(ColumnSchema {
            name: name.to_owned(),
            ty,
        });
    }
    let parsed = parse(source).unwrap_or_else(|error| panic!("{source}: {error}"));
    compile(&parsed, &schema, Context::Row)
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

fn only(source: &str) -> Diagnostic {
    let list = plan(source)
        .err()
        .unwrap_or_else(|| panic!("{source} compiled"));
    assert_eq!(list.len(), 1, "{source}: {list:?}");
    list[0].clone()
}

fn reason(source: &str) -> String {
    let diagnostic = only(source);
    assert_eq!(diagnostic.code, Code::NotCompiled, "{source}");
    diagnostic.param("reason").unwrap_or_default().to_owned()
}

#[test]
fn every_text_function_of_the_row_context_compiles_to_its_operation_fr_expr_004() {
    for (source, operation, ty) in [
        ("LEN([Region])", "len", Type::Integer),
        ("LEFT([Region])", "left", Type::Text),
        ("LEFT([Region], 2)", "left", Type::Text),
        ("RIGHT([Region], [Count])", "right", Type::Text),
        ("MID([Region], 2, 3)", "mid", Type::Text),
        ("UPPER([Region])", "upper", Type::Text),
        ("LOWER([Region])", "lower", Type::Text),
        ("PROPER([Region])", "proper", Type::Text),
        ("TRIM([Region])", "trim", Type::Text),
        ("CLEAN([Region])", "clean", Type::Text),
        ("CONCAT([Region], [Status], 1)", "concat_all", Type::Text),
        ("CONCATENATE([Region], \"-\")", "concat_all", Type::Text),
        (
            "SUBSTITUTE([Region], \"a\", \"b\")",
            "substitute",
            Type::Text,
        ),
        (
            "SUBSTITUTE([Region], \"a\", \"b\", 2)",
            "substitute",
            Type::Text,
        ),
        ("REPLACE([Region], 1, 2, \"x\")", "replace", Type::Text),
        ("FIND(\"a\", [Region])", "find", Type::Integer),
        ("FIND(\"a\", [Region], 2)", "find", Type::Integer),
        ("SEARCH(\"a\", [Region], 2)", "search", Type::Integer),
        ("EXACT([Region], [Status])", "exact", Type::Boolean),
        ("REPT([Region], 3)", "rept", Type::Text),
        ("TEXT([Amount], \"0.00\")", "text_number", Type::Text),
        ("TEXT([Rate], \"#,##0\")", "text_number", Type::Text),
        ("TEXT([Price], \"0%\")", "text_number", Type::Text),
        ("TEXT([OrderDate], \"yyyy-mm-dd\")", "text_date", Type::Text),
        ("TEXT([Ts], \"hh:mm\")", "text_date", Type::Text),
        ("TEXT([Clock], \"hh:mm\")", "text_date", Type::Text),
        ("FIXED([Rate])", "fixed", Type::Text),
        ("FIXED([Rate], 1, TRUE)", "fixed", Type::Text),
        ("CHAR(65)", "char", Type::Text),
        ("CODE([Region])", "code", Type::Integer),
        ("UNICHAR(65)", "unichar", Type::Text),
        ("UNICODE([Region])", "unicode", Type::Integer),
        ("T([Amount])", "t", Type::Text),
        ("TEXTBEFORE([Region], \"-\")", "textbefore", Type::Text),
        ("TEXTAFTER([Region], \"-\", 2)", "textafter", Type::Text),
        ("SPLITPART([Region], \",\", 2)", "splitpart", Type::Text),
        ("REGEXTEST([Region], \"^a\")", "regextest", Type::Boolean),
        (
            "REGEXEXTRACT([Region], \"(a)b\")",
            "regexextract",
            Type::Text,
        ),
        (
            "REGEXEXTRACT([Region], \"(a)b\", 1)",
            "regexextract",
            Type::Text,
        ),
        (
            "REGEXREPLACE([Region], \"a\", \"b\")",
            "regexreplace",
            Type::Text,
        ),
        ("PADLEFT([Region], 5)", "padleft", Type::Text),
        ("PADLEFT([Region], 5, \"0\")", "padleft", Type::Text),
        ("PADRIGHT([Region], 5, \"0\")", "padright", Type::Text),
        ("CONTAINS([Region], \"a\")", "contains", Type::Boolean),
    ] {
        let done = plan(source).unwrap_or_else(|error| panic!("{source}: {error:?}"));
        assert_eq!(op(&done.expr), operation, "{source}");
        assert_eq!(done.ty, ty, "{source}");
    }
}

#[test]
fn every_date_and_time_function_of_the_row_context_compiles_to_its_operation_fr_expr_004() {
    for (source, operation, ty) in [
        ("TODAY()", "today", Type::Date),
        ("NOW()", "now", Type::DateTime),
        ("DATE(2024, 2, 29)", "date", Type::Date),
        ("DATE([Amount], 1, [Count])", "date", Type::Date),
        ("TIME(1, 2, 3)", "time", Type::Time),
        ("DATEVALUE(\"2024-02-29\")", "convert", Type::Date),
        (
            "DATEVALUE([Region], \"dd/mm/yyyy\")",
            "parse_date",
            Type::Date,
        ),
        ("TIMEVALUE([Region])", "convert", Type::Time),
        ("TODATE([Region], \"yyyy-mm-dd\")", "parse_date", Type::Date),
        (
            "TODATETIME([Region], \"yyyy-mm-dd hh:mm\")",
            "parse_datetime",
            Type::DateTime,
        ),
        (
            "TODATETIME([Region], \"yyyy-mm-dd hh:mm\", \"Europe/Paris\")",
            "parse_datetime",
            Type::DateTime,
        ),
        (
            "TODATETIME([Region], , [Label])",
            "parse_datetime",
            Type::DateTime,
        ),
        ("YEAR([OrderDate])", "year", Type::Integer),
        ("YEAR([Ts])", "year", Type::Integer),
        ("MONTH([OrderDate])", "month", Type::Integer),
        ("DAY([OrderDate])", "day", Type::Integer),
        ("HOUR([Clock])", "hour", Type::Integer),
        ("HOUR([Ts])", "hour", Type::Integer),
        ("MINUTE([Clock])", "minute", Type::Integer),
        ("SECOND([Clock])", "second", Type::Integer),
        ("QUARTER([OrderDate])", "quarter", Type::Integer),
        ("WEEKDAY([OrderDate])", "weekday", Type::Integer),
        ("WEEKDAY([OrderDate], 2)", "weekday", Type::Integer),
        ("WEEKNUM([OrderDate], 21)", "weeknum", Type::Integer),
        ("ISOWEEKNUM([OrderDate])", "isoweeknum", Type::Integer),
        ("EOMONTH([OrderDate], 1)", "eomonth", Type::Date),
        ("EDATE([OrderDate], -1)", "edate", Type::Date),
        (
            "DATEDIF([OrderDate], [Other], \"M\")",
            "datedif",
            Type::Integer,
        ),
        ("DAYS([OrderDate], [Other])", "days", Type::Integer),
        (
            "NETWORKDAYS([OrderDate], [Other])",
            "networkdays",
            Type::Integer,
        ),
        ("WORKDAY([OrderDate], 3)", "workday", Type::Date),
        ("YEARFRAC([OrderDate], [Other])", "yearfrac", Type::Number),
        (
            "YEARFRAC([OrderDate], [Other], 1)",
            "yearfrac",
            Type::Number,
        ),
        ("DATEADD([OrderDate], 1, \"month\")", "dateadd", Type::Date),
        ("DATEADD([Ts], 1, \"hour\")", "dateadd", Type::DateTime),
        ("DATETRUNC([OrderDate], \"month\")", "datetrunc", Type::Date),
        ("DATETRUNC([Ts], \"hour\")", "datetrunc", Type::DateTime),
        (
            "CONVERTTZ([Ts], \"UTC\", \"Europe/Paris\")",
            "converttz",
            Type::DateTime,
        ),
        ("MONTHNAME([OrderDate])", "monthname", Type::Text),
        ("MONTHNAME([OrderDate], TRUE)", "monthname", Type::Text),
        ("DAYNAME([OrderDate], FALSE)", "dayname", Type::Text),
    ] {
        let done = plan(source).unwrap_or_else(|error| panic!("{source}: {error:?}"));
        assert_eq!(op(&done.expr), operation, "{source}");
        assert_eq!(done.ty, ty, "{source}");
    }
}

#[test]
fn what_is_not_in_the_row_context_or_has_no_definition_yet_is_refused_by_name_fr_expr_004() {
    // The holidays of NETWORKDAYS and WORKDAY would be a range, which a row has not.
    assert_eq!(
        reason("NETWORKDAYS([OrderDate], [Other], [Count])"),
        "holidays"
    );
    assert_eq!(reason("WORKDAY([OrderDate], 2, [Count])"), "holidays");
    // A value the format cannot be applied to, a format for a value that is not text.
    assert_eq!(reason("TEXT([Region], \"0\")"), "text_value_type");
    assert_eq!(reason("TEXT([Paid], \"0\")"), "text_value_type");
    assert_eq!(reason("TODATE([OrderDate], \"yyyy\")"), "format_needs_text");
    assert_eq!(reason("TODATETIME([Ts], \"yyyy\")"), "format_needs_text");
    assert_eq!(
        reason("TODATETIME([OrderDate], , \"UTC\")"),
        "zone_needs_text"
    );
    assert_eq!(reason("TODATETIME([Ts], , \"UTC\")"), "zone_needs_text");
    // A pattern, a replacement, a format or a group that is not written in the expression.
    assert_eq!(reason("REGEXTEST([Region], [Status])"), "not_constant");
    assert_eq!(
        reason("REGEXEXTRACT([Region], \"(a)\", [Count])"),
        "not_constant"
    );
    assert_eq!(
        reason("REGEXREPLACE([Region], \"a\", [Status])"),
        "not_constant"
    );
    assert_eq!(reason("TEXT([Amount], [Region])"), "not_constant");
    assert_eq!(reason("FIXED([Rate], [Count])"), "not_constant");
    assert_eq!(reason("FIXED([Rate], 2, [Paid])"), "not_constant");
    assert_eq!(reason("FIXED([Rate], 16)"), "decimals_range");
    assert_eq!(reason("FIXED([Rate], -16)"), "decimals_range");
    assert_eq!(reason("TODATE([Region], [Status])"), "not_constant");
    // The time of a date, the text of an instant: no rule says how.
    assert_eq!(reason("CONCAT([Ts])"), "convert_datetime_to_text");
}

#[test]
fn the_defaults_of_the_optional_arguments_are_written_in_the_plan_fr_expr_004() {
    let done = plan("LEFT([Region])").unwrap();
    assert_eq!(args(&done.expr)[1], PlanExpr::Int(1));
    let done = plan("SUBSTITUTE([Region], \"a\", \"b\")").unwrap();
    assert_eq!(args(&done.expr)[3], PlanExpr::Null);
    let done = plan("FIND(\"a\", [Region])").unwrap();
    assert_eq!(args(&done.expr)[2], PlanExpr::Int(1));
    let done = plan("TEXTBEFORE([Region], \"a\")").unwrap();
    assert_eq!(args(&done.expr)[2], PlanExpr::Int(1));
    let done = plan("PADLEFT([Region], 3)").unwrap();
    assert_eq!(args(&done.expr)[2], PlanExpr::Text(" ".to_owned()));
    let done = plan("WEEKDAY([OrderDate])").unwrap();
    assert_eq!(args(&done.expr)[1], PlanExpr::Int(1));
    let done = plan("YEARFRAC([OrderDate], [Other])").unwrap();
    assert_eq!(args(&done.expr)[2], PlanExpr::Int(0));
    let done = plan("MONTHNAME([OrderDate])").unwrap();
    assert_eq!(args(&done.expr)[1], PlanExpr::Bool(false));
    let done = plan("FIXED([Rate])").unwrap();
    assert_eq!(args(&done.expr)[1], PlanExpr::Int(2));
    assert_eq!(args(&done.expr)[2], PlanExpr::Bool(false));
    let done = plan("REGEXEXTRACT([Region], \"(a)\")").unwrap();
    assert_eq!(args(&done.expr)[2], PlanExpr::Int(0));
}

fn text_of(expr: &PlanExpr) -> &str {
    match expr {
        PlanExpr::Text(text) => text,
        other => panic!("not a text: {other:?}"),
    }
}

#[test]
fn a_number_format_is_written_as_a_checked_specification_fr_expr_004() {
    // [prefix, digits, grouping, decimals, percent, suffix]
    for (format, spec) in [
        ("0", r#"["",1,false,0,false,""]"#),
        ("00000", r#"["",5,false,0,false,""]"#),
        ("0.00", r#"["",1,false,2,false,""]"#),
        ("#,##0", r#"["",1,true,0,false,""]"#),
        ("#,##0.00", r#"["",1,true,2,false,""]"#),
        ("0%", r#"["",1,false,0,true,""]"#),
        ("0.0%", r#"["",1,false,1,true,""]"#),
        ("$#,##0.00", r#"["$",1,true,2,false,""]"#),
        ("\"EUR \"#,##0.00", r#"["EUR ",1,true,2,false,""]"#),
        ("0\" units\"", r#"["",1,false,0,false," units"]"#),
        ("(0.0)", r#"["(",1,false,1,false,")"]"#),
        ("0\\%", r#"["",1,false,0,false,"%"]"#),
    ] {
        let done = plan(&format!(
            "TEXT([Rate], \"{}\")",
            format.replace('"', "\"\"")
        ))
        .unwrap();
        assert_eq!(text_of(&args(&done.expr)[1]), spec, "{format}");
    }
}

#[test]
fn a_date_format_is_written_as_a_list_of_tokens_with_the_minutes_told_from_the_months_fr_expr_004()
{
    // [["t", token] | ["l", literal text]]: `nn` and `n` are minutes, `mm` and `m` months.
    for (format, spec) in [
        (
            "yyyy-mm-dd",
            r#"[["t","yyyy"],["l","-"],["t","mm"],["l","-"],["t","dd"]]"#,
        ),
        (
            "d/m/yy",
            r#"[["t","d"],["l","/"],["t","m"],["l","/"],["t","yy"]]"#,
        ),
        (
            "dddd d mmmm",
            r#"[["t","dddd"],["l"," "],["t","d"],["l"," "],["t","mmmm"]]"#,
        ),
        ("ddd mmm", r#"[["t","ddd"],["l"," "],["t","mmm"]]"#),
        (
            "hh:mm:ss",
            r#"[["t","hh"],["l",":"],["t","nn"],["l",":"],["t","ss"]]"#,
        ),
        ("mm:ss", r#"[["t","nn"],["l",":"],["t","ss"]]"#),
        ("h:m", r#"[["t","h"],["l",":"],["t","n"]]"#),
        (
            "mm/dd mm:ss",
            r#"[["t","mm"],["l","/"],["t","dd"],["l"," "],["t","nn"],["l",":"],["t","ss"]]"#,
        ),
        (
            "h:mm AM/PM",
            r#"[["t","h"],["l",":"],["t","nn"],["l"," "],["t","ampm"]]"#,
        ),
        ("yyyy\"T\"hh", r#"[["t","yyyy"],["l","T"],["t","hh"]]"#),
        ("yyyy\\-mm", r#"[["t","yyyy"],["l","-"],["t","mm"]]"#),
    ] {
        let done = plan(&format!("TEXT([Ts], \"{}\")", format.replace('"', "\"\""))).unwrap();
        assert_eq!(text_of(&args(&done.expr)[1]), spec, "{format}");
    }
    // The hours are on 12 hours when AM/PM is there, anywhere in the format.
    let done = plan("TEXT([Ts], \"AM/PM h\")").unwrap();
    assert!(text_of(&args(&done.expr)[1]).contains(r#"["t","h"]"#));
}

#[test]
fn a_format_that_cannot_be_applied_is_a_positioned_error_fr_expr_009() {
    for source in [
        "TEXT([Amount], \"\")",
        "TEXT([Amount], \"00.00.00\")",
        "TEXT([Amount], \"0.\")",
        "TEXT([Amount], \"#,#0\")",
        "TEXT([Amount], \"0;0\")",
        "TEXT([Amount], \"0e+00\")",
        "TEXT([Amount], \"yyyy\")",
        "TEXT([Amount], \"abc\")",
        "TEXT([Amount], \"0\\\")",
        "TEXT([Amount], \"\"\"abc\")",
        "TEXT([Amount], \"0 %s\")",
        "TEXT([OrderDate], \"yyyy-xx\")",
        "TEXT([OrderDate], \"0.00\")",
        "TEXT([OrderDate], \"\")",
        "TEXT([OrderDate], \"yyyy %\")",
        "TEXT([Clock], \"yyyy\")",
        "TEXT([Clock], \"dd\")",
        "TEXT([Clock], \"mmm\")",
        "TODATE([Region], \"yyyy\")",
        "TODATE([Region], \"dd/mm\")",
        "TODATE([Region], \"yy-mm-dd\")",
        "TODATE([Region], \"dddd yyyy-mm-dd\")",
        "TODATE([Region], \"hh:mm\")",
        "TODATETIME([Region], \"hh:mm\")",
        "DATEVALUE([Region], \"x\")",
    ] {
        let diagnostic = only(source);
        assert_eq!(diagnostic.code, Code::InvalidFormat, "{source}");
        assert!(diagnostic.param("function").is_some(), "{source}");
        assert_eq!(diagnostic.param("argument"), Some("2"), "{source}");
        assert!(diagnostic.param("reason").is_some(), "{source}");
        // The span is the format as written, in the expression.
        let start = source.find(", \"").unwrap() + 2;
        assert_eq!(diagnostic.span.start, start, "{source}");
        assert_eq!(diagnostic.span.end, source.len() - 1, "{source}");
    }
}

#[test]
fn a_constant_pattern_that_re2_refuses_is_a_positioned_error_fr_expr_004() {
    for (pattern, offset) in [
        ("(", Some(0)),
        ("ab(cd", Some(2)),
        ("ab)cd", Some(2)),
        ("[abc", Some(0)),
        ("a{2,1}", Some(1)),
        ("a{1001}", Some(1)),
        ("(a{1000}){2}", Some(9)),
        ("*a", Some(0)),
        ("a**", Some(2)),
        ("a|*", Some(2)),
        ("(?=a)", Some(0)),
        ("(?<!a)", Some(0)),
        ("(a)\\1", Some(3)),
        ("\\k<n>", Some(0)),
        ("[z-a]", Some(1)),
        ("\\pX", Some(0)),
        ("\\p{Foo}", Some(0)),
        ("[[:foo:]]", Some(1)),
        ("\\", Some(0)),
        ("a\\", Some(1)),
        ("(?P<n>a)(?P=n)", Some(8)),
        ("(?i", Some(0)),
        ("\\Q\\E*", Some(4)),
        ("(?z)", Some(0)),
    ] {
        let source = format!("REGEXTEST([Region], \"{pattern}\")");
        let diagnostic = only(&source);
        assert_eq!(diagnostic.code, Code::InvalidPattern, "{pattern}");
        assert_eq!(diagnostic.param("function"), Some("REGEXTEST"), "{pattern}");
        assert_eq!(diagnostic.param("argument"), Some("2"), "{pattern}");
        assert!(diagnostic.param("reason").is_some(), "{pattern}");
        let written = diagnostic.span.end - diagnostic.span.start;
        assert_eq!(written, pattern.chars().count() + 2, "{pattern}");
        let at: usize = offset.expect("an offset");
        assert_eq!(
            diagnostic.param("offset"),
            Some(at.to_string().as_str()),
            "{pattern}"
        );
    }
}

#[test]
fn the_patterns_of_ordinary_use_are_accepted_fr_expr_004() {
    for pattern in [
        "",
        "a",
        "^a",
        "a$",
        "a|b",
        "(a|b)+",
        "[a-z]+",
        "[^a-z]",
        "\\d{4}-\\d{2}",
        "\\w+@\\w+\\.\\w+",
        "(?i)abc",
        "(?s).*",
        "(?:ab)*",
        "(?P<year>\\d{4})",
        "\\pL+",
        "\\p{Lu}\\p{Ll}*",
        "[[:alpha:]]+",
        "a{2}",
        "a{2,}",
        "a{2,5}?",
        "\\bword\\b",
        "\\.",
        "\\x41",
        "\\x{1F600}",
        "[\\d\\s]",
        "[]a]",
        "[a-]",
        "(a)(b)(c)",
        "é+",
        "😀",
        "\\Qa.b\\E",
        "x{1000}",
        "((a{10}){10}){10}",
    ] {
        let source = format!("REGEXTEST([Region], \"{}\")", pattern.replace('"', "\"\""));
        assert!(
            plan(&source).is_ok(),
            "{pattern}: {:?}",
            plan(&source).err()
        );
    }
}

#[test]
fn a_group_that_the_pattern_does_not_have_and_a_bad_replacement_are_positioned_errors_fr_expr_004()
{
    for (source, argument) in [
        ("REGEXEXTRACT([Region], \"(a)\", 2)", "3"),
        ("REGEXEXTRACT([Region], \"a\", 1)", "3"),
        ("REGEXEXTRACT([Region], \"(a)\", -1)", "3"),
        ("REGEXREPLACE([Region], \"(a)\", \"\\2\")", "3"),
        ("REGEXREPLACE([Region], \"a\", \"\\1\")", "3"),
        ("REGEXREPLACE([Region], \"a\", \"\\\")", "3"),
        ("REGEXREPLACE([Region], \"a\", \"\\x\")", "3"),
    ] {
        let diagnostic = only(source);
        assert!(
            matches!(
                diagnostic.code,
                Code::InvalidArgument | Code::InvalidPattern
            ),
            "{source}: {diagnostic:?}"
        );
        assert_eq!(diagnostic.param("argument"), Some(argument), "{source}");
    }
    assert!(plan("REGEXREPLACE([Region], \"(a)\", \"\\1\\\\\\0\")").is_ok());
}

fn nested(template: &str, base: &str, levels: usize) -> String {
    let mut source = base.to_owned();
    for _ in 0..levels {
        source = template.replace("{}", &source);
    }
    source
}

#[test]
fn the_functions_of_this_package_take_each_operand_once_so_the_plan_stays_small_fr_expr_006() {
    // Sixty levels of the compiler need more stack than a test thread has in a debug build.
    std::thread::Builder::new()
        .stack_size(64 << 20)
        .spawn(plans_stay_small)
        .unwrap()
        .join()
        .unwrap();
}

fn plans_stay_small() {
    // A plan as large as the text: nesting a function does not copy its operand, so the size is
    // linear in the levels and the depth limit is what stops a deep one.
    let text = "SUBSTITUTE(MID(UPPER(TRIM({})), 1, 50), \"a\", \"b\", 2)";
    let done = plan(&nested(text, "[Region]", 15)).unwrap_or_else(|error| panic!("{error:?}"));
    assert!(done.expr.size() < 15 * 14, "{}", done.expr.size());
    assert!(done.expr.depth() <= MAX_PLAN_DEPTH);
    // The parser stops the nesting before the plan can grow: 64 levels.
    assert!(parse(&nested(text, "[Region]", 30)).is_err());
    // Dates: the same.
    let text = "EDATE(EOMONTH({}, 1), -1)";
    let done = plan(&nested(text, "[OrderDate]", 30)).unwrap_or_else(|error| panic!("{error:?}"));
    assert!(done.expr.size() < 30 * 6, "{}", done.expr.size());
    let text = "WORKDAY(DATEADD(DATETRUNC({}, \"month\"), 1, \"day\"), 2)";
    let done = plan(&nested(text, "[OrderDate]", 20)).unwrap_or_else(|error| panic!("{error:?}"));
    assert!(done.expr.size() < 20 * 12, "{}", done.expr.size());
    // A call with too many operands.
    let many = vec!["[Region]"; 300].join(", ");
    assert_eq!(reason(&format!("CONCAT({many})")), "too_many_arguments");
    assert_eq!(
        reason(&format!("CONCATENATE({many})")),
        "too_many_arguments"
    );
    let ok = vec!["[Region]"; 200].join(", ");
    let done = plan(&format!("CONCAT({ok})")).unwrap_or_else(|error| panic!("{error:?}"));
    assert!(done.expr.size() <= MAX_PLAN_NODES);
}

#[test]
fn the_functions_of_this_package_are_refused_in_other_contexts_fr_expr_004() {
    let corpus = load(TYPING);
    let schema = schema(&corpus, Some("Sales"));
    for context in [Context::Aggregate, Context::Cell] {
        let parsed = parse("UPPER(\"a\")").unwrap();
        let list = compile(&parsed, &schema, context).err().unwrap();
        assert_eq!(list[0].code, Code::NotCompiled);
    }
}

#[test]
fn a_hostile_literal_reaches_the_plan_as_a_value_fr_expr_006() {
    let hostile = "'; DROP TABLE t; --";
    let done = plan(&format!(
        "SUBSTITUTE([Region], \"{hostile}\", \"{hostile}\")"
    ))
    .unwrap();
    assert_eq!(args(&done.expr)[1], PlanExpr::Text(hostile.to_owned()));
    let done = plan(&format!("CONTAINS([Region], \"{hostile}\")")).unwrap();
    assert_eq!(args(&done.expr)[1], PlanExpr::Text(hostile.to_owned()));
    let done = plan(&format!("DATEADD([OrderDate], 1, \"{hostile}\")")).unwrap();
    assert_eq!(args(&done.expr)[2], PlanExpr::Text(hostile.to_owned()));
    // In a format or a pattern a hostile text is checked, not passed through.
    assert_eq!(
        only(&format!("TEXT([OrderDate], \"{hostile}\")")).code,
        Code::InvalidFormat
    );
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(512))]

    // Whatever the pattern or the format, the compiler answers (a plan or a diagnostic), twice the
    // same, and a refused pattern never gives a plan.
    #[test]
    fn any_constant_pattern_or_format_gives_the_same_answer_twice_fr_expr_004(
        pattern in "[a-z()\\[\\]{}*+?|^$.\\\\,0-9:-]{0,12}"
    ) {
        for template in ["REGEXTEST([Region], \"{}\")", "REGEXREPLACE([Region], \"{}\", \"x\")", "TEXT([Amount], \"{}\")", "TEXT([Ts], \"{}\")", "TODATE([Region], \"{}\")"] {
            let source = template.replace("{}", &pattern.replace('"', "\"\""));
            let Ok(parsed) = parse(&source) else { continue };
            let corpus = load(TYPING);
            let schema = schema(&corpus, Some("Sales"));
            let first = compile(&parsed, &schema, Context::Row);
            let second = compile(&parsed, &schema, Context::Row);
            prop_assert_eq!(&first, &second);
            if let Err(list) = &first {
                prop_assert!(!list.is_empty());
            }
        }
    }
}

#[test]
fn a_group_above_nine_and_a_date_format_of_more_than_200_items_are_refused_fr_expr_004() {
    // The engine reads the groups 0 to 9 of a pattern; the checker says so with the position.
    let groups = "(a)".repeat(12);
    for group in [10, 11] {
        let diagnostic = only(&format!("REGEXEXTRACT([Region], \"{groups}\", {group})"));
        assert_eq!(diagnostic.code, Code::InvalidArgument, "{group}");
        assert_eq!(diagnostic.param("argument"), Some("3"));
    }
    assert!(plan(&format!("REGEXEXTRACT([Region], \"{groups}\", 9)")).is_ok());
    // A date format has at most 200 tokens and literals.
    let long = "d/".repeat(101);
    let diagnostic = only(&format!("TEXT([OrderDate], \"{long}\")"));
    assert_eq!(diagnostic.code, Code::InvalidFormat);
    assert_eq!(diagnostic.param("reason"), Some("too_many_items"));
    let fits = "d/".repeat(100);
    assert!(plan(&format!("TEXT([OrderDate], \"{fits}\")")).is_ok());
}
