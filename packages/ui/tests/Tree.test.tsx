// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Tree, type TreeItem } from "../src/Tree.js";
import { axe } from "./axe.js";

afterEach(cleanup);

const ITEMS: TreeItem[] = [
  {
    id: "sales",
    label: "Sales",
    icon: "folder",
    children: [
      { id: "q1", label: "Q1 report", icon: "chart" },
      { id: "q2", label: "Q2 report", icon: "chart" },
    ],
  },
  { id: "empty", label: "Empty", icon: "folder", children: [] },
  { id: "notes", label: "Notes", icon: "notebook" },
  { id: "old", label: "Old", disabled: true },
];

function Harness({
  onOpen = vi.fn(),
  onMove,
  initial = ["sales"],
}: {
  onOpen?: (id: string) => void;
  onMove?: (ids: string[], into: string | null) => void;
  initial?: string[];
}) {
  const [expanded, setExpanded] = useState<Set<string>>(new Set(initial));
  const [selected, setSelected] = useState<Set<string>>(new Set());
  return (
    <>
      <Tree
        label="Workspace"
        items={ITEMS}
        expanded={expanded}
        onExpandedChange={setExpanded}
        selected={selected}
        onSelectedChange={setSelected}
        onOpen={onOpen}
        onMove={onMove}
      />
      <output data-testid="selected">{[...selected].sort().join(",")}</output>
    </>
  );
}

const item = (name: string) =>
  screen.getByRole("treeitem", { name: (accessible) => accessible.startsWith(name) });
const selection = () => screen.getByTestId("selected").textContent;

describe("Tree", () => {
  it("is one tab stop; arrows move, open and close folders [FR-NAV-008] [NFR-USE-002]", async () => {
    const user = userEvent.setup();
    const { container } = render(<Harness />);
    expect(await axe(container)).toEqual([]);
    expect(screen.getAllByRole("treeitem").filter((each) => each.tabIndex === 0)).toHaveLength(1);
    await user.tab();
    expect(document.activeElement).toBe(item("Sales"));
    expect(item("Sales").getAttribute("aria-expanded")).toBe("true");
    await user.keyboard("{ArrowRight}");
    expect(document.activeElement).toBe(item("Q1 report"));
    expect(item("Q1 report").getAttribute("aria-level")).toBe("2");
    await user.keyboard("{ArrowDown}{ArrowDown}");
    expect(document.activeElement).toBe(item("Empty"));
    await user.keyboard("{ArrowUp}{ArrowLeft}");
    expect(document.activeElement).toBe(item("Sales"));
    await user.keyboard("{ArrowLeft}");
    expect(item("Sales").getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByRole("treeitem", { name: "Q1 report" })).toBeNull();
    await user.keyboard("{ArrowRight}");
    expect(item("Sales").getAttribute("aria-expanded")).toBe("true");
    await user.keyboard("{End}");
    expect(document.activeElement).toBe(item("Old"));
    await user.keyboard("{Home}");
    expect(document.activeElement).toBe(item("Sales"));
    // A leaf has nothing to open; Left from a top-level leaf goes nowhere.
    await user.keyboard("{End}{ArrowUp}{ArrowRight}{ArrowLeft}");
    expect(document.activeElement).toBe(item("Notes"));
  });

  it("Space selects, Ctrl adds, Shift extends, Escape clears; Enter opens [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    const opened = vi.fn();
    render(<Harness onOpen={opened} />);
    await user.tab();
    await user.keyboard(" ");
    expect(selection()).toBe("sales");
    await user.keyboard("{ArrowDown}{ArrowDown}{Control>} {/Control}");
    expect(selection()).toBe("q2,sales");
    await user.keyboard("{Shift>}{ArrowDown}{ArrowDown}{/Shift}");
    expect(selection()).toBe("empty,notes,q2");
    await user.keyboard("{Escape}");
    expect(selection()).toBe("");
    await user.keyboard("{Shift>} {/Shift}");
    expect(selection()).toBe("notes");
    await user.keyboard("{Enter}");
    expect(opened).toHaveBeenCalledWith("notes");
    expect(item("Notes").getAttribute("aria-selected")).toBe("true");
  });

  it("selects by click, Ctrl+click and Shift+click; double click opens; the arrow toggles [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    const opened = vi.fn();
    const { container } = render(<Harness onOpen={opened} />);
    await user.click(screen.getByText("Q1 report"));
    expect(selection()).toBe("q1");
    await user.keyboard("{Control>}");
    await user.click(screen.getByText("Notes"));
    await user.click(screen.getByText("Q1 report"));
    await user.keyboard("{/Control}");
    expect(selection()).toBe("notes");
    await user.keyboard("{Shift>}");
    await user.click(screen.getByText("Q2 report"));
    await user.keyboard("{/Shift}");
    // The range starts from the item last clicked, with or without Ctrl.
    expect(selection()).toBe("q1,q2");
    await user.dblClick(screen.getByText("Q2 report"));
    expect(opened).toHaveBeenCalledWith("q2");
    const twisty = container.querySelector(".dl-tree__twisty");
    if (twisty === null) {
      throw new Error("no twisty");
    }
    await user.click(twisty);
    expect(item("Sales").getAttribute("aria-expanded")).toBe("false");
  });

  it("cut and paste move items from the keyboard, as dragging does [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    const moved = vi.fn();
    render(<Harness onMove={moved} />);
    await user.tab();
    await user.keyboard("{ArrowDown}{Control>}x{/Control}");
    expect(item("Q1 report").className).toContain("dl-tree__item--cut");
    // Pasting into itself does nothing; pasting on a folder moves into it.
    await user.keyboard("{ArrowDown}{ArrowDown}{Control>}v{/Control}");
    expect(moved).toHaveBeenCalledWith(["q1"], "empty");
    // Pasting on a top-level leaf moves to the top level; Escape forgets a cut.
    await user.keyboard(
      "{Home}{ArrowDown} {ArrowDown}{Control>} x{/Control}{End}{ArrowUp}{Control>}v{/Control}",
    );
    expect(moved).toHaveBeenLastCalledWith(["q1", "q2"], null);
    await user.keyboard("{Home}{Control>}x{/Control}{Escape}{End}{Control>}v{/Control}");
    expect(moved).toHaveBeenCalledTimes(2);
  });

  it("without a move handler, nothing can be cut or dragged [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.tab();
    await user.keyboard("{Control>}x{/Control}");
    expect(item("Sales").className).not.toContain("dl-tree__item--cut");
    expect(item("Sales").getAttribute("draggable")).toBe("false");
  });

  it("drags items onto a folder, highlighting the target [FR-NAV-008]", () => {
    const moved = vi.fn();
    render(<Harness onMove={moved} />);
    const transfer = { effectAllowed: "" };
    fireEvent.dragStart(item("Notes"), { dataTransfer: transfer });
    expect(transfer.effectAllowed).toBe("move");
    fireEvent.dragOver(item("Empty"));
    expect(item("Empty").className).toContain("dl-tree__item--target");
    fireEvent.drop(item("Empty"));
    expect(moved).toHaveBeenCalledWith(["notes"], "empty");
    expect(item("Empty").className).not.toContain("dl-tree__item--target");
    // Dragging a folder onto itself is refused.
    fireEvent.dragStart(item("Empty"), { dataTransfer: transfer });
    fireEvent.dragOver(item("Empty"));
    expect(item("Empty").className).not.toContain("dl-tree__item--target");
    fireEvent.dragEnd(item("Empty"));
    expect(moved).toHaveBeenCalledOnce();
  });
});
