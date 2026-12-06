// SPDX-License-Identifier: AGPL-3.0-or-later
// The expression input of the editors: the design system's input connected to the expression
// language of the core: completion of the functions (signature and one-line documentation) and
// of the datasets and columns of a schema, and errors with their place as typing pauses
// (FR-EXPR-009, FR-EXPR-010; SCR-PREP-03, SCR-MODEL-02).
import type { ExpressionSchema } from "@datalab/core-wasm";
import { ExpressionInput } from "@datalab/ui";
import { useMemo } from "react";

import { useI18n } from "../../i18n/context.js";
import { functionLibrary } from "./expressionCore.js";
import { type ExpressionContext, functionNames, schemaNames } from "./expressionNames.js";
import { useExpressionCore, useExpressionProblems } from "./useExpressionProblems.js";

export interface ExpressionFieldProps {
  value: string;
  onChange: (value: string) => void;
  /** The columns, measures and datasets to complete and to check against. Keep it stable between
   * renders (memoised) so that the check runs only when the text changes. */
  schema: ExpressionSchema;
  /** Where the expression lives: a sheet cell, a value per row or an aggregate. */
  context: ExpressionContext;
  /** The dataset that owns the expression: its columns are written `[Column]`. */
  owner?: string;
  /** The accessible name; by default "Expression". */
  label?: string;
  readOnly?: boolean;
  disabled?: boolean;
  /** Enter. */
  onSubmit?: () => void;
}

export function ExpressionField({
  value: given,
  onChange,
  schema,
  context,
  owner,
  label,
  readOnly,
  disabled,
  onSubmit,
}: ExpressionFieldProps) {
  const { t } = useI18n();
  // The editor keeps one character for a line break, and the checker counts what it is given.
  const value = given.replace(/\r\n?/gu, "\n");
  const core = useExpressionCore();
  const problems = useExpressionProblems(value, schema, context, owner);
  const names = useMemo(
    () => [
      ...(core === true ? functionNames(functionLibrary(), context, t) : []),
      ...schemaNames(schema, owner),
    ],
    [core, context, t, schema, owner],
  );
  return (
    <ExpressionInput
      value={value}
      onChange={onChange}
      language="excel"
      names={names}
      problems={problems}
      readOnly={readOnly}
      disabled={disabled}
      onSubmit={onSubmit}
      placeLabel={(line, column) =>
        t("expr.input.place", { line: String(line), column: String(column) })
      }
      labels={{
        input: label ?? t("expr.input.label"),
        language: t("expr.input.language"),
        excel: t("expr.input.excel"),
        python: t("expr.input.python"),
        sql: t("expr.input.sql"),
        expand: t("expr.input.expand"),
        collapse: t("expr.input.collapse"),
      }}
    />
  );
}
