// SPDX-License-Identifier: AGPL-3.0-or-later
//! The formats of `TEXT`, and of the reading of a date from text (`TODATE`, `DATEVALUE`,
//! `TODATETIME`), in the English form (WP-M2-07, `FR-EXPR-004`).
//!
//! A format is checked when it is a constant, and the plan carries the checked specification,
//! never the text of the format, so that the generator reads a closed vocabulary: for a number a
//! JSON list `[prefix, digits, grouping, decimals, percent, suffix]`; for a date a JSON list of
//! `["t", token]` and `["l", literal text]`. The rules are in `expression-language.md`
//! ("Formats of TEXT").

/// The first error of a format: its place in characters and a stable reason.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct FormatError {
    pub offset: usize,
    pub reason: &'static str,
}

type Res<T> = Result<T, FormatError>;

fn fail<T>(offset: usize, reason: &'static str) -> Res<T> {
    Err(FormatError { offset, reason })
}

use std::fmt::Write;

/// What a date format is applied to.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Subject {
    /// A date or an instant: every part of the format may be used.
    Moment,
    /// A time of day: only the hours, minutes, seconds and AM/PM.
    Time,
}

/// A text, quoted for JSON.
fn json(text: &str) -> String {
    let mut out = String::with_capacity(text.len() + 2);
    out.push('"');
    for c in text.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            c if u32::from(c) < 0x20 => {
                let _ = write!(out, "\\u{:04x}", u32::from(c));
            }
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

// --- Numbers -----------------------------------------------------------------------------------

/// The characters that stand for themselves in a number format, outside quotes.
const NUMBER_LITERALS: &str = " $€£¥-+()/:";

/// Checks a number format and gives its specification.
///
/// The format is some literal text, the digits (`0`s, or `#,##0` for thousands separators), an
/// optional point and `0`s, an optional `%`, and some literal text. A literal is a text in double
/// quotes, a character after a backslash, or one of the characters of ` $€£¥-+()/:`.
///
/// # Errors
/// The first error of the format.
pub fn number_spec(format: &str) -> Result<String, FormatError> {
    let chars: Vec<char> = format.chars().collect();
    if chars.is_empty() {
        return fail(0, "empty");
    }
    let mut at = 0;
    let mut prefix = String::new();
    literals(&chars, &mut at, &mut prefix)?;
    // The digits.
    let grouping = chars[at..].starts_with(&['#', ',', '#', '#', '0']);
    let digits;
    if grouping {
        digits = 1;
        at += 5;
    } else {
        let begin = at;
        while chars.get(at) == Some(&'0') {
            at += 1;
        }
        digits = at - begin;
        if digits == 0 {
            return fail(at, "digits");
        }
        if digits > 15 {
            return fail(begin, "too_many_digits");
        }
    }
    let mut decimals = 0;
    if chars.get(at) == Some(&'.') {
        let point = at;
        at += 1;
        let begin = at;
        while chars.get(at) == Some(&'0') {
            at += 1;
        }
        decimals = at - begin;
        if decimals == 0 {
            return fail(point, "decimals");
        }
        if decimals > 15 {
            return fail(begin, "too_many_digits");
        }
    }
    let percent = chars.get(at) == Some(&'%');
    if percent {
        at += 1;
    }
    let mut suffix = String::new();
    literals(&chars, &mut at, &mut suffix)?;
    if at < chars.len() {
        return fail(at, "unexpected_character");
    }
    Ok(format!(
        "[{},{digits},{grouping},{decimals},{percent},{}]",
        json(&prefix),
        json(&suffix)
    ))
}

/// Reads literal text from `at`: quoted text, an escaped character, or a bare character that is
/// one of `NUMBER_LITERALS`. Stops at any other character.
fn literals(chars: &[char], at: &mut usize, out: &mut String) -> Res<()> {
    while let Some(&c) = chars.get(*at) {
        match c {
            '"' => {
                let open = *at;
                *at += 1;
                loop {
                    match chars.get(*at) {
                        None => return fail(open, "unterminated_quote"),
                        Some('"') => {
                            *at += 1;
                            break;
                        }
                        Some(&inner) => {
                            out.push(inner);
                            *at += 1;
                        }
                    }
                }
            }
            '\\' => match chars.get(*at + 1) {
                Some(&next) => {
                    out.push(next);
                    *at += 2;
                }
                None => return fail(*at, "trailing_backslash"),
            },
            c if NUMBER_LITERALS.contains(c) => {
                out.push(c);
                *at += 1;
            }
            _ => break,
        }
    }
    Ok(())
}

// --- Dates and times ---------------------------------------------------------------------------

/// The most tokens and literals of a date format (the generator reads no more).
const MAX_ITEMS: usize = 200;

/// The characters that stand for themselves in a date format, outside quotes.
const DATE_LITERALS: &str = " -/:.,()'";

#[derive(Clone, Debug, PartialEq, Eq)]
enum Piece {
    /// A run of one letter of the format: `y`, `m`, `d`, `h` or `s`, and its length.
    Letters(char, usize, usize),
    /// `AM/PM` and where it starts.
    AmPm(usize),
    Literal(String),
}

fn pieces(format: &str) -> Res<Vec<Piece>> {
    let chars: Vec<char> = format.chars().collect();
    if chars.is_empty() {
        return fail(0, "empty");
    }
    let mut out: Vec<Piece> = Vec::new();
    let mut at = 0;
    let literal = |out: &mut Vec<Piece>, text: &str| {
        if let Some(Piece::Literal(last)) = out.last_mut() {
            last.push_str(text);
        } else {
            out.push(Piece::Literal(text.to_owned()));
        }
    };
    while at < chars.len() {
        let c = chars[at];
        match c {
            '"' => {
                let open = at;
                at += 1;
                let mut text = String::new();
                loop {
                    match chars.get(at) {
                        None => return fail(open, "unterminated_quote"),
                        Some('"') => {
                            at += 1;
                            break;
                        }
                        Some(&inner) => {
                            text.push(inner);
                            at += 1;
                        }
                    }
                }
                literal(&mut out, &text);
            }
            '\\' => match chars.get(at + 1) {
                Some(&next) => {
                    literal(&mut out, &next.to_string());
                    at += 2;
                }
                None => return fail(at, "trailing_backslash"),
            },
            'y' | 'm' | 'd' | 'h' | 's' => {
                let begin = at;
                while chars.get(at) == Some(&c) {
                    at += 1;
                }
                let length = at - begin;
                let fits = match c {
                    'y' => length == 2 || length == 4,
                    'm' | 'd' => length <= 4,
                    _ => length <= 2,
                };
                if !fits {
                    return fail(begin, "bad_token");
                }
                out.push(Piece::Letters(c, length, begin));
            }
            'A' if chars[at..].starts_with(&['A', 'M', '/', 'P', 'M']) => {
                out.push(Piece::AmPm(at));
                at += 5;
            }
            c if DATE_LITERALS.contains(c) => {
                literal(&mut out, &c.to_string());
                at += 1;
            }
            _ => return fail(at, "unknown_character"),
        }
    }
    Ok(out)
}

/// A token of a date format: its name in the specification, where it starts, and what it is.
#[derive(Clone, Debug, PartialEq, Eq)]
enum Item {
    Token(&'static str, usize),
    Literal(String),
}

const YEARS: [&str; 5] = ["", "", "yy", "", "yyyy"];
const MONTHS: [&str; 5] = ["", "m", "mm", "mmm", "mmmm"];
const MINUTES: [&str; 3] = ["", "n", "nn"];
const DAYS: [&str; 5] = ["", "d", "dd", "ddd", "dddd"];
const HOURS: [&str; 3] = ["", "h", "hh"];
const SECONDS: [&str; 3] = ["", "s", "ss"];

/// The pieces as tokens, with `m` and `mm` told as minutes where they follow the hours or come
/// before the seconds, and as months everywhere else.
fn items(format: &str) -> Res<Vec<Item>> {
    let pieces = pieces(format)?;
    if pieces.len() > MAX_ITEMS {
        return fail(0, "too_many_items");
    }
    let letter = |p: &Piece| match p {
        Piece::Letters(c, _, _) => Some(*c),
        _ => None,
    };
    let mut out = Vec::new();
    for (index, piece) in pieces.iter().enumerate() {
        match piece {
            Piece::Literal(text) => out.push(Item::Literal(text.clone())),
            Piece::AmPm(begin) => out.push(Item::Token("ampm", *begin)),
            Piece::Letters(c, length, begin) => {
                let name = match c {
                    'y' => YEARS[*length],
                    'd' => DAYS[*length],
                    'h' => HOURS[*length],
                    's' => SECONDS[*length],
                    _ => {
                        // m: minutes after hours or before seconds, with only literals between.
                        let before = pieces[..index].iter().rev().find_map(letter);
                        let after = pieces[index + 1..].iter().find_map(letter);
                        if *length <= 2 && (before == Some('h') || after == Some('s')) {
                            MINUTES[*length]
                        } else {
                            MONTHS[*length]
                        }
                    }
                };
                out.push(Item::Token(name, *begin));
            }
        }
    }
    Ok(out)
}

fn date_json(items: &[Item]) -> String {
    let mut text = String::from("[");
    for (index, item) in items.iter().enumerate() {
        if index > 0 {
            text.push(',');
        }
        match item {
            Item::Token(name, _) => {
                let _ = write!(text, "[\"t\",\"{name}\"]");
            }
            Item::Literal(literal) => {
                let _ = write!(text, "[\"l\",{}]", json(literal));
            }
        }
    }
    text.push(']');
    text
}

/// Checks the format of `TEXT` for a date, an instant or a time, and gives its specification.
///
/// The tokens are `yyyy yy mmmm mmm mm m dddd ddd dd d hh h mm m ss s AM/PM`, where `mm` and `m`
/// are the minutes next to the hours or before the seconds and the months elsewhere; a literal is
/// a text in double quotes, a character after a backslash, or one of ` -/:.,()'`.
///
/// # Errors
/// The first error of the format.
pub fn date_spec(format: &str, subject: Subject) -> Result<String, FormatError> {
    let items = items(format)?;
    if subject == Subject::Time {
        for item in &items {
            if let Item::Token(name, at) = item
                && (name.starts_with(['y', 'd']) || matches!(*name, "m" | "mm" | "mmm" | "mmmm"))
            {
                return fail(*at, "date_part_in_time");
            }
        }
    }
    Ok(date_json(&items))
}

/// Checks the format that reads a date or an instant from text, and gives its specification.
///
/// The year is `yyyy`, the month `mm`, `m`, `mmm` or `mmmm`, the day `dd` or `d`; with `with_time`
/// the hours, minutes and seconds and AM/PM may follow. The two-digit year and the names of the
/// days are not read.
///
/// # Errors
/// The first error of the format.
pub fn parse_spec(format: &str, with_time: bool) -> Result<String, FormatError> {
    let items = items(format)?;
    let (mut years, mut months, mut days, mut hours, mut clock, mut ampm) = (0, 0, 0, 0, 0, 0);
    for item in &items {
        let Item::Token(name, at) = item else {
            continue;
        };
        match *name {
            "yy" | "ddd" | "dddd" => return fail(*at, "unsupported_token"),
            "yyyy" => years += 1,
            "m" | "mm" | "mmm" | "mmmm" => months += 1,
            "d" | "dd" => days += 1,
            "h" | "hh" => {
                hours += 1;
                if !with_time {
                    return fail(*at, "time_in_date");
                }
            }
            "n" | "nn" | "s" | "ss" => {
                clock += 1;
                if !with_time {
                    return fail(*at, "time_in_date");
                }
            }
            _ => {
                ampm += 1;
                if !with_time {
                    return fail(*at, "time_in_date");
                }
            }
        }
        if years > 1 || months > 1 || days > 1 || hours > 1 || ampm > 1 {
            return fail(*at, "duplicate_token");
        }
    }
    if years == 0 || months == 0 || days == 0 {
        return fail(0, "needs_year_month_day");
    }
    if (clock > 0 || ampm > 0) && hours == 0 {
        return fail(0, "needs_hours");
    }
    Ok(date_json(&items))
}
