// SPDX-License-Identifier: AGPL-3.0-or-later
// From the diagnostics of the checker to the problems the editor shows: the text comes from the
// translation files by code and parameters, never from the English message of the checker, and
// the positions, which count characters (code points), become the editor's offsets (UTF-16
// units) (FR-EXPR-009; expression-language.md, "Checker decisions").
import type { ExpressionDiagnostic } from "@datalab/core-wasm";
import type { CodeProblem } from "@datalab/ui";

import type { MessageKey } from "../../i18n/catalogue.js";
import type { Translate } from "../../i18n/translate.js";
import { DIAGNOSTIC_MESSAGES, TYPE_NAMES } from "./expressionKeys.js";

/** The offset in UTF-16 units of the character at `index` (a count of code points); past the
 * end, the length of the text. */
export function unitsAt(text: string, index: number): number {
  let units = 0;
  let characters = 0;
  for (const character of text) {
    if (characters === index) {
      return units;
    }
    units += character.length;
    characters += 1;
  }
  return units;
}

/** The key of the message of a diagnostic: some codes say more or less according to what they
 * carry. */
function keyOf(diagnostic: ExpressionDiagnostic): string {
  const { code, params } = diagnostic;
  switch (code) {
    case "unknown_column":
      return params["dataset"] === undefined ? code : "unknown_column_in_dataset";
    case "wrong_argument_count":
      return params["max"] === undefined
        ? "wrong_argument_count_more"
        : params["max"] === params["min"]
          ? code
          : "wrong_argument_count_range";
    case "type_mismatch":
      return params["function"] === undefined ? "type_mismatch_operator" : code;
    case "invalid_argument":
      return params["function"] === undefined ? "invalid_argument_dataset" : code;
    case "not_allowed_in_context":
      return params["function"] === undefined ? "not_allowed_in_context_any" : code;
    case "not_compiled":
      if ((params["function"] ?? "") !== "") {
        return code;
      }
      return params["operator"] === undefined ? "not_compiled_other" : "not_compiled_operator";
    default:
      return code;
  }
}

/** The message of a diagnostic in the language of the person. A code this version does not know
 * is shown as itself, never hidden. */
export function diagnosticMessage(diagnostic: ExpressionDiagnostic, t: Translate): string {
  const key: MessageKey | undefined = DIAGNOSTIC_MESSAGES.get(keyOf(diagnostic));
  if (key === undefined) {
    return diagnostic.code;
  }
  const values = Object.fromEntries(
    Object.entries(diagnostic.params).map(([name, value]) => {
      const type = name === "expected" || name === "found" ? TYPE_NAMES.get(value) : undefined;
      return [name, type === undefined ? value : t(type)];
    }),
  );
  const text = t(key, values);
  const suggestion = diagnostic.params["suggestion"];
  return suggestion === undefined ? text : `${text} ${t("expr.input.suggestion", { suggestion })}`;
}

/** The problems of the editor for the diagnostics of `text`. */
export function problemsOf(
  text: string,
  diagnostics: readonly ExpressionDiagnostic[],
  t: Translate,
): CodeProblem[] {
  return diagnostics.map((diagnostic) => ({
    from: unitsAt(text, diagnostic.start),
    to: unitsAt(text, diagnostic.end),
    severity: "error",
    message: diagnosticMessage(diagnostic, t),
  }));
}
