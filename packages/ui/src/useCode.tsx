// SPDX-License-Identifier: AGPL-3.0-or-later
// The CodeMirror view behind the code editor and the expression input (ADR-0006).
import { autocompletion } from "@codemirror/autocomplete";
import { setDiagnostics } from "@codemirror/lint";
import {
  Annotation,
  Compartment,
  EditorState,
  type Extension,
  type TransactionSpec,
} from "@codemirror/state";
import { EditorView, type KeyBinding, keymap } from "@codemirror/view";
import { type RefObject, useEffect, useId, useRef } from "react";

import {
  type CodeLanguage,
  type CodeName,
  type CodeProblem,
  completeFrom,
  diagnostics,
  language,
  LOOK,
  position,
  styleRoot,
} from "./code.js";
import { Icon } from "./Icon.js";

export interface CodeOptions {
  label: string;
  value: string;
  onChange: (value: string) => void;
  language: CodeLanguage;
  readOnly: boolean;
  /** Not editable and out of the tab order; dimmed, and said so to assistive technology. */
  disabled: boolean;
  names: readonly CodeName[];
  problems: readonly CodeProblem[];
  /** One line: a new line typed or pasted becomes a space. */
  multiline: boolean;
  /** Fixed for the life of the view. */
  extensions: readonly Extension[];
  keys: readonly KeyBinding[];
  /** Called with the text and the cursor whenever either changes. */
  onCursor?: (text: string, cursor: number) => void;
}

/** In one line, a line break typed or pasted becomes a space. Breaks already in the value, for
 * example inside a string, are kept as they are. */
/** Marks the replacement of the text by a value given from outside: it is kept as it is. */
const FROM_OUTSIDE = Annotation.define<boolean>();

const SINGLE_LINE = EditorState.transactionFilter.of((transaction) => {
  if (!transaction.docChanged || transaction.annotation(FROM_OUTSIDE) === true) {
    return transaction;
  }
  const breaks: { from: number; to: number; insert: string }[] = [];
  transaction.changes.iterChanges((_fromA, _toA, fromB, _toB, inserted) => {
    const text = inserted.toString();
    for (let index = text.indexOf("\n"); index !== -1; index = text.indexOf("\n", index + 1)) {
      breaks.push({ from: fromB + index, to: fromB + index + 1, insert: " " });
    }
  });
  if (breaks.length === 0) {
    return transaction;
  }
  const spaces: TransactionSpec = { changes: breaks, sequential: true };
  return [transaction, spaces];
});

function attributes(
  label: string,
  describedBy: string | undefined,
  multiline: boolean,
  readOnly: boolean,
  disabled: boolean,
): Extension {
  const found: Record<string, string> = {
    "aria-label": label,
    "aria-multiline": String(multiline),
  };
  if (describedBy !== undefined) {
    found["aria-describedby"] = describedBy;
  }
  if (readOnly) {
    found["aria-readonly"] = "true";
  }
  if (disabled) {
    found["aria-disabled"] = "true";
  }
  return EditorView.contentAttributes.of(found);
}

/** Make the view once in `host`; later props reach it through reconfiguration. */
export function useCode(options: CodeOptions): {
  host: RefObject<HTMLDivElement | null>;
  problemsId: string;
} {
  const { label, value, language: name, readOnly, disabled, problems, multiline } = options;
  const id = useId();
  const problemsId = `${id}-problems`;
  const listed = problems.length > 0;
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView | null>(null);
  const initial = useRef(options);
  const latest = useRef(options);
  // The texts the editor reported that the caller has not given back yet. A caller's value that
  // is one of them is the echo of what was typed, possibly late: the text is kept as it is.
  const reported = useRef<string[]>([]);
  // The problems last put in the text (null: none, or dropped by a replacement of the text).
  const applied = useRef<string | null>(null);
  latest.current = options;
  const parts = useRef({
    language: new Compartment(),
    readOnly: new Compartment(),
    attributes: new Compartment(),
    editable: new Compartment(),
    lines: new Compartment(),
  });

  useEffect(() => {
    const parent = host.current;
    if (parent === null) {
      return undefined;
    }
    const start = initial.current;
    const compartments = parts.current;
    const editor = new EditorView({
      parent,
      root: styleRoot(),
      state: EditorState.create({
        doc: start.value,
        extensions: [
          ...start.extensions,
          autocompletion({ override: [completeFrom(() => latest.current.names)] }),
          keymap.of(start.keys),
          LOOK,
          compartments.language.of(language(start.language)),
          compartments.readOnly.of(EditorState.readOnly.of(start.readOnly)),
          compartments.attributes.of(
            attributes(start.label, undefined, start.multiline, start.readOnly, start.disabled),
          ),
          compartments.editable.of(EditorView.editable.of(!start.disabled)),
          compartments.lines.of(start.multiline ? [] : SINGLE_LINE),
          EditorView.updateListener.of((update) => {
            const text = update.state.doc.toString();
            if (update.docChanged && text !== latest.current.value) {
              reported.current.push(text);
              reported.current.splice(0, reported.current.length - 50);
              latest.current.onChange(text);
            }
            if (update.docChanged || update.selectionSet) {
              latest.current.onCursor?.(text, update.state.selection.main.head);
            }
          }),
        ],
      }),
    });
    view.current = editor;
    return () => {
      editor.destroy();
      view.current = null;
    };
  }, []);

  // A value given from outside (another user's edit, an undo elsewhere) replaces the text.
  useEffect(() => {
    const editor = view.current;
    const echoed = reported.current.indexOf(value);
    if (echoed !== -1) {
      reported.current.splice(0, echoed + 1);
      return;
    }
    reported.current = [];
    if (editor !== null && editor.state.doc.toString() !== value) {
      // The replacement drops the errors shown in the text: they are put back below.
      applied.current = null;
      editor.dispatch({
        changes: { from: 0, to: editor.state.doc.length, insert: value },
        annotations: FROM_OUTSIDE.of(true),
      });
    }
  }, [value]);
  useEffect(() => {
    view.current?.dispatch({ effects: parts.current.language.reconfigure(language(name)) });
  }, [name]);
  useEffect(() => {
    view.current?.dispatch({
      effects: [
        parts.current.readOnly.reconfigure(EditorState.readOnly.of(readOnly)),
        parts.current.attributes.reconfigure(
          attributes(label, listed ? problemsId : undefined, multiline, readOnly, disabled),
        ),
        parts.current.editable.reconfigure(EditorView.editable.of(!disabled)),
        parts.current.lines.reconfigure(multiline ? [] : SINGLE_LINE),
      ],
    });
  }, [label, listed, problemsId, multiline, readOnly, disabled]);
  // The problems are put in the text when they change in content, not at each render: after an
  // edit, the ones already shown follow the text until the caller gives new ones.
  const shown = JSON.stringify(problems);
  useEffect(() => {
    const editor = view.current;
    if (editor !== null && applied.current !== shown) {
      applied.current = shown;
      editor.dispatch(setDiagnostics(editor.state, diagnostics(problems, editor.state.doc.length)));
    }
  }, [shown, problems, value]);
  // Names are read from `latest` when completion runs: nothing to push.
  return { host, problemsId };
}

export interface ProblemListProps {
  id: string;
  text: string;
  problems: readonly CodeProblem[];
  placeLabel: (line: number, column: number) => string;
}

/** The problems in words, with their place: what the wavy underline means, readable without a
 * pointer (FR-EXPR-009). */
export function ProblemList({ id, text, problems, placeLabel }: ProblemListProps) {
  // The live region is always there, so that an error that appears is announced (FR-EXPR-009).
  return (
    <div className="dl-code__live" aria-live="polite" aria-atomic="false">
      {problems.length > 0 && (
        <ul id={id} className="dl-code__problems">
          {problems.map((problem, index) => {
            const place = position(text, problem.from);
            return (
              <li key={index} className={`dl-code__problem dl-code__problem--${problem.severity}`}>
                <Icon name={problem.severity === "error" ? "error" : "warning"} />
                <span>
                  {placeLabel(place.line, place.column)}: {problem.message}
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
