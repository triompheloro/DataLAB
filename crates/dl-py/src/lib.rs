// SPDX-License-Identifier: AGPL-3.0-or-later
//! Python bindings exposing dl-expr, dl-sheet and dl-doc: the module `datalab_core`, built by
//! maturin into the services' Python environment. The document functions are those of
//! `shared`, and the expression functions those of `shared_expr`, which the WebAssembly build also
//! uses, so that both give the native results (`FR-COLLAB-003`, `FR-EXPR-001`). Its typed interface is `datalab_core.pyi`.

use pyo3::create_exception;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;

mod plan;
mod shared;
mod shared_expr;

create_exception!(
    datalab_core,
    DocumentError,
    PyValueError,
    "A document call refused; its one argument is the Problem."
);

/// Why a document call is refused: the code of the rule, the node it concerns and the limit of
/// a size rule.
#[pyclass(frozen, eq, module = "datalab_core")]
#[derive(PartialEq, Eq)]
struct Problem {
    #[pyo3(get)]
    code: &'static str,
    #[pyo3(get)]
    node: String,
    #[pyo3(get)]
    limit: Option<u32>,
}

#[pymethods]
impl Problem {
    fn __repr__(&self) -> String {
        format!(
            "Problem(code={:?}, node={:?}, limit={:?})",
            self.code, self.node, self.limit
        )
    }
}

impl From<shared::Problem> for Problem {
    fn from(problem: shared::Problem) -> Self {
        Self {
            code: problem.code,
            node: problem.node,
            limit: problem.limit,
        }
    }
}

fn refused(problem: shared::Problem) -> PyErr {
    DocumentError::new_err(Problem::from(problem))
}

fn stored(blocks: Vec<(String, u32, Vec<u8>)>) -> Vec<shared::StoredBlock<Vec<u8>>> {
    blocks
        .into_iter()
        .map(|(path, index, state)| shared::StoredBlock { path, index, state })
        .collect()
}

/// The document kinds this build knows.
#[pyfunction]
fn kinds() -> Vec<&'static str> {
    shared::kinds()
}

/// The state of a new, empty document.
#[pyfunction]
fn create<'py>(py: Python<'py>, kind: &str, client: u64) -> PyResult<Bound<'py, PyBytes>> {
    let state = shared::create(kind, client).map_err(refused)?;
    Ok(PyBytes::new(py, &state))
}

/// Whether an update is accepted by the stored document: `None`, or why not.
#[pyfunction]
#[pyo3(signature = (kind, root, blocks, update, block=None))]
fn validate(
    kind: &str,
    root: &[u8],
    blocks: Vec<(String, u32, Vec<u8>)>,
    update: &[u8],
    block: Option<(String, u32)>,
) -> PyResult<Option<Problem>> {
    let verdict = shared::validate(kind, root, stored(blocks), block, update).map_err(refused)?;
    Ok(verdict.map(Problem::from))
}

/// The stored document's materialised content, as JSON bytes.
#[pyfunction]
fn materialise<'py>(
    py: Python<'py>,
    kind: &str,
    root: &[u8],
    blocks: Vec<(String, u32, Vec<u8>)>,
) -> PyResult<Bound<'py, PyBytes>> {
    let content = shared::materialise(kind, root, stored(blocks)).map_err(refused)?;
    Ok(PyBytes::new(py, &content))
}

/// Several updates of one part (the root state, then the updates stored after it) merged into
/// one: the state the services read.
#[pyfunction]
// pyo3 extracts a Python list into an owned `Vec`; there is no borrowed form of its argument.
#[allow(clippy::needless_pass_by_value)]
fn merge_updates(py: Python<'_>, updates: Vec<Vec<u8>>) -> PyResult<Bound<'_, PyBytes>> {
    let updates: Vec<&[u8]> = updates.iter().map(Vec::as_slice).collect();
    let merged = dl_doc::merge_updates(&updates).map_err(|rejection| {
        let (code, limit) = shared::rule_code(rejection.rule);
        refused(shared::Problem {
            code,
            node: rejection.node,
            limit,
        })
    })?;
    Ok(PyBytes::new(py, &merged))
}

/// The update that turns a stored root state into the document holding `content` (JSON bytes),
/// made with the client id `client`.
#[pyfunction]
fn replace<'py>(
    py: Python<'py>,
    kind: &str,
    root: &[u8],
    content: &[u8],
    client: u64,
) -> PyResult<Bound<'py, PyBytes>> {
    let update = shared::replace(kind, root, content, client).map_err(refused)?;
    Ok(PyBytes::new(py, &update))
}

/// The differences between two materialised contents, as JSON bytes.
#[pyfunction]
fn diff<'py>(py: Python<'py>, kind: &str, a: &[u8], b: &[u8]) -> PyResult<Bound<'py, PyBytes>> {
    let changes = shared::diff(kind, a, b).map_err(refused)?;
    Ok(PyBytes::new(py, &changes))
}

/// Parses an expression of the language: JSON text with the tree, or the first error.
#[pyfunction]
fn parse_expression(expression: &str) -> String {
    shared_expr::parse_expression(expression)
}

/// Type checks an expression against a schema (JSON text), in a context (`cell`, `row` or
/// `aggregate`): JSON text with the type and the diagnostics.
#[pyfunction]
#[pyo3(signature = (expression, schema, context, owner=None))]
fn check_expression(
    expression: &str,
    schema: &str,
    context: &str,
    owner: Option<&str>,
) -> PyResult<String> {
    shared_expr::check_expression(expression, schema, context, owner).map_err(PyValueError::new_err)
}

/// Compiles an expression of a row context to a plan expression: JSON text with the plan, or the
/// diagnostics of the checker (nothing is compiled then).
#[pyfunction]
#[pyo3(signature = (expression, schema, owner=None))]
fn compile_expression(expression: &str, schema: &str, owner: Option<&str>) -> PyResult<String> {
    plan::compile_expression(expression, schema, owner).map_err(PyValueError::new_err)
}

/// The signatures of the function library: JSON text.
#[pyfunction]
fn function_signatures() -> String {
    shared_expr::function_signatures()
}

#[pymodule]
fn datalab_core(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add("DocumentError", module.py().get_type::<DocumentError>())?;
    module.add_class::<Problem>()?;
    module.add_function(wrap_pyfunction!(kinds, module)?)?;
    module.add_function(wrap_pyfunction!(create, module)?)?;
    module.add_function(wrap_pyfunction!(validate, module)?)?;
    module.add_function(wrap_pyfunction!(materialise, module)?)?;
    module.add_function(wrap_pyfunction!(merge_updates, module)?)?;
    module.add_function(wrap_pyfunction!(replace, module)?)?;
    module.add_function(wrap_pyfunction!(diff, module)?)?;
    module.add_function(wrap_pyfunction!(parse_expression, module)?)?;
    module.add_function(wrap_pyfunction!(check_expression, module)?)?;
    module.add_function(wrap_pyfunction!(compile_expression, module)?)?;
    module.add_function(wrap_pyfunction!(function_signatures, module)?)?;
    Ok(())
}

#[cfg(test)]
mod embedded;
#[cfg(test)]
mod tests;
#[cfg(test)]
mod tests_expr;
