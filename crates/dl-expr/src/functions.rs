// SPDX-License-Identifier: AGPL-3.0-or-later
//! The function signature table: the name, the arguments and the result of every function of
//! the R1 library, as data (`src/functions.table`), without implementations. The checker reads
//! it; the evaluators of WP-M2-06 and -07 and the milestones after implement each entry.

use std::sync::OnceLock;

/// The kind of value a parameter takes.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ArgType {
    Number,
    Integer,
    Text,
    Boolean,
    Date,
    DateTime,
    Time,
    /// Any value.
    Any,
    /// A range of cells, or a column or row expression over a group.
    Range,
    /// The name of a dataset.
    Dataset,
    /// A `Dataset[Column]` reference, not its value.
    Column,
    /// The name of a dataset or a `Dataset[Column]` reference.
    DatasetOrColumn,
    /// A boolean row expression or a filter function: a modifier of `CALCULATE`.
    Modifier,
}

impl ArgType {
    /// The name shown in diagnostics and signatures.
    #[must_use]
    pub fn as_str(self) -> &'static str {
        match self {
            ArgType::Number => "number",
            ArgType::Integer => "integer",
            ArgType::Text => "text",
            ArgType::Boolean => "boolean",
            ArgType::Date => "date",
            ArgType::DateTime => "datetime",
            ArgType::Time => "time",
            ArgType::Any => "any",
            ArgType::Range => "range",
            ArgType::Dataset => "dataset",
            ArgType::Column => "column",
            ArgType::DatasetOrColumn => "dataset or column",
            ArgType::Modifier => "filter",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Param {
    pub name: &'static str,
    pub ty: ArgType,
    pub optional: bool,
}

/// Which arguments a result rule looks at.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Select {
    /// Every argument.
    All,
    /// From the second argument.
    FromSecond,
    /// The second, fourth... argument: the values of `IFS`.
    Odd,
    /// The results and the default of `SWITCH`.
    Switch,
    /// These positions, from 0.
    These(Vec<usize>),
}

/// How the type of a call is found.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ResultRule {
    Fixed(crate::Type),
    /// The numeric type of one argument: integer, decimal, or number.
    Numeric(usize),
    /// The type of one argument.
    Same(usize),
    /// The widest numeric type of the selected arguments.
    Widest(Select),
    /// The one type of the selected arguments, which must widen without loss.
    Common(Select),
}

/// In which contexts a function exists.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Availability {
    All,
    /// Sheets (cell context) only.
    Sheets,
    /// Datasets (row or aggregate context) only.
    Datasets,
}

/// What the checker must know of a function beyond its types.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Kind {
    Plain,
    /// `CALCULATE`.
    Calculate,
    /// A filter function, valid as a modifier of `CALCULATE`.
    Modifier,
    /// `RUNNINGTOTAL`, `ROLLING`, `RANK`, `SHAREOF`.
    Window,
    /// Reads columns of another dataset: `XLOOKUP`, `VLOOKUP`.
    Lookup,
    /// `RELATED`.
    Related,
}

/// The argument counts a function accepts.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Arity {
    pub min: usize,
    pub max: Option<usize>,
    /// A group repeats `step` arguments at a time (1 when nothing repeats).
    pub step: usize,
    /// Optional arguments that close a repeating list: counts of `min + k * step + 0..=slack`.
    pub slack: usize,
}

impl Arity {
    #[must_use]
    pub fn accepts(self, count: usize) -> bool {
        count >= self.min
            && self.max.is_none_or(|max| count <= max)
            && (count - self.min) % self.step <= self.slack
    }
}

#[derive(Clone, Debug)]
pub struct Function {
    /// In upper case.
    pub name: &'static str,
    pub params: Vec<Param>,
    /// The parameters that repeat: `params[start..start + len]`.
    pub group: Option<(usize, usize)>,
    pub result: ResultRule,
    pub availability: Availability,
    /// Aggregates over the rows of a group in a dataset.
    pub aggregates: bool,
    pub kind: Kind,
}

impl Function {
    #[must_use]
    pub fn arity(&self) -> Arity {
        match self.group {
            None => Arity {
                min: self.params.iter().filter(|p| !p.optional).count(),
                max: Some(self.params.len()),
                step: 1,
                slack: 0,
            },
            Some((start, len)) => {
                let after = self.params.len() - start - len;
                Arity {
                    min: start + len,
                    max: None,
                    step: len,
                    slack: after.min(len.saturating_sub(1)),
                }
            }
        }
    }

    /// The parameter an argument at `index` is matched with.
    #[must_use]
    pub fn param_at(&self, index: usize, count: usize) -> Option<&Param> {
        match self.group {
            None => self.params.get(index),
            Some((start, len)) => {
                let grouped_end = count - count.saturating_sub(start) % len;
                if index < start {
                    self.params.get(index)
                } else if index < grouped_end {
                    self.params.get(start + (index - start) % len)
                } else {
                    self.params.get(start + len + (index - grouped_end))
                }
            }
        }
    }
}

fn parse_type(token: &str) -> Option<ArgType> {
    Some(match token {
        "n" => ArgType::Number,
        "i" => ArgType::Integer,
        "t" => ArgType::Text,
        "b" => ArgType::Boolean,
        "d" => ArgType::Date,
        "dt" => ArgType::DateTime,
        "tm" => ArgType::Time,
        "a" => ArgType::Any,
        "r" => ArgType::Range,
        "ds" => ArgType::Dataset,
        "c" => ArgType::Column,
        "dc" => ArgType::DatasetOrColumn,
        "m" => ArgType::Modifier,
        _ => return None,
    })
}

fn parse_select(text: &str) -> Option<Select> {
    Some(match text {
        "all" => Select::All,
        "from1" => Select::FromSecond,
        "odd" => Select::Odd,
        "switch" => Select::Switch,
        list => Select::These(
            list.split(',')
                .map(|n| n.trim().parse().ok())
                .collect::<Option<Vec<usize>>>()?,
        ),
    })
}

fn parse_result(text: &str) -> Option<ResultRule> {
    use crate::Type;
    let fixed = |ty| Some(ResultRule::Fixed(ty));
    match text {
        "n" => fixed(Type::Number),
        "i" => fixed(Type::Integer),
        "t" => fixed(Type::Text),
        "b" => fixed(Type::Boolean),
        "d" => fixed(Type::Date),
        "dt" => fixed(Type::DateTime),
        "tm" => fixed(Type::Time),
        "dur" => fixed(Type::Duration),
        "a" => fixed(Type::Any),
        "arr" => fixed(Type::Array),
        "f" => fixed(Type::Filter),
        _ => {
            if let Some(index) = text.strip_prefix('=') {
                return Some(ResultRule::Numeric(index.parse().ok()?));
            }
            if let Some(index) = text.strip_prefix('~') {
                return Some(ResultRule::Same(index.parse().ok()?));
            }
            let (head, rest) = text.split_once('(')?;
            let select = parse_select(rest.strip_suffix(')')?)?;
            match head {
                "num" => Some(ResultRule::Widest(select)),
                "common" => Some(ResultRule::Common(select)),
                _ => None,
            }
        }
    }
}

/// Reads the parameters field: fixed parameters, at most one `{...}+` group, then optional ones.
/// The parameters and the repeating group (`start`, `len`) among them.
type Params = (Vec<Param>, Option<(usize, usize)>);

fn parse_params(text: &'static str) -> Option<Params> {
    let mut params = Vec::new();
    let mut group = None;
    let mut rest = text.trim();
    while !rest.is_empty() {
        rest = rest.trim_start_matches(',').trim_start();
        if let Some(inner) = rest.strip_prefix('{') {
            let (body, after) = inner.split_once("}+")?;
            if group.is_some() {
                return None;
            }
            let start = params.len();
            for item in body.split(',') {
                params.push(parse_param(item)?);
            }
            group = Some((start, params.len() - start));
            rest = after.trim_start();
        } else {
            let (item, after) = rest.split_once(',').unwrap_or((rest, ""));
            if item.trim().is_empty() {
                break;
            }
            params.push(parse_param(item)?);
            rest = after.trim_start();
        }
    }
    Some((params, group))
}

fn parse_param(item: &'static str) -> Option<Param> {
    let item = item.trim();
    let (optional, item) = match item.strip_prefix('?') {
        Some(item) => (true, item),
        None => (false, item),
    };
    let (name, ty) = item.split_once(':')?;
    Some(Param {
        name,
        ty: parse_type(ty.trim())?,
        optional,
    })
}

fn parse_line(line: &'static str) -> Option<Function> {
    let fields: Vec<&str> = line.split('|').map(str::trim).collect();
    let [name, params, result, availability] = fields[..] else {
        return None;
    };
    let (letter, flags) = availability.split_once(' ').unwrap_or((availability, ""));
    let availability = match letter {
        "A" => Availability::All,
        "S" => Availability::Sheets,
        "D" => Availability::Datasets,
        _ => return None,
    };
    let mut kind = Kind::Plain;
    let mut aggregates = false;
    for flag in flags.split_whitespace() {
        match flag {
            "agg" => aggregates = true,
            "calc" => kind = Kind::Calculate,
            "mod" => kind = Kind::Modifier,
            "win" => kind = Kind::Window,
            "look" => kind = Kind::Lookup,
            "rel" => kind = Kind::Related,
            _ => return None,
        }
    }
    let (params, group) = parse_params(params)?;
    Some(Function {
        name,
        params,
        group,
        result: parse_result(result)?,
        availability,
        aggregates,
        kind,
    })
}

const TABLE: &str = include_str!("functions.table");

/// Reads the table; the lines that do not parse are returned apart, for the test that requires
/// there to be none.
fn load() -> (Vec<Function>, Vec<&'static str>) {
    let mut found = Vec::new();
    let mut broken = Vec::new();
    for line in TABLE
        .lines()
        .map(str::trim)
        .filter(|l| !l.is_empty() && !l.starts_with('#'))
    {
        match parse_line(line) {
            Some(function) => found.push(function),
            None => broken.push(line),
        }
    }
    (found, broken)
}

static LIBRARY: OnceLock<(Vec<Function>, Vec<&'static str>)> = OnceLock::new();

/// Every function of the R1 library.
#[must_use]
pub fn functions() -> &'static [Function] {
    &LIBRARY.get_or_init(load).0
}

/// The lines of the table that cannot be read: none, unless the table is broken.
#[must_use]
pub fn broken_lines() -> &'static [&'static str] {
    &LIBRARY.get_or_init(load).1
}

/// A function by name, whatever the case.
#[must_use]
pub fn function(name: &str) -> Option<&'static Function> {
    functions()
        .iter()
        .find(|f| f.name.eq_ignore_ascii_case(name))
}
