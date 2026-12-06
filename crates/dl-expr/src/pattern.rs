// SPDX-License-Identifier: AGPL-3.0-or-later
//! The check of a constant regular expression (WP-M2-07, `FR-EXPR-004`): the RE2 syntax, which has
//! no backtracking, so that a pattern runs in linear time in both back ends.
//!
//! This is a validator, not an engine: it follows the rules of the RE2 parser for the subset
//! DataLab accepts and says where the first error is. It never accepts what the engine of the
//! query service (`DuckDB`, which uses RE2) refuses; it refuses a few things RE2 accepts, listed
//! in `expression-language.md` ("Regular expressions"): `\C`, an empty group of flags `(?)`, a
//! group name that does not start with a letter or an underscore or that is used twice, a
//! repetition count of more than four digits, a pattern whose estimated program is too large,
//! nesting of more than 64 groups, and more than 2,000 characters. Look-around, back references
//! and named groups in the `(?<name>` form are refused as RE2 refuses them.

/// What is known of a valid pattern.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct PatternInfo {
    /// The number of capturing groups.
    pub groups: usize,
}

/// The first error of a pattern: its place (in characters from the start) and a stable reason.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct PatternError {
    pub offset: usize,
    pub reason: &'static str,
}

const MAX_CHARS: usize = 2_000;
const MAX_NESTING: usize = 64;
/// An estimate of the size of the program RE2 would build, far below its own limit.
const MAX_COST: usize = 20_000;
/// RE2's limit on the product of nested repetition counts.
const MAX_REPEAT: usize = 1_000;

const CATEGORIES: &[&str] = &[
    "L", "M", "N", "P", "S", "Z", "C", "Lu", "Ll", "Lt", "Lm", "Lo", "Mn", "Mc", "Me", "Nd", "Nl",
    "No", "Pc", "Pd", "Ps", "Pe", "Pi", "Pf", "Po", "Sm", "Sc", "Sk", "So", "Zs", "Zl", "Zp", "Cc",
    "Cf", "Cs", "Co", "Any",
];
const SCRIPTS: &[&str] = &[
    "Latin",
    "Greek",
    "Cyrillic",
    "Han",
    "Hiragana",
    "Katakana",
    "Arabic",
    "Hebrew",
    "Thai",
    "Hangul",
    "Devanagari",
    "Armenian",
    "Georgian",
    "Common",
    "Inherited",
    "Bengali",
    "Tamil",
    "Ethiopic",
    "Khmer",
    "Lao",
    "Tibetan",
    "Mongolian",
];
const POSIX: &[&str] = &[
    "alnum", "alpha", "ascii", "blank", "cntrl", "digit", "graph", "lower", "print", "punct",
    "space", "upper", "word", "xdigit",
];

/// A part of a pattern: its estimated cost and the largest product of the repetition counts on a
/// path through it.
#[derive(Clone, Copy)]
struct Frag {
    cost: usize,
    repeat: usize,
}

impl Frag {
    const EMPTY: Frag = Frag { cost: 0, repeat: 1 };

    fn atom(cost: usize) -> Frag {
        Frag { cost, repeat: 1 }
    }

    fn then(self, other: Frag) -> Frag {
        Frag {
            cost: self.cost.saturating_add(other.cost),
            repeat: self.repeat.max(other.repeat),
        }
    }
}

type Res<T> = Result<T, PatternError>;

fn fail<T>(offset: usize, reason: &'static str) -> Res<T> {
    Err(PatternError { offset, reason })
}

struct Parser {
    chars: Vec<char>,
    at: usize,
    groups: usize,
    names: Vec<String>,
}

/// Checks a pattern.
///
/// # Errors
/// The first error: where it is and why.
pub fn check_pattern(pattern: &str) -> Result<PatternInfo, PatternError> {
    let chars: Vec<char> = pattern.chars().collect();
    if chars.len() > MAX_CHARS {
        return fail(MAX_CHARS, "too_long");
    }
    let mut parser = Parser {
        chars,
        at: 0,
        groups: 0,
        names: Vec::new(),
    };
    let whole = parser.alternation(0)?;
    if parser.at < parser.chars.len() {
        // Only an unmatched `)` stops the top level.
        return fail(parser.at, "unmatched_paren");
    }
    if whole.cost > MAX_COST {
        return fail(0, "too_large");
    }
    Ok(PatternInfo {
        groups: parser.groups,
    })
}

/// Checks the replacement of `REGEXREPLACE`: `\0` to `\9` for the text of the match and of the
/// groups, `\\` for a backslash, any other character as it is.
///
/// # Errors
/// A backslash that is not followed by a digit or a backslash, or a group the pattern lacks.
pub fn check_replacement(replacement: &str, groups: usize) -> Result<(), PatternError> {
    let chars: Vec<char> = replacement.chars().collect();
    let mut at = 0;
    while at < chars.len() {
        if chars[at] == '\\' {
            match chars.get(at + 1) {
                Some('\\') => {}
                Some(digit) if digit.is_ascii_digit() => {
                    if (*digit as usize - '0' as usize) > groups {
                        return fail(at, "missing_group");
                    }
                }
                _ => return fail(at, "bad_escape"),
            }
            at += 2;
        } else {
            at += 1;
        }
    }
    Ok(())
}

impl Parser {
    fn peek(&self) -> Option<char> {
        self.chars.get(self.at).copied()
    }

    fn peek_at(&self, ahead: usize) -> Option<char> {
        self.chars.get(self.at + ahead).copied()
    }

    fn alternation(&mut self, depth: usize) -> Res<Frag> {
        if depth > MAX_NESTING {
            return fail(self.at, "too_deep");
        }
        let mut whole = self.concatenation(depth)?;
        while self.peek() == Some('|') {
            self.at += 1;
            whole = whole.then(self.concatenation(depth)?);
        }
        Ok(whole)
    }

    fn concatenation(&mut self, depth: usize) -> Res<Frag> {
        let mut whole = Frag::EMPTY;
        while let Some(c) = self.peek() {
            if c == '|' || c == ')' {
                break;
            }
            let Some(atom) = self.atom(depth, c)? else {
                // A group of flags has nothing to repeat.
                if self.repeat_ahead() {
                    return fail(self.at, "missing_argument");
                }
                continue;
            };
            let mut item = atom;
            if let Some((start, min, max, bounded)) = self.repeat()? {
                item = Self::repeated(item, start, min, max, bounded)?;
                if self.repeat_ahead() {
                    return fail(self.at, "bad_repetition");
                }
            }
            whole = whole.then(item);
            if whole.cost > MAX_COST {
                return fail(self.at, "too_large");
            }
        }
        Ok(whole)
    }

    fn repeated(item: Frag, start: usize, min: usize, max: usize, braces: bool) -> Res<Frag> {
        let copies = if max == usize::MAX {
            min.max(1) + 1
        } else {
            max.max(1)
        };
        let cost = item.cost.saturating_mul(copies);
        let mut repeat = item.repeat;
        if braces {
            // RE2 counts the largest count, or the smallest when there is no largest.
            let count = if max == usize::MAX { min } else { max };
            if count > 0 {
                repeat = repeat.saturating_mul(count);
            }
            if repeat > MAX_REPEAT {
                return fail(start, "bad_repetition_size");
            }
        }
        Ok(Frag { cost, repeat })
    }

    /// Whether a repetition operator comes next.
    fn repeat_ahead(&self) -> bool {
        match self.peek() {
            Some('*' | '+' | '?') => true,
            Some('{') => self.brace_repeat().is_some(),
            _ => false,
        }
    }

    /// The `{n}`, `{n,}` or `{n,m}` that starts here, if it is one: `(length, min, max)`, with a
    /// `max` of `usize::MAX` for none. Anything else that starts with `{` is a plain `{`.
    fn brace_repeat(&self) -> Option<(usize, usize, usize)> {
        let mut at = self.at + 1;
        let number = |from: &mut usize| -> Option<usize> {
            let begin = *from;
            let mut value: usize = 0;
            while let Some(d) = self.chars.get(*from).and_then(|c| c.to_digit(10)) {
                value = value
                    .saturating_mul(10)
                    .saturating_add(d as usize)
                    .min(1_000_000);
                *from += 1;
            }
            (*from > begin).then_some(value)
        };
        let min = number(&mut at)?;
        let max = if self.chars.get(at) == Some(&',') {
            at += 1;
            number(&mut at).unwrap_or(usize::MAX)
        } else {
            min
        };
        (self.chars.get(at) == Some(&'}')).then_some((at + 1 - self.at, min, max))
    }

    /// A repetition operator after an atom, with its place; a `?` after it makes it non-greedy.
    fn repeat(&mut self) -> Res<Option<(usize, usize, usize, bool)>> {
        let start = self.at;
        let found = match self.peek() {
            Some('*') => {
                self.at += 1;
                Some((0, usize::MAX, false))
            }
            Some('+') => {
                self.at += 1;
                Some((1, usize::MAX, false))
            }
            Some('?') => {
                self.at += 1;
                Some((0, 1, false))
            }
            Some('{') => match self.brace_repeat() {
                Some((length, min, max)) => {
                    if min > MAX_REPEAT || (max != usize::MAX && (max > MAX_REPEAT || max < min)) {
                        return fail(start, "bad_repetition_size");
                    }
                    self.at += length;
                    Some((min, max, true))
                }
                None => None,
            },
            _ => None,
        };
        if found.is_some() && self.peek() == Some('?') {
            self.at += 1;
        }
        Ok(found.map(|(min, max, braces)| (start, min, max, braces)))
    }

    /// One atom; `None` for a group of flags.
    fn atom(&mut self, depth: usize, c: char) -> Res<Option<Frag>> {
        let start = self.at;
        match c {
            '(' => self.group(depth),
            '[' => self.class().map(Some),
            '.' => {
                self.at += 1;
                Ok(Some(Frag::atom(10)))
            }
            '\\' => self.escape(),
            '*' | '+' | '?' => fail(start, "missing_argument"),
            '{' if self.brace_repeat().is_some() => fail(start, "missing_argument"),
            _ => {
                self.at += 1;
                Ok(Some(Frag::atom(1)))
            }
        }
    }

    fn group(&mut self, depth: usize) -> Res<Option<Frag>> {
        let open = self.at;
        self.at += 1;
        let mut capturing = true;
        let mut flags_only = false;
        if self.peek() == Some('?') {
            self.at += 1;
            match self.peek() {
                Some('P') => {
                    self.at += 1;
                    match self.peek() {
                        Some('<') => {
                            self.at += 1;
                            let begin = self.at;
                            while self
                                .peek()
                                .is_some_and(|c| c.is_ascii_alphanumeric() || c == '_')
                            {
                                self.at += 1;
                            }
                            let name: String = self.chars[begin..self.at].iter().collect();
                            if self.peek() != Some('>')
                                || name.is_empty()
                                || name.starts_with(|c: char| c.is_ascii_digit())
                                || self.names.contains(&name)
                            {
                                return fail(open, "bad_group_name");
                            }
                            self.at += 1;
                            self.names.push(name);
                        }
                        Some('=' | '>') => return fail(open, "backreference"),
                        _ => return fail(open, "bad_group"),
                    }
                }
                Some(':') => {
                    self.at += 1;
                    capturing = false;
                }
                Some('=' | '!' | '<') => return fail(open, "lookaround"),
                Some('>') => return fail(open, "atomic_group"),
                Some(c) if "imsU-".contains(c) => {
                    flags_only = self.flags(open)?;
                    capturing = false;
                }
                _ => return fail(open, "bad_group"),
            }
        }
        if flags_only {
            return Ok(None);
        }
        if capturing {
            self.groups += 1;
        }
        let inner = self.alternation(depth + 1)?;
        if self.peek() != Some(')') {
            return fail(open, "missing_paren");
        }
        self.at += 1;
        Ok(Some(Frag {
            cost: inner.cost.saturating_add(2),
            repeat: inner.repeat,
        }))
    }

    /// The flags of `(?i)`, `(?i-s)`, `(?-i:`...; true when the group ends with `)`.
    fn flags(&mut self, open: usize) -> Res<bool> {
        let (mut negated, mut seen_flag) = (false, false);
        loop {
            match self.peek() {
                Some('-') => {
                    if negated {
                        return fail(open, "bad_flags");
                    }
                    negated = true;
                    seen_flag = false;
                    self.at += 1;
                }
                Some(c) if "imsU".contains(c) => {
                    seen_flag = true;
                    self.at += 1;
                }
                Some(c @ (':' | ')')) => {
                    if negated && !seen_flag {
                        return fail(open, "bad_flags");
                    }
                    self.at += 1;
                    return Ok(c == ')');
                }
                _ => return fail(open, "bad_flags"),
            }
        }
    }

    /// An escape outside a class; `None` for an empty `\Q\E`, which stands for nothing.
    fn escape(&mut self) -> Res<Option<Frag>> {
        let start = self.at;
        self.at += 1;
        let Some(c) = self.peek() else {
            return fail(start, "trailing_backslash");
        };
        match c {
            'A' | 'z' | 'b' | 'B' => {
                self.at += 1;
                Ok(Some(Frag::atom(1)))
            }
            'Q' => {
                self.at += 1;
                let quoted = self.quoted(start)?;
                Ok((quoted.cost > 0).then_some(quoted))
            }
            '1'..='9' => fail(start, "backreference"),
            _ => self
                .single_escape(start)
                .map(|cost| Some(Frag::atom(cost.unwrap_or(1)))),
        }
    }

    /// `\Q ... \E`: the characters between are themselves. A backslash inside is not accepted.
    fn quoted(&mut self, start: usize) -> Res<Frag> {
        let mut cost = 0;
        loop {
            match self.peek() {
                None => break,
                Some('\\') => {
                    if self.peek_at(1) == Some('E') {
                        self.at += 2;
                        break;
                    }
                    return fail(start, "bad_quote");
                }
                Some(_) => {
                    cost += 1;
                    self.at += 1;
                }
            }
        }
        Ok(Frag::atom(cost))
    }

    /// The escapes of one character, or of a class of characters (`\d`, `\pL`), after the
    /// backslash at `start`. Gives the cost of a class, and `None` for a single character.
    fn single_escape(&mut self, start: usize) -> Res<Option<usize>> {
        let Some(c) = self.peek() else {
            return fail(start, "trailing_backslash");
        };
        match c {
            'd' | 'D' | 's' | 'S' | 'w' | 'W' => {
                self.at += 1;
                Ok(Some(3))
            }
            'p' | 'P' => {
                self.at += 1;
                self.unicode_class(start)?;
                Ok(Some(500))
            }
            'a' | 'f' | 'n' | 'r' | 't' | 'v' => {
                self.at += 1;
                Ok(None)
            }
            '0' => {
                self.at += 1;
                for _ in 0..2 {
                    if self.peek().is_some_and(|d| ('0'..='7').contains(&d)) {
                        self.at += 1;
                    }
                }
                Ok(None)
            }
            'x' => {
                self.at += 1;
                self.hex(start)?;
                Ok(None)
            }
            c if c.is_ascii() && !c.is_ascii_alphanumeric() => {
                self.at += 1;
                Ok(None)
            }
            _ => fail(start, "bad_escape"),
        }
    }

    /// `\x41` or `\x{1F600}` after the `x`.
    fn hex(&mut self, start: usize) -> Res<()> {
        if self.peek() == Some('{') {
            self.at += 1;
            let begin = self.at;
            let mut value: u32 = 0;
            while let Some(d) = self.peek().and_then(|c| c.to_digit(16)) {
                value = value.saturating_mul(16).saturating_add(d).min(0x11_0000);
                self.at += 1;
            }
            if self.at == begin || self.peek() != Some('}') || value > 0x10_FFFF {
                return fail(start, "bad_escape");
            }
            self.at += 1;
        } else {
            for _ in 0..2 {
                if self.peek().is_some_and(|c| c.is_ascii_hexdigit()) {
                    self.at += 1;
                } else {
                    return fail(start, "bad_escape");
                }
            }
        }
        Ok(())
    }

    /// `\pL`, `\p{Lu}`, `\p{^Greek}` after the `p`.
    fn unicode_class(&mut self, start: usize) -> Res<()> {
        let name: String = if self.peek() == Some('{') {
            self.at += 1;
            let begin = self.at;
            while self.peek().is_some_and(|c| c != '}') {
                self.at += 1;
            }
            if self.peek() != Some('}') {
                return fail(start, "bad_class_name");
            }
            let name: String = self.chars[begin..self.at].iter().collect();
            self.at += 1;
            name
        } else {
            match self.peek() {
                Some(c) => {
                    self.at += 1;
                    c.to_string()
                }
                None => return fail(start, "bad_class_name"),
            }
        };
        let name = name.strip_prefix('^').unwrap_or(&name);
        if CATEGORIES.contains(&name) || SCRIPTS.contains(&name) {
            Ok(())
        } else {
            fail(start, "bad_class_name")
        }
    }

    /// A class `[...]`.
    fn class(&mut self) -> Res<Frag> {
        let open = self.at;
        self.at += 1;
        if self.peek() == Some('^') {
            self.at += 1;
        }
        let mut cost = 2;
        let mut first = true;
        loop {
            let Some(c) = self.peek() else {
                return fail(open, "missing_bracket");
            };
            if c == ']' && !first {
                self.at += 1;
                return Ok(Frag::atom(cost));
            }
            first = false;
            let item = self.at;
            if c == '['
                && self.peek_at(1) == Some(':')
                && let Some(end) = self.posix_end()
            {
                let name: String = self.chars[self.at + 2..end].iter().collect();
                let name = name.strip_prefix('^').unwrap_or(&name);
                if !POSIX.contains(&name) {
                    return fail(item, "bad_class_name");
                }
                self.at = end + 2;
                cost += 5;
                continue;
            }
            // A class of characters stands alone; a single character may start a range.
            let low = if c == '\\' {
                self.at += 1;
                match self.single_escape(item)? {
                    Some(extra) => {
                        cost += extra;
                        continue;
                    }
                    None => self.escaped_value(item),
                }
            } else {
                self.at += 1;
                u32::from(c)
            };
            cost += 1;
            if self.peek() == Some('-') && self.peek_at(1).is_some_and(|n| n != ']') {
                self.at += 1;
                let high_start = self.at;
                let high = match self.peek() {
                    Some('\\') => {
                        self.at += 1;
                        if self.single_escape(high_start)?.is_some() {
                            return fail(high_start, "bad_range");
                        }
                        self.escaped_value(high_start)
                    }
                    Some(n) => {
                        self.at += 1;
                        u32::from(n)
                    }
                    None => return fail(open, "missing_bracket"),
                };
                if high < low {
                    return fail(item, "bad_range");
                }
            }
        }
    }

    /// The code point of the single-character escape that was just read, from the backslash at
    /// `start`: only its order matters in a range, so the common cases are enough, and an escape
    /// the range cannot compare is the one that stands for a class (refused before).
    fn escaped_value(&self, start: usize) -> u32 {
        let body = &self.chars[start + 1..self.at];
        match body.first() {
            Some('a') => 7,
            Some('f') => 12,
            Some('n') => 10,
            Some('r') => 13,
            Some('t') => 9,
            Some('v') => 11,
            Some('0') => body[1..]
                .iter()
                .fold(0, |value, d| value * 8 + d.to_digit(8).unwrap_or(0)),
            Some('x') => {
                let digits: String = body[1..].iter().filter(|c| c.is_ascii_hexdigit()).collect();
                u32::from_str_radix(&digits, 16).unwrap_or(0)
            }
            Some(c) => u32::from(*c),
            None => 0,
        }
    }

    /// The place of the `:]` that closes a `[:name:]` starting here, found as RE2 finds it: the
    /// first `:]` of the rest of the pattern.
    fn posix_end(&self) -> Option<usize> {
        (self.at + 2..self.chars.len().saturating_sub(1))
            .find(|&i| self.chars[i] == ':' && self.chars[i + 1] == ']')
    }
}
