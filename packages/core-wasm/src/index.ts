// SPDX-License-Identifier: AGPL-3.0-or-later
// The typed wrapper of the WebAssembly build of the Rust core (#155, decision 3). The document
// functions give the same results as the native crate and the Python extension
// (FR-COLLAB-003). `just bindings` builds the module into target/core-wasm/pkg.
import load, {
  Problem as WasmProblem,
  Stored,
  create as wasmCreate,
  diff as wasmDiff,
  initSync,
  kinds as wasmKinds,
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
