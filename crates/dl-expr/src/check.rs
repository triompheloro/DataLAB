// SPDX-License-Identifier: AGPL-3.0-or-later
//! The type checker: an expression against a schema, in a context. It reports every error with
//! its span and the name of the function or column at fault (`FR-EXPR-009`), and gives the type of
//! the expression. In a sheet cell the value types are dynamic: only syntax, names and argument
//! counts are checked there, and the type is the best the tree allows.

use crate::error::{Code, Diagnostic, Span};
use crate::functions::{ArgType, Function, Kind, ResultRule, Select, function, functions};
use crate::parser::Parsed;
use crate::schema::{Context, DatasetSchema, Schema};
use crate::suggest::closest;
use crate::syntax::{BinaryOp, Name, Node, NodeKind, UnaryOp};
use crate::types::Type;
use std::cell::RefCell;
use std::collections::HashMap;

/// How deep `CALCULATE` may nest (expression-language.md, "Filter modification").
pub const MAX_CALCULATE_DEPTH: usize = 8;

/// The result of checking: the type of the expression and the errors, sorted by position.
#[derive(Clone, Debug, PartialEq)]
pub struct Checked {
    pub ty: Type,
    pub diagnostics: Vec<Diagnostic>,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Scope {
    /// A sheet cell: everything is allowed, types are dynamic.
    Cell,
    /// Once per row: columns are values, measures and aggregations are not allowed.
    Rowlike,
    /// Once per group: measures and aggregations, columns only inside an aggregation.
    Aggregate,
}

#[derive(Clone, Copy)]
struct Env {
    scope: Scope,
    /// Columns of other datasets are allowed: the arguments of a lookup.
    lookup: bool,
    /// Inside the arguments of an aggregation function of an aggregate expression.
    in_agg: bool,
    /// Inside the modifiers of `CALCULATE`.
    in_calc: bool,
    calc_depth: usize,
}

struct Checker<'s> {
    schema: &'s Schema,
    context: Context,
    diagnostics: Vec<Diagnostic>,
    /// The dataset whose columns the aggregation being checked reads.
    agg_dataset: Option<String>,
    suggestions: RefCell<Suggestions>,
    /// The type of every node, by address, for the compiler (`check_typed`).
    types: HashMap<usize, Type>,
}

/// The suggestions of one check: bounded, so that an expression full of unknown names costs a
/// bounded search, and cached by name.
#[derive(Default)]
struct Suggestions {
    cache: HashMap<String, Option<String>>,
    computed: usize,
}

/// The most suggestions searched for in one check.
const MAX_SUGGESTIONS: usize = 50;

/// Checks `parsed` against `schema`, in `context`.
#[must_use]
pub fn check(parsed: &Parsed, schema: &Schema, context: Context) -> Checked {
    check_typed(parsed, schema, context).0
}

/// The type the checker found for each node of a tree, by the address of the node.
pub(crate) type NodeTypes = HashMap<usize, Type>;

/// The address that identifies a node in [`NodeTypes`].
pub(crate) fn node_key(node: &Node) -> usize {
    std::ptr::from_ref(node) as usize
}

/// [`check`], and the type of every node: what the compiler needs, so that the types it uses are
/// the ones the checker accepted.
pub(crate) fn check_typed(
    parsed: &Parsed,
    schema: &Schema,
    context: Context,
) -> (Checked, NodeTypes) {
    let mut checker = Checker {
        schema,
        context,
        diagnostics: Vec::new(),
        agg_dataset: None,
        suggestions: RefCell::new(Suggestions::default()),
        types: HashMap::new(),
    };
    let scope = match context {
        Context::Cell => Scope::Cell,
        Context::Row => Scope::Rowlike,
        Context::Aggregate => Scope::Aggregate,
    };
    let env = Env {
        scope,
        lookup: false,
        in_agg: false,
        in_calc: false,
        calc_depth: 0,
    };
    let ty = checker.value(parsed.tree(), env);
    let mut diagnostics = checker.diagnostics;
    diagnostics.sort_by_key(|d| d.span.start);
    (Checked { ty, diagnostics }, checker.types)
}

/// What a column reference resolved to.
enum Resolved {
    Column {
        dataset: String,
        name: String,
        ty: Type,
    },
    Measure {
        name: String,
        ty: Type,
    },
}

fn type_names(ty: ArgType) -> Option<Type> {
    Some(match ty {
        ArgType::Number => Type::Number,
        ArgType::Integer => Type::Integer,
        ArgType::Text => Type::Text,
        ArgType::Boolean => Type::Boolean,
        ArgType::Date => Type::Date,
        ArgType::DateTime => Type::DateTime,
        ArgType::Time => Type::Time,
        _ => return None,
    })
}

fn select(select: &Select, count: usize) -> Vec<usize> {
    match select {
        Select::All => (0..count).collect(),
        Select::FromSecond => (1..count).collect(),
        Select::Odd => (1..count).step_by(2).collect(),
        Select::Switch => {
            let mut picked: Vec<usize> = (2..count).step_by(2).collect();
            if count >= 4 && count.is_multiple_of(2) {
                picked.push(count - 1);
            }
            picked
        }
        Select::These(list) => list.iter().copied().filter(|&at| at < count).collect(),
    }
}

impl Checker<'_> {
    /// The close name among the candidates of one kind (`tag`), if one is close. The search is
    /// done once per distinct name and at most `MAX_SUGGESTIONS` times in a check.
    fn suggest<'a>(
        &self,
        tag: &str,
        name: &str,
        candidates: impl IntoIterator<Item = &'a str>,
    ) -> Option<String> {
        let key = format!("{tag}\u{0}{name}");
        let mut state = self.suggestions.borrow_mut();
        if let Some(known) = state.cache.get(&key) {
            return known.clone();
        }
        if state.computed >= MAX_SUGGESTIONS {
            return None;
        }
        state.computed += 1;
        let found = closest(name, candidates).map(str::to_owned);
        state.cache.insert(key, found.clone());
        found
    }

    /// Whether a sheet formula part reads a dataset or a measure: a dataset part is evaluated by
    /// the engine, in aggregate scope (expression-language.md, "Where expressions are used").
    fn mentions_dataset(&self, node: &Node) -> bool {
        match &node.kind {
            NodeKind::Column {
                dataset: Some(_), ..
            } => true,
            NodeKind::Column {
                dataset: None,
                field,
            } => self.schema.measures.iter().any(|m| m.name == field.text),
            NodeKind::Name(text) => self.dataset(text).is_some(),
            _ => node
                .children()
                .into_iter()
                .any(|child| self.mentions_dataset(child)),
        }
    }

    fn lenient(&self) -> bool {
        self.context == Context::Cell
    }

    fn report(&mut self, diagnostic: Diagnostic) {
        self.diagnostics.push(diagnostic);
    }

    /// An error of types, which a sheet formula does not have (its types are dynamic).
    fn type_error(&mut self, diagnostic: Diagnostic) {
        if !self.lenient() {
            self.report(diagnostic);
        }
    }

    fn dataset(&self, name: &str) -> Option<&DatasetSchema> {
        self.schema.datasets.iter().find(|d| d.name == name)
    }

    fn rowlike(&self) -> Scope {
        if self.lenient() {
            Scope::Cell
        } else {
            Scope::Rowlike
        }
    }

    fn aggregate(&self) -> Scope {
        if self.lenient() {
            Scope::Cell
        } else {
            Scope::Aggregate
        }
    }

    /// The type of a node that must be a value, not a dataset name.
    fn value(&mut self, node: &Node, env: Env) -> Type {
        let ty = self.expr(node, env);
        if ty == Type::Dataset {
            self.report(
                Diagnostic::new(Code::InvalidArgument, node.span).with("expected", "value"),
            );
            return Type::Any;
        }
        ty
    }

    fn expr(&mut self, node: &Node, env: Env) -> Type {
        let ty = self.expr_of_kind(node, env);
        self.types.insert(node_key(node), ty);
        ty
    }

    fn expr_of_kind(&mut self, node: &Node, env: Env) -> Type {
        match &node.kind {
            NodeKind::Number { value: _, text } => {
                let integer = !text.contains(['.', 'e', 'E']) && text.parse::<i64>().is_ok();
                if integer { Type::Integer } else { Type::Number }
            }
            NodeKind::Text(_) => Type::Text,
            NodeKind::Boolean(_) => Type::Boolean,
            NodeKind::Omitted => Type::Empty,
            NodeKind::Group(inner) => self.expr(inner, env),
            NodeKind::Array(_) => {
                if self.lenient() {
                    Type::Array
                } else {
                    self.report(Diagnostic::new(Code::NotAllowedInContext, node.span));
                    Type::Any
                }
            }
            NodeKind::Reference(_) | NodeKind::Table(_) => {
                if !self.lenient() {
                    self.report(Diagnostic::new(Code::NotAllowedInContext, node.span));
                }
                Type::Any
            }
            NodeKind::Name(text) => self.name(text, node.span),
            NodeKind::Column { dataset, field } => {
                self.column(dataset.as_ref(), field, node.span, env)
            }
            NodeKind::Unary { op, operand } => self.unary(*op, operand, env),
            NodeKind::Percent { operand, .. } => {
                let ty = self.value(operand, env);
                match ty.numeric_class() {
                    _ if ty == Type::Any => Type::Any,
                    Some(_) => Type::Number,
                    None => {
                        self.mismatch(operand.span, "%", ty);
                        Type::Any
                    }
                }
            }
            NodeKind::Chain { first, rest } => {
                let mut left = self.value(first, env);
                let mut span = first.span;
                for (op, operand) in rest {
                    let right = self.value(operand, env);
                    left = self.binary(*op, (left, span), (right, operand.span));
                    span = span.to(operand.span);
                }
                left
            }
            NodeKind::Call {
                name,
                name_span,
                args,
            } => self.call(name, *name_span, args, env),
        }
    }

    fn mismatch(&mut self, span: Span, operator: &str, found: Type) {
        let expected = if operator == "&" { "text" } else { "number" };
        self.type_error(
            Diagnostic::new(Code::TypeMismatch, span)
                .with("operator", operator)
                .with("expected", expected)
                .with("found", found.as_str()),
        );
    }

    fn name(&mut self, text: &str, span: Span) -> Type {
        if let Some(named) = self
            .schema
            .names
            .iter()
            .find(|n| n.name.eq_ignore_ascii_case(text))
        {
            // Named ranges and recipe parameters are for cells and rows, not for measures.
            if self.context == Context::Aggregate {
                self.report(Diagnostic::new(Code::NotAllowedInContext, span).with("name", text));
                return Type::Any;
            }
            return named.ty;
        }
        if self.dataset(text).is_some() {
            return Type::Dataset;
        }
        let candidates = self
            .schema
            .names
            .iter()
            .map(|n| n.name.as_str())
            .chain(self.schema.datasets.iter().map(|d| d.name.as_str()));
        let mut diagnostic = Diagnostic::new(Code::UnknownName, span).with("name", text);
        if let Some(suggestion) = self.suggest("name", text, candidates) {
            diagnostic = diagnostic.with("suggestion", suggestion);
        }
        self.report(diagnostic);
        Type::Any
    }

    /// Finds what `dataset[field]` or `[field]` names; reports it when there is none.
    fn resolve(&mut self, dataset: Option<&Name>, field: &Name) -> Option<Resolved> {
        let column = field.text.as_str();
        if let Some(dataset_name) = dataset {
            let Some(found) = self.dataset(&dataset_name.text) else {
                let mut diagnostic = Diagnostic::new(Code::UnknownDataset, dataset_name.span)
                    .with("dataset", dataset_name.text.as_str());
                if let Some(suggestion) = self.suggest(
                    "dataset",
                    &dataset_name.text,
                    self.schema.datasets.iter().map(|d| d.name.as_str()),
                ) {
                    diagnostic = diagnostic.with("suggestion", suggestion);
                }
                self.report(diagnostic);
                return None;
            };
            if let Some(found_column) = found.columns.iter().find(|c| c.name == column) {
                return Some(Resolved::Column {
                    dataset: found.name.clone(),
                    name: found_column.name.clone(),
                    ty: found_column.ty,
                });
            }
            let mut diagnostic = Diagnostic::new(Code::UnknownColumn, field.span)
                .with("column", column)
                .with("dataset", found.name.as_str());
            if let Some(suggestion) = self.suggest(
                &format!("col:{}", found.name),
                column,
                found.columns.iter().map(|c| c.name.as_str()),
            ) {
                diagnostic = diagnostic.with("suggestion", suggestion);
            }
            self.report(diagnostic);
            return None;
        }
        let owned = self
            .schema
            .owner
            .as_deref()
            .and_then(|owner| self.dataset(owner))
            .and_then(|owner| {
                owner
                    .columns
                    .iter()
                    .find(|c| c.name == column)
                    .map(|c| (owner.name.clone(), c.clone()))
            });
        let measure = self.schema.measures.iter().find(|m| m.name == column);
        match (owned, measure) {
            (Some(_), Some(_)) => {
                self.report(
                    Diagnostic::new(Code::AmbiguousReference, field.span).with("column", column),
                );
                None
            }
            (Some((dataset, found)), None) => Some(Resolved::Column {
                dataset,
                name: found.name,
                ty: found.ty,
            }),
            (None, Some(measure)) => Some(Resolved::Measure {
                name: measure.name.clone(),
                ty: measure.ty,
            }),
            (None, None) => {
                let owner_columns: Vec<&str> = self
                    .schema
                    .owner
                    .as_deref()
                    .and_then(|owner| self.dataset(owner))
                    .map_or_else(Vec::new, |owner| {
                        owner.columns.iter().map(|c| c.name.as_str()).collect()
                    });
                let candidates = owner_columns
                    .into_iter()
                    .chain(self.schema.measures.iter().map(|m| m.name.as_str()));
                let mut diagnostic =
                    Diagnostic::new(Code::UnknownColumn, field.span).with("column", column);
                if let Some(suggestion) = self.suggest("owner", column, candidates) {
                    diagnostic = diagnostic.with("suggestion", suggestion);
                }
                self.report(diagnostic);
                None
            }
        }
    }

    fn column(&mut self, dataset: Option<&Name>, field: &Name, span: Span, env: Env) -> Type {
        match self.resolve(dataset, field) {
            None => Type::Any,
            Some(Resolved::Measure { name, ty }) => {
                if env.scope == Scope::Rowlike {
                    self.report(
                        Diagnostic::new(Code::MeasureInRowContext, span).with("column", name),
                    );
                    return Type::Any;
                }
                ty
            }
            Some(Resolved::Column { dataset, name, ty }) => {
                if env.scope == Scope::Aggregate {
                    self.report(
                        Diagnostic::new(Code::ColumnOutsideAggregation, span)
                            .with("column", name)
                            .with("dataset", dataset),
                    );
                    return Type::Any;
                }
                if env.in_agg && !env.lookup && self.context == Context::Aggregate {
                    match &self.agg_dataset {
                        None => self.agg_dataset = Some(dataset.clone()),
                        Some(first) if *first != dataset => {
                            self.report(
                                Diagnostic::new(Code::ForeignColumnInRow, span)
                                    .with("column", name.clone())
                                    .with("dataset", dataset.clone()),
                            );
                        }
                        Some(_) => {}
                    }
                }
                let foreign = self.schema.owner.as_deref() != Some(dataset.as_str());
                if self.context == Context::Row && foreign && !env.lookup {
                    self.report(
                        Diagnostic::new(Code::ForeignColumnInRow, span)
                            .with("column", name)
                            .with("dataset", dataset),
                    );
                }
                ty
            }
        }
    }

    fn unary(&mut self, op: UnaryOp, operand: &Node, env: Env) -> Type {
        let ty = self.value(operand, env);
        if ty == Type::Any {
            return Type::Any;
        }
        match ty.numeric_class() {
            Some(Type::Number) if ty == Type::Duration => Type::Duration,
            Some(class) => class,
            None => {
                self.mismatch(operand.span, if op == UnaryOp::Neg { "-" } else { "+" }, ty);
                Type::Any
            }
        }
    }

    fn binary(&mut self, op: BinaryOp, left: (Type, Span), right: (Type, Span)) -> Type {
        let ((l, lspan), (r, rspan)) = (left, right);
        let symbol = op.symbol();
        if op == BinaryOp::Concat {
            if l == Type::Array || r == Type::Array || l == Type::Any || r == Type::Any {
                return if l.is_scalar() && r.is_scalar() {
                    Type::Text
                } else {
                    Type::Any
                };
            }
            for (ty, span) in [(l, lspan), (r, rspan)] {
                if !ty.is_scalar() {
                    self.mismatch(span, symbol, ty);
                    return Type::Any;
                }
            }
            return Type::Text;
        }
        if op.is_comparison() {
            for (ty, span) in [(l, lspan), (r, rspan)] {
                if ty != Type::Any && !ty.is_scalar() && ty != Type::Array {
                    self.type_error(
                        Diagnostic::new(Code::TypeMismatch, span)
                            .with("operator", symbol)
                            .with("expected", "value")
                            .with("found", ty.as_str()),
                    );
                    return Type::Any;
                }
            }
            return if l == Type::Array || r == Type::Array {
                Type::Any
            } else {
                Type::Boolean
            };
        }
        if l == Type::Any || r == Type::Any {
            return Type::Any;
        }
        if matches!(op, BinaryOp::Add | BinaryOp::Sub) && (l.is_date_like() || r.is_date_like()) {
            return self.date_arithmetic(op, (l, lspan), (r, rspan));
        }
        if matches!(op, BinaryOp::Add | BinaryOp::Sub) && l == Type::Duration && r == Type::Duration
        {
            return Type::Duration;
        }
        let (Some(lc), Some(rc)) = (l.numeric_class(), r.numeric_class()) else {
            let (found, span) = if l.numeric_class().is_none() {
                (l, lspan)
            } else {
                (r, rspan)
            };
            self.mismatch(span, symbol, found);
            return Type::Any;
        };
        let exact = |t: Type| t == Type::Integer || t == Type::Decimal;
        match op {
            BinaryOp::Div
                if exact(lc) && exact(rc) && (lc == Type::Decimal || rc == Type::Decimal) =>
            {
                Type::Decimal
            }
            BinaryOp::Pow | BinaryOp::Div => Type::Number,
            _ if lc == Type::Integer && rc == Type::Integer => Type::Integer,
            _ if exact(lc) && exact(rc) => Type::Decimal,
            _ => Type::Number,
        }
    }

    /// `date + 1`, `date - 1`, `date2 - date1`, `datetime2 - datetime1`: dates are not serial
    /// numbers, and arithmetic still works on them (expression-language.md, "Differences").
    fn date_arithmetic(&mut self, op: BinaryOp, left: (Type, Span), right: (Type, Span)) -> Type {
        let ((l, _), (r, rspan)) = (left, right);
        let symbol = op.symbol();
        if l.is_date_like() && r.is_date_like() {
            if op == BinaryOp::Sub {
                return if l == Type::Date && r == Type::Date {
                    Type::Number
                } else {
                    Type::Duration
                };
            }
            self.mismatch(rspan, symbol, r);
            return Type::Any;
        }
        if l.is_date_like() {
            if r.numeric_class().is_some() {
                return l;
            }
            self.mismatch(rspan, symbol, r);
            return Type::Any;
        }
        // A number and a date: only `number + date`.
        if op == BinaryOp::Add && l.numeric_class().is_some() {
            return r;
        }
        self.mismatch(rspan, symbol, r);
        Type::Any
    }

    fn call(&mut self, name: &str, name_span: Span, args: &[Node], env: Env) -> Type {
        let Some(def) = function(name) else {
            let mut diagnostic =
                Diagnostic::new(Code::UnknownFunction, name_span).with("function", name);
            if let Some(suggestion) =
                self.suggest("function", name, functions().iter().map(|f| f.name))
            {
                diagnostic = diagnostic.with("suggestion", suggestion);
            }
            self.report(diagnostic);
            for arg in args {
                self.value(arg, env);
            }
            return Type::Any;
        };
        if !self.lenient() && def.availability == crate::functions::Availability::Sheets {
            self.report(
                Diagnostic::new(Code::NotAvailableInContext, name_span).with("function", def.name),
            );
            return Type::Any;
        }
        if self.lenient()
            && def.availability == crate::functions::Availability::Datasets
            && !env.in_calc
            && !args.iter().any(|arg| self.mentions_dataset(arg))
        {
            self.report(
                Diagnostic::new(Code::NotAvailableInContext, name_span).with("function", def.name),
            );
            return Type::Any;
        }
        let mut refused = false;
        let mut refuse = |this: &mut Self, code: Code| {
            this.report(Diagnostic::new(code, name_span).with("function", def.name));
            refused = true;
        };
        let natural = Env {
            scope: self.aggregate(),
            in_calc: false,
            lookup: false,
            in_agg: false,
            ..env
        };
        let mut inner = env;
        match def.kind {
            Kind::Calculate | Kind::Window => {
                if env.scope == Scope::Rowlike {
                    refuse(self, Code::NotAllowedInContext);
                }
                inner = natural;
            }
            Kind::Modifier => {
                if !env.in_calc {
                    refuse(self, Code::NotAllowedInContext);
                }
                inner.scope = self.rowlike();
                inner.in_calc = true;
            }
            Kind::Plain | Kind::Related | Kind::Lookup => {}
        }
        if def.aggregates {
            if env.scope == Scope::Rowlike {
                refuse(self, Code::AggregateInRowContext);
            }
            inner.scope = self.rowlike();
            inner.in_calc = false;
            inner.in_agg = !self.lenient();
        }
        if def.kind == Kind::Calculate {
            inner.calc_depth = env.calc_depth + 1;
            if inner.calc_depth > MAX_CALCULATE_DEPTH {
                self.report(
                    Diagnostic::new(Code::CalculateTooDeep, name_span).with("function", def.name),
                );
            }
        }
        let arity = def.arity();
        if !arity.accepts(args.len()) {
            let mut diagnostic = Diagnostic::new(Code::WrongArgumentCount, name_span)
                .with("function", def.name)
                .with("min", arity.min.to_string());
            if let Some(max) = arity.max {
                diagnostic = diagnostic.with("max", max.to_string());
            }
            self.report(diagnostic.with("got", args.len().to_string()));
            for arg in args {
                self.value(arg, inner);
            }
            return Type::Any;
        }
        let types = self.arguments(def, args, inner);
        if refused {
            return Type::Any;
        }
        self.result(def, args, &types)
    }

    /// The arguments of a call against the parameters: the type of each.
    fn arguments(&mut self, def: &Function, args: &[Node], inner: Env) -> Vec<Type> {
        let saved_dataset = if def.aggregates {
            self.agg_dataset.take()
        } else {
            None
        };
        let mut types = Vec::with_capacity(args.len());
        for (index, arg) in args.iter().enumerate() {
            let param = def.param_at(index, args.len()).map(|p| p.ty);
            let mut arg_env = if def.kind == Kind::Calculate && index > 0 {
                Env {
                    scope: self.rowlike(),
                    in_calc: true,
                    ..inner
                }
            } else {
                inner
            };
            // Only the lookup and return arguments read another dataset's columns.
            if def.kind == Kind::Lookup && param == Some(ArgType::Range) {
                arg_env.lookup = true;
            }
            if def.name == "ALLEXCEPT" && index > 0 && self.outside_dataset(args, arg) {
                self.report(
                    Diagnostic::new(Code::InvalidArgument, arg.span)
                        .with("function", def.name)
                        .with("argument", (index + 1).to_string())
                        .with("expected", "column of the dataset"),
                );
                types.push(Type::Any);
                continue;
            }
            let ty = self.argument(def, index, arg, param, arg_env);
            types.push(ty);
        }
        if def.aggregates {
            self.agg_dataset = saved_dataset;
        }
        types
    }

    /// Whether a column argument of `ALLEXCEPT` is of another dataset than its first argument.
    fn outside_dataset(&self, args: &[Node], arg: &Node) -> bool {
        match (&args[0].kind, &arg.kind) {
            (
                NodeKind::Name(dataset),
                NodeKind::Column {
                    dataset: Some(of), ..
                },
            ) => self.dataset(dataset).is_some() && of.text != *dataset,
            _ => false,
        }
    }

    /// One argument against its parameter: the type of the argument.
    fn argument(
        &mut self,
        def: &Function,
        index: usize,
        arg: &Node,
        param: Option<ArgType>,
        env: Env,
    ) -> Type {
        let position = (index + 1).to_string();
        let invalid = |this: &mut Self, expected: &str| {
            this.report(
                Diagnostic::new(Code::InvalidArgument, arg.span)
                    .with("function", def.name)
                    .with("argument", position.clone())
                    .with("expected", expected),
            );
            Type::Any
        };
        match param {
            Some(ArgType::Dataset) => match &arg.kind {
                NodeKind::Name(text) => self.dataset_name(text, arg.span),
                _ => invalid(self, "dataset"),
            },
            Some(ArgType::Column) => match &arg.kind {
                NodeKind::Column { dataset, field } => {
                    if def.kind == Kind::Related {
                        let owner = self.schema.owner.as_deref();
                        if dataset
                            .as_ref()
                            .is_none_or(|d| Some(d.text.as_str()) == owner)
                        {
                            return invalid(self, "column of another dataset");
                        }
                    }
                    self.reference_type(dataset.as_ref(), field)
                }
                _ => invalid(self, "column"),
            },
            Some(ArgType::DatasetOrColumn) => match &arg.kind {
                NodeKind::Name(text) => self.dataset_name(text, arg.span),
                NodeKind::Column { dataset, field } => self.reference_type(dataset.as_ref(), field),
                _ => invalid(self, "dataset or column"),
            },
            Some(ArgType::Modifier) => {
                let ty = self.value(arg, env);
                if !matches!(ty, Type::Boolean | Type::Filter | Type::Any) {
                    self.type_error(
                        Diagnostic::new(Code::TypeMismatch, arg.span)
                            .with("function", def.name)
                            .with("argument", position)
                            .with("expected", "boolean")
                            .with("found", ty.as_str()),
                    );
                }
                ty
            }
            other => {
                let ty = self.expr(arg, env);
                if ty == Type::Dataset {
                    return invalid(self, "value");
                }
                if let Some(target) = other.and_then(type_names)
                    && !ty.converts_to(target)
                {
                    self.type_error(
                        Diagnostic::new(Code::TypeMismatch, arg.span)
                            .with("function", def.name)
                            .with("argument", position)
                            .with("expected", target.as_str())
                            .with("found", ty.as_str()),
                    );
                }
                ty
            }
        }
    }

    fn dataset_name(&mut self, text: &str, span: Span) -> Type {
        if self.dataset(text).is_some() {
            return Type::Dataset;
        }
        let mut diagnostic = Diagnostic::new(Code::UnknownDataset, span).with("dataset", text);
        if let Some(suggestion) = self.suggest(
            "dataset",
            text,
            self.schema.datasets.iter().map(|d| d.name.as_str()),
        ) {
            diagnostic = diagnostic.with("suggestion", suggestion);
        }
        self.report(diagnostic);
        Type::Any
    }

    /// The type of a column named as an argument (not read as a value), whatever the scope.
    fn reference_type(&mut self, dataset: Option<&Name>, field: &Name) -> Type {
        match self.resolve(dataset, field) {
            Some(Resolved::Column { ty, .. } | Resolved::Measure { ty, .. }) => ty,
            None => Type::Any,
        }
    }

    fn result(&mut self, def: &Function, args: &[Node], types: &[Type]) -> Type {
        match &def.result {
            // NA() is no value in a dataset: it is empty there, and an error value in a sheet.
            ResultRule::Fixed(_) if def.name == "NA" && !self.lenient() => Type::Empty,
            ResultRule::Fixed(ty) => *ty,
            ResultRule::DateOf(at) => match types.get(*at).copied() {
                Some(Type::DateTime) => Type::DateTime,
                Some(Type::Any) | None => Type::Any,
                Some(_) => Type::Date,
            },
            ResultRule::Same(at) => types.get(*at).copied().unwrap_or(Type::Any),
            ResultRule::Numeric(at) => match types.get(*at).copied() {
                Some(Type::Any) | None => Type::Any,
                Some(ty) => ty.numeric_class().unwrap_or(Type::Number),
            },
            ResultRule::Widest(chosen) => {
                let picked = select(chosen, types.len());
                if picked.iter().any(|&at| types[at] == Type::Any) {
                    return Type::Any;
                }
                let classes: Vec<Type> = picked
                    .iter()
                    .map(|&at| types[at].numeric_class().unwrap_or(Type::Number))
                    .collect();
                if classes.iter().all(|&c| c == Type::Integer) {
                    Type::Integer
                } else if classes
                    .iter()
                    .all(|&c| c == Type::Integer || c == Type::Decimal)
                {
                    Type::Decimal
                } else {
                    Type::Number
                }
            }
            ResultRule::Common(chosen) => {
                let mut common: Option<Type> = None;
                for at in select(chosen, types.len()) {
                    let ty = types[at];
                    if ty == Type::Empty {
                        continue;
                    }
                    let Some(known) = common else {
                        common = Some(ty);
                        continue;
                    };
                    if let Some(unified) = known.unify(ty) {
                        common = Some(unified);
                    } else {
                        self.type_error(
                            Diagnostic::new(Code::BranchTypeMismatch, args[at].span)
                                .with("function", def.name)
                                .with("argument", (at + 1).to_string())
                                .with("expected", known.as_str())
                                .with("found", ty.as_str()),
                        );
                        return Type::Any;
                    }
                }
                common.unwrap_or(Type::Empty)
            }
        }
    }
}
