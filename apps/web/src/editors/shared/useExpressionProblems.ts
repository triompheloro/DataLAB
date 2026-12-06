// SPDX-License-Identifier: AGPL-3.0-or-later
import { checkExpression, type ExpressionSchema } from "@datalab/core-wasm";
import type { CodeProblem } from "@datalab/ui";
import { useEffect, useState } from "react";

import { useI18n } from "../../i18n/context.js";
import { problemsOf } from "./expressionDiagnostics.js";
import { loadExpressionCore } from "./expressionCore.js";
import type { ExpressionContext } from "./expressionNames.js";

/** The pause in typing after which the expression is checked: well inside the 300 ms the
 * specification allows (FR-EXPR-009; WP-M2-08, criterion 2). */
export const CHECK_DELAY_MS = 150;

/** Whether the expression language is loaded (true) or failed to load (false); null while loading. */
export function useExpressionCore(): boolean | null {
  const [state, setState] = useState<boolean | null>(null);
  useEffect(() => {
    let live = true;
    loadExpressionCore().then(
      () => {
        if (live) setState(true);
      },
      () => {
        if (live) setState(false);
      },
    );
    return () => {
      live = false;
    };
  }, []);
  return state;
}

/** The errors of `text`, found once typing has paused and replaced at the next pause: none for a
 * valid expression, and none for an empty one (whether a value is required is the caller's). */
export function useExpressionProblems(
  text: string,
  schema: ExpressionSchema,
  context: ExpressionContext,
  owner: string | undefined,
): readonly CodeProblem[] {
  const { t } = useI18n();
  const core = useExpressionCore();
  const [problems, setProblems] = useState<readonly CodeProblem[]>([]);
  useEffect(() => {
    if (core !== true) {
      return undefined;
    }
    if (text.trim() === "") {
      setProblems([]);
      return undefined;
    }
    const timer = setTimeout(() => {
      try {
        const checked = checkExpression(text, schema, context, owner);
        setProblems(problemsOf(text, checked.diagnostics, t));
      } catch {
        // A schema or a context the checker refuses: said, never taken for a valid expression.
        setProblems([{ from: 0, to: 0, severity: "error", message: t("expr.input.unavailable") }]);
      }
    }, CHECK_DELAY_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [core, text, schema, context, owner, t]);
  if (core === false) {
    return [{ from: 0, to: 0, severity: "error", message: t("expr.input.unavailable") }];
  }
  return problems;
}
