// SPDX-License-Identifier: AGPL-3.0-or-later
//! The parser: tokens to a syntax tree, by recursive descent over the grammar of
//! expression-language.md. It reports the first error and does not recover.

use crate::error::{Code, Diagnostic, Span};
use crate::lexer::{Lexed, Op, Tok, Token, lex};
use crate::syntax::{
    BinaryOp, CellPart, Line, Name, Node, NodeKind, Reference, TableRef, Target, UnaryOp,
};

/// The longest text parsed, in characters.
pub const MAX_LEN: usize = 100_000;
/// The deepest nesting of parentheses, calls and unary signs: Excel's own limit.
pub const MAX_NEST: usize = 64;

const MAX_COLUMN: u32 = 16_384;
const MAX_ROW: u32 = 1_048_576;

/// A parsed expression: the text, the tokens that cover it (white space and comments included)
/// and the tree.
#[derive(Clone, Debug)]
pub struct Parsed {
    source: String,
    tokens: Vec<Span>,
    has_equals: bool,
    tree: Node,
}

impl Parsed {
    /// The syntax tree, without the leading `=`.
    #[must_use]
    pub fn tree(&self) -> &Node {
        &self.tree
    }

    /// Whether the text began with `=`.
    #[must_use]
    pub fn has_equals(&self) -> bool {
        self.has_equals
    }

    /// The text as written, rebuilt from the tokens: comments and spacing included.
    #[must_use]
    pub fn to_text(&self) -> String {
        let chars: Vec<char> = self.source.chars().collect();
        let mut out = String::with_capacity(self.source.len());
        for span in &self.tokens {
            out.extend(&chars[span.start..span.end]);
        }
        out
    }

    /// The expression printed from the tree, see [`Node::canonical`].
    #[must_use]
    pub fn canonical(&self) -> String {
        self.tree.canonical()
    }

    /// The number of characters of the text.
    #[must_use]
    pub fn len(&self) -> usize {
        self.tokens.last().map_or(0, |span| span.end)
    }

    #[must_use]
    pub fn is_empty(&self) -> bool {
        self.len() == 0
    }
}

/// Parses an expression, with or without its leading `=`.
///
/// # Errors
/// The first error of the text, with its span.
pub fn parse(text: &str) -> Result<Parsed, Diagnostic> {
    if text.chars().nth(MAX_LEN).is_some() {
        let length = text.chars().count();
        return Err(Diagnostic::new(Code::TooLong, Span::new(MAX_LEN, length)));
    }
    let chars: Vec<char> = text.chars().collect();
    let Lexed { tokens, error } = lex(&chars);
    let significant: Vec<&Token> = tokens.iter().filter(|t| t.tok != Tok::Trivia).collect();
    let mut parser = Parser {
        sig: significant,
        pos: 0,
        nest: 0,
        length: chars.len(),
        lex_error: error,
    };
    let has_equals = parser.accept(Op::Eq);
    if parser.pos >= parser.sig.len() {
        return Err(parser.lex_error.take().unwrap_or_else(|| {
            Diagnostic::new(Code::EmptyExpression, Span::new(chars.len(), chars.len()))
        }));
    }
    let tree = parser.expression()?;
    if parser.pos < parser.sig.len() {
        return Err(parser.unexpected());
    }
    if let Some(error) = parser.lex_error.take() {
        return Err(error);
    }
    let spans: Vec<Span> = tokens.iter().map(|t| t.span).collect();
    Ok(Parsed {
        source: text.to_owned(),
        tokens: spans,
        has_equals,
        tree,
    })
}

struct Parser<'t> {
    sig: Vec<&'t Token>,
    pos: usize,
    nest: usize,
    length: usize,
    lex_error: Option<Diagnostic>,
}

/// The binary operators of each precedence level, loosest first.
const LEVELS: [&[(Op, BinaryOp)]; 4] = [
    &[
        (Op::Eq, BinaryOp::Eq),
        (Op::Ne, BinaryOp::Ne),
        (Op::Le, BinaryOp::Le),
        (Op::Ge, BinaryOp::Ge),
        (Op::Lt, BinaryOp::Lt),
        (Op::Gt, BinaryOp::Gt),
    ],
    &[(Op::Amp, BinaryOp::Concat)],
    &[(Op::Plus, BinaryOp::Add), (Op::Minus, BinaryOp::Sub)],
    &[(Op::Star, BinaryOp::Mul), (Op::Slash, BinaryOp::Div)],
];
const POWER: (Op, BinaryOp) = (Op::Caret, BinaryOp::Pow);

/// A cell reference endpoint, before it is known whether it is alone or half of a range.
#[derive(Clone, Copy)]
enum Endpoint {
    Cell(CellPart),
    Column(Line),
    Row(Line),
}

fn column_index(letters: &str) -> Option<u32> {
    if letters.is_empty() || letters.len() > 3 || !letters.chars().all(|c| c.is_ascii_alphabetic())
    {
        return None;
    }
    let index = letters.chars().fold(0u32, |acc, c| {
        acc * 26 + (c.to_ascii_uppercase() as u32 - 'A' as u32 + 1)
    });
    (index <= MAX_COLUMN).then_some(index)
}

fn row_index(digits: &str) -> Option<u32> {
    if digits.is_empty() || digits.len() > 8 || !digits.chars().all(|c| c.is_ascii_digit()) {
        return None;
    }
    let row: u32 = digits.parse().ok()?;
    (1..=MAX_ROW).contains(&row).then_some(row)
}

/// Splits `A1` into its column and row, if it is a valid cell.
fn cell_text(text: &str) -> Option<(u32, u32)> {
    let letters = text
        .find(|c: char| !c.is_ascii_alphabetic())
        .unwrap_or(text.len());
    Some((
        column_index(&text[..letters])?,
        row_index(&text[letters..])?,
    ))
}

impl<'t> Parser<'t> {
    fn peek(&self) -> Option<&'t Token> {
        self.sig.get(self.pos).copied()
    }

    fn peek_at(&self, offset: usize) -> Option<&'t Token> {
        self.sig.get(self.pos + offset).copied()
    }

    fn peek_op(&self) -> Option<Op> {
        match self.peek()?.tok {
            Tok::Op(op) => Some(op),
            _ => None,
        }
    }

    fn accept(&mut self, op: Op) -> bool {
        if self.peek_op() == Some(op) {
            self.pos += 1;
            true
        } else {
            false
        }
    }

    fn end_error(&mut self) -> Diagnostic {
        self.lex_error.clone().unwrap_or_else(|| {
            Diagnostic::new(Code::UnexpectedEnd, Span::new(self.length, self.length))
        })
    }

    /// The error of the token at the cursor, or of the end of the text.
    fn unexpected(&mut self) -> Diagnostic {
        match self.peek() {
            Some(token) => Diagnostic::new(Code::UnexpectedToken, token.span),
            None => self.end_error(),
        }
    }

    fn expect(&mut self, op: Op) -> Result<Span, Diagnostic> {
        match self.peek() {
            Some(token) if token.tok == Tok::Op(op) => {
                self.pos += 1;
                Ok(token.span)
            }
            _ => Err(self.unexpected()),
        }
    }

    fn previous_end(&self) -> usize {
        self.pos
            .checked_sub(1)
            .and_then(|at| self.sig.get(at))
            .map_or(0, |t| t.span.end)
    }

    fn enter(&mut self, span: Span) -> Result<(), Diagnostic> {
        self.nest += 1;
        if self.nest > MAX_NEST {
            return Err(Diagnostic::new(Code::TooDeep, span));
        }
        Ok(())
    }

    fn expression(&mut self) -> Result<Node, Diagnostic> {
        self.level(0)
    }

    fn level(&mut self, level: usize) -> Result<Node, Diagnostic> {
        let operators: &[(Op, BinaryOp)] = if level < LEVELS.len() {
            LEVELS[level]
        } else {
            std::slice::from_ref(&POWER)
        };
        let operand = |parser: &mut Self| {
            if level < LEVELS.len() {
                parser.level(level + 1)
            } else {
                parser.unary()
            }
        };
        let first = if level < LEVELS.len() {
            self.level(level + 1)?
        } else {
            self.unary()?
        };
        let mut rest = Vec::new();
        while let Some(op) = self.peek_op() {
            let Some((_, binary)) = operators.iter().find(|(symbol, _)| *symbol == op) else {
                break;
            };
            self.pos += 1;
            rest.push((*binary, operand(self)?));
        }
        let Some((_, last)) = rest.last() else {
            return Ok(first);
        };
        let span = first.span.to(last.span);
        Ok(Node {
            span,
            kind: NodeKind::Chain {
                first: Box::new(first),
                rest,
            },
        })
    }

    fn unary(&mut self) -> Result<Node, Diagnostic> {
        let sign = match self.peek() {
            Some(Token {
                tok: Tok::Op(Op::Minus),
                span,
            }) => Some((UnaryOp::Neg, *span)),
            Some(Token {
                tok: Tok::Op(Op::Plus),
                span,
            }) => Some((UnaryOp::Pos, *span)),
            _ => None,
        };
        if let Some((op, span)) = sign {
            self.pos += 1;
            self.enter(span)?;
            let operand = self.unary()?;
            self.nest -= 1;
            return Ok(Node {
                span: span.to(operand.span),
                kind: NodeKind::Unary {
                    op,
                    operand: Box::new(operand),
                },
            });
        }
        let mut node = self.primary()?;
        let mut count = 0;
        let mut end = node.span.end;
        while let Some(token) = self.peek().filter(|t| t.tok == Tok::Op(Op::Percent)) {
            self.pos += 1;
            count += 1;
            end = token.span.end;
        }
        if count > 0 {
            node = Node {
                span: Span::new(node.span.start, end),
                kind: NodeKind::Percent {
                    operand: Box::new(node),
                    count,
                },
            };
        }
        Ok(node)
    }

    fn primary(&mut self) -> Result<Node, Diagnostic> {
        let Some(token) = self.peek() else {
            return Err(self.end_error());
        };
        let span = token.span;
        match &token.tok {
            Tok::Number(text) => {
                if text.chars().all(|c| c.is_ascii_digit())
                    && self.peek_at(1).is_some_and(|t| t.tok == Tok::Op(Op::Colon))
                {
                    return self.reference(None, span);
                }
                self.pos += 1;
                number_node(text, span)
            }
            Tok::Text(text) => {
                self.pos += 1;
                Ok(Node {
                    span,
                    kind: NodeKind::Text(text.clone()),
                })
            }
            Tok::Bracket(field) => {
                self.pos += 1;
                Ok(Node {
                    span,
                    kind: NodeKind::Column {
                        dataset: None,
                        field: Name {
                            text: field.clone(),
                            span,
                        },
                    },
                })
            }
            Tok::Quoted(name) => {
                self.pos += 1;
                self.after_name(Name {
                    text: name.clone(),
                    span,
                })
            }
            Tok::Ident(text) => self.identifier(text, span),
            Tok::Op(Op::LParen) => {
                self.pos += 1;
                self.enter(span)?;
                let inner = self.expression()?;
                let close = self.expect(Op::RParen)?;
                self.nest -= 1;
                Ok(Node {
                    span: span.to(close),
                    kind: NodeKind::Group(Box::new(inner)),
                })
            }
            Tok::Op(Op::LBrace) => self.array(),
            Tok::Op(Op::Dollar) => self.reference(None, span),
            Tok::Op(_) | Tok::Trivia => Err(self.unexpected()),
        }
    }

    fn identifier(&mut self, text: &str, span: Span) -> Result<Node, Diagnostic> {
        if self
            .peek_at(1)
            .is_some_and(|t| t.tok == Tok::Op(Op::LParen))
        {
            self.pos += 2;
            return self.call(text, span);
        }
        if text.eq_ignore_ascii_case("TRUE") || text.eq_ignore_ascii_case("FALSE") {
            self.pos += 1;
            return Ok(Node {
                span,
                kind: NodeKind::Boolean(text.eq_ignore_ascii_case("TRUE")),
            });
        }
        if matches!(
            self.peek_at(1),
            Some(Token {
                tok: Tok::Bracket(_) | Tok::Op(Op::Bang),
                ..
            })
        ) {
            self.pos += 1;
            return self.after_name(Name {
                text: text.to_owned(),
                span,
            });
        }
        if let Some(node) = self.try_reference(None, span)? {
            return Ok(node);
        }
        self.pos += 1;
        Ok(Node {
            span,
            kind: NodeKind::Name(text.to_owned()),
        })
    }

    /// After a dataset, table or tab name: its `[column]`, or `!` and the cell.
    fn after_name(&mut self, name: Name) -> Result<Node, Diagnostic> {
        match self.peek() {
            Some(Token {
                tok: Tok::Bracket(inside),
                span: bracket,
            }) => {
                self.pos += 1;
                Ok(column_or_table(name, inside, *bracket))
            }
            Some(Token {
                tok: Tok::Op(Op::Bang),
                ..
            }) => {
                self.pos += 1;
                let start = name.span;
                match self.peek() {
                    Some(token) => {
                        let first = token.span;
                        match self.try_reference(Some(name), start)? {
                            Some(node) => Ok(node),
                            None => Err(Diagnostic::new(Code::UnexpectedToken, first)),
                        }
                    }
                    None => Err(self.end_error()),
                }
            }
            _ => Err(self.unexpected()),
        }
    }

    fn call(&mut self, name: &str, name_span: Span) -> Result<Node, Diagnostic> {
        let open = self.sig[self.pos - 1].span;
        self.enter(open)?;
        let mut args = Vec::new();
        if self.peek_op() != Some(Op::RParen) {
            loop {
                if matches!(self.peek_op(), Some(Op::Comma | Op::RParen)) {
                    let at = self.previous_end();
                    args.push(Node {
                        span: Span::new(at, at),
                        kind: NodeKind::Omitted,
                    });
                } else {
                    args.push(self.expression()?);
                }
                if self.accept(Op::Comma) {
                    continue;
                }
                break;
            }
        }
        let close = self.expect(Op::RParen)?;
        self.nest -= 1;
        Ok(Node {
            span: name_span.to(close),
            kind: NodeKind::Call {
                name: name.to_uppercase(),
                name_span,
                args,
            },
        })
    }

    fn array(&mut self) -> Result<Node, Diagnostic> {
        let open = self.sig[self.pos].span;
        self.pos += 1;
        let mut rows: Vec<Vec<Node>> = Vec::new();
        let mut row: Vec<Node> = Vec::new();
        loop {
            row.push(self.constant()?);
            match self.peek_op() {
                Some(Op::Comma) => self.pos += 1,
                Some(Op::Semi | Op::RBrace) => {
                    let width = rows.first().map_or(row.len(), Vec::len);
                    if row.len() != width {
                        let span = row[0].span.to(row[row.len() - 1].span);
                        return Err(Diagnostic::new(Code::ArrayNotRectangular, span));
                    }
                    rows.push(std::mem::take(&mut row));
                    if self.accept(Op::Semi) {
                        continue;
                    }
                    let close = self.expect(Op::RBrace)?;
                    return Ok(Node {
                        span: open.to(close),
                        kind: NodeKind::Array(rows),
                    });
                }
                _ => return Err(self.unexpected()),
            }
        }
    }

    /// A constant of an array: a number with an optional sign, a text or a boolean.
    fn constant(&mut self) -> Result<Node, Diagnostic> {
        let Some(token) = self.peek() else {
            return Err(self.end_error());
        };
        let span = token.span;
        match &token.tok {
            Tok::Number(text) => {
                self.pos += 1;
                number_node(text, span)
            }
            Tok::Op(sign @ (Op::Plus | Op::Minus)) => {
                let digits = self.peek_at(1).and_then(|t| match &t.tok {
                    Tok::Number(text) if t.span.start == span.end => Some((text, t.span)),
                    _ => None,
                });
                let Some((text, number_span)) = digits else {
                    if let Some(next) = self.peek_at(1) {
                        return Err(Diagnostic::new(Code::UnexpectedToken, next.span));
                    }
                    self.pos += 1;
                    return Err(self.end_error());
                };
                self.pos += 2;
                let sign = if *sign == Op::Minus { "-" } else { "+" };
                let mut node = number_node(text, number_span)?;
                if let NodeKind::Number { value, text } = &mut node.kind {
                    *value = if sign == "-" { -*value } else { *value };
                    *text = format!("{sign}{text}");
                }
                node.span = span.to(number_span);
                Ok(node)
            }
            Tok::Text(text) => {
                self.pos += 1;
                Ok(Node {
                    span,
                    kind: NodeKind::Text(text.clone()),
                })
            }
            Tok::Ident(text)
                if text.eq_ignore_ascii_case("TRUE") || text.eq_ignore_ascii_case("FALSE") =>
            {
                self.pos += 1;
                Ok(Node {
                    span,
                    kind: NodeKind::Boolean(text.eq_ignore_ascii_case("TRUE")),
                })
            }
            _ => Err(self.unexpected()),
        }
    }

    /// A cell, range, column range or row range starting at the cursor, or `None` when the tokens
    /// are not a reference (a name, a number). `from` is where the node starts.
    fn try_reference(
        &mut self,
        sheet: Option<Name>,
        from: Span,
    ) -> Result<Option<Node>, Diagnostic> {
        let start_pos = self.pos;
        let Some(first) = self.endpoint(false)? else {
            return Ok(None);
        };
        let colon = self.peek_op() == Some(Op::Colon);
        // Whole columns and rows exist only as `A:A` and `1:1`; alone, they are a name or a number.
        if !matches!(first, Endpoint::Cell(_)) && !colon {
            self.pos = start_pos;
            return Ok(None);
        }
        Ok(Some(self.finish_reference(sheet, from, first, colon)?))
    }

    /// A reference that the caller knows starts here (`$`, or a row number before `:`).
    fn reference(&mut self, sheet: Option<Name>, from: Span) -> Result<Node, Diagnostic> {
        let Some(first) = self.endpoint(true)? else {
            return Err(self.unexpected());
        };
        let colon = self.peek_op() == Some(Op::Colon);
        if !matches!(first, Endpoint::Cell(_)) && !colon {
            return Err(Diagnostic::new(Code::InvalidReference, from));
        }
        self.finish_reference(sheet, from, first, colon)
    }

    fn finish_reference(
        &mut self,
        sheet: Option<Name>,
        from: Span,
        first: Endpoint,
        colon: bool,
    ) -> Result<Node, Diagnostic> {
        let target = if colon {
            self.pos += 1;
            let at = self.peek().map(|t| t.span);
            let Some(second) = self.endpoint(false)? else {
                return Err(match at {
                    Some(span) => Diagnostic::new(Code::UnexpectedToken, span),
                    None => self.end_error(),
                });
            };
            match (first, second) {
                (Endpoint::Cell(a), Endpoint::Cell(b)) => Target::Range(a, b),
                (Endpoint::Column(a), Endpoint::Column(b)) => Target::Columns(a, b),
                (Endpoint::Row(a), Endpoint::Row(b)) => Target::Rows(a, b),
                _ => {
                    return Err(Diagnostic::new(
                        Code::UnexpectedToken,
                        at.unwrap_or_default(),
                    ));
                }
            }
        } else if let Endpoint::Cell(cell) = first {
            Target::Cell(cell)
        } else {
            return Err(Diagnostic::new(Code::InvalidReference, from));
        };
        let last = self.sig[self.pos - 1].span;
        let mut end = last.end;
        let mut spill = false;
        if let Some(token) = self
            .peek()
            .filter(|t| t.tok == Tok::Op(Op::Hash) && t.span.start == last.end)
        {
            self.pos += 1;
            spill = true;
            end = token.span.end;
        }
        Ok(Node {
            span: Span::new(
                sheet.as_ref().map_or(from.start, |name| name.span.start),
                end,
            ),
            kind: NodeKind::Reference(Reference {
                sheet,
                target,
                spill,
            }),
        })
    }

    /// One end of a reference: `A1`, `$A$1`, `A`, `$A`, `3`, `$3`. `None` when the tokens at the
    /// cursor are not one (nothing is consumed); a malformed `$` is an error.
    fn endpoint(&mut self, certain: bool) -> Result<Option<Endpoint>, Diagnostic> {
        let Some(first) = self.peek() else {
            return Ok(None);
        };
        let dollar = first.tok == Tok::Op(Op::Dollar);
        let (absolute, body, body_at) = if dollar {
            match adjacent(first.span, self.peek_at(1)) {
                Some(body) => (true, body, 1),
                None => return Err(Diagnostic::new(Code::InvalidReference, first.span)),
            }
        } else {
            (false, first, 0)
        };
        let bad = || Diagnostic::new(Code::InvalidReference, first.span);
        match &body.tok {
            Tok::Ident(text) => {
                if let Some((column, row)) = cell_text(text) {
                    self.pos += body_at + 1;
                    return Ok(Some(Endpoint::Cell(CellPart {
                        column,
                        column_absolute: absolute,
                        row,
                        row_absolute: false,
                    })));
                }
                let Some(column) = column_index(text) else {
                    return if dollar { Err(bad()) } else { Ok(None) };
                };
                // `A$1`, `$A$1`: the dollar of the row, then the row.
                if let Some(second) = adjacent(body.span, self.peek_at(body_at + 1))
                    .filter(|t| t.tok == Tok::Op(Op::Dollar))
                {
                    let row =
                        adjacent(second.span, self.peek_at(body_at + 2)).and_then(|t| {
                            match &t.tok {
                                Tok::Number(digits) => row_index(digits),
                                _ => None,
                            }
                        });
                    return match row {
                        Some(row) => {
                            self.pos += body_at + 3;
                            Ok(Some(Endpoint::Cell(CellPart {
                                column,
                                column_absolute: absolute,
                                row,
                                row_absolute: true,
                            })))
                        }
                        None => Err(Diagnostic::new(Code::InvalidReference, second.span)),
                    };
                }
                self.pos += body_at + 1;
                Ok(Some(Endpoint::Column(Line {
                    index: column,
                    absolute,
                })))
            }
            Tok::Number(digits) if digits.chars().all(|c| c.is_ascii_digit()) => {
                match row_index(digits) {
                    Some(row) => {
                        self.pos += body_at + 1;
                        Ok(Some(Endpoint::Row(Line {
                            index: row,
                            absolute,
                        })))
                    }
                    None if dollar || certain => Err(bad()),
                    None => Ok(None),
                }
            }
            _ if dollar => Err(bad()),
            _ => Ok(None),
        }
    }
}

/// The token that follows `previous` with nothing between them.
fn adjacent(previous: Span, next: Option<&Token>) -> Option<&Token> {
    next.filter(|t| t.span.start == previous.end)
}

fn number_node(text: &str, span: Span) -> Result<Node, Diagnostic> {
    match text.parse::<f64>() {
        Ok(value) if value.is_finite() => Ok(Node {
            span,
            kind: NodeKind::Number {
                value,
                text: text.to_owned(),
            },
        }),
        _ => Err(Diagnostic::new(Code::NumberOutOfRange, span)),
    }
}

/// `Dataset[inside]`: a column, or a sheet table reference when `inside` starts with `@` or `#`.
fn column_or_table(name: Name, inside: &str, bracket: Span) -> Node {
    let span = name.span.to(bracket);
    let table = |special: Option<String>, this_row: bool, field: Option<String>| Node {
        span,
        kind: NodeKind::Table(TableRef {
            table: name.clone(),
            special,
            this_row,
            field,
        }),
    };
    if let Some(field) = inside.strip_prefix('@') {
        return table(None, true, Some(field.to_owned()));
    }
    if let Some(rest) = inside.strip_prefix('#') {
        let (keyword, field) = match rest.split_once(',') {
            Some((keyword, field)) => (keyword, Some(field)),
            None => (rest, None),
        };
        if !keyword.is_empty()
            && keyword
                .chars()
                .all(|c| c.is_ascii_alphanumeric() || c == ' ')
        {
            let (this_row, field) = match field {
                Some(field) => match field.strip_prefix('@') {
                    Some(field) => (true, Some(field.to_owned())),
                    None => (false, Some(field.to_owned())),
                },
                None => (false, None),
            };
            return table(Some(keyword.to_owned()), this_row, field);
        }
    }
    Node {
        span,
        kind: NodeKind::Column {
            dataset: Some(name),
            field: Name {
                text: inside.to_owned(),
                span: bracket,
            },
        },
    }
}
