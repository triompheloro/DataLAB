// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";

import { CommentMarker, type Comment, CommentThread } from "../src/CommentThread.js";
import { FieldPill } from "../src/FieldPill.js";
import { type FormCodePosition, FormCodeSwitch } from "../src/FormCodeSwitch.js";
import { StepItem, type StepState } from "../src/StepItem.js";
import { Tree, type TreeItem } from "../src/Tree.js";
import { Section } from "./Gallery.js";

const NOTHING = () => undefined;
const ITEMS: TreeItem[] = [
  {
    id: "sales",
    label: "Sales",
    icon: "folder",
    children: [
      { id: "overview", label: "Overview", icon: "chart" },
      { id: "regions", label: "Regions", icon: "table" },
    ],
  },
  { id: "finance", label: "Finance", icon: "folder", children: [] },
  { id: "forecast", label: "Forecast", icon: "notebook" },
  { id: "archived", label: "Archived pipeline", icon: "diagram", disabled: true },
];
const STEP_ACTIONS = [
  { id: "up", label: "Move up", icon: "previous" as const },
  { id: "down", label: "Move down", icon: "next" as const },
  { id: "disable", label: "Disable", icon: "hide" as const },
  { separator: true as const, id: "s" },
  { id: "delete", label: "Delete", icon: "delete" as const, danger: true },
];
const STEPS: [StepState, string, string, string?][] = [
  ["default", "Import Sales", "From the sales.csv file"],
  ["selected", "Filter rows", "Keep rows where Amount > 0"],
  ["disabled", "Remove duplicates", "On Order number", "Disabled"],
  ["failed", "Join Customers", "On Customer id: the column is missing", "Failed"],
  ["not-evaluated", "Group by Region", "Sum of Amount", "Not evaluated"],
];
const ADA = { id: "u1", name: "Ada Lovelace" };
const GRACE = { id: "u2", name: "Grace Hopper" };
const COMMENTS: Comment[] = [
  {
    id: "c1",
    author: ADA,
    time: "2 h ago",
    exactTime: "2026-11-21T08:00:00Z",
    body: "Is the March total missing the refunds?",
  },
  {
    id: "c2",
    author: GRACE,
    time: "1 h ago",
    exactTime: "2026-11-21T09:00:00Z",
    body: "@Ada Lovelace yes, they arrive on Monday.",
  },
];
const LABELS = {
  thread: "Comments on cell B4",
  reply: "Reply",
  send: "Send",
  resolve: "Resolve",
  resolved: "Resolved",
  mentions: "People",
};

export function Editing() {
  const [expanded, setExpanded] = useState<Set<string>>(new Set(["sales"]));
  const [selected, setSelected] = useState<Set<string>>(new Set(["regions"]));
  const [mode, setMode] = useState<FormCodePosition>("form");
  return (
    <>
      <Section title="Tree">
        <div className="gallery__column">
          <Tree
            label="Workspace"
            items={ITEMS}
            expanded={expanded}
            onExpandedChange={setExpanded}
            selected={selected}
            onSelectedChange={setSelected}
            onMove={NOTHING}
          />
        </div>
      </Section>
      <Section title="Step item">
        <div className="gallery__column">
          {STEPS.map(([state, name, summary, word], index) => (
            <StepItem
              key={name}
              number={index + 1}
              icon={state === "default" ? "upload" : "filter"}
              name={name}
              summary={summary}
              state={state}
              stateLabel={word}
              onSelect={NOTHING}
              menuLabel={`Actions of ${name}`}
              actions={STEP_ACTIONS}
              onAction={NOTHING}
              onDragStart={NOTHING}
            />
          ))}
        </div>
      </Section>
      <Section title="Field pill">
        <div className="gallery__row">
          <FieldPill
            name="Amount"
            icon="type-number"
            aggregation="Sum"
            aggregationLabel="Aggregation of Amount"
            aggregations={[
              { id: "sum", label: "Sum" },
              { id: "average", label: "Average" },
              { id: "count", label: "Count" },
            ]}
            onAggregation={NOTHING}
            removeLabel="Remove Amount"
            onRemove={NOTHING}
            onDragStart={NOTHING}
          />
          <FieldPill
            name="Region"
            icon="type-text"
            removeLabel="Remove Region"
            onRemove={NOTHING}
            onDragStart={NOTHING}
          />
        </div>
      </Section>
      <Section title="Form / code switch">
        <div className="gallery__row">
          <FormCodeSwitch
            value={mode}
            onChange={setMode}
            labels={{ switch: "Editing mode", form: "Form", split: "Split", code: "Code" }}
          />
          <FormCodeSwitch
            value="code"
            onChange={NOTHING}
            labels={{
              switch: "Editing mode of a step written by hand",
              form: "Form",
              split: "Split",
              code: "Code",
            }}
            codeOnly={{ reason: "This step was written as code." }}
          />
        </div>
      </Section>
      <Section title="Comment thread">
        <div className="gallery__row">
          <CommentMarker count={2} label="2 comments on cell B4" onOpen={NOTHING} />
          <div className="gallery__column">
            <CommentThread
              comments={COMMENTS}
              resolved={false}
              people={[ADA, GRACE]}
              onReply={NOTHING}
              onResolve={NOTHING}
              labels={LABELS}
            />
          </div>
          <div className="gallery__column">
            <CommentThread
              comments={COMMENTS.slice(0, 1)}
              resolved
              people={[]}
              onReply={NOTHING}
              onResolve={NOTHING}
              labels={{ ...LABELS, thread: "Resolved comments on cell C2" }}
            />
          </div>
        </div>
      </Section>
    </>
  );
}
