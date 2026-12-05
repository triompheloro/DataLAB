// SPDX-License-Identifier: AGPL-3.0-or-later
// The typed wrapper of the WebAssembly build of the Rust core (#155, decision 3). The document
// functions give the same results as the native crate and the Python extension
// (FR-COLLAB-003). `just bindings` builds the module into target/core-wasm/pkg.
import load, {
  Problem as WasmProblem,
  Stored,
  checkExpression as wasmCheckExpression,
  create as wasmCreate,
  diff as wasmDiff,
  functionSignatures as wasmFunctionSignatures,
  initSync,
  kinds as wasmKinds,
  parseExpression as wasmParseExpression,
  type InitInput,
  type SyncInitInput,
} from "../../../target/core-wasm/pkg/core.js";

/** Why a document call is refused: the rule's code, the node's path and a size rule's limit. */
export interface Problem {
  readonly code: string;
  readonly node: string;
  readonly limit: number | null;
}

/** A refused document call. */
export class DocumentError extends Error {
  readonly problem: Problem;

  constructor(problem: Problem) {
    super(problem.node === "" ? problem.code : `${problem.code} at ${problem.node}`);
    this.name = "DocumentError";
    this.problem = problem;
  }
}

/** A stored block: the path of its node, its index and its state. */
export interface StoredBlock {
  readonly path: string;
  readonly index: number;
  readonly state: Uint8Array;
}

/** A stored document: its root state and the states of its blocks. */
export interface StoredDocument {
  readonly root: Uint8Array;
  readonly blocks: readonly StoredBlock[];
}

/** Loads the module; in the browser, from the address of its `.wasm` file. */
export async function initialise(source: InitInput): Promise<void> {
  await load({ module_or_path: source });
}

/** Loads the module from its bytes or a compiled module. */
export function initialiseSync(module: SyncInitInput): void {
  initSync({ module });
}

function plain(problem: WasmProblem): Problem {
  const copy = { code: problem.code, node: problem.node, limit: problem.limit ?? null };
  problem.free();
  return copy;
}

function guarded<T>(call: () => T): T {
  try {
    return call();
  } catch (error) {
    if (error instanceof WasmProblem) {
      throw new DocumentError(plain(error));
    }
    throw error;
  }
}

function withStored<T>(kind: string, document: StoredDocument, use: (stored: Stored) => T): T {
  const stored = new Stored(kind, document.root);
  try {
    for (const block of document.blocks) {
      stored.addBlock(block.path, block.index, block.state);
    }
    return guarded(() => use(stored));
  } finally {
    stored.free();
  }
}

/** The document kinds this build knows. */
export function kinds(): string[] {
  return wasmKinds();
}

/** The state of a new, empty document of `kind`. */
export function create(kind: string, client: bigint): Uint8Array {
  return guarded(() => wasmCreate(kind, client));
}

/** Whether `update` to the root, or to `block`, is accepted: null, or why not. */
export function validate(
  kind: string,
  document: StoredDocument,
  update: Uint8Array,
  block?: { readonly path: string; readonly index: number },
): Problem | null {
  return withStored(kind, document, (stored) => {
    const verdict = stored.validate(update, block?.path, block?.index);
    return verdict === undefined ? null : plain(verdict);
  });
}

/** The materialised content as JSON bytes: keys sorted, no spaces. */
export function materialise(kind: string, document: StoredDocument): Uint8Array {
  return withStored(kind, document, (stored) => stored.materialise());
}

/** How an element differs between two documents. */
export type ChangeKind = "added" | "removed" | "changed";

/** One difference: the anchor of the element (field names and element ids joined by `/`, such as
 * `items/i_abc123/text` or `grid/12:3`) and how it differs. */
export interface Change {
  readonly path: string;
  readonly change: ChangeKind;
}

/**
 * The update that turns the stored root state into the document holding `content` (JSON bytes,
 * as `materialise` gives them), written as `client`, an id the state never used. Applied to the
 * state it gives exactly that content, as one update on the same root. Refused with `not_loaded`
 * when the content has cells or the state names a block, and with `header` when the state is of
 * an older schema version, `client_used` when `client` already wrote to the state and
 * `client_range` when it is above 2^53 - 1.
 */
export function replace(
  kind: string,
  document: StoredDocument,
  content: Uint8Array,
  client: bigint,
): Uint8Array {
  return withStored(kind, document, (stored) => stored.replace(content, client));
}

/** What differs between two materialised contents (JSON bytes), sorted by anchor. */
export function diff(kind: string, a: Uint8Array, b: Uint8Array): Change[] {
  const bytes = guarded(() => wasmDiff(kind, a, b));
  return JSON.parse(new TextDecoder().decode(bytes)) as Change[];
}

/** An error of an expression: a stable code, the span in characters and the names it concerns. */
export interface ExpressionDiagnostic {
  readonly code: string;
  readonly start: number;
  readonly end: number;
  /** `function`, `column`, `dataset`, `suggestion`, `argument`, `expected`, `found`, `operator`,
   * `min`, `max` and `got`, as the code uses them. */
  readonly params: Readonly<Record<string, string>>;
  /** English, for logs: the person sees the translation of the code. */
  readonly message: string;
}

/** A syntax node: its kind, its span in characters, and what the kind carries. */
export interface ExpressionNode {
  readonly kind: string;
  readonly span: readonly [number, number];
  readonly [field: string]: unknown;
}

/** The result of parsing: the tree and its canonical text, or the first error. */
export type ParsedExpression =
  | {
      readonly ok: true;
      readonly has_equals: boolean;
      readonly canonical: string;
      readonly sexp: string;
      readonly tree: ExpressionNode;
    }
  | { readonly ok: false; readonly error: ExpressionDiagnostic };

/** Parses an expression of the language (FR-EXPR-001). Positions count characters, not UTF-16
 * units. */
export function parseExpression(expression: string): ParsedExpression {
  return JSON.parse(wasmParseExpression(expression)) as ParsedExpression;
}

/** The columns and types an expression is checked against. */
export interface ExpressionSchema {
  readonly datasets?: readonly {
    readonly name: string;
    readonly columns: readonly { readonly name: string; readonly type: string }[];
  }[];
  readonly measures?: readonly { readonly name: string; readonly type: string }[];
  readonly names?: readonly { readonly name: string; readonly type: string }[];
}

/** The type of an expression (null when it does not parse) and its errors. */
export interface CheckedExpression {
  readonly type: string | null;
  readonly diagnostics: readonly ExpressionDiagnostic[];
}

/** Type checks an expression in `context` (`cell`, `row` or `aggregate`); `owner` is the dataset
 * that owns it. Throws when the context is unknown (FR-EXPR-009). */
export function checkExpression(
  expression: string,
  schema: ExpressionSchema,
  context: "cell" | "row" | "aggregate",
  owner?: string,
): CheckedExpression {
  return JSON.parse(
    wasmCheckExpression(expression, JSON.stringify(schema), context, owner),
  ) as CheckedExpression;
}

/** One function of the library: its parameters, argument counts, result rule and availability. */
export interface FunctionSignature {
  readonly name: string;
  readonly params: readonly {
    readonly name: string;
    readonly type: string;
    readonly optional: boolean;
  }[];
  readonly group: readonly [number, number] | null;
  readonly arity: {
    readonly min: number;
    readonly max: number | null;
    readonly step: number;
    readonly slack: number;
  };
  readonly result: Readonly<Record<string, unknown>>;
  readonly availability: "all" | "sheets" | "datasets";
  readonly aggregates: boolean;
  readonly kind: string;
}

/** The signatures of the whole function library (FR-EXPR-004, FR-EXPR-010). */
export function functionSignatures(): FunctionSignature[] {
  return JSON.parse(wasmFunctionSignatures()) as FunctionSignature[];
}
