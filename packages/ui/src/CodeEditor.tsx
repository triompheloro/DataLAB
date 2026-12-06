// SPDX-License-Identifier: AGPL-3.0-or-later
import "./CodeEditor.css";

import { closeBrackets, closeBracketsKeymap, completionKeymap } from "@codemirror/autocomplete";
import { defaultKeymap, history, historyKeymap } from "@codemirror/commands";
import { bracketMatching, indentOnInput } from "@codemirror/language";
import { lintGutter } from "@codemirror/lint";
import { lineNumbers } from "@codemirror/view";

import { classes } from "./classes.js";
import { type CodeLanguage, type CodeName, type CodeProblem } from "./code.js";
import { ProblemList, useCode } from "./useCode.js";

export interface CodeEditorProps {
  /** The editor's accessible name. */
  label: string;
  value: string;
  onChange: (value: string) => void;
  language: Exclude<CodeLanguage, "excel">;
  /** Shown and selectable, not editable (design-system.md, "Code editor"). */
  readOnly?: boolean;
  /** Dimmed, not editable and skipped by Tab. */
  disabled?: boolean;
  /** The column and dataset names to complete (FR-CODE-009). */
  names?: readonly CodeName[];
  /** The errors to show in the text and listed below it. */
  problems?: readonly CodeProblem[];
  /** How a problem's place is said, for example "Line 2, column 5". */
  placeLabel: (line: number, column: number) => string;
}

const EXTRAS = [
  lineNumbers(),
  lintGutter(),
  history(),
  indentOnInput(),
  bracketMatching(),
  closeBrackets(),
];
// Completion takes Enter first, when its list is open.
const KEYS = [...completionKeymap, ...closeBracketsKeymap, ...defaultKeymap, ...historyKeymap];

/** A code editor on CodeMirror 6: highlighting, completion, inline errors, read-only. Tab moves
 * the focus out, as everywhere else; indentation follows the line above. */
export function CodeEditor({
  label,
  value,
  onChange,
  language,
  readOnly = false,
  disabled = false,
  names = [],
  problems = [],
  placeLabel,
}: CodeEditorProps) {
  const { host, problemsId } = useCode({
    label,
    value,
    onChange,
    language,
    readOnly,
    disabled,
    names,
    problems,
    multiline: true,
    extensions: EXTRAS,
    keys: KEYS,
  });
  return (
    <div className={classes("dl-code", disabled && "dl-code--disabled")}>
      <div ref={host} className="dl-code__editor" />
      <ProblemList id={problemsId} text={value} problems={problems} placeLabel={placeLabel} />
    </div>
  );
}
