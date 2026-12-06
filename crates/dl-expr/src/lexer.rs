// SPDX-License-Identifier: AGPL-3.0-or-later
//! The lexer: characters to tokens, with the white space and comments kept as tokens so that the
//! text can be rebuilt exactly. It stops at the first malformed token and reports it.

use crate::error::{Code, Diagnostic, Span};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Op {
    Plus,
    Minus,
    Star,
    Slash,
    Caret,
    Amp,
    Eq,
    Ne,
    Lt,
    Le,
    Gt,
    Ge,
    Percent,
    LParen,
    RParen,
    Comma,
    Semi,
    LBrace,
    RBrace,
    Bang,
    Colon,
    Hash,
    Dollar,
}

#[derive(Clone, Debug, PartialEq)]
pub(crate) enum Tok {
    Number(String),
    /// A text literal, unescaped.
    Text(String),
    Ident(String),
    /// A `'quoted name'`, unescaped.
    Quoted(String),
    /// The inside of a `[bracket]`, unescaped.
    Bracket(String),
    Op(Op),
    /// White space or a comment.
    Trivia,
}

#[derive(Clone, Debug)]
pub(crate) struct Token {
    pub tok: Tok,
    pub span: Span,
}

pub(crate) struct Lexed {
    pub tokens: Vec<Token>,
    /// The first malformed token, after the tokens that precede it.
    pub error: Option<Diagnostic>,
}

fn is_ident_start(c: char) -> bool {
    c.is_alphabetic() || c == '_'
}

fn is_ident_part(c: char) -> bool {
    c.is_alphanumeric() || c == '_' || c == '.'
}

/// Reads a delimited run (`"..."`, `[...]`, `'...'`) starting at `at`: the content with the doubled
/// closing character undone, and the index after the run; `None` when it is not closed.
fn delimited(chars: &[char], at: usize, close: char) -> Option<(String, usize)> {
    let mut content = String::new();
    let mut i = at + 1;
    while i < chars.len() {
        let c = chars[i];
        if c == close {
            if chars.get(i + 1) == Some(&close) {
                content.push(close);
                i += 2;
                continue;
            }
            return Some((content, i + 1));
        }
        content.push(c);
        i += 1;
    }
    None
}

fn number(chars: &[char], at: usize) -> usize {
    let digits = |mut i: usize| {
        while chars.get(i).is_some_and(char::is_ascii_digit) {
            i += 1;
        }
        i
    };
    let mut i = digits(at);
    if chars.get(i) == Some(&'.') {
        i = digits(i + 1);
    }
    if matches!(chars.get(i), Some('e' | 'E')) {
        let mut j = i + 1;
        if matches!(chars.get(j), Some('+' | '-')) {
            j += 1;
        }
        if chars.get(j).is_some_and(char::is_ascii_digit) {
            i = digits(j);
        }
    }
    i
}

/// The operator at `at`, and its width.
fn operator(c: char, next: Option<char>) -> Option<(Op, usize)> {
    Some(match (c, next) {
        ('<', Some('=')) => (Op::Le, 2),
        ('<', Some('>')) => (Op::Ne, 2),
        ('>', Some('=')) => (Op::Ge, 2),
        ('<', _) => (Op::Lt, 1),
        ('>', _) => (Op::Gt, 1),
        ('=', _) => (Op::Eq, 1),
        ('+', _) => (Op::Plus, 1),
        ('-', _) => (Op::Minus, 1),
        ('*', _) => (Op::Star, 1),
        ('/', _) => (Op::Slash, 1),
        ('^', _) => (Op::Caret, 1),
        ('&', _) => (Op::Amp, 1),
        ('%', _) => (Op::Percent, 1),
        ('(', _) => (Op::LParen, 1),
        (')', _) => (Op::RParen, 1),
        (',', _) => (Op::Comma, 1),
        (';', _) => (Op::Semi, 1),
        ('{', _) => (Op::LBrace, 1),
        ('}', _) => (Op::RBrace, 1),
        ('!', _) => (Op::Bang, 1),
        (':', _) => (Op::Colon, 1),
        ('#', _) => (Op::Hash, 1),
        ('$', _) => (Op::Dollar, 1),
        _ => return None,
    })
}

/// The index after the white space, comment or run of `"`, `[` or `'` at `at`, as a token, or
/// the error of the one that is not closed.
fn trivia_or_delimited(chars: &[char], at: usize) -> Option<Result<(Tok, usize), Diagnostic>> {
    let end = chars.len();
    let c = chars[at];
    let unterminated = |code: Code| Err(Diagnostic::new(code, Span::new(at, end)));
    if c.is_whitespace() {
        let mut i = at;
        while i < end && chars[i].is_whitespace() {
            i += 1;
        }
        return Some(Ok((Tok::Trivia, i)));
    }
    if c == '/' && chars.get(at + 1) == Some(&'*') {
        let mut j = at + 2;
        while j + 1 < end && !(chars[j] == '*' && chars[j + 1] == '/') {
            j += 1;
        }
        return Some(if j + 1 >= end {
            unterminated(Code::UnterminatedComment)
        } else {
            Ok((Tok::Trivia, j + 2))
        });
    }
    if c == '/' && chars.get(at + 1) == Some(&'/') {
        let mut i = at;
        while i < end && chars[i] != '\n' {
            i += 1;
        }
        return Some(Ok((Tok::Trivia, i)));
    }
    let (close, code) = match c {
        '"' => ('"', Code::UnterminatedText),
        '[' => (']', Code::UnterminatedBracket),
        '\'' => ('\'', Code::UnterminatedQuote),
        _ => return None,
    };
    Some(match delimited(chars, at, close) {
        None => unterminated(code),
        Some((content, next)) => Ok((
            match c {
                '"' => Tok::Text(content),
                '[' => Tok::Bracket(content),
                _ => Tok::Quoted(content),
            },
            next,
        )),
    })
}

pub(crate) fn lex(chars: &[char]) -> Lexed {
    let mut tokens = Vec::new();
    let mut i = 0;
    let end = chars.len();
    while i < end {
        let c = chars[i];
        let from = i;
        let tok = if let Some(found) = trivia_or_delimited(chars, i) {
            match found {
                Ok((tok, next)) => {
                    i = next;
                    tok
                }
                Err(error) => {
                    return Lexed {
                        tokens,
                        error: Some(error),
                    };
                }
            }
        } else if c.is_ascii_digit()
            || (c == '.' && chars.get(i + 1).is_some_and(char::is_ascii_digit))
        {
            i = number(chars, i);
            Tok::Number(chars[from..i].iter().collect())
        } else if is_ident_start(c) {
            while i < end && is_ident_part(chars[i]) {
                i += 1;
            }
            Tok::Ident(chars[from..i].iter().collect())
        } else if let Some((op, width)) = operator(c, chars.get(i + 1).copied()) {
            i += width;
            Tok::Op(op)
        } else {
            let error = Diagnostic::new(Code::UnexpectedCharacter, Span::new(i, i + 1));
            return Lexed {
                tokens,
                error: Some(error),
            };
        };
        tokens.push(Token {
            tok,
            span: Span::new(from, i),
        });
    }
    Lexed {
        tokens,
        error: None,
    }
}
