// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
// The expression input and the code field in the editors (WP-M2-08): completion of functions and
// of the columns of a schema, errors with their place after a pause in typing, translated by
// code, SQL and Python with the caller's names and problems [FR-EXPR-010] [FR-CODE-009]
// [FR-EXPR-009] [NFR-USE-004] [NFR-USE-002].
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { type ExpressionDiagnostic, type ExpressionSchema } from "@datalab/core-wasm";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import { axe } from "../../../tests/axe.js";
import type { Language } from "../../i18n/catalogue.js";
import en from "../../i18n/en.json";
import fr from "../../i18n/fr.json";
import { I18nProvider } from "../../i18n/I18nProvider.js";
import { translator } from "../../i18n/translate.js";
import { messages } from "../../i18n/catalogue.js";
import { formatter } from "../../i18n/format.js";
import { CodeField } from "./CodeField.js";
import { diagnosticMessage, problemsOf, unitsAt } from "./expressionDiagnostics.js";
import { ExpressionField } from "./ExpressionField.js";
import { functionLibrary } from "./expressionCore.js";
import { FUNCTION_DOCUMENTATION } from "./expressionKeys.js";
import { signatureText } from "./expressionNames.js";
import { CHECK_DELAY_MS } from "./useExpressionProblems.js";

const ROOT = join(import.meta.dirname, "..", "..", "..", "..", "..");

// The module is read from disk: jsdom has no fetch of a file address.
vi.mock("@datalab/core-wasm", async (original) => {
  const real = await original<typeof import("@datalab/core-wasm")>();
  return {
    ...real,
    initialise: () => {
      real.initialiseSync(readFileSync(join(ROOT, "target", "core-wasm", "pkg", "core_bg.wasm")));
      return Promise.resolve();
    },
  };
});

// jsdom lays nothing out; CodeMirror measures text ranges.
beforeAll(() => {
  const empty = () => new DOMRect(0, 0, 0, 0);
  const rects = () => Object.assign([], { item: () => null }) as unknown as DOMRectList;
  Range.prototype.getBoundingClientRect = empty;
  Range.prototype.getClientRects = rects;
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

const SCHEMA: ExpressionSchema = {
  datasets: [
    {
      name: "Sales",
      columns: [
        { name: "Amount", type: "number" },
        { name: "Region", type: "text" },
      ],
    },
  ],
};

function translatorFor(language: Language) {
  return translator(messages(language), language, formatter("en-GB", language));
}

function Field({ initial = "", language = "en" }: { initial?: string; language?: Language }) {
  const [value, setValue] = useState(initial);
  return (
    <I18nProvider language={language} region="en-GB">
      <ExpressionField
        value={value}
        onChange={setValue}
        schema={SCHEMA}
        context="row"
        owner="Sales"
      />
      <output data-testid="value">{value}</output>
    </I18nProvider>
  );
}

function box(name = "Expression"): HTMLElement {
  return screen.getByRole("textbox", { name });
}

/** The text of each option of the open list. */
async function optionTexts(): Promise<string[]> {
  const options = await screen.findAllByRole("option", { hidden: true });
  return options.map((option) => option.textContent);
}

async function ready(): Promise<void> {
  await waitFor(() => {
    expect(functionLibrary().length).toBeGreaterThan(100);
  });
  // The component has taken the loaded module into its names.
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 100));
  });
}

describe("translations of the expression language", () => {
  it("has a one-line documentation, in both languages, for every function of the library [FR-EXPR-010] [NFR-USE-004]", async () => {
    render(<Field />);
    await ready();
    for (const signature of functionLibrary()) {
      const key = FUNCTION_DOCUMENTATION.get(signature.name);
      expect(key, signature.name).toBeDefined();
      for (const language of ["en", "fr"] as const) {
        const text = key === undefined ? "" : translatorFor(language)(key);
        expect(text, `${signature.name} ${language}`).not.toBe(key);
        expect(text.length, `${signature.name} ${language}`).toBeGreaterThan(5);
        expect(text, `${signature.name} ${language}`).not.toContain("\n");
      }
    }
  });

  it("has a message in both languages for every diagnostic code of dl-expr [FR-EXPR-009] [NFR-USE-004]", () => {
    const source = readFileSync(join(ROOT, "crates", "dl-expr", "src", "error.rs"), "utf8");
    const block = /codes! \{([\s\S]*?)\n\}/u.exec(source)?.[1] ?? "";
    const codes = [...block.matchAll(/=> "([a-z_]+)",/gu)].map((match) => match[1] ?? "");
    expect(codes.length).toBeGreaterThan(30);
    for (const code of codes) {
      expect(Object.keys(en.expr.diagnostic), code).toContain(code);
      expect(Object.keys(fr.expr.diagnostic), code).toContain(code);
    }
  });

  it("has the same keys in English and in French under expr [NFR-USE-004]", () => {
    const keys = (tree: object, prefix = ""): string[] =>
      Object.entries(tree).flatMap(([name, value]) =>
        typeof value === "object" && value !== null
          ? keys(value as object, `${prefix}${name}.`)
          : [`${prefix}${name}`],
      );
    expect(keys(fr.expr).sort()).toEqual(keys(en.expr).sort());
    expect(keys(en.expr).length).toBeGreaterThan(250);
  });

  it("shows the signature as it is read, optional arguments in brackets [FR-EXPR-010]", async () => {
    render(<Field />);
    await ready();
    const text = (name: string) => {
      const found = functionLibrary().find((signature) => signature.name === name);
      return found === undefined ? "missing" : signatureText(found);
    };
    expect(text("IF")).toBe("IF(condition, then, [else])");
    expect(text("IFS")).toBe("IFS(condition, value, …)");
    expect(text("TRUE")).toBe("TRUE()");
    expect(text("SUM")).toBe("SUM(x, …)");
  });

  it("writes a diagnostic from its code and parameters, never from the English message [FR-EXPR-009] [NFR-USE-004]", () => {
    const diagnostic: ExpressionDiagnostic = {
      code: "unknown_function",
      start: 0,
      end: 4,
      params: { function: "SUMM", suggestion: "SUM" },
      message: "ENGLISH MESSAGE OF THE CHECKER",
    };
    expect(diagnosticMessage(diagnostic, translatorFor("en"))).toBe(
      "Unknown function SUMM. Did you mean SUM?",
    );
    expect(diagnosticMessage(diagnostic, translatorFor("fr"))).toBe(
      "Fonction inconnue : SUMM. Vouliez-vous dire SUM ?",
    );
    const count: ExpressionDiagnostic = {
      code: "wrong_argument_count",
      start: 0,
      end: 1,
      params: { function: "ROUND", min: "2", max: "2", got: "1" },
      message: "",
    };
    expect(diagnosticMessage(count, translatorFor("en"))).toBe(
      "ROUND expects 2 arguments, 1 given.",
    );
    expect(
      diagnosticMessage(
        { ...count, params: { function: "SUM", min: "1", got: "0" } },
        translatorFor("en"),
      ),
    ).toBe("SUM expects at least 1 arguments, 0 given.");
    expect(diagnosticMessage({ ...count, code: "something_new" }, translatorFor("en"))).toBe(
      "something_new",
    );
  });

  it("converts positions in characters to offsets in UTF-16 units [FR-EXPR-009]", () => {
    expect(unitsAt("a😀b", 0)).toBe(0);
    expect(unitsAt("a😀b", 2)).toBe(3);
    expect(unitsAt("a😀b", 99)).toBe(4);
    const text = '"😀" & [Nope]';
    const problems = problemsOf(
      text,
      [{ code: "unknown_column", start: 6, end: 12, params: { column: "Nope" }, message: "" }],
      translatorFor("en"),
    );
    expect(text.slice(problems[0]?.from, problems[0]?.to)).toBe("[Nope]");
  });
});

describe("ExpressionField", () => {
  it("completes functions with signature and documentation, and inserts the one chosen [FR-EXPR-010]", async () => {
    const user = userEvent.setup();
    render(<Field />);
    await ready();
    await user.click(box());
    await user.keyboard("rou");
    expect((await optionTexts())[0]).toContain("ROUND(n, digits)");
    await waitFor(() => {
      expect(document.querySelector(".cm-completionInfo")?.textContent).toContain(
        "Rounds a number to a number of digits.",
      );
    });
    await new Promise((resolve) => setTimeout(resolve, 150));
    await user.keyboard("{Enter}");
    expect(screen.getByTestId("value").textContent).toBe("ROUND");
  });

  it("completes the columns of the schema and writes them as references [FR-EXPR-010]", async () => {
    const user = userEvent.setup();
    render(<Field />);
    await ready();
    await user.click(box());
    await user.keyboard("Amo");
    expect((await optionTexts())[0]).toContain("Amountnumber");
    await new Promise((resolve) => setTimeout(resolve, 150));
    await user.keyboard("{Enter}");
    expect(screen.getByTestId("value").textContent).toBe("[Amount]");
  });

  it("shows an error with its place within the pause, and clears it when fixed [FR-EXPR-009] [FR-EXPR-010]", async () => {
    expect(CHECK_DELAY_MS).toBeLessThan(300);
    const user = userEvent.setup();
    const { container } = render(<Field />);
    await ready();
    await user.click(box());
    // Typing: nothing is checked until the pause, then the error comes within 300 ms of it.
    await user.keyboard("1 +");
    expect(container.querySelector(".dl-code__problems")).toBeNull();
    const pause = performance.now();
    await waitFor(
      () => {
        expect(container.querySelector(".dl-code__problems")).not.toBeNull();
      },
      { timeout: 300, interval: 10 },
    );
    expect(performance.now() - pause).toBeLessThan(300);
    const list = container.querySelector(".dl-code__problems");
    expect(list?.textContent).toBe(
      "Line 1, column 4: The expression ends too early: something is missing.",
    );
    expect(list?.parentElement?.getAttribute("aria-live")).toBe("polite");
    expect(box().getAttribute("aria-describedby")).toBe(list?.id);
    // Fixed: the error clears; a valid expression shows none.
    await user.keyboard("{Control>}a{/Control}1 + 2");
    await waitFor(
      () => {
        expect(container.querySelector(".dl-code__problems")).toBeNull();
      },
      { timeout: 300, interval: 10 },
    );
    expect(await axe(container)).toEqual([]);
  });

  it("names an unknown column in the language of the person, with its place [FR-EXPR-009] [NFR-USE-004]", async () => {
    const { container } = render(<Field initial="1 + [Amont]" language="fr" />);
    await ready();
    await waitFor(() => {
      expect(container.querySelector(".dl-code__problems")?.textContent).toBe(
        "Ligne 1, colonne 5: Colonne inconnue : [Amont]. Vouliez-vous dire Amount ?",
      );
    });
  });

  it("shows no error for an empty or a valid expression [FR-EXPR-009]", async () => {
    const { container, rerender } = render(<Field initial="" />);
    await ready();
    await new Promise((resolve) => setTimeout(resolve, CHECK_DELAY_MS + 50));
    expect(container.querySelector(".dl-code__problems")).toBeNull();
    rerender(<Field initial="IF([Amount] > 10, ROUND([Amount], 1), 0)" />);
    await new Promise((resolve) => setTimeout(resolve, CHECK_DELAY_MS + 50));
    expect(container.querySelector(".dl-code__problems")).toBeNull();
  });

  it("has no accessibility violation and is operated by keyboard, Tab leaving it [FR-EXPR-010] [NFR-USE-002] [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    const { container } = render(
      <>
        <Field />
        <button type="button">{en.shell.home}</button>
      </>,
    );
    await ready();
    expect(await axe(container)).toEqual([]);
    await user.click(box());
    await user.keyboard("{Escape}");
    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Expand the editor" }));
    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: en.shell.home }));
  });
});

function Code({
  language,
  empty,
  readOnly,
  disabled,
}: {
  language: "sql" | "python";
  empty?: boolean;
  readOnly?: boolean;
  disabled?: boolean;
}) {
  const [value, setValue] = useState(
    empty === true ? "" : language === "sql" ? "SELECT amount FROM sales" : "x = 1",
  );
  return (
    <I18nProvider language="fr" region="fr-FR">
      <CodeField
        value={value}
        onChange={setValue}
        language={language}
        readOnly={readOnly}
        disabled={disabled}
        names={[
          { label: "sales", kind: "dataset", detail: "jeu" },
          { label: "amount", kind: "column", detail: "number" },
        ]}
        problems={[{ from: 7, to: 13, severity: "error", message: "Colonne inconnue" }]}
      />
      <output data-testid="value">{value}</output>
    </I18nProvider>
  );
}

describe("CodeField", () => {
  it("highlights SQL and Python and completes the caller's names [FR-CODE-009]", async () => {
    const user = userEvent.setup();
    for (const language of ["sql", "python"] as const) {
      const first = render(<Code language={language} />);
      expect(first.container.querySelector(".cm-line span")).not.toBeNull();
      first.unmount();
      const { unmount } = render(<Code language={language} empty />);
      await user.click(screen.getByRole("textbox", { name: "Code" }));
      await user.keyboard("sal");
      expect((await optionTexts()).join(" ")).toContain("sales");
      unmount();
    }
  });

  it("shows the caller's problems with a place in the language of the person, announced [FR-CODE-009] [NFR-USE-004]", async () => {
    const { container } = render(<Code language="sql" />);
    expect(container.querySelector(".dl-code__problems")?.textContent).toBe(
      "Ligne 1, colonne 8: Colonne inconnue",
    );
    expect(container.querySelector(".dl-code__live")?.getAttribute("aria-live")).toBe("polite");
    await waitFor(() => {
      expect(container.querySelector(".cm-lintRange-error")).not.toBeNull();
    });
    expect(await axe(container)).toEqual([]);
  });

  it("is read-only or disabled when told so [FR-CODE-009] [NFR-USE-002]", async () => {
    const user = userEvent.setup();
    const first = render(<Code language="sql" readOnly />);
    const readOnly = screen.getByRole("textbox", { name: "Code" });
    expect(readOnly.getAttribute("aria-readonly")).toBe("true");
    await user.click(readOnly);
    await user.keyboard("zz");
    expect(screen.getByTestId("value").textContent).toBe("SELECT amount FROM sales");
    first.unmount();
    const { container } = render(<Code language="python" disabled />);
    const disabled = screen.getByRole("textbox", { name: "Code" });
    expect(disabled.getAttribute("aria-disabled")).toBe("true");
    expect(disabled.getAttribute("contenteditable")).toBe("false");
    await user.click(disabled);
    await user.keyboard("zz");
    expect(screen.getByTestId("value").textContent).toBe("x = 1");
    expect(await axe(container)).toEqual([]);
  });
});
