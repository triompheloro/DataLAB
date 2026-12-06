// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";

import type { CodeLanguage, CodeName } from "../src/code.js";
import { CodeEditor } from "../src/CodeEditor.js";
import { ExpressionInput } from "../src/ExpressionInput.js";
import { Section } from "./Gallery.js";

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
    signature: "IF(condition, value_if_true, value_if_false)",
    description: "Chooses between two values.",
  },
];
const PLACE = (line: number, column: number) => `Line ${String(line)}, column ${String(column)}`;
const LABELS = {
  language: "Language",
  excel: "Excel-like",
  python: "Python",
  sql: "SQL",
  expand: "Expand",
  collapse: "Collapse",
};
const PYTHON = `# Monthly totals
totals = sales.groupby("month")["amount"].sum()
if totals.empty:
    raise ValueError("no sales")
`;
const SQL = `SELECT region, SUM(amount) AS total
FROM sales
WHERE amount > 0 -- refunds excluded
GROUP BY region`;

export function Code() {
  const [formula, setFormula] = useState('IF([Amount] > 1000, "Large", "Small")');
  const [language, setLanguage] = useState<CodeLanguage>("excel");
  const [broken, setBroken] = useState("SUM([Amont])");
  const [python, setPython] = useState(PYTHON);
  const [sql, setSql] = useState(SQL);
  const [empty, setEmpty] = useState("");
  const [typed, setTyped] = useState("SELECT region, total\nFROM sales");
  return (
    <>
      <Section title="Expression input">
        <div className="gallery__wide">
          <ExpressionInput
            value={formula}
            onChange={setFormula}
            language={language}
            onLanguageChange={setLanguage}
            names={NAMES}
            labels={{ ...LABELS, input: "Formula" }}
            placeLabel={PLACE}
          />
        </div>
        <div className="gallery__wide">
          <ExpressionInput
            value={broken}
            onChange={setBroken}
            language="excel"
            names={NAMES}
            problems={[
              { from: 4, to: 11, severity: "error", message: "No column is named Amont in Sales." },
            ]}
            labels={{ ...LABELS, input: "Formula with an error" }}
            placeLabel={PLACE}
          />
        </div>
        <div className="gallery__wide">
          <ExpressionInput
            value={empty}
            onChange={setEmpty}
            language="excel"
            names={NAMES}
            labels={{ ...LABELS, input: "Empty formula" }}
            placeLabel={PLACE}
          />
        </div>
        <div className="gallery__wide">
          <ExpressionInput
            value="SUM([Amount])"
            onChange={setEmpty}
            language="excel"
            names={NAMES}
            readOnly
            labels={{ ...LABELS, input: "Formula, read-only" }}
            placeLabel={PLACE}
          />
        </div>
        <div className="gallery__wide">
          <ExpressionInput
            value="SUM([Amount])"
            onChange={setEmpty}
            language="excel"
            names={NAMES}
            disabled
            labels={{ ...LABELS, input: "Formula, disabled" }}
            placeLabel={PLACE}
          />
        </div>
      </Section>
      <Section title="Code editor">
        <div className="gallery__wide">
          <CodeEditor
            label="Python code"
            value={python}
            onChange={setPython}
            language="python"
            names={NAMES}
            problems={[
              {
                from: 51,
                to: 59,
                severity: "warning",
                message: "The column amount is named Amount.",
              },
            ]}
            placeLabel={PLACE}
          />
        </div>
        <div className="gallery__wide">
          <CodeEditor
            label="SQL query, with an error"
            value={typed}
            onChange={setTyped}
            language="sql"
            names={NAMES}
            problems={[
              { from: 15, to: 20, severity: "error", message: "The column total does not exist." },
            ]}
            placeLabel={PLACE}
          />
        </div>
        <div className="gallery__wide">
          <CodeEditor
            label="Python code, disabled"
            value="print(1)"
            onChange={setTyped}
            language="python"
            disabled
            placeLabel={PLACE}
          />
        </div>
        <div className="gallery__wide">
          <CodeEditor
            label="SQL query, read-only"
            value={sql}
            onChange={setSql}
            language="sql"
            readOnly
            placeLabel={PLACE}
          />
        </div>
      </Section>
    </>
  );
}
