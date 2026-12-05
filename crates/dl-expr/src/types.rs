// SPDX-License-Identifier: AGPL-3.0-or-later
//! The types of the language and the conversions between them (expression-language.md, "Types").

/// A type of a value, or of an expression.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Type {
    /// 64-bit integer.
    Integer,
    /// 64-bit floating point.
    Number,
    /// Fixed-point decimal.
    Decimal,
    Text,
    Boolean,
    Date,
    DateTime,
    Time,
    /// The result of subtracting two date-times.
    Duration,
    /// The absence of a value (an omitted argument).
    Empty,
    /// A sheet error value.
    Error,
    /// A rectangle of values, in sheets.
    Array,
    /// A filter modifier of `CALCULATE`.
    Filter,
    /// A dataset named where a value is expected; never the type of a value.
    Dataset,
    /// Not known statically: sheet values, and the result of an expression that has an error.
    Any,
}

impl Type {
    /// The name used in schemas and diagnostics.
    #[must_use]
    pub fn as_str(self) -> &'static str {
        match self {
            Type::Integer => "integer",
            Type::Number => "number",
            Type::Decimal => "decimal",
            Type::Text => "text",
            Type::Boolean => "boolean",
            Type::Date => "date",
            Type::DateTime => "datetime",
            Type::Time => "time",
            Type::Duration => "duration",
            Type::Empty => "empty",
            Type::Error => "error",
            Type::Array => "array",
            Type::Filter => "filter",
            Type::Dataset => "dataset",
            Type::Any => "any",
        }
    }

    #[must_use]
    pub fn from_name(name: &str) -> Option<Type> {
        Some(match name {
            "integer" => Type::Integer,
            "number" => Type::Number,
            "decimal" => Type::Decimal,
            "text" => Type::Text,
            "boolean" => Type::Boolean,
            "date" => Type::Date,
            "datetime" => Type::DateTime,
            "time" => Type::Time,
            "duration" => Type::Duration,
            "empty" => Type::Empty,
            "error" => Type::Error,
            "array" => Type::Array,
            "filter" => Type::Filter,
            "dataset" => Type::Dataset,
            "any" => Type::Any,
            _ => return None,
        })
    }

    /// A type of a column or a value that can be stored.
    #[must_use]
    pub fn is_scalar(self) -> bool {
        !matches!(
            self,
            Type::Array | Type::Filter | Type::Dataset | Type::Error
        )
    }

    /// `integer`, `number`, `decimal`.
    #[must_use]
    pub fn is_numeric(self) -> bool {
        matches!(self, Type::Integer | Type::Number | Type::Decimal)
    }

    /// `date` and `datetime`.
    #[must_use]
    pub fn is_date_like(self) -> bool {
        matches!(self, Type::Date | Type::DateTime)
    }

    /// The numeric type a value takes in arithmetic, when it converts: `integer`, `decimal` or
    /// `number`. `TRUE` is 1 and empty is 0 (integers), text that looks like a number and a
    /// duration (a number of days) are numbers.
    #[must_use]
    pub fn numeric_class(self) -> Option<Type> {
        match self {
            Type::Integer | Type::Boolean | Type::Empty => Some(Type::Integer),
            Type::Decimal => Some(Type::Decimal),
            Type::Number | Type::Text | Type::Duration => Some(Type::Number),
            _ => None,
        }
    }

    /// Whether a value of this type converts implicitly to `target`, as Excel does: text that
    /// looks like a number is a number, a number is text with `&`, `TRUE` is 1, empty is 0, `""`
    /// or `FALSE`. A conversion that fails at run time is an error value in a sheet and empty
    /// with a warning in a dataset; this is the check that it can be tried at all.
    #[must_use]
    pub fn converts_to(self, target: Type) -> bool {
        if self == target || self == Type::Any || target == Type::Any {
            return true;
        }
        match target {
            Type::Integer | Type::Number | Type::Decimal => self.numeric_class().is_some(),
            Type::Boolean => matches!(
                self,
                Type::Integer | Type::Number | Type::Decimal | Type::Text | Type::Empty
            ),
            Type::Text => self.is_scalar(),
            Type::Date | Type::DateTime => {
                matches!(self, Type::Date | Type::DateTime | Type::Text | Type::Empty)
            }
            Type::Time => matches!(self, Type::Time | Type::DateTime | Type::Text | Type::Empty),
            Type::Duration => matches!(
                self,
                Type::Duration | Type::Number | Type::Integer | Type::Decimal | Type::Empty
            ),
            _ => false,
        }
    }

    /// The one type that holds both, without loss: `integer` and `number` give `number`, `integer`
    /// and `decimal` give `decimal`, `decimal` and `number` give `number`, `date` and `datetime`
    /// give `datetime`. Empty fits any type. `None` when there is none.
    #[must_use]
    pub fn unify(self, other: Type) -> Option<Type> {
        match (self, other) {
            (a, b) if a == b => Some(a),
            (Type::Empty, other) | (other, Type::Empty) => Some(other),
            (Type::Any, _) | (_, Type::Any) => Some(Type::Any),
            (Type::Integer, Type::Decimal) | (Type::Decimal, Type::Integer) => Some(Type::Decimal),
            (a, b) if a.is_numeric() && b.is_numeric() => Some(Type::Number),
            (Type::Date, Type::DateTime) | (Type::DateTime, Type::Date) => Some(Type::DateTime),
            _ => None,
        }
    }
}
