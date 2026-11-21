// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { type Comment, CommentMarker, CommentThread, mentionAt } from "../src/CommentThread.js";
import { FieldPill } from "../src/FieldPill.js";
import { type FormCodePosition, FormCodeSwitch } from "../src/FormCodeSwitch.js";
import { StepItem, type StepState } from "../src/StepItem.js";
import { axe } from "./axe.js";

afterEach(cleanup);

const ACTIONS = [
  { id: "up", label: "Move up" },
  { id: "down", label: "Move down" },
  { separator: true as const, id: "s" },
  { id: "delete", label: "Delete", danger: true },
];

describe("StepItem", () => {
  it.each(["default", "selected", "disabled", "failed", "not-evaluated"] as StepState[])(
    "the %s step shows its state and has no violation [NFR-USE-002]",
    async (state) => {
      const { container } = render(
        <StepItem
          number={2}
          icon="filter"
          name="Filter rows"
          summary="Keep rows where Amount > 0"
          state={state}
          stateLabel={state}
          onSelect={vi.fn()}
          menuLabel="Step actions"
          actions={ACTIONS}
          onAction={vi.fn()}
          onDragStart={vi.fn()}
        />,
      );
      expect(screen.getByRole("group", { name: "Filter rows" })).toBeTruthy();
      expect(
        screen.getByRole("button", { name: /Filter rows/u }).getAttribute("aria-pressed"),
      ).toBe(String(state === "selected"));
      expect(container.querySelector(".dl-step__state") !== null).toBe(
        state !== "default" && state !== "selected",
      );
      expect(await axe(container)).toEqual([]);
    },
  );

  it("is selected and reordered from the keyboard through its menu [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    const selected = vi.fn();
    const action = vi.fn();
    const dragged = vi.fn();
    render(
      <StepItem
        number={1}
        icon="filter"
        name="Filter rows"
        summary="Amount > 0"
        onSelect={selected}
        menuLabel="Step actions"
        actions={ACTIONS}
        onAction={action}
        onDragStart={dragged}
      />,
    );
    await user.tab();
    await user.keyboard("{Enter}");
    expect(selected).toHaveBeenCalledOnce();
    await user.tab();
    await user.keyboard("{ArrowDown}");
    expect(screen.getByRole("menu", { name: "Step actions" })).toBeTruthy();
    await user.keyboard("{ArrowDown}{Enter}");
    expect(action).toHaveBeenCalledWith("down");
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Step actions" }));
    await user.keyboard("{ArrowUp}");
    expect(document.activeElement?.textContent).toContain("Delete");
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: "Step actions" }));
    await user.click(screen.getByRole("button", { name: "Step actions" }));
    expect(screen.queryByRole("menu")).toBeNull();
    fireEvent.dragStart(screen.getByRole("button", { name: /Filter rows/u }));
    expect(dragged).toHaveBeenCalledOnce();
  });
});

describe("FieldPill", () => {
  it("names its field, changes aggregation and is removed by keyboard [FR-NAV-008] [NFR-USE-002]", async () => {
    const user = userEvent.setup();
    const removed = vi.fn();
    const aggregated = vi.fn();
    const dragged = vi.fn();
    const { container, unmount } = render(
      <FieldPill
        name="Amount"
        icon="type-number"
        aggregation="Sum"
        aggregationLabel="Aggregation of Amount"
        aggregations={[
          { id: "sum", label: "Sum" },
          { id: "avg", label: "Average" },
        ]}
        onAggregation={aggregated}
        removeLabel="Remove Amount"
        onRemove={removed}
        onDragStart={dragged}
      />,
    );
    expect(screen.getByRole("group", { name: "Amount" }).textContent).toContain("Sum");
    expect(await axe(container)).toEqual([]);
    await user.tab();
    await user.keyboard("{Enter}{ArrowDown}{Enter}");
    expect(aggregated).toHaveBeenCalledWith("avg");
    await user.tab();
    await user.keyboard("{Enter}");
    expect(removed).toHaveBeenCalledOnce();
    fireEvent.dragStart(screen.getByRole("group", { name: "Amount" }));
    expect(dragged).toHaveBeenCalledOnce();
    unmount();
    render(
      <FieldPill name="Region" icon="type-text" removeLabel="Remove Region" onRemove={removed} />,
    );
    expect(screen.getAllByRole("button")).toHaveLength(1);
  });
});

function Switch({ codeOnly }: { codeOnly?: { reason: string } }) {
  const [value, setValue] = useState<FormCodePosition>("form");
  return (
    <FormCodeSwitch
      value={value}
      onChange={setValue}
      codeOnly={codeOnly}
      labels={{ switch: "Editing mode", form: "Form", split: "Split", code: "Code" }}
    />
  );
}

describe("FormCodeSwitch", () => {
  it("moves between form, split and code by keyboard [FR-NAV-008] [NFR-USE-002]", async () => {
    const user = userEvent.setup();
    const { container } = render(<Switch />);
    expect(screen.getByRole("group", { name: "Editing mode" })).toBeTruthy();
    expect(screen.getByRole<HTMLInputElement>("radio", { name: "Form" }).checked).toBe(true);
    await user.click(screen.getByRole("radio", { name: "Form" }));
    await user.keyboard("{ArrowRight}");
    expect(screen.getByRole<HTMLInputElement>("radio", { name: "Split" }).checked).toBe(true);
    await user.keyboard("{ArrowRight}");
    expect(screen.getByRole<HTMLInputElement>("radio", { name: "Code" }).checked).toBe(true);
    expect(await axe(container)).toEqual([]);
  });

  it("a step written by hand is code only, and says why [NFR-USE-002]", async () => {
    const { container } = render(
      <Switch codeOnly={{ reason: "This step was written as code." }} />,
    );
    expect(screen.getByRole<HTMLInputElement>("radio", { name: "Code" }).checked).toBe(true);
    const form = screen.getByRole<HTMLInputElement>("radio", { name: "Form" });
    expect(form.disabled).toBe(true);
    expect(
      screen.getByRole("radio", { name: "Split" }).getAttribute("aria-describedby"),
    ).toBeTruthy();
    expect(screen.getAllByText("This step was written as code.")).toHaveLength(2);
    expect(await axe(container)).toEqual([]);
  });
});

const ADA = { id: "u1", name: "Ada Lovelace" };
const ALAN = { id: "u2", name: "Alan Turing" };
const GRACE = { id: "u3", name: "Grace Hopper" };
const COMMENTS: Comment[] = [
  {
    id: "c1",
    author: ADA,
    time: "2 h ago",
    exactTime: "2026-11-21T10:00:00Z",
    body: "<b>Check</b> this total.",
  },
];
const LABELS = {
  thread: "Comments on B4",
  reply: "Reply",
  send: "Send",
  resolve: "Resolve",
  resolved: "Resolved",
  mentions: "People",
};

describe("mentionAt", () => {
  it("finds the name being typed after @ [FR-NAV-008]", () => {
    expect(mentionAt("Hi @Al", 6)).toEqual({ start: 3, query: "Al" });
    expect(mentionAt("@", 1)).toEqual({ start: 0, query: "" });
    expect(mentionAt("mail a@b", 8)).toBeNull();
    expect(mentionAt("Hi @Al there", 12)).toBeNull();
  });
});

describe("CommentThread", () => {
  it("shows comments as text, never as markup, with no violation [NFR-USE-002]", async () => {
    const { container } = render(
      <CommentThread
        comments={COMMENTS}
        resolved={false}
        people={[]}
        onReply={vi.fn()}
        onResolve={vi.fn()}
        labels={LABELS}
      />,
    );
    expect(container.querySelector("b")).toBeNull();
    expect(screen.getByText("<b>Check</b> this total.")).toBeTruthy();
    expect(screen.getByText("2 h ago").getAttribute("title")).toBe("2026-11-21T10:00:00Z");
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Send" }).disabled).toBe(true);
    expect(await axe(container)).toEqual([]);
  });

  it("mentions a person from the keyboard and sends with Ctrl+Enter [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    const replied = vi.fn();
    render(
      <CommentThread
        comments={COMMENTS}
        resolved={false}
        people={[ADA, ALAN, GRACE]}
        onReply={replied}
        onResolve={vi.fn()}
        labels={LABELS}
      />,
    );
    const box = screen.getByRole("combobox", { name: "Reply" });
    await user.click(box);
    await user.keyboard("Thanks @a");
    expect(box.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getAllByRole("option").map((each) => each.textContent)).toEqual([
      "Ada Lovelace",
      "Alan Turing",
      "Grace Hopper",
    ]);
    await user.keyboard("{ArrowDown}{ArrowDown}{ArrowUp}");
    expect(box.getAttribute("aria-activedescendant")).toBe(
      screen.getByRole("option", { name: "Alan Turing" }).id,
    );
    await user.keyboard("{Enter}");
    expect((box as HTMLTextAreaElement).value).toBe("Thanks @Alan Turing ");
    expect(box.getAttribute("aria-expanded")).toBe("false");
    await user.keyboard("and @gr");
    await user.keyboard("{Escape}");
    expect(box.getAttribute("aria-expanded")).toBe("false");
    await user.keyboard("{Backspace}{Backspace}zz{Enter}");
    // No match: Enter is a new line, not a mention.
    expect((box as HTMLTextAreaElement).value).toBe("Thanks @Alan Turing and @zz\n");
    await user.keyboard("{Control>}{Enter}{/Control}");
    expect(replied).toHaveBeenCalledWith("Thanks @Alan Turing and @zz", ["u2"]);
    expect((box as HTMLTextAreaElement).value).toBe("");
  });

  it("picks by mouse; a mention removed from the text is not sent; blank is not sent [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    const replied = vi.fn();
    render(
      <CommentThread
        comments={[]}
        resolved={false}
        people={[ADA, GRACE]}
        onReply={replied}
        onResolve={vi.fn()}
        labels={LABELS}
      />,
    );
    const box = screen.getByRole<HTMLTextAreaElement>("combobox");
    await user.click(box);
    await user.keyboard("@g");
    fireEvent.mouseDown(screen.getByRole("option", { name: "Grace Hopper" }));
    expect(box.value).toBe("@Grace Hopper ");
    await user.keyboard("@a{Tab}");
    expect(box.value).toBe("@Grace Hopper @Ada Lovelace ");
    await user.clear(box);
    await user.keyboard("   {Control>}{Enter}{/Control}");
    expect(replied).not.toHaveBeenCalled();
    await user.keyboard("Done");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(replied).toHaveBeenCalledWith("Done", []);
  });

  it("resolves; a resolved thread has no reply box; the marker opens it [FR-NAV-008] [NFR-USE-002]", async () => {
    const user = userEvent.setup();
    const resolved = vi.fn();
    const opened = vi.fn();
    const first = render(
      <CommentThread
        comments={COMMENTS}
        resolved={false}
        people={[]}
        onReply={vi.fn()}
        onResolve={resolved}
        labels={LABELS}
      />,
    );
    await user.click(screen.getByRole("button", { name: "Resolve" }));
    expect(resolved).toHaveBeenCalledOnce();
    first.unmount();
    const { container } = render(
      <>
        <CommentThread
          comments={COMMENTS}
          resolved
          people={[]}
          onReply={vi.fn()}
          onResolve={resolved}
          labels={LABELS}
        />
        <CommentMarker count={3} label="3 comments on B4" onOpen={opened} />
      </>,
    );
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.getByText("Resolved")).toBeTruthy();
    screen.getByRole("button", { name: "3 comments on B4" }).focus();
    await user.keyboard("{Enter}");
    expect(opened).toHaveBeenCalledOnce();
    expect(await axe(container)).toEqual([]);
  });
});
