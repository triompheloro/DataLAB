// SPDX-License-Identifier: AGPL-3.0-or-later
// The code editor of the editors, translated: SQL or Python with highlighting, completion of the
// names the caller gives and the problems the caller gives (FR-CODE-009). There is no language
// server: the caller says what is wrong and where.
import { type CodeName, type CodeProblem, CodeEditor } from "@datalab/ui";

import { useI18n } from "../../i18n/context.js";

export interface CodeFieldProps {
  value: string;
  onChange: (value: string) => void;
  language: "python" | "sql";
  /** The columns and datasets to complete. */
  names?: readonly CodeName[];
  /** The errors to show, with their offsets in the text. */
  problems?: readonly CodeProblem[];
  /** The accessible name; by default "Code". */
  label?: string;
  readOnly?: boolean;
  disabled?: boolean;
}

export function CodeField({ label, ...rest }: CodeFieldProps) {
  const { t } = useI18n();
  return (
    <CodeEditor
      {...rest}
      label={label ?? t("expr.input.code")}
      placeLabel={(line, column) =>
        t("expr.input.place", { line: String(line), column: String(column) })
      }
    />
  );
}
