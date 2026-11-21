// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
// Where focus goes when layers open and close inside one another, and when the control pressed
// goes away (FR-NAV-008).
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { useRef, useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Button, IconButton } from "../src/Button.js";
import { CommentThread } from "../src/CommentThread.js";
import { Dialog } from "../src/Dialog.js";
import { MenuButton } from "../src/MenuButton.js";
import { Popover } from "../src/Popover.js";
import { RadioGroup } from "../src/RadioGroup.js";
import { Select } from "../src/Select.js";
import { SidePanel } from "../src/SidePanel.js";
import { TOOLTIP_LEAVE_MS } from "../src/Tooltip.js";
import { Tree, type TreeItem } from "../src/Tree.js";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

function InDialog({ onClose, children }: { onClose: () => void; children: React.ReactNode }) {
  return (
    <>
      <button type="button">Outside</button>
      <Dialog title="Settings" onClose={onClose} actions={<Button>Done</Button>}>
        <p>Some text.</p>
        {children}
      </Dialog>
    </>
  );
}

describe("Dialog keeps focus", () => {
  it("after a click on its text, Tab and Shift+Tab stay inside [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    render(<InDialog onClose={vi.fn()}>{null}</InDialog>);
    await user.click(screen.getByText("Some text."));
    expect(document.activeElement).toBe(screen.getByRole("dialog"));
    await user.tab({ shift: true });
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Done" }));
    await user.click(screen.getByText("Some text."));
    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Done" }));
  });

  it("a radio group is one Tab stop, so Tab from it wraps inside [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    render(
      <InDialog onClose={vi.fn()}>
        <RadioGroup
          label="Size"
          value="b"
          onChange={vi.fn()}
          options={[
            { value: "a", label: "A" },
            { value: "b", label: "B" },
            { value: "c", label: "C" },
          ]}
        />
      </InDialog>,
    );
    screen.getByRole("button", { name: "Done" }).focus();
    await user.tab({ shift: true });
    expect(document.activeElement).toBe(screen.getByRole("radio", { name: "B" }));
    await user.tab({ shift: true });
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Done" }));
  });

  it("Escape in a list or a menu inside closes only that [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    const closed = vi.fn();
    render(
      <InDialog onClose={closed}>
        <Select
          label="Colour"
          value="red"
          onChange={vi.fn()}
          options={[
            { value: "red", label: "Red" },
            { value: "blue", label: "Blue" },
          ]}
        />
        <MenuButton label="More" items={[{ id: "a", label: "Action" }]} onSelect={vi.fn()} />
      </InDialog>,
    );
    screen.getByRole("combobox", { name: "Colour" }).focus();
    await user.keyboard("{ArrowDown}");
    expect(screen.getByRole("listbox")).toBeTruthy();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(closed).not.toHaveBeenCalled();
    screen.getByRole("button", { name: "More" }).focus();
    await user.keyboard("{ArrowDown}");
    expect(screen.getByRole("menu")).toBeTruthy();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).toBeNull();
    expect(closed).not.toHaveBeenCalled();
    // With nothing open inside, Escape closes the dialog.
    await user.keyboard("{Escape}");
    expect(closed).toHaveBeenCalledOnce();
  });
});

describe("Leaving a menu or a popover with Tab", () => {
  it("Tab in an open menu closes it and moves on from its button [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    render(
      <>
        <MenuButton label="More" items={[{ id: "a", label: "Action" }]} onSelect={vi.fn()} />
        <button type="button">Next</button>
      </>,
    );
    screen.getByRole("button", { name: "More" }).focus();
    await user.keyboard("{ArrowDown}");
    expect(screen.getByRole("menu")).toBeTruthy();
    await user.tab();
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Next" }));
  });

  function WithPopover() {
    const [open, setOpen] = useState(false);
    const anchor = useRef<HTMLButtonElement>(null);
    return (
      <>
        <button
          ref={anchor}
          type="button"
          onClick={() => {
            setOpen(true);
          }}
        >
          Filter
        </button>
        <button type="button">Next</button>
        {open && (
          <Popover
            label="Filter rows"
            anchor={anchor}
            onClose={(restore) => {
              setOpen(false);
              if (restore) {
                anchor.current?.focus();
              }
            }}
          >
            <button type="button">One</button>
            <button type="button">Two</button>
          </Popover>
        )}
      </>
    );
  }

  it("Tab past the popover's last control closes it and goes on; Shift+Tab past its first goes back [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    render(<WithPopover />);
    await user.click(screen.getByRole("button", { name: "Filter" }));
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "One" }));
    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Two" }));
    await user.tab();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Next" }));
    await user.click(screen.getByRole("button", { name: "Filter" }));
    await user.tab({ shift: true });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Filter" }));
  });
});

describe("Escape inside a popover", () => {
  function WithSelect({ onClose }: { onClose: () => void }) {
    const anchor = useRef<HTMLButtonElement>(null);
    return (
      <>
        <button ref={anchor} type="button">
          Filter
        </button>
        <Popover label="Filter rows" anchor={anchor} onClose={onClose}>
          <Select
            label="Column"
            value="a"
            onChange={vi.fn()}
            options={[
              { value: "a", label: "A" },
              { value: "b", label: "B" },
            ]}
          />
        </Popover>
      </>
    );
  }

  it("closes the open list first, then the popover [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    const closed = vi.fn();
    render(<WithSelect onClose={closed} />);
    screen.getByRole("combobox", { name: "Column" }).focus();
    await user.keyboard("{ArrowDown}");
    expect(screen.getByRole("listbox")).toBeTruthy();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(closed).not.toHaveBeenCalled();
    await user.keyboard("{Escape}");
    expect(closed).toHaveBeenCalledWith(true);
  });
});

describe("Focus after the control pressed goes away", () => {
  function Panel() {
    const [open, setOpen] = useState(true);
    return (
      <SidePanel
        title="Fields"
        side="left"
        open={open}
        onOpenChange={setOpen}
        collapseLabel="Hide"
        expandLabel="Show"
        resizeLabel="Width"
      >
        <p>x</p>
      </SidePanel>
    );
  }

  it("Hide hands focus to Show, and back [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    render(<Panel />);
    screen.getByRole("button", { name: "Hide" }).focus();
    await user.keyboard("{Enter}");
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Show" }));
    await user.keyboard("{Enter}");
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Hide" }));
  });

  function Thread() {
    const [resolved, setResolved] = useState(false);
    return (
      <CommentThread
        comments={[]}
        resolved={resolved}
        people={[]}
        onReply={vi.fn()}
        onResolve={() => {
          setResolved(true);
        }}
        labels={{
          thread: "Thread",
          reply: "Reply",
          send: "Send",
          resolve: "Resolve",
          resolved: "Resolved",
          mentions: "People",
        }}
      />
    );
  }

  it("Resolve hands focus to the line saying it is resolved [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    render(<Thread />);
    screen.getByRole("button", { name: "Resolve" }).focus();
    await user.keyboard("{Enter}");
    expect(document.activeElement).toBe(screen.getByText("Resolved"));
  });
});

describe("Tree moves", () => {
  const ITEMS: TreeItem[] = [
    {
      id: "a",
      label: "A",
      children: [{ id: "b", label: "B", children: [{ id: "c", label: "C", children: [] }] }],
    },
    { id: "d", label: "D", children: [] },
  ];
  function Moving({ onMove }: { onMove: (ids: string[], into: string | null) => void }) {
    const [expanded, setExpanded] = useState<Set<string>>(new Set(["a", "b"]));
    const [selected, setSelected] = useState<Set<string>>(new Set());
    return (
      <Tree
        label="T"
        items={ITEMS}
        expanded={expanded}
        onExpandedChange={setExpanded}
        selected={selected}
        onSelectedChange={setSelected}
        onMove={onMove}
      />
    );
  }
  const item = (name: string) =>
    screen.getByRole("treeitem", { name: (accessible) => accessible.startsWith(name) });

  it("a folder never goes into what it holds, by keyboard or by dragging [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    const moved = vi.fn();
    render(<Moving onMove={moved} />);
    await user.tab();
    await user.keyboard(
      "{Control>}x{/Control}{ArrowDown}{Control>}v{/Control}{ArrowDown}{Control>}v{/Control}",
    );
    expect(moved).not.toHaveBeenCalled();
    fireEvent.dragStart(item("A"), { dataTransfer: {} });
    fireEvent.dragOver(item("C"));
    expect(item("C").className).not.toContain("dl-tree__item--target");
    fireEvent.dragOver(item("D"));
    fireEvent.drop(item("D"));
    expect(moved).toHaveBeenCalledWith(["a"], "d");
  });
});

describe("Tooltip", () => {
  it("stays while the pointer moves onto it, and goes once the pointer is on neither [NFR-USE-002]", () => {
    vi.useFakeTimers();
    render(<IconButton icon="settings" label="Settings" />);
    const button = screen.getByRole("button", { name: "Settings" });
    fireEvent.mouseEnter(button);
    const tip = screen.getByRole("tooltip");
    fireEvent.mouseLeave(button);
    fireEvent.mouseEnter(tip);
    act(() => {
      vi.advanceTimersByTime(TOOLTIP_LEAVE_MS * 2);
    });
    expect(screen.getByRole("tooltip")).toBe(tip);
    fireEvent.mouseLeave(tip);
    act(() => {
      vi.advanceTimersByTime(TOOLTIP_LEAVE_MS);
    });
    expect(screen.queryByRole("tooltip")).toBeNull();
  });
});
