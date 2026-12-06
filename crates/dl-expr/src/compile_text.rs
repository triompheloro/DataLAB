// SPDX-License-Identifier: AGPL-3.0-or-later
//! The text, and date and time functions of the row context (WP-M2-07, `FR-EXPR-004`): each
//! function becomes one call of the plan, its operands converted as its signature says and the
//! optional ones given their default, so that the generator never guesses. A pattern, a format, a
//! group and a replacement must be written in the expression and are checked here, with their
//! position (`FR-EXPR-009`); the plan carries the checked specification of a format, never its
//! text. Every operand is used once: nothing here copies a part of the plan.

use crate::compile::{Compiler, PlanExpr, Res, V, call, not_compiled};
use crate::error::{Code, Diagnostic, Span};
use crate::format::{self, FormatError, Subject};
use crate::pattern::{self, PatternError};
use crate::types::Type;

/// What an operand of a function is converted to; the default of an optional one is written in.
#[derive(Clone, Copy)]
enum Want {
    Text(Option<&'static str>),
    Int(Option<i64>),
    Bool(Option<bool>),
    Date,
    DateTime,
    Time,
    /// A date, or an instant when that is what the operand is.
    Moment,
}

use Want::{Bool, Date, DateTime, Int, Moment, Text, Time};

const T: Want = Text(None);
const I: Want = Int(None);

/// The functions that are one call of one operation over converted operands: the name of the
/// function, the operation, the operands.
const SIMPLE: &[(&str, &str, &[Want])] = &[
    ("LEN", "len", &[T]),
    ("LEFT", "left", &[T, Int(Some(1))]),
    ("RIGHT", "right", &[T, Int(Some(1))]),
    ("MID", "mid", &[T, I, I]),
    ("UPPER", "upper", &[T]),
    ("LOWER", "lower", &[T]),
    ("PROPER", "proper", &[T]),
    ("TRIM", "trim", &[T]),
    ("CLEAN", "clean", &[T]),
    ("SUBSTITUTE", "substitute", &[T, T, T, I]),
    ("REPLACE", "replace", &[T, I, I, T]),
    ("FIND", "find", &[T, T, Int(Some(1))]),
    ("SEARCH", "search", &[T, T, Int(Some(1))]),
    ("EXACT", "exact", &[T, T]),
    ("REPT", "rept", &[T, I]),
    ("CHAR", "char", &[I]),
    ("CODE", "code", &[T]),
    ("UNICHAR", "unichar", &[I]),
    ("UNICODE", "unicode", &[T]),
    ("TEXTBEFORE", "textbefore", &[T, T, Int(Some(1))]),
    ("TEXTAFTER", "textafter", &[T, T, Int(Some(1))]),
    ("SPLITPART", "splitpart", &[T, T, I]),
    ("PADLEFT", "padleft", &[T, I, Text(Some(" "))]),
    ("PADRIGHT", "padright", &[T, I, Text(Some(" "))]),
    ("CONTAINS", "contains", &[T, T]),
    ("TODAY", "today", &[]),
    ("NOW", "now", &[]),
    ("DATE", "date", &[I, I, I]),
    ("TIME", "time", &[I, I, I]),
    ("YEAR", "year", &[Date]),
    ("MONTH", "month", &[Date]),
    ("DAY", "day", &[Date]),
    ("QUARTER", "quarter", &[Date]),
    ("HOUR", "hour", &[Time]),
    ("MINUTE", "minute", &[Time]),
    ("SECOND", "second", &[Time]),
    ("WEEKDAY", "weekday", &[Date, Int(Some(1))]),
    ("WEEKNUM", "weeknum", &[Date, Int(Some(1))]),
    ("ISOWEEKNUM", "isoweeknum", &[Date]),
    ("EOMONTH", "eomonth", &[Date, I]),
    ("EDATE", "edate", &[Date, I]),
    ("DATEDIF", "datedif", &[Date, Date, T]),
    ("DAYS", "days", &[Date, Date]),
    ("NETWORKDAYS", "networkdays", &[Date, Date]),
    ("WORKDAY", "workday", &[Date, I]),
    ("YEARFRAC", "yearfrac", &[Date, Date, Int(Some(0))]),
    ("CONVERTTZ", "converttz", &[DateTime, T, T]),
    ("MONTHNAME", "monthname", &[Date, Bool(Some(false))]),
    ("DAYNAME", "dayname", &[Date, Bool(Some(false))]),
    ("DATEADD", "dateadd", &[Moment, I, T]),
    ("DATETRUNC", "datetrunc", &[Moment, T]),
];

fn pattern_error(span: Span, function: &str, argument: usize, error: &PatternError) -> Diagnostic {
    Diagnostic::new(Code::InvalidPattern, span)
        .with("function", function)
        .with("argument", argument.to_string())
        .with("reason", error.reason)
        .with("offset", error.offset.to_string())
}

fn format_error(span: Span, function: &str, argument: usize, error: &FormatError) -> Diagnostic {
    Diagnostic::new(Code::InvalidFormat, span)
        .with("function", function)
        .with("argument", argument.to_string())
        .with("reason", error.reason)
        .with("offset", error.offset.to_string())
}

/// The text of a constant written in the expression.
fn constant(value: &V, span: Span, function: &str) -> Res<String> {
    match (&value.e, value.ty) {
        (PlanExpr::Text(text), Type::Text) => Ok(text.clone()),
        _ => Err(not_compiled(span, "function", function, "not_constant")),
    }
}

/// An optional operand that is there: an omitted one is the empty value written as `Null`.
fn given(value: Option<&V>) -> Option<&V> {
    value.filter(|v| !matches!(v.e, PlanExpr::Null))
}

impl Compiler {
    /// An operand as the signature wants it, or the default.
    fn want(want: Want, value: Option<&V>, span: Span) -> Res<PlanExpr> {
        let value = given(value);
        Ok(match (want, value) {
            (Text(_), Some(v)) => Self::text(v.clone(), span)?,
            (Text(default), None) => {
                default.map_or(PlanExpr::Null, |t| PlanExpr::Text(t.to_owned()))
            }
            (Int(_), Some(v)) => Self::integer_argument(v.clone(), span)?,
            (Int(default), None) => default.map_or(PlanExpr::Null, PlanExpr::Int),
            (Bool(_), Some(v)) => Self::boolean(v.clone(), span)?,
            (Bool(default), None) => default.map_or(PlanExpr::Null, PlanExpr::Bool),
            (DateTime, Some(v)) => Self::coerce(v.clone(), Type::DateTime, span)?,
            (Time, Some(v)) => Self::coerce(v.clone(), Type::Time, span)?,
            (Moment, Some(v)) if v.ty == Type::DateTime => v.e.clone(),
            (Date | Moment, Some(v)) => Self::coerce(v.clone(), Type::Date, span)?,
            (Date | DateTime | Time | Moment, None) => PlanExpr::Null,
        })
    }

    /// One of the functions of this package, after its operands are compiled.
    pub(crate) fn text_date_call(
        name: &str,
        name_span: Span,
        vals: &[V],
        spans: &[Span],
        ty: Type,
    ) -> Res<V> {
        let at = |i: usize| spans.get(i).copied().unwrap_or(name_span);
        let result = |e: PlanExpr| Ok(V { e, ty });
        if let Some((_, op, wants)) = SIMPLE.iter().find(|(function, _, _)| *function == name) {
            if matches!(name, "NETWORKDAYS" | "WORKDAY") && given(vals.get(2)).is_some() {
                // The holidays would be a range, which a row has not.
                return Err(not_compiled(at(2), "function", name, "holidays"));
            }
            let mut list = Vec::with_capacity(wants.len());
            for (i, want) in wants.iter().enumerate() {
                list.push(Self::want(*want, vals.get(i), at(i))?);
            }
            // The type of the first operand tells the meaning of the operation on dates.
            let of = matches!(name, "DATEADD" | "DATETRUNC").then(|| {
                if vals[0].ty == Type::DateTime {
                    Type::DateTime
                } else {
                    Type::Date
                }
            });
            return result(call(op, ty, of, list));
        }
        match name {
            "CONCAT" | "CONCATENATE" => {
                let mut list = Vec::with_capacity(vals.len());
                for (i, v) in vals.iter().enumerate() {
                    list.push(Self::text(v.clone(), at(i))?);
                }
                result(call("concat_all", Type::Text, None, list))
            }
            "T" => result(call(
                "t",
                Type::Text,
                Some(vals[0].ty),
                vec![vals[0].e.clone()],
            )),
            "FIXED" => {
                // The decimals and the choice of the separators are written in the expression:
                // the layout of the result is then known when the query is built.
                let value = Self::numeric(vals[0].clone(), at(0))?;
                let decimals = match given(vals.get(1)) {
                    None => 2,
                    Some(V {
                        e: PlanExpr::Int(decimals),
                        ..
                    }) if (-15..=15).contains(decimals) => *decimals,
                    Some(V {
                        e: PlanExpr::Int(_),
                        ..
                    }) => return Err(not_compiled(at(1), "function", name, "decimals_range")),
                    Some(_) => return Err(not_compiled(at(1), "function", name, "not_constant")),
                };
                let commas = match given(vals.get(2)) {
                    None => false,
                    Some(V {
                        e: PlanExpr::Bool(commas),
                        ..
                    }) => *commas,
                    Some(_) => return Err(not_compiled(at(2), "function", name, "not_constant")),
                };
                result(call(
                    "fixed",
                    Type::Text,
                    Some(value.ty),
                    vec![value.e, PlanExpr::Int(decimals), PlanExpr::Bool(commas)],
                ))
            }
            "TEXT" => Self::text_format(name, name_span, vals, spans),
            "TIMEVALUE" => result(Self::coerce(vals[0].clone(), Type::Time, at(0))?),
            "REGEXTEST" | "REGEXEXTRACT" | "REGEXREPLACE" => {
                Self::regex(name, name_span, vals, spans)
            }
            "TODATE" | "DATEVALUE" | "TODATETIME" => Self::parse_text(name, name_span, vals, spans),
            other => Err(not_compiled(
                name_span,
                "function",
                other,
                "not_in_this_version",
            )),
        }
    }

    fn text_format(name: &str, name_span: Span, vals: &[V], spans: &[Span]) -> Res<V> {
        let at = |i: usize| spans.get(i).copied().unwrap_or(name_span);
        let value = &vals[0];
        let subject = match value.ty {
            Type::Integer
            | Type::Number
            | Type::Decimal
            | Type::Date
            | Type::DateTime
            | Type::Time => value.ty,
            _ => return Err(not_compiled(at(0), "function", name, "text_value_type")),
        };
        let format = constant(&vals[1], at(1), name)?;
        let spec = match subject {
            Type::Integer | Type::Number | Type::Decimal => format::number_spec(&format),
            Type::Time => format::date_spec(&format, Subject::Time),
            _ => format::date_spec(&format, Subject::Moment),
        }
        .map_err(|error| format_error(at(1), name, 2, &error))?;
        let op = if subject.is_numeric() {
            "text_number"
        } else {
            "text_date"
        };
        Ok(V {
            e: call(
                op,
                Type::Text,
                Some(subject),
                vec![value.e.clone(), PlanExpr::Text(spec)],
            ),
            ty: Type::Text,
        })
    }

    fn regex(name: &str, name_span: Span, vals: &[V], spans: &[Span]) -> Res<V> {
        let at = |i: usize| spans.get(i).copied().unwrap_or(name_span);
        let text = Self::text(vals[0].clone(), at(0))?;
        let source = constant(&vals[1], at(1), name)?;
        let info = pattern::check_pattern(&source)
            .map_err(|error| pattern_error(at(1), name, 2, &error))?;
        let pattern = PlanExpr::Text(source);
        let (op, ty, rest) = match name {
            "REGEXTEST" => ("regextest", Type::Boolean, vec![]),
            "REGEXEXTRACT" => {
                let group = match given(vals.get(2)) {
                    None => 0,
                    Some(V {
                        e: PlanExpr::Int(group),
                        ..
                    }) => *group,
                    Some(_) => return Err(not_compiled(at(2), "function", name, "not_constant")),
                };
                if group < 0 || usize::try_from(group).is_ok_and(|g| g > info.groups.min(9)) {
                    return Err(Diagnostic::new(Code::InvalidArgument, at(2))
                        .with("function", name)
                        .with("argument", "3")
                        .with("expected", "group"));
                }
                ("regexextract", Type::Text, vec![PlanExpr::Int(group)])
            }
            _ => {
                let replacement = constant(&vals[2], at(2), name)?;
                pattern::check_replacement(&replacement, info.groups)
                    .map_err(|error| pattern_error(at(2), name, 3, &error))?;
                (
                    "regexreplace",
                    Type::Text,
                    vec![PlanExpr::Text(replacement)],
                )
            }
        };
        let mut list = vec![text, pattern];
        list.extend(rest);
        Ok(V {
            e: call(op, ty, None, list),
            ty,
        })
    }

    /// `TODATE`, `DATEVALUE` and `TODATETIME` with a format or a zone (the one-operand forms read
    /// ISO text and are compiled as conversions).
    fn parse_text(name: &str, name_span: Span, vals: &[V], spans: &[Span]) -> Res<V> {
        let at = |i: usize| spans.get(i).copied().unwrap_or(name_span);
        let moment = name == "TODATETIME";
        let format = given(vals.get(1));
        let zone = if moment { given(vals.get(2)) } else { None };
        let to = if moment { Type::DateTime } else { Type::Date };
        if format.is_none() && zone.is_none() {
            let e = Self::coerce(vals[0].clone(), to, at(0))?;
            return Ok(V { e, ty: to });
        }
        if vals[0].ty != Type::Text {
            let reason = if zone.is_some() {
                "zone_needs_text"
            } else {
                "format_needs_text"
            };
            return Err(not_compiled(at(0), "function", name, reason));
        }
        let text = Self::text(vals[0].clone(), at(0))?;
        let spec = match format {
            Some(f) => {
                let source = constant(f, at(1), name)?;
                let spec = format::parse_spec(&source, moment)
                    .map_err(|error| format_error(at(1), name, 2, &error))?;
                PlanExpr::Text(spec)
            }
            None => PlanExpr::Null,
        };
        if moment {
            let zone = match zone {
                Some(z) => Self::text(z.clone(), at(2))?,
                None => PlanExpr::Null,
            };
            return Ok(V {
                e: call(
                    "parse_datetime",
                    Type::DateTime,
                    None,
                    vec![text, spec, zone],
                ),
                ty: Type::DateTime,
            });
        }
        Ok(V {
            e: call("parse_date", Type::Date, None, vec![text, spec]),
            ty: Type::Date,
        })
    }
}
