// SPDX-License-Identifier: AGPL-3.0-or-later
import "./CodeEditor.css";

import { closeBrackets, closeBracketsKeymap, completionKeymap } from "@codemirror/autocomplete";
import { defaultKeymap, history, historyKeymap } from "@codemirror/commands";
import type { KeyBinding } from "@codemirror/view";
import { useRef, useState } from "react";

import { IconButton } from "./Button.js";
import { callAt, type CodeLanguage, type CodeName, type CodeProblem } from "./code.js";
import { classes } from "./classes.js";
import { Select } from "./Select.js";
import { ProblemList, useCode } from "./useCode.js";

export interface ExpressionInputLabels {
  /** The input's accessible name. */
  input: string;
  language: string;
  excel: string;
  python: string;
  sql: string;
  expand: string;
  collapse: string;
}

export interface ExpressionInputProps {
  value: string;
  onChange: (value: string) => void;
  language: CodeLanguage;
  /** Without it, no language picker: the language is fixed. */
  onLanguageChange?: (language: CodeLanguage) => void;
  /** Shown and selectable, not editable. */
  readOnly?: boolean;
  /** Dimmed, not editable and skipped by Tab. */
  disabled?: boolean;
  /** Columns, datasets and functions to complete; functions with their signature. */
  names: readonly CodeName[];
  problems?: readonly CodeProblem[];
  /** Enter on one line, or Ctrl+Enter when expanded. */
  onSubmit?: () => void;
  labels: ExpressionInputLabels;
  placeLabel: (line: number, column: number) => string;
}

const EXTRAS = [history(), closeBrackets()];

/** The signature of a function, with the argument at `index` marked. */
function signatureParts(
  signature: string,
  index: number,
): { before: string; current: string; after: string } {
  const open = signature.indexOf("(");
  const close = signature.lastIndexOf(")");
  if (open === -1 || close < open) {
    return { before: signature, current: "", after: "" };
  }
  const args = signature.slice(open + 1, close).split(",");
  const at = Math.min(index, args.length - 1);
  const before = `${signature.slice(0, open + 1)}${args.slice(0, at).join(",")}${at > 0 ? "," : ""}`;
  const after = `${at < args.length - 1 ? "," : ""}${args.slice(at + 1).join(",")}${signature.slice(close)}`;
  return { before, current: args.at(at) ?? "", after };
}

/** One line, expandable to several, for an expression in the Excel-like language, Python or SQL,
 * with completion and the signature of the function being typed (design-system.md,
 * "Expression input"; FR-EXPR-007, FR-EXPR-010). */
export function ExpressionInput({
  value,
  onChange,
  language,
  onLanguageChange,
  readOnly = false,
  disabled = false,
  names,
  problems = [],
  onSubmit,
  labels,
  placeLabel,
}: ExpressionInputProps) {
  const [expanded, setExpanded] = useState(false);
  const [call, setCall] = useState<{ name: string; argument: number } | null>(null);
  const state = useRef({ expanded, onSubmit });
  state.current = { expanded, onSubmit };
  const submit: KeyBinding[] = [
    {
      key: "Enter",
      run: () => {
        if (state.current.expanded) {
          return false;
        }
        state.current.onSubmit?.();
        return true;
      },
    },
    {
      key: "Mod-Enter",
      run: () => {
        state.current.onSubmit?.();
        return true;
      },
    },
  ];
  const { host, problemsId } = useCode({
    label: labels.input,
    value,
    onChange,
    language,
    readOnly,
    disabled,
    names,
    problems,
    multiline: expanded,
    extensions: EXTRAS,
    // Completion takes Enter first, when its list is open.
    keys: [
      ...completionKeymap,
      ...submit,
      ...closeBracketsKeymap,
      ...defaultKeymap,
      ...historyKeymap,
    ],
    onCursor: (text, cursor) => {
      setCall(callAt(text, cursor));
    },
  });
  const named =
    call === null
      ? undefined
      : names.find(
          (each) =>
            each.kind === "function" && each.label.toLowerCase() === call.name.toLowerCase(),
        );
  const signature =
    named?.signature === undefined || call === null
      ? null
      : signatureParts(named.signature, call.argument);
  return (
    <div className={classes("dl-expression", disabled && "dl-code--disabled")}>
      <div className="dl-expression__line">
        {onLanguageChange !== undefined && (
          <div className="dl-expression__language">
            <Select
              label={labels.language}
              value={language}
              disabled={disabled}
              options={[
                { value: "excel", label: labels.excel },
                { value: "python", label: labels.python },
                { value: "sql", label: labels.sql },
              ]}
              onChange={(next) => {
                if (next === "excel" || next === "python" || next === "sql") {
                  onLanguageChange(next);
                }
              }}
            />
          </div>
        )}
        <div
          ref={host}
          className={classes(
            "dl-code__editor",
            "dl-expression__editor",
            expanded && "dl-expression__editor--expanded",
          )}
        />
        <IconButton
          icon={expanded ? "collapse" : "expand"}
          label={expanded ? labels.collapse : labels.expand}
          aria-expanded={expanded}
          disabled={disabled}
          onClick={() => {
            setExpanded(!expanded);
          }}
        />
      </div>
      <p className="dl-expression__signature" aria-live="polite">
        {signature !== null && (
          <>
            <code>
              {signature.before}
              <strong>{signature.current}</strong>
              {signature.after}
            </code>
            {named?.description !== undefined && <span> — {named.description}</span>}
          </>
        )}
      </p>
      <ProblemList id={problemsId} text={value} problems={problems} placeLabel={placeLabel} />
    </div>
  );
}
