// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
import { act, cleanup, render, screen } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { acceptCompletion, currentCompletions, startCompletion } from "@codemirror/autocomplete";
import { StreamLanguage } from "@codemirror/language";
import { EditorView } from "@codemirror/view";
import { useState } from "react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import {
  callAt,
  type CodeLanguage,
  type CodeName,
  type CodeProblem,
  diagnostics,
  language,
  position,
} from "../src/code.js";
import { CodeEditor } from "../src/CodeEditor.js";
import { ExpressionInput } from "../src/ExpressionInput.js";
import { axe } from "./axe.js";

// jsdom lays nothing out; CodeMirror measures text ranges.
beforeAll(() => {
  const empty = () => new DOMRect(0, 0, 0, 0);
  const rects = () => Object.assign([], { item: () => null }) as unknown as DOMRectList;
  Range.prototype.getBoundingClientRect = empty;
  Range.prototype.getClientRects = rects;
});
afterEach(cleanup);

const NAMES: CodeName[] = [
  { label: "Amount", kind: "column", detail: "Number" },
  { label: "Region", kind: "column", detail: "Text" },
  { label: "Sales", kind: "dataset" },
  {
    label: "SUM",
    kind: "function",
    signature: "SUM(number1, [number2], …)",
    description: "Adds numbers.",
  },
  {
    label: "IF",
    kind: "function",
    signature: "IF(condition, then, else)",
    description: "Chooses a value.",
  },
];
const PLACE = (line: number, column: number) => `Line ${String(line)}, column ${String(column)}`;

function content(name: string): HTMLElement {
  return screen.getByRole("textbox", { name });
}

function view(element: HTMLElement): EditorView {
  const found = EditorView.findFromDOM(element);
  if (found === null) {
    throw new Error("no editor");
  }
  return found;
}

describe("code helpers", () => {
  it("finds the call and argument at the cursor, skipping strings and references", () => {
    expect(callAt("SUM(1, 2", 8)).toEqual({ name: "SUM", argument: 1 });
    expect(callAt('IF([a,b] > 1, "x,y", SUM(', 25)).toEqual({ name: "SUM", argument: 0 });
    expect(callAt('IF(1, "x,', 9)).toBeNull();
    expect(callAt("IF([a,", 6)).toBeNull();
    expect(callAt("SUM(1)", 6)).toBeNull();
    expect(callAt("(1, 2", 5)).toBeNull();
    expect(callAt("IF(1; 2", 7)).toEqual({ name: "IF", argument: 1 });
    expect(callAt("1, 2)", 5)).toBeNull();
  });

  it("reads the Excel-like language: strings, numbers, booleans, references, functions", () => {
    const excel = language("excel");
    if (!(excel instanceof StreamLanguage)) {
      throw new Error("not a stream language");
    }
    const text = 'IF([Amount] >= 1.5e2%, "a""b", Sales[Region]) & Sheet2!A1:$B$10 & TRUE & x ~';
    const found: string[] = [];
    excel.parser.parse(text).iterate({
      enter: (node) => {
        if (node.from < node.to && node.name !== "Document") {
          found.push(`${node.name}:${text.slice(node.from, node.to)}`);
        }
      },
    });
    expect(found).toEqual([
      "function:IF",
      "variableName:[Amount]",
      "operator:>=",
      "number:1.5e2%",
      'string:"a""b"',
      // Adjacent pieces of one reference are one node.
      "variableName:Sales[Region]",
      "operator:&",
      "variableName:Sheet2!A1",
      "operator::",
      "variableName:$B$10",
      "operator:&",
      "atom:TRUE",
      "operator:&",
      "variableName:x",
    ]);
    expect(language("python")).not.toBe(excel);
  });

  it("places problems by line and column, kept inside the text", () => {
    expect(position("a\nbc", 3)).toEqual({ line: 2, column: 2 });
    expect(position("abc", 99)).toEqual({ line: 1, column: 4 });
    const problems: CodeProblem[] = [{ from: 5, to: 50, severity: "error", message: "x" }];
    expect(diagnostics(problems, 8)).toEqual([{ from: 5, to: 8, severity: "error", message: "x" }]);
    expect(
      diagnostics([{ from: 20, to: 2, severity: "warning", message: "y" }], 8)[0],
    ).toMatchObject({ from: 8, to: 8 });
  });
});

function Editor({
  problems,
  readOnly,
  language = "python",
}: {
  problems?: CodeProblem[];
  readOnly?: boolean;
  language?: "python" | "sql";
}) {
  const [value, setValue] = useState("df = sales\n");
  return (
    <>
      <CodeEditor
        label="Code"
        value={value}
        onChange={setValue}
        language={language}
        readOnly={readOnly}
        names={NAMES}
        problems={problems}
        placeLabel={PLACE}
      />
      <output data-testid="value">{value}</output>
    </>
  );
}

describe("CodeEditor", () => {
  it("is a named multi-line text box with highlighting and no violation [NFR-USE-002]", async () => {
    const { container } = render(<Editor />);
    const box = content("Code");
    expect(box.getAttribute("aria-multiline")).toBe("true");
    expect(box.getAttribute("contenteditable")).toBe("true");
    expect(container.querySelector(".cm-line")?.textContent).toBe("df = sales");
    expect(await axe(container)).toEqual([]);
  });

  it("types, keeps Tab for leaving the editor, and reports the text [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    render(
      <>
        <Editor />
        <button type="button">After</button>
      </>,
    );
    await user.click(content("Code"));
    await user.keyboard("x");
    expect(screen.getByTestId("value").textContent).toContain("x");
    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "After" }));
  });

  it("lists its problems with their place and links them to the text box", async () => {
    const { container } = render(
      <Editor problems={[{ from: 5, to: 10, severity: "error", message: "Unknown name sales" }]} />,
    );
    const list = screen.getByText("Line 1, column 6: Unknown name sales");
    expect(content("Code").getAttribute("aria-describedby")).toBe(list.closest("ul")?.id);
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(container.querySelector(".cm-lintRange-error")).toBeTruthy();
  });

  it("read-only: selectable, not editable, and said so", async () => {
    const user = userEvent.setup();
    render(<Editor readOnly language="sql" />);
    const box = content("Code");
    expect(box.getAttribute("aria-readonly")).toBe("true");
    await user.click(box);
    await user.keyboard("zz");
    expect(screen.getByTestId("value").textContent).toBe("df = sales\n");
  });

  it("takes a value given from outside", () => {
    const { rerender, container } = render(
      <CodeEditor label="Code" value="a" onChange={vi.fn()} language="python" placeLabel={PLACE} />,
    );
    rerender(
      <CodeEditor
        label="Code"
        value="b = 2"
        onChange={vi.fn()}
        language="sql"
        placeLabel={PLACE}
      />,
    );
    expect(container.querySelector(".cm-line")?.textContent).toBe("b = 2");
  });
});

function Expression({ onSubmit, fixed }: { onSubmit?: () => void; fixed?: boolean }) {
  const [value, setValue] = useState("");
  const [language, setLanguage] = useState<CodeLanguage>("excel");
  return (
    <>
      <ExpressionInput
        value={value}
        onChange={setValue}
        language={language}
        onLanguageChange={fixed === true ? undefined : setLanguage}
        names={NAMES}
        onSubmit={onSubmit}
        placeLabel={PLACE}
        labels={{
          input: "Formula",
          language: "Language",
          excel: "Excel-like",
          python: "Python",
          sql: "SQL",
          expand: "Expand",
          collapse: "Collapse",
        }}
      />
      <output data-testid="value">{value}</output>
      <output data-testid="language">{language}</output>
    </>
  );
}

describe("ExpressionInput", () => {
  it("is one line: Enter submits, a pasted line break becomes a space [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    const submitted = vi.fn();
    const { container } = render(<Expression onSubmit={submitted} />);
    const box = content("Formula");
    expect(box.getAttribute("aria-multiline")).toBe("false");
    await user.click(box);
    await user.keyboard("1+2");
    await user.keyboard("{Enter}");
    expect(submitted).toHaveBeenCalledOnce();
    await user.paste("\n3");
    expect(screen.getByTestId("value").textContent).toBe("1+2 3");
    expect(await axe(container)).toEqual([]);
  });

  it("one line keeps the line breaks already in the value, inside strings too", () => {
    const changed = vi.fn();
    render(
      <ExpressionInput
        value={'CONCAT("a\nb", 1)'}
        onChange={changed}
        language="excel"
        names={[]}
        placeLabel={PLACE}
        labels={{
          input: "Formula",
          language: "L",
          excel: "E",
          python: "P",
          sql: "S",
          expand: "Expand",
          collapse: "Collapse",
        }}
      />,
    );
    const editor = view(content("Formula"));
    act(() => {
      editor.dispatch({ changes: { from: editor.state.doc.length, insert: " " } });
    });
    expect(changed).toHaveBeenLastCalledWith('CONCAT("a\nb", 1) ');
    act(() => {
      editor.dispatch({ changes: { from: 0, insert: "x\ny" } });
    });
    expect(changed).toHaveBeenLastCalledWith('x yCONCAT("a\nb", 1) ');
  });

  it("one line keeps a value given from outside as it is, and does not write it back", () => {
    const changed = vi.fn();
    const props = {
      onChange: changed,
      language: "excel" as const,
      names: [],
      placeLabel: PLACE,
      labels: {
        input: "Formula",
        language: "L",
        excel: "E",
        python: "P",
        sql: "S",
        expand: "Expand",
        collapse: "Collapse",
      },
    };
    const { rerender } = render(<ExpressionInput value="1" {...props} />);
    rerender(<ExpressionInput value={'CONCAT("a\nb", 1)'} {...props} />);
    expect(view(content("Formula")).state.doc.toString()).toBe('CONCAT("a\nb", 1)');
    expect(changed).not.toHaveBeenCalled();
  });

  it("expands to several lines; Ctrl+Enter submits there [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    const submitted = vi.fn();
    render(<Expression onSubmit={submitted} />);
    await user.click(screen.getByRole("button", { name: "Expand" }));
    expect(screen.getByRole("button", { name: "Collapse" }).getAttribute("aria-expanded")).toBe(
      "true",
    );
    const box = content("Formula");
    expect(box.getAttribute("aria-multiline")).toBe("true");
    await user.click(box);
    await user.keyboard("1{Enter}2");
    expect(screen.getByTestId("value").textContent).toBe("1\n2");
    expect(submitted).not.toHaveBeenCalled();
    await user.keyboard("{Control>}{Enter}{/Control}");
    expect(submitted).toHaveBeenCalledOnce();
  });

  it("shows the signature of the function being typed, the current argument marked", () => {
    const { container } = render(<Expression />);
    const editor = view(content("Formula"));
    act(() => {
      editor.dispatch({ changes: { from: 0, insert: "sum(1, " }, selection: { anchor: 7 } });
    });
    const signature = container.querySelector(".dl-expression__signature");
    expect(signature?.textContent).toContain("SUM(number1, [number2], …)");
    expect(signature?.textContent).toContain("Adds numbers.");
    expect(signature?.querySelector("strong")?.textContent).toBe(" [number2]");
    expect(screen.getByTestId("value").textContent).toBe("sum(1, ");
    act(() => {
      editor.dispatch({ changes: { from: 7, insert: "2)" }, selection: { anchor: 9 } });
    });
    expect(signature?.textContent).toBe("");
    // A function without a signature, or a name that is no function, shows nothing.
    act(() => {
      editor.dispatch({ changes: { from: 0, to: 9, insert: "Amount(" }, selection: { anchor: 7 } });
    });
    expect(signature?.textContent).toBe("");
  });

  it("completes columns, datasets and functions; inside [ only columns", async () => {
    render(<Expression />);
    const editor = view(content("Formula"));
    act(() => {
      editor.dispatch({ changes: { from: 0, insert: "s" }, selection: { anchor: 1 } });
      startCompletion(editor);
    });
    await vi.waitFor(() => {
      expect(currentCompletions(editor.state).map((each) => each.label)).toEqual(
        expect.arrayContaining(["Sales", "SUM"]),
      );
    });
    act(() => {
      editor.dispatch({ changes: { from: 0, to: 1, insert: "[" }, selection: { anchor: 1 } });
      startCompletion(editor);
    });
    await vi.waitFor(() => {
      expect(currentCompletions(editor.state).map((each) => each.label)).toEqual([
        "[Amount]",
        "[Region]",
      ]);
    });
  });

  it("picks its language; without a picker the language is fixed", async () => {
    const user = userEvent.setup();
    const first = render(<Expression />);
    await user.click(screen.getByRole("combobox", { name: "Language" }));
    await user.click(screen.getByRole("option", { name: "Python" }));
    expect(screen.getByTestId("language").textContent).toBe("python");
    first.unmount();
    render(<Expression fixed />);
    expect(screen.queryByRole("combobox", { name: "Language" })).toBeNull();
  });
});

const LABELS = {
  input: "Formula",
  language: "Language",
  excel: "Excel-like",
  python: "Python",
  sql: "SQL",
  expand: "Expand",
  collapse: "Collapse",
};
const INSERTING: CodeName[] = [
  { label: "Amount", insert: "[Amount]", kind: "column", detail: "number" },
  { label: "Unit price", insert: "[Unit price]", kind: "column" },
  { label: "Sales", insert: "Sales", kind: "dataset" },
];

describe("completion inserts what the caller says [FR-EXPR-010] [FR-CODE-009]", () => {
  it("inserts the text of the item, not its label", async () => {
    let text = "";
    render(
      <ExpressionInput
        value=""
        onChange={(next) => {
          text = next;
        }}
        language="excel"
        names={INSERTING}
        placeLabel={PLACE}
        labels={LABELS}
      />,
    );
    const editor = view(content("Formula"));
    act(() => {
      editor.dispatch({ changes: { from: 0, insert: "Am" }, selection: { anchor: 2 } });
      startCompletion(editor);
    });
    await vi.waitFor(() => {
      expect(currentCompletions(editor.state).map((each) => each.label)).toEqual(["Amount"]);
    });
    // CodeMirror ignores a choice made in the first 75 ms after the list opens.
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 120));
      acceptCompletion(editor);
    });
    expect(text).toBe("[Amount]");
  });

  it("inside brackets, replaces the closing bracket that was already there", async () => {
    let text = "";
    render(
      <ExpressionInput
        value=""
        onChange={(next) => {
          text = next;
        }}
        language="excel"
        names={INSERTING}
        placeLabel={PLACE}
        labels={LABELS}
      />,
    );
    const editor = view(content("Formula"));
    act(() => {
      editor.dispatch({ changes: { from: 0, insert: "1+[Unit]" }, selection: { anchor: 7 } });
      startCompletion(editor);
    });
    await vi.waitFor(() => {
      expect(currentCompletions(editor.state)[0]?.label).toBe("[Unit price]");
    });
    // CodeMirror ignores a choice made in the first 75 ms after the list opens.
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 120));
      acceptCompletion(editor);
    });
    expect(text).toBe("1+[Unit price]");
  });
});

describe("a value given back late [FR-NAV-008]", () => {
  it("keeps what was typed since: the echo of an earlier text does not erase it", () => {
    const props = {
      onChange: vi.fn(),
      language: "excel" as const,
      names: [],
      placeLabel: PLACE,
      labels: LABELS,
    };
    const { rerender } = render(<ExpressionInput value="" {...props} />);
    const editor = view(content("Formula"));
    act(() => {
      editor.dispatch({ changes: { from: 0, insert: "a" }, selection: { anchor: 1 } });
      editor.dispatch({ changes: { from: 1, insert: "b" }, selection: { anchor: 2 } });
    });
    // The caller gives back the first text after the second was typed.
    rerender(<ExpressionInput value="a" {...props} />);
    expect(editor.state.doc.toString()).toBe("ab");
    rerender(<ExpressionInput value="ab" {...props} />);
    expect(editor.state.doc.toString()).toBe("ab");
    // A different value is a change from outside.
    rerender(<ExpressionInput value="zz" {...props} />);
    expect(editor.state.doc.toString()).toBe("zz");
  });
});

describe("disabled and announced [NFR-USE-002] [FR-CODE-009]", () => {
  it("a disabled editor is dimmed, not editable, out of the tab order and said so", async () => {
    const user = userEvent.setup();
    const { container } = render(
      <>
        <CodeEditor
          label="Code"
          value="df = sales"
          onChange={vi.fn()}
          language="python"
          disabled
          placeLabel={PLACE}
        />
        <button type="button">After</button>
      </>,
    );
    const box = content("Code");
    expect(box.getAttribute("aria-disabled")).toBe("true");
    expect(box.getAttribute("contenteditable")).toBe("false");
    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "After" }));
    expect(container.querySelector(".dl-code--disabled")).not.toBeNull();
    expect(await axe(container)).toEqual([]);
  });

  it("an expression input can be disabled or read-only", () => {
    const props = {
      value: "1+2",
      onChange: vi.fn(),
      language: "excel" as const,
      names: [],
      placeLabel: PLACE,
      labels: LABELS,
    };
    const { rerender } = render(<ExpressionInput {...props} disabled />);
    expect(content("Formula").getAttribute("aria-disabled")).toBe("true");
    expect(screen.getByRole("button", { name: "Expand" }).hasAttribute("disabled")).toBe(true);
    rerender(<ExpressionInput {...props} readOnly />);
    expect(content("Formula").getAttribute("aria-readonly")).toBe("true");
  });

  it("the errors are in a live region that is there before the first error", () => {
    const { container, rerender } = render(<Editor />);
    const region = container.querySelector(".dl-code__live");
    expect(region?.getAttribute("aria-live")).toBe("polite");
    expect(region?.textContent).toBe("");
    rerender(
      <Editor problems={[{ from: 0, to: 2, severity: "error", message: "Unknown name" }]} />,
    );
    expect(container.querySelector(".dl-code__live")).toBe(region);
    expect(region?.textContent).toContain("Unknown name");
  });
});

describe("completion in the middle of a reference, and stale errors [FR-EXPR-010] [FR-EXPR-009]", () => {
  const labels = LABELS;
  const props = { language: "excel" as const, placeLabel: PLACE, labels };

  it("replaces up to the closing bracket when completing inside a reference", async () => {
    let text = "";
    render(
      <ExpressionInput
        value=""
        onChange={(next) => {
          text = next;
        }}
        names={INSERTING}
        {...props}
      />,
    );
    const editor = view(content("Formula"));
    act(() => {
      editor.dispatch({
        changes: { from: 0, insert: "[Unitt] + [Amount]" },
        selection: { anchor: 5 },
      });
      startCompletion(editor);
    });
    await vi.waitFor(() => {
      expect(currentCompletions(editor.state)[0]?.label).toBe("[Unit price]");
    });
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 120));
      acceptCompletion(editor);
    });
    expect(text).toBe("[Unit price] + [Amount]");
  });

  it("after a quote, offers the names written in quotes and includes the quote", async () => {
    let text = "";
    render(
      <ExpressionInput
        value=""
        onChange={(next) => {
          text = next;
        }}
        names={[{ label: "Order lines", insert: "'Order lines'", kind: "dataset" }, ...INSERTING]}
        {...props}
      />,
    );
    const editor = view(content("Formula"));
    act(() => {
      editor.dispatch({ changes: { from: 0, insert: "'Ord" }, selection: { anchor: 4 } });
      startCompletion(editor);
    });
    await vi.waitFor(() => {
      expect(currentCompletions(editor.state).map((each) => each.label)).toEqual(["'Order lines'"]);
    });
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 120));
      acceptCompletion(editor);
    });
    expect(text).toBe("'Order lines'");
  });

  it("an error keeps its place when the text changes before it, until new ones come", async () => {
    function Controlled() {
      const [value, setValue] = useState("abcdef");
      return (
        <ExpressionInput
          value={value}
          onChange={setValue}
          problems={[{ from: 3, to: 5, severity: "error", message: "x" }]}
          names={[]}
          {...props}
        />
      );
    }
    const { container } = render(<Controlled />);
    const editor = view(content("Formula"));
    await vi.waitFor(() => {
      expect(container.querySelector(".cm-lintRange-error")?.textContent).toBe("de");
    });
    act(() => {
      editor.dispatch({ changes: { from: 0, insert: "XX" } });
    });
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
    });
    expect(container.querySelector(".cm-lintRange-error")?.textContent).toBe("de");
  });
});

describe("round 2 of the review [FR-EXPR-010] [FR-EXPR-009]", () => {
  const props = { language: "excel" as const, placeLabel: PLACE, labels: LABELS };
  const NAMES2: CodeName[] = [
    { label: "Order lines", insert: "'Order lines'", kind: "dataset" },
    { label: "Qty", insert: "[Qty]", kind: "column" },
    { label: "ROUND", kind: "function", signature: "ROUND(n, digits)" },
    { label: "LEFT", kind: "function", signature: "LEFT(text, [n])" },
  ];

  async function offered(text: string, cursor: number): Promise<string[]> {
    render(<ExpressionInput value="" onChange={vi.fn()} names={NAMES2} {...props} />);
    const editor = view(content("Formula"));
    act(() => {
      editor.dispatch({ changes: { from: 0, insert: text }, selection: { anchor: cursor } });
      startCompletion(editor);
    });
    await vi.waitFor(() => {
      expect(currentCompletions(editor.state).length).toBeGreaterThan(0);
    });
    return currentCompletions(editor.state).map((each) => each.label);
  }

  it("keeps the errors in the text when the value is replaced from outside with the same errors", async () => {
    const problems = [{ from: 3, to: 5, severity: "error" as const, message: "x" }];
    const { container, rerender } = render(
      <CodeEditor
        label="Code"
        value="abcdef"
        onChange={vi.fn()}
        language="sql"
        problems={problems}
        placeLabel={PLACE}
      />,
    );
    await vi.waitFor(() => {
      expect(container.querySelector(".cm-lintRange-error")?.textContent).toBe("de");
    });
    rerender(
      <CodeEditor
        label="Code"
        value="ABCDEF"
        onChange={vi.fn()}
        language="sql"
        problems={problems}
        placeLabel={PLACE}
      />,
    );
    await vi.waitFor(() => {
      expect(container.querySelector(".cm-lintRange-error")?.textContent).toBe("DE");
    });
  });

  it("an apostrophe or a closing quote earlier on the line does not open a name in quotes", async () => {
    expect(await offered("SUM('Order lines'[Qty]) + rou", 29)).toContain("ROUND");
    cleanup();
    const second = await offered('"it\'s" & LE', 11);
    expect(second).toContain("LEFT");
    expect(second).not.toContain("'Order lines'");
  });

  it("completes in the middle of a name in quotes, spaces included", async () => {
    let text = "";
    render(
      <ExpressionInput
        value=""
        onChange={(next) => {
          text = next;
        }}
        names={NAMES2}
        {...props}
      />,
    );
    const editor = view(content("Formula"));
    act(() => {
      editor.dispatch({
        changes: { from: 0, insert: "'Ordxx lines' + 1" },
        selection: { anchor: 4 },
      });
      startCompletion(editor);
    });
    await vi.waitFor(() => {
      expect(currentCompletions(editor.state).map((each) => each.label)).toEqual(["'Order lines'"]);
    });
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 120));
      acceptCompletion(editor);
    });
    expect(text).toBe("'Order lines' + 1");
  });
});
