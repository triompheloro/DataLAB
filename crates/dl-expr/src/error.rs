// SPDX-License-Identifier: AGPL-3.0-or-later
//! Error codes and diagnostics: a stable code, the character span, and the parameters that name
//! the function or the column at fault (`FR-EXPR-009`).
//!
//! The text of a diagnostic shown to a person comes from the translation files, by code and
//! parameters. `Display` gives an English rendering for logs and tests only.

use std::fmt;

/// A range of characters (not bytes) of the expression text, `start` included, `end` excluded.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash)]
pub struct Span {
    pub start: usize,
    pub end: usize,
}

impl Span {
    #[must_use]
    pub fn new(start: usize, end: usize) -> Self {
        Self { start, end }
    }

    /// The smallest span holding both.
    #[must_use]
    pub fn to(self, other: Span) -> Span {
        Span::new(self.start.min(other.start), self.end.max(other.end))
    }
}

macro_rules! codes {
    ($($(#[$doc:meta])* $variant:ident => $name:literal,)*) => {
        /// The stable code of an error. The names never change once released.
        #[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
        pub enum Code {
            $($(#[$doc])* $variant,)*
        }

        impl Code {
            /// Every code, in declaration order.
            pub const ALL: &'static [Code] = &[$(Code::$variant,)*];

            /// The stable name of the code.
            #[must_use]
            pub fn as_str(self) -> &'static str {
                match self {
                    $(Code::$variant => $name,)*
                }
            }
        }
    };
}

codes! {
    /// A token that the grammar does not allow here.
    UnexpectedToken => "unexpected_token",
    /// The text ends where the grammar expects more.
    UnexpectedEnd => "unexpected_end",
    /// A character that is not part of the language.
    UnexpectedCharacter => "unexpected_character",
    /// A text literal without its closing quote.
    UnterminatedText => "unterminated_text",
    /// A `[...]` without its closing bracket.
    UnterminatedBracket => "unterminated_bracket",
    /// A `'...'` name without its closing quote.
    UnterminatedQuote => "unterminated_quote",
    /// A `/* ... */` comment without its end.
    UnterminatedComment => "unterminated_comment",
    /// Nothing but white space and comments.
    EmptyExpression => "empty_expression",
    /// A number that is not finite as a 64-bit float.
    NumberOutOfRange => "number_out_of_range",
    /// A malformed cell, column or row reference.
    InvalidReference => "invalid_reference",
    /// An array constant whose rows differ in length.
    ArrayNotRectangular => "array_not_rectangular",
    /// More nested levels than the parser accepts.
    TooDeep => "too_deep",
    /// A text longer than the parser accepts.
    TooLong => "too_long",
    /// A function that does not exist.
    UnknownFunction => "unknown_function",
    /// A dataset that is not in the schema.
    UnknownDataset => "unknown_dataset",
    /// A column or measure that is not in the schema.
    UnknownColumn => "unknown_column",
    /// A name that is neither a named range, a parameter nor a dataset.
    UnknownName => "unknown_name",
    /// A bare reference that is both a column of the owner dataset and a measure.
    AmbiguousReference => "ambiguous_reference",
    /// A call with an argument count the function does not accept.
    WrongArgumentCount => "wrong_argument_count",
    /// A value that cannot be converted to the type the operator or function needs.
    TypeMismatch => "type_mismatch",
    /// The branches of `IF`, `IFS`, `SWITCH`, `IFERROR`... that have no common type.
    BranchTypeMismatch => "branch_type_mismatch",
    /// An argument of the wrong kind: a column reference, a dataset name.
    InvalidArgument => "invalid_argument",
    /// A function that exists only in sheets, used in a dataset.
    NotAvailableInContext => "not_available_in_context",
    /// A construct that the context does not allow: an array in a dataset, `ALL()` in a row.
    NotAllowedInContext => "not_allowed_in_context",
    /// A column in an aggregate expression outside an aggregation function.
    ColumnOutsideAggregation => "column_outside_aggregation",
    /// An aggregation function where a value per row is expected.
    AggregateInRowContext => "aggregate_in_row_context",
    /// A measure where a value per row is expected.
    MeasureInRowContext => "measure_in_row_context",
    /// A column of another dataset in a row expression, outside `RELATED` and the lookups.
    ForeignColumnInRow => "foreign_column_in_row",
    /// `CALCULATE` nested more than 8 levels.
    CalculateTooDeep => "calculate_too_deep",
    /// A constant regular expression, or the replacement of one, that RE2 or the subset of
    /// DataLab refuses. Parameters: `function`, `argument`, `reason`, and `offset` (characters).
    InvalidPattern => "invalid_pattern",
    /// A constant format that cannot be applied. Parameters: as `invalid_pattern`.
    InvalidFormat => "invalid_format",
    /// A well-typed expression that this version of the compiler does not turn into a plan:
    /// a function of a later work package, dates in arithmetic, a decimal division. Parameters:
    /// `function` or `operator`, and `reason`.
    NotCompiled => "not_compiled",
}

/// One error: its code, where it is, and the names it concerns.
///
/// Parameters, by key: `function`, `column`, `dataset`, `suggestion` (the close name, when one
/// exists), `argument` (1-based position), `expected` and `found` (type names), `operator`,
/// `min`, `max` and `got` (argument counts), `reason` and `offset` (a pattern or a format).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Diagnostic {
    pub code: Code,
    pub span: Span,
    pub params: Vec<(&'static str, String)>,
}

impl Diagnostic {
    #[must_use]
    pub fn new(code: Code, span: Span) -> Self {
        Self {
            code,
            span,
            params: Vec::new(),
        }
    }

    /// Adds a parameter.
    #[must_use]
    pub fn with(mut self, key: &'static str, value: impl Into<String>) -> Self {
        self.params.push((key, value.into()));
        self
    }

    /// The value of a parameter.
    #[must_use]
    pub fn param(&self, key: &str) -> Option<&str> {
        self.params
            .iter()
            .find(|(name, _)| *name == key)
            .map(|(_, value)| value.as_str())
    }

    /// The function or column the error names.
    #[must_use]
    pub fn subject(&self) -> Option<&str> {
        self.param("function")
            .or_else(|| self.param("column"))
            .or_else(|| self.param("dataset"))
    }
}

impl Diagnostic {
    /// The rendering of a pattern or a format that cannot be applied.
    fn english_text(&self) -> String {
        let name = |key: &str| self.param(key).unwrap_or("?");
        let what = if self.code == Code::InvalidPattern {
            "pattern"
        } else {
            "format"
        };
        format!(
            "argument {} of {} is not a valid {what} ({})",
            name("argument"),
            name("function"),
            name("reason")
        )
    }

    /// The English rendering of the code and its parameters.
    fn english(&self) -> String {
        let name = |key: &str| self.param(key).unwrap_or("?");
        match self.code {
            Code::UnknownFunction => format!("unknown function {}", name("function")),
            Code::UnknownDataset => format!("unknown dataset {}", name("dataset")),
            Code::UnknownColumn => match self.param("dataset") {
                Some(dataset) => format!("unknown column {dataset}[{}]", name("column")),
                None => format!("unknown column [{}]", name("column")),
            },
            Code::UnknownName => format!("unknown name {}", name("name")),
            Code::AmbiguousReference => {
                format!("[{}] is both a column and a measure", name("column"))
            }
            Code::WrongArgumentCount => {
                let accepted = match self.param("max") {
                    Some(max) if max == name("min") => max.to_owned(),
                    Some(max) => format!("{} to {max}", name("min")),
                    None => format!("{} or more", name("min")),
                };
                format!(
                    "{} takes {accepted} arguments, {} given",
                    name("function"),
                    name("got")
                )
            }
            Code::TypeMismatch => match self.param("function") {
                Some(function) => format!(
                    "argument {} of {function} must be {}, not {}",
                    name("argument"),
                    name("expected"),
                    name("found")
                ),
                None => format!(
                    "operator {} needs {}, not {}",
                    name("operator"),
                    name("expected"),
                    name("found")
                ),
            },
            Code::BranchTypeMismatch => format!(
                "{}: argument {} has type {}, which does not fit the other branches ({})",
                name("function"),
                name("argument"),
                name("found"),
                name("expected")
            ),
            Code::InvalidArgument => match self.param("function") {
                Some(function) => format!(
                    "argument {} of {function} must be {}",
                    name("argument"),
                    name("expected")
                ),
                None => "a dataset name is not a value".to_owned(),
            },
            Code::NotAvailableInContext => format!("{} exists only in sheets", name("function")),
            Code::NotAllowedInContext => match self.param("function") {
                Some(function) => format!("{function} is not allowed here"),
                None => "this is not allowed here".to_owned(),
            },
            Code::ColumnOutsideAggregation => {
                format!(
                    "column {} must be inside an aggregation function",
                    name("column")
                )
            }
            Code::AggregateInRowContext => {
                format!(
                    "{} aggregates, and a value per row is expected here",
                    name("function")
                )
            }
            Code::MeasureInRowContext => format!(
                "measure {} cannot be used in a row expression",
                name("column")
            ),
            Code::ForeignColumnInRow => format!(
                "column {}[{}] needs RELATED",
                name("dataset"),
                name("column")
            ),
            Code::InvalidPattern | Code::InvalidFormat => self.english_text(),
            Code::CalculateTooDeep => format!("{} is nested more than 8 levels", name("function")),
            Code::NotCompiled => match (self.param("function"), self.param("operator")) {
                (Some(function), _) if !function.is_empty() => {
                    format!("{function} is not compiled yet ({})", name("reason"))
                }
                (_, Some(operator)) => {
                    format!(
                        "operator {operator} is not compiled yet ({})",
                        name("reason")
                    )
                }
                _ => format!("this is not compiled yet ({})", name("reason")),
            },
            other => other.as_str().replace('_', " "),
        }
    }
}

impl fmt::Display for Diagnostic {
    fn fmt(&self, out: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(out, "{}", self.english())?;
        if let Some(suggestion) = self.param("suggestion") {
            write!(out, "; did you mean {suggestion}?")?;
        }
        write!(out, " (at {}..{})", self.span.start, self.span.end)
    }
}

impl std::error::Error for Diagnostic {}
