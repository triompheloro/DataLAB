// SPDX-License-Identifier: AGPL-3.0-or-later
// The names the expression input completes: the functions of the library, with their signature
// and one-line documentation, and the datasets, columns and measures of a schema given by the
// caller (FR-EXPR-010).
import type { ExpressionSchema, FunctionSignature } from "@datalab/core-wasm";
import type { CodeName } from "@datalab/ui";

import type { Translate } from "../../i18n/translate.js";
import { FUNCTION_DOCUMENTATION } from "./expressionKeys.js";

export type ExpressionContext = "cell" | "row" | "aggregate";

/** The signature as it is read: optional arguments in brackets, a repeating group followed by
 * an ellipsis, for example `IFS(condition, value, …)` and `ROUND(n, digits)`. */
export function signatureText(signature: FunctionSignature): string {
  const [start, length] = signature.group ?? [-1, 0];
  const shown: string[] = [];
  signature.params.forEach((param, index) => {
    shown.push(param.optional ? `[${param.name}]` : param.name);
    if (index === start + length - 1) {
      shown.push("…");
    }
  });
  return `${signature.name}(${shown.join(", ")})`;
}

/** A name written in the language: as it is when it reads as one, otherwise in quotes. */
export function dataset(name: string): string {
  return /^[\p{L}_][\p{L}\p{N}_.]*$/u.test(name) && !/^(true|false)$/iu.test(name)
    ? name
    : `'${name.replaceAll("'", "''")}'`;
}

/** A column or measure reference: `[Name]`, a closing bracket doubled. */
export function reference(name: string): string {
  return `[${name.replaceAll("]", "]]")}]`;
}

function available(signature: FunctionSignature, context: ExpressionContext): boolean {
  // A value per row cannot hold an aggregation.
  if (context === "row" && signature.aggregates) {
    return false;
  }
  return (
    signature.availability === "all" ||
    (signature.availability === "sheets") === (context === "cell")
  );
}

/** The functions the context allows: a sheet formula has no dataset-only function and a dataset
 * expression has no sheet-only function. */
export function functionNames(
  library: readonly FunctionSignature[],
  context: ExpressionContext,
  t: Translate,
): CodeName[] {
  return library
    .filter((signature) => available(signature, context))
    .map((signature) => {
      const key = FUNCTION_DOCUMENTATION.get(signature.name);
      return {
        label: signature.name,
        kind: "function",
        signature: signatureText(signature),
        description: key === undefined ? undefined : t(key),
      };
    });
}

/** The datasets, columns and measures of the schema. A column of the owner dataset is written `[Column]`; the columns of other datasets are written
 * `Dataset[Column]`. */
export function schemaNames(schema: ExpressionSchema, owner: string | undefined): CodeName[] {
  const datasets = schema.datasets ?? [];
  // Only the owner's columns are written bare: the check reads a bare name against the owner.
  const home = owner;
  const names: CodeName[] = [];
  for (const each of datasets) {
    names.push({ label: each.name, insert: dataset(each.name), kind: "dataset" });
    for (const column of each.columns) {
      if (each.name === home) {
        names.push({
          label: column.name,
          insert: reference(column.name),
          kind: "column",
          detail: column.type,
        });
      } else {
        const written = `${dataset(each.name)}${reference(column.name)}`;
        names.push({
          label: written,
          insert: written,
          kind: "variable",
          detail: column.type,
        });
      }
    }
  }
  for (const measure of schema.measures ?? []) {
    names.push({
      label: measure.name,
      insert: reference(measure.name),
      kind: "column",
      detail: measure.type,
    });
  }
  for (const name of schema.names ?? []) {
    names.push({
      label: name.name,
      insert: dataset(name.name),
      kind: "variable",
      detail: name.type,
    });
  }
  return names;
}
