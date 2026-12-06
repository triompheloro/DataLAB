// SPDX-License-Identifier: AGPL-3.0-or-later
//! The relational compiler of the row context (WP-M2-06): the typed tree of an expression the
//! checker accepted, to a plan expression the query service turns into engine expressions
//! (`FR-EXPR-006`). Only an expression without a diagnostic is compiled (`compile` returns the
//! diagnostics of the checker instead), so a type error never reaches the generator.
//!
//! The plan expression is data: literals are values, a column is its name, every other node is a
//! call of one operation of a closed list, with its result type, and the explicit conversions
//! the language implies already written as `convert` calls. The meaning of each operation (empty,
//! failure, overflow) is defined once, in `services/query/datalab_query/planner/README.md`.
//! Nothing here is text of SQL.

use crate::check::{NodeTypes, check_typed, node_key};
use crate::error::{Code, Diagnostic, Span};
use crate::functions::function;
use crate::parser::Parsed;
use crate::schema::{Context, Schema};
use crate::syntax::{BinaryOp, Node, NodeKind, UnaryOp};
use crate::types::Type;

/// The most nodes a plan expression may have: a bound on what a hostile expression can cost.
pub const MAX_PLAN_NODES: usize = 20_000;
/// The most arguments of one call, and the deepest nesting of a plan expression.
pub const MAX_CALL_ARGS: usize = 256;
pub const MAX_PLAN_DEPTH: usize = 200;

/// A node of a plan expression.
#[derive(Clone, Debug, PartialEq)]
pub enum PlanExpr {
    /// The empty value.
    Null,
    Bool(bool),
    Int(i64),
    /// A finite 64-bit float.
    Number(f64),
    Text(String),
    /// A column of the input, by name.
    Column(String),
    /// An operation of the closed list. `of` is the type of the operands where the meaning
    /// depends on it (comparisons, conversions, information functions).
    Call {
        op: &'static str,
        ty: Type,
        of: Option<String>,
        args: Vec<PlanExpr>,
        /// The nodes and the depth of this tree, kept as it is built so that its size is known
        /// without walking it.
        size: usize,
        depth: usize,
    },
}

/// A compiled expression and its type.
#[derive(Clone, Debug, PartialEq)]
pub struct Compiled {
    pub expr: PlanExpr,
    pub ty: Type,
}

type Res<T> = Result<T, Diagnostic>;

#[derive(Clone, Debug)]
struct V {
    e: PlanExpr,
    ty: Type,
}

/// Compiles an expression of a row context.
///
/// # Errors
/// The diagnostics of the checker when there are any (nothing is compiled then), or one
/// `not_compiled` diagnostic for a construct this version of the compiler does not generate: the
/// functions of other work packages, dates in arithmetic, aggregates and sheets.
pub fn compile(
    parsed: &Parsed,
    schema: &Schema,
    context: Context,
) -> Result<Compiled, Vec<Diagnostic>> {
    let (checked, types) = check_typed(parsed, schema, context);
    if !checked.diagnostics.is_empty() {
        return Err(checked.diagnostics);
    }
    let tree = parsed.tree();
    if context != Context::Row {
        return Err(vec![
            Diagnostic::new(Code::NotCompiled, tree.span).with("reason", "row_context_only"),
        ]);
    }
    let mut compiler = Compiler { types, nodes: 0 };
    let value = compiler.node(tree).map_err(|d| vec![d])?;
    // The size and depth of the plan are bounded by construction: the nodes compiled, SWITCH (the
    // one operation that copies an operand) and the length of a chain are counted before the
    // plan is built; the fuzz target asserts the bounds.
    debug_assert_eq!(value.ty, checked.ty, "the compiler agrees with the checker");
    Ok(Compiled {
        expr: value.e,
        ty: value.ty,
    })
}

struct Compiler {
    types: NodeTypes,
    nodes: usize,
}

fn call(op: &'static str, ty: Type, of: Option<Type>, args: Vec<PlanExpr>) -> PlanExpr {
    call_of(op, ty, of.map(|t| t.as_str().to_owned()), args)
}

fn call_of(op: &'static str, ty: Type, of: Option<String>, args: Vec<PlanExpr>) -> PlanExpr {
    let size = 1 + args.iter().map(PlanExpr::size).sum::<usize>();
    let depth = 1 + args.iter().map(PlanExpr::depth).max().unwrap_or(0);
    PlanExpr::Call {
        op,
        ty,
        of,
        args,
        size,
        depth,
    }
}

fn not_compiled(span: Span, what: &'static str, name: &str, reason: &str) -> Diagnostic {
    Diagnostic::new(Code::NotCompiled, span)
        .with(what, name)
        .with("reason", reason)
}

/// Every argument converted by `convert`, with the span of each for the refusal.
fn convert_all(
    values: &[V],
    spans: &[Span],
    fallback: Span,
    convert: impl Fn(V, Span) -> Res<PlanExpr>,
) -> Res<Vec<PlanExpr>> {
    values
        .iter()
        .enumerate()
        .map(|(i, value)| convert(value.clone(), spans.get(i).copied().unwrap_or(fallback)))
        .collect()
}

fn is_number(ty: Type) -> bool {
    matches!(ty, Type::Integer | Type::Number | Type::Decimal)
}

/// The widest numeric class of two classes, as the checker's `Widest` and `binary` rules.
fn widest(a: Type, b: Type) -> Type {
    if a == Type::Integer && b == Type::Integer {
        Type::Integer
    } else if matches!(a, Type::Integer | Type::Decimal)
        && matches!(b, Type::Integer | Type::Decimal)
    {
        Type::Decimal
    } else {
        Type::Number
    }
}

impl Compiler {
    fn tick(&mut self, span: Span) -> Res<()> {
        self.nodes += 1;
        if self.nodes > MAX_PLAN_NODES {
            return Err(not_compiled(span, "function", "", "too_large"));
        }
        Ok(())
    }

    fn type_of(&self, node: &Node) -> Type {
        self.types
            .get(&node_key(node))
            .copied()
            .unwrap_or(Type::Any)
    }

    /// A node, refused as soon as the plan built for it is larger or deeper than the limits: no
    /// work follows the length of the text beyond them.
    fn node(&mut self, node: &Node) -> Res<V> {
        let value = self.build(node)?;
        if value.e.size() > MAX_PLAN_NODES || value.e.depth() > MAX_PLAN_DEPTH {
            return Err(not_compiled(node.span, "function", "", "too_large"));
        }
        Ok(value)
    }

    fn build(&mut self, node: &Node) -> Res<V> {
        self.tick(node.span)?;
        let ty = self.type_of(node);
        match &node.kind {
            NodeKind::Number { value, text } => {
                // The checker calls a number an integer only when it reads as one.
                let whole = text.parse::<i64>().ok().filter(|_| ty == Type::Integer);
                let e = whole.map_or(PlanExpr::Number(*value), PlanExpr::Int);
                Ok(V { e, ty })
            }
            NodeKind::Text(text) => Ok(V {
                e: PlanExpr::Text(text.clone()),
                ty,
            }),
            NodeKind::Boolean(value) => Ok(V {
                e: PlanExpr::Bool(*value),
                ty,
            }),
            NodeKind::Omitted => Ok(V {
                e: PlanExpr::Null,
                ty: Type::Empty,
            }),
            NodeKind::Group(inner) => self.node(inner),
            NodeKind::Column { field, .. } => Ok(V {
                e: PlanExpr::Column(field.text.clone()),
                ty,
            }),
            NodeKind::Unary { op, operand } => self.unary(*op, operand, node.span),
            NodeKind::Percent { operand, count } => {
                if *count >= MAX_PLAN_DEPTH {
                    return Err(not_compiled(node.span, "operator", "%", "too_deep"));
                }
                let v = self.node(operand)?;
                let mut e = Self::coerce(v, Type::Number, operand.span)?;
                for _ in 0..*count {
                    e = call("div", Type::Number, None, vec![e, PlanExpr::Number(100.0)]);
                }
                Ok(V {
                    e,
                    ty: Type::Number,
                })
            }
            NodeKind::Chain { first, rest } => {
                // Operators of one level apply left to right: the plan is as deep as the chain.
                if rest.len() >= MAX_PLAN_DEPTH {
                    return Err(not_compiled(node.span, "operator", "chain", "too_deep"));
                }
                let mut left = self.node(first)?;
                let mut span = first.span;
                for (op, operand) in rest {
                    let right = self.node(operand)?;
                    span = span.to(operand.span);
                    left = Self::binary(*op, left, right, span)?;
                    if left.e.size() > MAX_PLAN_NODES || left.e.depth() > MAX_PLAN_DEPTH {
                        return Err(not_compiled(span, "operator", "chain", "too_large"));
                    }
                }
                Ok(left)
            }
            NodeKind::Call {
                name,
                name_span,
                args,
            } => self.call(name, *name_span, args, ty),
            NodeKind::Array(_)
            | NodeKind::Table(_)
            | NodeKind::Name(_)
            | NodeKind::Reference(_) => {
                Err(not_compiled(node.span, "function", "", "not_a_row_value"))
            }
        }
    }

    // --- Conversions ------------------------------------------------------------------------

    /// The value `v` as type `to`, with the conversion the language implies written out.
    fn coerce(v: V, to: Type, span: Span) -> Res<PlanExpr> {
        use Type::{Boolean, Date, DateTime, Decimal, Empty, Integer, Number, Text};
        let from = v.ty;
        if from == to || from == Empty {
            return Ok(v.e);
        }
        // A whole number written in the expression is converted here: no work for the engine.
        if let (PlanExpr::Int(whole), Number) = (&v.e, to)
            && whole.unsigned_abs() <= (1_u64 << 53)
        {
            #[allow(clippy::cast_precision_loss)]
            return Ok(PlanExpr::Number(*whole as f64));
        }
        let convert = |args: PlanExpr| Ok(call("convert", to, Some(from), vec![args]));
        match (from, to) {
            (Integer, Decimal) => Ok(v.e),
            (Integer | Decimal | Text | Boolean | Date | DateTime, Number)
            | (Integer | Number | Decimal | Text | Boolean, Integer)
            | (Integer | Number | Decimal | Text, Boolean)
            | (Integer | Number | Decimal | Boolean | Date, Text)
            | (Text | DateTime, Date)
            | (Text | Date, DateTime) => convert(v.e),
            _ => Err(not_compiled(
                span,
                "function",
                "",
                &format!("convert_{}_to_{}", from.as_str(), to.as_str()),
            )),
        }
    }

    fn boolean(v: V, span: Span) -> Res<PlanExpr> {
        Self::coerce(v, Type::Boolean, span)
    }

    fn text(v: V, span: Span) -> Res<PlanExpr> {
        Self::coerce(v, Type::Text, span)
    }

    fn number(v: V, span: Span) -> Res<PlanExpr> {
        Self::coerce(v, Type::Number, span)
    }

    /// A numeric operand keeping its class: booleans and empty are integers, text is a number.
    fn numeric(v: V, span: Span) -> Res<V> {
        match v.ty {
            Type::Integer | Type::Number | Type::Decimal => Ok(v),
            Type::Boolean | Type::Empty => {
                let e = Self::coerce(v, Type::Integer, span)?;
                Ok(V {
                    e,
                    ty: Type::Integer,
                })
            }
            Type::Text => {
                let e = Self::coerce(v, Type::Number, span)?;
                Ok(V {
                    e,
                    ty: Type::Number,
                })
            }
            other => Err(not_compiled(
                span,
                "function",
                "",
                &format!("arithmetic_on_{}", other.as_str()),
            )),
        }
    }

    /// An integer argument (a number of digits): a number is cut toward zero, as Excel does.
    fn integer_argument(v: V, span: Span) -> Res<PlanExpr> {
        match v.ty {
            Type::Integer | Type::Empty => Ok(v.e),
            Type::Boolean => Self::coerce(v, Type::Integer, span),
            Type::Number | Type::Decimal | Type::Text => {
                let from = v.ty;
                let e = if from == Type::Text {
                    Self::coerce(v, Type::Number, span)?
                } else {
                    v.e
                };
                let of = if from == Type::Text {
                    Type::Number
                } else {
                    from
                };
                Ok(call("trunc_int", Type::Integer, Some(of), vec![e]))
            }
            other => Err(not_compiled(
                span,
                "function",
                "",
                &format!("integer_from_{}", other.as_str()),
            )),
        }
    }

    /// The value widened to the common type of the branches of a function.
    fn widen(v: V, to: Type, span: Span) -> Res<PlanExpr> {
        if to == Type::Empty || to == Type::Any {
            return Ok(v.e);
        }
        Self::coerce(v, to, span)
    }

    // --- Operators --------------------------------------------------------------------------

    fn unary(&mut self, op: UnaryOp, operand: &Node, span: Span) -> Res<V> {
        let v = self.node(operand)?;
        if v.ty == Type::Duration {
            return Err(not_compiled(span, "operator", "-", "duration"));
        }
        let v = Self::numeric(v, operand.span)?;
        let ty = v.ty;
        // A sign written before a number is part of the number.
        match (&v.e, op) {
            (PlanExpr::Int(whole), UnaryOp::Neg) if whole.checked_neg().is_some() => {
                return Ok(V {
                    e: PlanExpr::Int(-whole),
                    ty,
                });
            }
            (PlanExpr::Number(real), UnaryOp::Neg) => {
                return Ok(V {
                    e: PlanExpr::Number(-real),
                    ty,
                });
            }
            (PlanExpr::Int(_) | PlanExpr::Number(_), UnaryOp::Pos) => return Ok(v),
            _ => {}
        }
        let name = if op == UnaryOp::Neg { "neg" } else { "pos" };
        Ok(V {
            e: call(name, ty, None, vec![v.e]),
            ty,
        })
    }

    fn binary(op: BinaryOp, l: V, r: V, span: Span) -> Res<V> {
        if op == BinaryOp::Concat {
            let l = Self::text(l, span)?;
            let r = Self::text(r, span)?;
            return Ok(V {
                e: call("concat", Type::Text, None, vec![l, r]),
                ty: Type::Text,
            });
        }
        if op.is_comparison() {
            return Self::compare(op, l, r, span);
        }
        if l.ty.is_date_like()
            || r.ty.is_date_like()
            || l.ty == Type::Duration
            || r.ty == Type::Duration
        {
            return Err(not_compiled(
                span,
                "operator",
                op.symbol(),
                "dates_in_arithmetic",
            ));
        }
        let (l, r) = (Self::numeric(l, span)?, Self::numeric(r, span)?);
        let exact = |t: Type| matches!(t, Type::Integer | Type::Decimal);
        let (name, ty) = match op {
            BinaryOp::Add => ("add", widest(l.ty, r.ty)),
            BinaryOp::Sub => ("sub", widest(l.ty, r.ty)),
            BinaryOp::Mul => ("mul", widest(l.ty, r.ty)),
            BinaryOp::Div => {
                if exact(l.ty) && exact(r.ty) && (l.ty == Type::Decimal || r.ty == Type::Decimal) {
                    return Err(not_compiled(span, "operator", "/", "decimal_division"));
                }
                ("div", Type::Number)
            }
            // The operators left are `^`: `&` and the comparisons were taken above.
            _ => ("pow", Type::Number),
        };
        let a = Self::coerce(l, ty, span)?;
        let b = Self::coerce(r, ty, span)?;
        Ok(V {
            e: call(name, ty, None, vec![a, b]),
            ty,
        })
    }

    fn compare(op: BinaryOp, l: V, r: V, span: Span) -> Res<V> {
        let name = match op {
            BinaryOp::Eq => "eq",
            BinaryOp::Ne => "ne",
            BinaryOp::Lt => "lt",
            BinaryOp::Le => "le",
            BinaryOp::Gt => "gt",
            _ => "ge",
        };
        let family = |t: Type| match t {
            Type::Integer | Type::Number | Type::Decimal => Some(0),
            Type::Text => Some(1),
            Type::Boolean => Some(2),
            _ => None,
        };
        let boolean = |e: PlanExpr| {
            Ok(V {
                e,
                ty: Type::Boolean,
            })
        };
        if l.ty == Type::Empty && r.ty == Type::Empty {
            return boolean(PlanExpr::Bool(op == BinaryOp::Eq));
        }
        // An empty operand takes the type of the other one.
        let (lt, rt) = (
            if l.ty == Type::Empty { r.ty } else { l.ty },
            if r.ty == Type::Empty { l.ty } else { r.ty },
        );
        if let (Some(lf), Some(rf)) = (family(lt), family(rt)) {
            if lf != rf {
                let of = format!("{},{}", lt.as_str(), rt.as_str());
                return boolean(call_of(name, Type::Boolean, Some(of), vec![l.e, r.e]));
            }
            let common = if lf == 0 { widest(lt, rt) } else { lt };
            let a = Self::coerce(l, common, span)?;
            let b = Self::coerce(r, common, span)?;
            return boolean(call(name, Type::Boolean, Some(common), vec![a, b]));
        }
        let same = lt == rt && matches!(lt, Type::Date | Type::DateTime | Type::Time);
        if same {
            return boolean(call(name, Type::Boolean, Some(lt), vec![l.e, r.e]));
        }
        Err(not_compiled(
            span,
            "operator",
            "comparison",
            &format!("compare_{}_with_{}", lt.as_str(), rt.as_str()),
        ))
    }

    // --- Functions --------------------------------------------------------------------------

    fn arguments(&mut self, args: &[Node]) -> Res<Vec<V>> {
        args.iter().map(|arg| self.node(arg)).collect()
    }

    #[allow(clippy::too_many_lines)]
    fn call(&mut self, name: &str, name_span: Span, args: &[Node], ty: Type) -> Res<V> {
        // The checker accepted the call: the function exists and is not for sheets only.
        let def = function(name).ok_or(not_compiled(name_span, "function", name, "unknown"))?;
        if args.len() > MAX_CALL_ARGS {
            return Err(not_compiled(
                name_span,
                "function",
                def.name,
                "too_many_arguments",
            ));
        }
        let vals = self.arguments(args)?;
        let spans: Vec<Span> = args.iter().map(|a| a.span).collect();
        let at = |i: usize| spans.get(i).copied().unwrap_or(name_span);
        let result = |e: PlanExpr, ty: Type| Ok(V { e, ty });
        let args_of = |i: usize| vals.get(i).cloned();
        // The first argument as a numeric operand keeping its class.
        let first_numeric = || -> Res<V> { Self::numeric(vals[0].clone(), at(0)) };
        let count = vals.len();
        match def.name {
            // Logical
            "TRUE" => result(PlanExpr::Bool(true), Type::Boolean),
            "FALSE" => result(PlanExpr::Bool(false), Type::Boolean),
            "IF" => {
                let c = Self::boolean(vals[0].clone(), at(0))?;
                let t = Self::widen(vals[1].clone(), ty, at(1))?;
                let e = match args_of(2) {
                    Some(e) => Self::widen(e, ty, at(2))?,
                    None => PlanExpr::Null,
                };
                result(call("if", ty, None, vec![c, t, e]), ty)
            }
            "IFS" => {
                // Pairs of a condition and a value, flat; none true is the failure not available.
                let mut list = Vec::new();
                for pair in 0..count / 2 {
                    list.push(Self::boolean(vals[2 * pair].clone(), at(2 * pair))?);
                    list.push(Self::widen(
                        vals[2 * pair + 1].clone(),
                        ty,
                        at(2 * pair + 1),
                    )?);
                }
                result(call("ifs", ty, None, list), ty)
            }
            "AND" | "OR" | "XOR" => {
                let op = match def.name {
                    "AND" => "and",
                    "OR" => "or",
                    _ => "xor",
                };
                let list = convert_all(&vals, &spans, name_span, Self::boolean)?;
                result(call(op, Type::Boolean, None, list), Type::Boolean)
            }
            "NOT" => {
                let a = Self::boolean(vals[0].clone(), at(0))?;
                result(call("not", Type::Boolean, None, vec![a]), Type::Boolean)
            }
            "SWITCH" => {
                // The value is compared with each case as `=` compares; no default and no match
                // is the failure not available, as in Excel.
                let rest = count - 1;
                // The subject is copied into every case: the copies are counted before they are
                // made, so that nested SWITCH cannot grow a plan the size check never sees.
                let copies = (rest / 2).max(1);
                if vals[0].e.size().saturating_mul(copies) > MAX_PLAN_NODES {
                    return Err(not_compiled(name_span, "function", def.name, "too_large"));
                }
                let mut list = Vec::new();
                for pair in 0..rest / 2 {
                    let case = vals[1 + 2 * pair].clone();
                    let hit = Self::compare(BinaryOp::Eq, vals[0].clone(), case, at(1 + 2 * pair))?;
                    list.push(hit.e);
                    list.push(Self::widen(
                        vals[2 + 2 * pair].clone(),
                        ty,
                        at(2 + 2 * pair),
                    )?);
                }
                if rest % 2 == 1 {
                    list.push(PlanExpr::Bool(true));
                    list.push(Self::widen(vals[count - 1].clone(), ty, at(count - 1))?);
                }
                result(call("ifs", ty, None, list), ty)
            }
            "IFERROR" | "IFNA" | "COALESCE" => {
                let op = match def.name {
                    "IFERROR" => "iferror",
                    "IFNA" => "ifna",
                    _ => "coalesce",
                };
                let list =
                    convert_all(&vals, &spans, name_span, |a, span| Self::widen(a, ty, span))?;
                result(call(op, ty, None, list), ty)
            }
            // Information
            "ISBLANK" => result(
                call("is_blank", Type::Boolean, None, vec![vals[0].e.clone()]),
                Type::Boolean,
            ),
            "ISNUMBER" | "ISTEXT" | "ISLOGICAL" | "ISDATE" => {
                let fits = match def.name {
                    "ISNUMBER" => is_number(vals[0].ty),
                    "ISTEXT" => vals[0].ty == Type::Text,
                    "ISLOGICAL" => vals[0].ty == Type::Boolean,
                    _ => vals[0].ty.is_date_like(),
                };
                // The type is known before the run: only an empty or a failed value is not one.
                let e = if fits {
                    call("has_value", Type::Boolean, None, vec![vals[0].e.clone()])
                } else {
                    PlanExpr::Bool(false)
                };
                result(e, Type::Boolean)
            }
            "ISERROR" => result(
                call("is_error", Type::Boolean, None, vec![vals[0].e.clone()]),
                Type::Boolean,
            ),
            "ISNA" => result(
                call("is_na", Type::Boolean, None, vec![vals[0].e.clone()]),
                Type::Boolean,
            ),
            "ISEVEN" | "ISODD" => {
                let a = first_numeric()?;
                let op = if def.name == "ISEVEN" {
                    "is_even"
                } else {
                    "is_odd"
                };
                result(
                    call(op, Type::Boolean, Some(a.ty), vec![a.e]),
                    Type::Boolean,
                )
            }
            "NA" => result(call("na", Type::Empty, None, vec![]), Type::Empty),
            "TYPE" => result(
                call(
                    "type_code",
                    Type::Integer,
                    Some(vals[0].ty),
                    vec![vals[0].e.clone()],
                ),
                Type::Integer,
            ),
            // Math
            "ABS" => {
                let a = first_numeric()?;
                let ty = a.ty;
                result(call("abs", ty, None, vec![a.e]), ty)
            }
            "SIGN" => {
                let a = first_numeric()?;
                result(
                    call("sign", Type::Integer, Some(a.ty), vec![a.e]),
                    Type::Integer,
                )
            }
            "SQRT" | "EXP" | "LN" | "LOG10" | "SIN" | "COS" | "TAN" | "ASIN" | "ACOS" | "ATAN"
            | "DEGREES" | "RADIANS" | "INT" | "FACT" => {
                let a = Self::number_of(&vals[0], at(0))?;
                let op = match def.name {
                    "SQRT" => "sqrt",
                    "EXP" => "exp",
                    "LN" => "ln",
                    "LOG10" => "log10",
                    "SIN" => "sin",
                    "COS" => "cos",
                    "TAN" => "tan",
                    "ASIN" => "asin",
                    "ACOS" => "acos",
                    "ATAN" => "atan",
                    "DEGREES" => "degrees",
                    "RADIANS" => "radians",
                    "INT" => "int",
                    _ => "fact",
                };
                result(call(op, Type::Number, None, vec![a]), Type::Number)
            }
            "PI" => result(PlanExpr::Number(std::f64::consts::PI), Type::Number),
            "POWER" | "ATAN2" | "DIVIDE" => {
                let a = Self::number_of(&vals[0], at(0))?;
                let b = Self::number_of(&vals[1], at(1))?;
                let mut list = vec![a, b];
                if def.name == "DIVIDE" {
                    list.push(match args_of(2) {
                        Some(o) => Self::number_of(&o, at(2))?,
                        None => PlanExpr::Null,
                    });
                }
                let op = match def.name {
                    "POWER" => "pow",
                    "ATAN2" => "atan2",
                    _ => "divide",
                };
                result(call(op, Type::Number, None, list), Type::Number)
            }
            "LOG" => {
                let a = Self::number_of(&vals[0], at(0))?;
                let base = match args_of(1) {
                    Some(b) => Self::number_of(&b, at(1))?,
                    None => PlanExpr::Number(10.0),
                };
                result(call("log", Type::Number, None, vec![a, base]), Type::Number)
            }
            "MOD" | "MROUND" => {
                let (a, b) = (
                    Self::numeric(vals[0].clone(), at(0))?,
                    Self::numeric(vals[1].clone(), at(1))?,
                );
                let ty = widest(a.ty, b.ty);
                if ty == Type::Decimal && def.name == "MROUND" {
                    return Err(not_compiled(name_span, "function", def.name, "decimal"));
                }
                let (a, b) = (Self::coerce(a, ty, at(0))?, Self::coerce(b, ty, at(1))?);
                let op = if def.name == "MOD" { "mod" } else { "mround" };
                result(call(op, ty, None, vec![a, b]), ty)
            }
            "QUOTIENT" => {
                let (a, b) = (
                    Self::numeric(vals[0].clone(), at(0))?,
                    Self::numeric(vals[1].clone(), at(1))?,
                );
                let of = if a.ty == Type::Integer && b.ty == Type::Integer {
                    Type::Integer
                } else {
                    Type::Number
                };
                let (a, b) = (Self::coerce(a, of, at(0))?, Self::coerce(b, of, at(1))?);
                result(
                    call("quotient", Type::Integer, Some(of), vec![a, b]),
                    Type::Integer,
                )
            }
            "TRUNC" | "ROUND" | "ROUNDUP" | "ROUNDDOWN" => {
                let a = first_numeric()?;
                let ty = a.ty;
                let digits = match args_of(1) {
                    Some(d) => Self::integer_argument(d, at(1))?,
                    None => PlanExpr::Int(0),
                };
                // A decimal is rounded exactly, which needs the digits written in the expression.
                if ty == Type::Decimal
                    && !matches!(digits, PlanExpr::Int(whole) if whole.abs() <= 30)
                {
                    return Err(not_compiled(at(1), "function", def.name, "decimal_digits"));
                }
                let op = match def.name {
                    "TRUNC" => "trunc",
                    "ROUND" => "round",
                    "ROUNDUP" => "roundup",
                    _ => "rounddown",
                };
                result(call(op, ty, None, vec![a.e, digits]), ty)
            }
            "CEILING" | "FLOOR" => {
                let a = first_numeric()?;
                let ty = a.ty;
                if ty == Type::Decimal {
                    return Err(not_compiled(name_span, "function", def.name, "decimal"));
                }
                let significance = match args_of(1) {
                    Some(s) => {
                        let s = Self::numeric(s, at(1))?;
                        Self::coerce(s, ty, at(1))?
                    }
                    None => {
                        if ty == Type::Integer {
                            PlanExpr::Int(1)
                        } else {
                            PlanExpr::Number(1.0)
                        }
                    }
                };
                let op = if def.name == "CEILING" {
                    "ceiling"
                } else {
                    "floor"
                };
                result(call(op, ty, None, vec![a.e, significance]), ty)
            }
            "EVEN" | "ODD" => {
                let a = first_numeric()?;
                let ty = a.ty;
                if ty == Type::Decimal {
                    return Err(not_compiled(name_span, "function", def.name, "decimal"));
                }
                let op = if def.name == "EVEN" { "even" } else { "odd" };
                result(call(op, ty, None, vec![a.e]), ty)
            }
            "GCD" | "LCM" => {
                // Whole numbers: a number is cut toward zero, as Excel does.
                let list = convert_all(&vals, &spans, name_span, Self::integer_argument)?;
                let op = if def.name == "GCD" { "gcd" } else { "lcm" };
                result(call(op, Type::Integer, None, list), Type::Integer)
            }
            "CLAMP" => {
                let mut ty = Type::Integer;
                let mut list = Vec::new();
                for (i, a) in vals.iter().enumerate() {
                    let a = Self::numeric(a.clone(), at(i))?;
                    ty = widest(ty, a.ty);
                    list.push(a);
                }
                if ty == Type::Decimal {
                    return Err(not_compiled(name_span, "function", def.name, "decimal"));
                }
                let list = convert_all(&list, &spans, name_span, |a, span| {
                    Self::coerce(a, ty, span)
                })?;
                result(call("clamp", ty, None, list), ty)
            }
            // Conversion
            "TONUMBER" | "VALUE" => {
                let e = Self::convert_explicit(&vals[0], Type::Number, at(0))?;
                result(e, Type::Number)
            }
            "TOINTEGER" => {
                let e = Self::convert_explicit(&vals[0], Type::Integer, at(0))?;
                result(e, Type::Integer)
            }
            "TOTEXT" => {
                let e = Self::convert_explicit(&vals[0], Type::Text, at(0))?;
                result(e, Type::Text)
            }
            "TOBOOLEAN" => {
                let e = Self::convert_explicit(&vals[0], Type::Boolean, at(0))?;
                result(e, Type::Boolean)
            }
            "TODATE" | "DATEVALUE" | "TODATETIME" => {
                if count > 1 {
                    return Err(not_compiled(
                        name_span,
                        "function",
                        def.name,
                        "format_or_zone",
                    ));
                }
                let to = if def.name == "TODATETIME" {
                    Type::DateTime
                } else {
                    Type::Date
                };
                let e = Self::convert_explicit(&vals[0], to, at(0))?;
                result(e, to)
            }
            "NUMBERVALUE" => {
                let text = Self::text(vals[0].clone(), at(0))?;
                let decimal = match args_of(1) {
                    Some(d) => Self::text(d, at(1))?,
                    None => PlanExpr::Text(".".to_owned()),
                };
                let group = match args_of(2) {
                    Some(g) => Self::text(g, at(2))?,
                    None => PlanExpr::Text(",".to_owned()),
                };
                result(
                    call(
                        "numbervalue",
                        Type::Number,
                        None,
                        vec![text, decimal, group],
                    ),
                    Type::Number,
                )
            }
            // The current user
            "USEREMAIL" => result(call("user_email", Type::Text, None, vec![]), Type::Text),
            "USERGROUPS" => result(call("user_groups", Type::Text, None, vec![]), Type::Text),
            "USERATTRIBUTE" | "USERINGROUP" => {
                let a = Self::text(vals[0].clone(), at(0))?;
                let (op, ty) = if def.name == "USERATTRIBUTE" {
                    ("user_attribute", Type::Text)
                } else {
                    ("user_in_group", Type::Boolean)
                };
                result(call(op, ty, None, vec![a]), ty)
            }
            other => Err(not_compiled(
                name_span,
                "function",
                other,
                "not_in_this_version",
            )),
        }
    }

    /// A numeric argument as a `number`.
    fn number_of(v: &V, span: Span) -> Res<PlanExpr> {
        let numeric = Self::numeric(v.clone(), span)?;
        Self::number(numeric, span)
    }

    /// The conversion functions: an explicit request, from the types they accept.
    fn convert_explicit(v: &V, to: Type, span: Span) -> Res<PlanExpr> {
        Self::coerce(v.clone(), to, span)
    }
}

impl PlanExpr {
    /// The depth of the tree.
    #[must_use]
    pub fn depth(&self) -> usize {
        match self {
            PlanExpr::Call { depth, .. } => *depth,
            _ => 1,
        }
    }

    /// The number of nodes of the tree.
    #[must_use]
    pub fn size(&self) -> usize {
        match self {
            PlanExpr::Call { size, .. } => *size,
            _ => 1,
        }
    }
}
