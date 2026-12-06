// SPDX-License-Identifier: AGPL-3.0-or-later
// The expression language in the browser: the WebAssembly build of the Rust core, loaded once from
// the page's own origin (FR-EXPR-009, FR-EXPR-010; no request leaves the origin).
import { type FunctionSignature, functionSignatures, initialise } from "@datalab/core-wasm";

let core: Promise<void> | undefined;
let library: readonly FunctionSignature[] | undefined;

/** Loads the module once; a failed load is tried again by the next call. */
export function loadExpressionCore(): Promise<void> {
  core ??= initialise(
    new URL("../../../../../target/core-wasm/pkg/core_bg.wasm", import.meta.url),
  ).catch((error: unknown) => {
    core = undefined;
    throw error;
  });
  return core;
}

/** The function library, read once the module is loaded. */
export function functionLibrary(): readonly FunctionSignature[] {
  library ??= functionSignatures();
  return library;
}
