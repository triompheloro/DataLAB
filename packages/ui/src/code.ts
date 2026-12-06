// SPDX-License-Identifier: AGPL-3.0-or-later
// What the code editor and the expression input share: CodeMirror 6 (ADR-0006), its look drawn
// from the design tokens, the languages, completion and diagnostics (design-system.md, "Code
// editor", "Expression input"). The package holds no function library and no catalogue: callers
// give the names and signatures to offer, and the errors to show.
import {
  type Completion,
  type CompletionContext,
  type CompletionResult,
} from "@codemirror/autocomplete";
import {
  HighlightStyle,
  type LanguageSupport,
  StreamLanguage,
  type StringStream,
  syntaxHighlighting,
} from "@codemirror/language";
import { python } from "@codemirror/lang-python";
import { sql } from "@codemirror/lang-sql";
import type { Diagnostic } from "@codemirror/lint";
import type { Extension } from "@codemirror/state";
import { EditorView } from "@codemirror/view";
import { tags } from "@lezer/highlight";

export type CodeLanguage = "excel" | "python" | "sql";

/** A name the editor completes: a column, a dataset, a function or a keyword. */
export interface CodeName {
  label: string;
  /** The text inserted when the name is chosen, when it is not the label (a name that needs
   * brackets or quotes). */
  insert?: string;
  kind: "column" | "dataset" | "function" | "keyword" | "variable";
  /** A short detail shown beside it, for example a column's type. */
  detail?: string;
  /** For a function: its signature, for example `SUM(number1, [number2], …)`. */
  signature?: string;
  /** For a function: one sentence saying what it does. */
  description?: string;
}

/** An error or a warning at a place in the text (FR-EXPR-009). */
export interface CodeProblem {
  from: number;
  to: number;
  severity: "error" | "warning";
  message: string;
}

/** The Excel-like language: strings, numbers, booleans, `[Column]` and `Dataset[Column]`,
 * `A1`, `A1:B10` and `Sheet2!A1` references, function names and operators (FR-EXPR-003). */
function excelToken(stream: StringStream): string | null {
  if (stream.eatSpace()) {
    return null;
  }
  if (stream.match(/^"(?:[^"]|"")*"?/u)) {
    return "string";
  }
  if (stream.match(/^\[[^\]]*\]?/u)) {
    return "variableName";
  }
  // A number, read piece by piece: digits and a decimal point, an exponent, a percent sign.
  if (stream.match(/^\.?\d/u, false)) {
    stream.eatWhile(/[\d.]/u);
    if (stream.match(/^[eE][+-]?\d/u)) {
      stream.eatWhile(/\d/u);
    }
    stream.eat("%");
    return "number";
  }
  if (stream.match(/^(?:TRUE|FALSE)\b/iu)) {
    return "atom";
  }
  if (stream.match(/^[A-Za-z_][\w.]*(?=\s*\()/u)) {
    return "function";
  }
  if (stream.match(/^(?:'[^']+'|[A-Za-z_][\w]*)!/u)) {
    return "variableName";
  }
  if (stream.match(/^\$?[A-Za-z]{1,3}\$?\d+\b/u)) {
    return "variableName";
  }
  if (stream.match(/^[A-Za-z_][\w]*/u)) {
    return "variableName";
  }
  if (stream.match(/^(?:<>|<=|>=|[-+*/^&=<>:%])/u)) {
    return "operator";
  }
  stream.next();
  return null;
}

const EXCEL = StreamLanguage.define({
  name: "excel",
  token: excelToken,
  languageData: {},
  tokenTable: { function: tags.function(tags.variableName) },
});

export function language(name: CodeLanguage): Extension | LanguageSupport {
  if (name === "python") {
    return python();
  }
  if (name === "sql") {
    return sql();
  }
  return EXCEL;
}

// The highlighting uses only text colours that are contrast-checked on every surface (#77,
// decision 9): it means nothing on its own, the text is always readable without it.
const HIGHLIGHT = HighlightStyle.define([
  {
    tag: [tags.keyword, tags.controlKeyword, tags.operatorKeyword, tags.definitionKeyword],
    color: "var(--accent)",
  },
  { tag: [tags.string, tags.special(tags.string)], color: "var(--success)" },
  { tag: [tags.number, tags.bool, tags.atom, tags.null], color: "var(--info)" },
  {
    tag: [tags.function(tags.variableName), tags.function(tags.propertyName)],
    color: "var(--warning)",
  },
  {
    tag: [tags.comment, tags.lineComment, tags.blockComment],
    color: "var(--text-muted)",
    fontStyle: "italic",
  },
  { tag: tags.invalid, color: "var(--danger)" },
]);

const THEME = EditorView.theme({
  "&": {
    color: "var(--text)",
    backgroundColor: "var(--bg-surface)",
    border: "1px solid var(--border-strong)",
    borderRadius: "var(--radius-sm)",
    font: "var(--text-md) var(--font-mono)",
  },
  "&.cm-focused": { outline: "2px solid var(--focus-ring)", outlineOffset: "1px" },
  ".cm-content": { caretColor: "var(--text)", padding: "var(--space-1) 0" },
  ".cm-line": { padding: "0 var(--space-2)" },
  ".cm-cursor": { borderLeftColor: "var(--text)" },
  "&.cm-focused .cm-selectionBackground, .cm-selectionBackground, ::selection": {
    backgroundColor: "var(--bg-selected)",
  },
  ".cm-gutters": {
    backgroundColor: "var(--bg-subtle)",
    color: "var(--text-muted)",
    borderRight: "1px solid var(--border)",
  },
  ".cm-activeLine, .cm-activeLineGutter": { backgroundColor: "transparent" },
  ".cm-tooltip": {
    border: "1px solid var(--border)",
    borderRadius: "var(--radius-md)",
    backgroundColor: "var(--bg-raised)",
    color: "var(--text)",
    boxShadow: "var(--shadow-float)",
  },
  ".cm-tooltip-autocomplete > ul > li[aria-selected]": {
    backgroundColor: "var(--bg-selected)",
    color: "var(--text)",
  },
  ".cm-completionDetail": { color: "var(--text-muted)" },
  ".cm-lintRange-error": {
    backgroundImage: "none",
    textDecoration: "wavy underline var(--danger)",
  },
  ".cm-lintRange-warning": {
    backgroundImage: "none",
    textDecoration: "wavy underline var(--warning)",
  },
  ".cm-diagnostic-error": { borderLeftColor: "var(--danger)" },
  ".cm-diagnostic-warning": { borderLeftColor: "var(--warning)" },
});

export const LOOK: Extension = [THEME, syntaxHighlighting(HIGHLIGHT)];

let constructed: Document | undefined;

/** The root the editors are mounted in. CodeMirror writes its styles in a `<style>` element of
 * the page, which the application's content security policy refuses (`style-src 'self'`, with
 * no inline style: application-security.md). Given a root without a `head`, it adopts a
 * constructed style sheet instead, which the policy allows: this is the page's document seen
 * without its `head`, for the browsers that have constructed style sheets. */
export function styleRoot(): Document | undefined {
  if (typeof document === "undefined" || !("adoptedStyleSheets" in document)) {
    return undefined;
  }
  constructed ??= new Proxy(document, {
    get(target, key) {
      if (key === "head") {
        return undefined;
      }
      const value: unknown = Reflect.get(target, key);
      return typeof value === "function"
        ? (value as (...args: unknown[]) => unknown).bind(target)
        : value;
    },
    set(target, key, value) {
      return Reflect.set(target, key, value);
    },
  });
  return constructed;
}

const KIND_TYPE: Record<CodeName["kind"], string> = {
  column: "property",
  dataset: "class",
  function: "function",
  keyword: "keyword",
  variable: "variable",
};

/** The name in quotes that is still open before the cursor, if any: the quotes are counted from
 * the start of the line, leaving out texts in double quotes and references in brackets, so that a
 * closing quote or an apostrophe in a text does not open one. */
function openQuote(context: CompletionContext): { from: number; to: number; text: string } | null {
  const line = context.state.doc.lineAt(context.pos);
  const before = context.state.sliceDoc(line.from, context.pos);
  let start = -1;
  let inText = false;
  let inBracket = false;
  for (let index = 0; index < before.length; index += 1) {
    const char = before.charAt(index);
    if (start !== -1) {
      if (char === "'") {
        start = -1;
      }
    } else if (inText) {
      inText = char !== '"';
    } else if (inBracket) {
      inBracket = char !== "]";
    } else if (char === "'") {
      start = index;
    } else if (char === '"') {
      inText = true;
    } else if (char === "[") {
      inBracket = true;
    }
  }
  return start === -1
    ? null
    : { from: line.from + start, to: context.pos, text: before.slice(start) };
}

/** Completion from the caller's names, matching the word before the cursor, case-insensitively
 * (FR-CODE-009, FR-EXPR-010). Inside `[`, only columns are offered. */
export function completeFrom(names: () => readonly CodeName[]) {
  return (context: CompletionContext): CompletionResult | null => {
    // A reference in brackets, or a name in quotes, still open before the cursor.
    const bracket = context.matchBefore(/\[(?:[^\]]|\]\])*/u);
    const quote = bracket === null ? openQuote(context) : null;
    const open = bracket ?? quote;
    const word = open ?? context.matchBefore(/[\p{L}\p{N}_.]+/u);
    if (word === null || (word.from === word.to && !context.explicit)) {
      return null;
    }
    // The rest of the reference after the cursor, up to its closing character, is replaced too:
    // as typed with closing brackets on, or when completing in the middle of a name. (Not past
    // another `[`, and in quotes not past a space: that would be the next reference.)
    const rest = context.state.sliceDoc(
      context.pos,
      Math.min(context.state.doc.length, context.pos + 200),
    );
    const ending =
      bracket !== null ? /^(?:[^[\]\n]|\]\])*\]/u : quote !== null ? /^[^'\n]*'/u : null;
    const extra = ending?.exec(rest)?.[0].length ?? 0;
    const options: Completion[] = names()
      .filter((name) => bracket === null || name.kind === "column")
      .map((name) => ({ name, text: name.insert ?? name.label }))
      // In quotes, only the names written in quotes.
      .filter(({ text }) => quote === null || text.startsWith("'"))
      .map(({ name, text }) => {
        const inserted = bracket === null ? text : (name.insert ?? `[${name.label}]`);
        return {
          label: bracket === null ? (quote === null ? name.label : text) : `[${name.label}]`,
          apply:
            extra === 0
              ? name.insert
              : (view: EditorView, _completion: Completion, from: number, to: number) => {
                  view.dispatch({
                    changes: {
                      from,
                      to: Math.min(to + extra, view.state.doc.length),
                      insert: inserted,
                    },
                    selection: { anchor: from + inserted.length },
                    userEvent: "input.complete",
                  });
                },
          type: KIND_TYPE[name.kind],
          detail: name.detail ?? name.signature,
          info: name.description,
        };
      });
    return {
      from: word.from,
      options,
      validFor:
        bracket !== null
          ? /^\[(?:[^\]]|\]\])*$/u
          : quote !== null
            ? /^'[^']*$/u
            : /^[\p{L}\p{N}_.]*$/u,
    };
  };
}

/** The diagnostics of CodeMirror's lint from the caller's problems, kept inside the text. */
export function diagnostics(problems: readonly CodeProblem[], length: number): Diagnostic[] {
  return problems.map((problem) => {
    const from = Math.max(0, Math.min(problem.from, length));
    return {
      from,
      to: Math.max(from, Math.min(problem.to, length)),
      severity: problem.severity,
      message: problem.message,
    };
  });
}

/** The line and column, from 1, of an offset: how problems are listed in words. */
export function position(text: string, offset: number): { line: number; column: number } {
  const before = text.slice(0, Math.max(0, Math.min(offset, text.length)));
  const lines = before.split("\n");
  return { line: lines.length, column: (lines.at(-1)?.length ?? 0) + 1 };
}

/** The function call around the cursor and which of its arguments the cursor is in, from 0;
 * strings and `[...]` references are skipped (signature help, FR-EXPR-010). */
export function callAt(text: string, cursor: number): { name: string; argument: number } | null {
  const stack: { name: string; argument: number }[] = [];
  let index = 0;
  const end = Math.min(cursor, text.length);
  while (index < end) {
    const char = text.charAt(index);
    if (char === '"' || char === "'") {
      const close = text.indexOf(char, index + 1);
      if (close === -1 || close >= end) {
        return null;
      }
      index = close + 1;
      continue;
    }
    if (char === "[") {
      const close = text.indexOf("]", index + 1);
      if (close === -1 || close >= end) {
        return null;
      }
      index = close + 1;
      continue;
    }
    if (char === "(") {
      const name = /([A-Za-z_][\w.]*)\s*$/u.exec(text.slice(0, index))?.[1] ?? "";
      stack.push({ name, argument: 0 });
    } else if (char === ")") {
      stack.pop();
    } else if (char === "," || char === ";") {
      const top = stack.at(-1);
      if (top !== undefined) {
        top.argument += 1;
      }
    }
    index += 1;
  }
  const call = stack.at(-1);
  return call === undefined || call.name === "" ? null : call;
}
