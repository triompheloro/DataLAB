// SPDX-License-Identifier: AGPL-3.0-or-later
//! The syntax tree of an expression, and its two printed forms: the s-expression that the
//! conformance corpus compares, and the canonical text.

pub use crate::error::Span;

/// A name with the place it was written at.
#[derive(Clone, Debug, PartialEq)]
pub struct Name {
    pub text: String,
    pub span: Span,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum UnaryOp {
    Neg,
    Pos,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum BinaryOp {
    Eq,
    Ne,
    Lt,
    Le,
    Gt,
    Ge,
    Concat,
    Add,
    Sub,
    Mul,
    Div,
    Pow,
}

impl BinaryOp {
    /// The operator as written.
    #[must_use]
    pub fn symbol(self) -> &'static str {
        match self {
            BinaryOp::Eq => "=",
            BinaryOp::Ne => "<>",
            BinaryOp::Lt => "<",
            BinaryOp::Le => "<=",
            BinaryOp::Gt => ">",
            BinaryOp::Ge => ">=",
            BinaryOp::Concat => "&",
            BinaryOp::Add => "+",
            BinaryOp::Sub => "-",
            BinaryOp::Mul => "*",
            BinaryOp::Div => "/",
            BinaryOp::Pow => "^",
        }
    }

    #[must_use]
    pub fn is_comparison(self) -> bool {
        matches!(
            self,
            BinaryOp::Eq | BinaryOp::Ne | BinaryOp::Lt | BinaryOp::Le | BinaryOp::Gt | BinaryOp::Ge
        )
    }
}

/// A cell: column and row from 1, and whether each is absolute (`$`).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct CellPart {
    pub column: u32,
    pub column_absolute: bool,
    pub row: u32,
    pub row_absolute: bool,
}

/// A whole column or a whole row, with its `$`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Line {
    pub index: u32,
    pub absolute: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Target {
    Cell(CellPart),
    Range(CellPart, CellPart),
    Columns(Line, Line),
    Rows(Line, Line),
}

/// A cell or range reference, possibly on another tab, possibly the spilled range (`#`).
#[derive(Clone, Debug, PartialEq)]
pub struct Reference {
    pub sheet: Option<Name>,
    pub target: Target,
    pub spill: bool,
}

/// A reference to a sheet table: `Orders[@Amount]`, `Orders[#Totals]`, `Orders[#Headers,Amount]`.
#[derive(Clone, Debug, PartialEq)]
pub struct TableRef {
    pub table: Name,
    /// The keyword after `#`, without the `#`.
    pub special: Option<String>,
    /// `@`: the current row.
    pub this_row: bool,
    pub field: Option<String>,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Node {
    pub span: Span,
    pub kind: NodeKind,
}

#[derive(Clone, Debug, PartialEq)]
pub enum NodeKind {
    /// `value` is the number, `text` how it was written (with its sign inside an array).
    Number {
        value: f64,
        text: String,
    },
    Text(String),
    Boolean(bool),
    /// An omitted argument: `IF(a,,b)`.
    Omitted,
    /// Rows of constants.
    Array(Vec<Vec<Node>>),
    /// `name` is in upper case.
    Call {
        name: String,
        name_span: Span,
        args: Vec<Node>,
    },
    /// `Dataset[Field]` or `[Field]`; `field.span` includes the brackets.
    Column {
        dataset: Option<Name>,
        field: Name,
    },
    Table(TableRef),
    /// A named range, a parameter or a dataset name.
    Name(String),
    Reference(Reference),
    Unary {
        op: UnaryOp,
        operand: Box<Node>,
    },
    /// `operand%` written `count` times.
    Percent {
        operand: Box<Node>,
        count: usize,
    },
    /// Operators of one precedence level, applied left to right: `first op1 n1 op2 n2 ...`.
    Chain {
        first: Box<Node>,
        rest: Vec<(BinaryOp, Node)>,
    },
    Group(Box<Node>),
}

impl Node {
    /// The direct children, in order.
    #[must_use]
    pub fn children(&self) -> Vec<&Node> {
        match &self.kind {
            NodeKind::Array(rows) => rows.iter().flatten().collect(),
            NodeKind::Call { args, .. } => args.iter().collect(),
            NodeKind::Unary { operand, .. } | NodeKind::Percent { operand, .. } => vec![operand],
            NodeKind::Group(inner) => vec![inner],
            NodeKind::Chain { first, rest } => std::iter::once(&**first)
                .chain(rest.iter().map(|(_, node)| node))
                .collect(),
            _ => Vec::new(),
        }
    }

    /// The tree as an s-expression, the form of the conformance corpus: `(+ 1 (* 2 3))`.
    #[must_use]
    pub fn to_sexp(&self) -> String {
        let mut out = String::new();
        self.write_sexp(&mut out);
        out
    }

    fn write_sexp(&self, out: &mut String) {
        match &self.kind {
            NodeKind::Number { text, .. } => out.push_str(text),
            NodeKind::Text(text) => out.push_str(&quote_sexp(text)),
            NodeKind::Boolean(value) => out.push_str(if *value { "TRUE" } else { "FALSE" }),
            NodeKind::Omitted => out.push('_'),
            NodeKind::Array(rows) => {
                out.push_str("(array");
                for row in rows {
                    out.push_str(" (");
                    for (at, node) in row.iter().enumerate() {
                        if at > 0 {
                            out.push(' ');
                        }
                        node.write_sexp(out);
                    }
                    out.push(')');
                }
                out.push(')');
            }
            NodeKind::Call { name, args, .. } => {
                out.push('(');
                out.push_str(name);
                for arg in args {
                    out.push(' ');
                    arg.write_sexp(out);
                }
                out.push(')');
            }
            NodeKind::Column { dataset, field } => {
                out.push_str("(col ");
                if let Some(dataset) = dataset {
                    out.push_str(&quote_sexp(&dataset.text));
                    out.push(' ');
                }
                out.push_str(&quote_sexp(&field.text));
                out.push(')');
            }
            NodeKind::Table(table) => {
                out.push_str("(table ");
                out.push_str(&quote_sexp(&table.table.text));
                if let Some(special) = &table.special {
                    out.push_str(" #");
                    out.push_str(special);
                }
                if table.this_row {
                    out.push_str(" @");
                }
                if let Some(field) = &table.field {
                    out.push(' ');
                    out.push_str(&quote_sexp(field));
                }
                out.push(')');
            }
            NodeKind::Name(name) => {
                out.push_str("(name ");
                out.push_str(&quote_sexp(name));
                out.push(')');
            }
            NodeKind::Reference(reference) => reference.write_sexp(out),
            NodeKind::Unary { op, operand } => {
                out.push_str(if *op == UnaryOp::Neg {
                    "(neg "
                } else {
                    "(pos "
                });
                operand.write_sexp(out);
                out.push(')');
            }
            NodeKind::Percent { operand, count } => {
                for _ in 0..*count {
                    out.push_str("(% ");
                }
                operand.write_sexp(out);
                for _ in 0..*count {
                    out.push(')');
                }
            }
            NodeKind::Chain { first, rest } => {
                // Left to right, in linear time: (o3 (o2 (o1 first n1) n2) n3).
                for (op, _) in rest.iter().rev() {
                    out.push('(');
                    out.push_str(op.symbol());
                    out.push(' ');
                }
                first.write_sexp(out);
                for (_, node) in rest {
                    out.push(' ');
                    node.write_sexp(out);
                    out.push(')');
                }
            }
            NodeKind::Group(inner) => {
                out.push_str("(group ");
                inner.write_sexp(out);
                out.push(')');
            }
        }
    }

    /// The expression printed from the tree: operators without spaces, `, ` between arguments,
    /// function names in upper case, no comments. Parsing it gives the same tree.
    #[must_use]
    pub fn canonical(&self) -> String {
        let mut out = String::new();
        self.write_canonical(&mut out);
        out
    }

    fn write_canonical(&self, out: &mut String) {
        match &self.kind {
            NodeKind::Number { text, .. } => out.push_str(text),
            NodeKind::Text(text) => {
                out.push('"');
                out.push_str(&text.replace('"', "\"\""));
                out.push('"');
            }
            NodeKind::Boolean(value) => out.push_str(if *value { "TRUE" } else { "FALSE" }),
            NodeKind::Omitted => {}
            NodeKind::Array(rows) => {
                out.push('{');
                for (at, row) in rows.iter().enumerate() {
                    if at > 0 {
                        out.push_str("; ");
                    }
                    for (index, node) in row.iter().enumerate() {
                        if index > 0 {
                            out.push_str(", ");
                        }
                        node.write_canonical(out);
                    }
                }
                out.push('}');
            }
            NodeKind::Call { name, args, .. } => {
                out.push_str(name);
                out.push('(');
                for (at, arg) in args.iter().enumerate() {
                    if at > 0 {
                        out.push_str(", ");
                    }
                    arg.write_canonical(out);
                }
                out.push(')');
            }
            NodeKind::Column { dataset, field } => {
                if let Some(dataset) = dataset {
                    out.push_str(&quote_name(&dataset.text));
                }
                out.push('[');
                out.push_str(&field.text.replace(']', "]]"));
                out.push(']');
            }
            NodeKind::Table(table) => {
                out.push_str(&quote_name(&table.table.text));
                out.push('[');
                if let Some(special) = &table.special {
                    out.push('#');
                    out.push_str(special);
                    if table.field.is_some() || table.this_row {
                        out.push(',');
                    }
                }
                if table.this_row {
                    out.push('@');
                }
                if let Some(field) = &table.field {
                    out.push_str(&field.replace(']', "]]"));
                }
                out.push(']');
            }
            NodeKind::Name(name) => out.push_str(name),
            NodeKind::Reference(reference) => reference.write_canonical(out),
            NodeKind::Unary { op, operand } => {
                out.push(if *op == UnaryOp::Neg { '-' } else { '+' });
                operand.write_canonical(out);
            }
            NodeKind::Percent { operand, count } => {
                operand.write_canonical(out);
                for _ in 0..*count {
                    out.push('%');
                }
            }
            NodeKind::Chain { first, rest } => {
                first.write_canonical(out);
                for (op, node) in rest {
                    out.push_str(op.symbol());
                    node.write_canonical(out);
                }
            }
            NodeKind::Group(inner) => {
                out.push('(');
                inner.write_canonical(out);
                out.push(')');
            }
        }
    }
}

/// The letters of a column index (1 is `A`).
#[must_use]
pub fn column_letters(mut index: u32) -> String {
    let mut letters = Vec::new();
    while index > 0 {
        index -= 1;
        letters.push(char::from(b'A' + u8::try_from(index % 26).unwrap_or(0)));
        index /= 26;
    }
    letters.iter().rev().collect()
}

impl CellPart {
    fn text(self) -> String {
        format!(
            "{}{}{}{}",
            if self.column_absolute { "$" } else { "" },
            column_letters(self.column),
            if self.row_absolute { "$" } else { "" },
            self.row
        )
    }
}

impl Line {
    fn column_text(self) -> String {
        format!(
            "{}{}",
            if self.absolute { "$" } else { "" },
            column_letters(self.index)
        )
    }

    fn row_text(self) -> String {
        format!("{}{}", if self.absolute { "$" } else { "" }, self.index)
    }
}

impl Reference {
    fn write_sexp(&self, out: &mut String) {
        if self.spill {
            out.push_str("(spill ");
        }
        if let Some(sheet) = &self.sheet {
            out.push_str("(ref ");
            out.push_str(&quote_sexp(&sheet.text));
            out.push(' ');
        }
        match self.target {
            Target::Cell(cell) => {
                out.push_str("(cell ");
                out.push_str(&cell.text());
            }
            Target::Range(a, b) => {
                out.push_str("(range ");
                out.push_str(&a.text());
                out.push(' ');
                out.push_str(&b.text());
            }
            Target::Columns(a, b) => {
                out.push_str("(cols ");
                out.push_str(&a.column_text());
                out.push(' ');
                out.push_str(&b.column_text());
            }
            Target::Rows(a, b) => {
                out.push_str("(rows ");
                out.push_str(&a.row_text());
                out.push(' ');
                out.push_str(&b.row_text());
            }
        }
        out.push(')');
        if self.sheet.is_some() {
            out.push(')');
        }
        if self.spill {
            out.push(')');
        }
    }

    fn write_canonical(&self, out: &mut String) {
        if let Some(sheet) = &self.sheet {
            out.push_str(&quote_name(&sheet.text));
            out.push('!');
        }
        match self.target {
            Target::Cell(cell) => out.push_str(&cell.text()),
            Target::Range(a, b) => {
                out.push_str(&a.text());
                out.push(':');
                out.push_str(&b.text());
            }
            Target::Columns(a, b) => {
                out.push_str(&a.column_text());
                out.push(':');
                out.push_str(&b.column_text());
            }
            Target::Rows(a, b) => {
                out.push_str(&a.row_text());
                out.push(':');
                out.push_str(&b.row_text());
            }
        }
        if self.spill {
            out.push('#');
        }
    }
}

fn quote_sexp(text: &str) -> String {
    let mut out = String::with_capacity(text.len() + 2);
    out.push('"');
    for c in text.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

/// Whether a name can be written without quotes: an identifier that is not `TRUE` or `FALSE`.
fn is_plain(name: &str) -> bool {
    let mut chars = name.chars();
    let starts = chars.next().is_some_and(|c| c.is_alphabetic() || c == '_');
    starts
        && chars.all(|c| c.is_alphanumeric() || c == '_' || c == '.')
        && !name.eq_ignore_ascii_case("TRUE")
        && !name.eq_ignore_ascii_case("FALSE")
}

fn quote_name(name: &str) -> String {
    if is_plain(name) {
        name.to_owned()
    } else {
        format!("'{}'", name.replace('\'', "''"))
    }
}
