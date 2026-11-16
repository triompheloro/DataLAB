# API contracts and file formats

The interfaces between DataLab's parts, and between DataLab and the outside: the HTTP API, the
real-time channels, the query and chart formats, the step model, the expression language, the
document file format and the Python client library.

## Documents

| Document | Content |
|---|---|
| [conventions.md](conventions.md) | Rules every endpoint follows: versions, authentication, errors, pagination, concurrency, long operations |
| [resources.md](resources.md) | Catalogue of resources and operations per module, with required permission and audit event |
| [data-queries.md](data-queries.md) | Semantic, rows and SQL queries; filters; results in Arrow; batches; exports |
| [expression-language.md](expression-language.md) | Grammar, types, evaluation contexts and the R1 function library |
| [steps.md](steps.md) | Step model and the catalogue of graphical step types |
| [chart-spec.md](chart-spec.md) | Chart specification shared by dashboards, sheets, notebooks and machine learning pages |
| [realtime.md](realtime.md) | Document synchronisation, kernel channel, server events |
| [file-format.md](file-format.md) | Text file format of documents, for Git and for moving between deployments |
| [client-python.md](client-python.md) | The `datalab` Python library, inside and outside DataLab |

## Scoping decisions

| Topic | Decision | Consequence |
|---|---|---|
| Level of detail | **Conventions and catalogue.** Common rules are binding and complete; every operation is listed; full schemas are written here only for the central formats (queries, steps, charts, expressions, files) | The complete OpenAPI file is generated from the API service's code, work package by work package, and committed ([repository.md](../02-architecture/repository.md)). A work package that adds an endpoint must follow [conventions.md](conventions.md) and match its line in [resources.md](resources.md); a lint of the generated OpenAPI enforces the conventions |
| Document file format | **A folder of text files per document**: YAML for structure, separate files for code | [file-format.md](file-format.md). Replaces the single-JSON export first sketched in the architecture |
| Python library | **Works outside DataLab in R1**, with a personal API token | One library, two transports ([client-python.md](client-python.md)); a script exported from a notebook runs unchanged on an analyst's machine (`FR-CODE-008`) |

## Contract ownership

| Contract | Source of truth | Checked by |
|---|---|---|
| HTTP API | `openapi.json`, generated from the API service and committed | Build fails if stale; lint against the conventions; contract tests |
| TypeScript client | Generated from `openapi.json` into `packages/api-client` | Build fails if stale |
| Query, chart and step schemas | JSON Schema files in `packages/` and `steps/`, from which TypeScript and Python types are generated | Schema tests; examples in this folder are validated against them |
| Document schemas and file format | Rust crate `dl-doc` | Round-trip tests: document → files → document |
| Expression language | Rust crate `dl-expr`; the function table is data, from which this folder's function list and the in-application help are generated | Shared test table for both back ends |
| Python library | `packages/client-python`, typed | Tests run against both transports |

Every example in this folder is extracted and validated in continuous integration, so the
documentation cannot drift from the schemas.

## Stability

| Surface | Promise |
|---|---|
| `/api/v1`, the `datalab` library, the file format, the expression language | Public. Additive changes within a major version; a breaking change needs a new version and a documented migration (`NFR-MNT-005`, `-006`) |
| `/sync`, `/kernels`, `/sandbox/v1`, calls between services | Internal. May change with any release; browser and services are always deployed together |
