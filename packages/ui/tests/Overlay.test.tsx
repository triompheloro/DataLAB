// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { useRef, useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { Button } from "../src/Button.js";
import { Dialog } from "../src/Dialog.js";
import { placement } from "../src/floating.js";
import { Popover } from "../src/Popover.js";
import { PANEL_WIDTH, SidePanel } from "../src/SidePanel.js";
import { axe } from "./axe.js";

afterEach(cleanup);

function WithDialog({ onDelete }: { onDelete: () => void }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button
        onClick={() => {
          setOpen(true);
        }}
      >
        Delete…
      </Button>
      {open && (
        <Dialog
          title="Delete dataset"
          onClose={() => {
            setOpen(false);
          }}
          actions={
            <>
              <Button
                onClick={() => {
                  setOpen(false);
                }}
              >
                Cancel
              </Button>
              <Button variant="danger" onClick={onDelete}>
                Delete dataset
              </Button>
            </>
          }
        >
          <p>The dataset and its history are deleted.</p>
        </Dialog>
      )}
    </>
  );
}

describe("Dialog", () => {
  it("traps focus, closes on Escape and gives focus back [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    render(<WithDialog onDelete={vi.fn()} />);
    const opener = screen.getByRole("button", { name: "Delete…" });
    await user.click(opener);
    const dialog = screen.getByRole("dialog", { name: "Delete dataset" });
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Cancel" }));
    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Delete dataset" }));
    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Cancel" }));
    await user.tab({ shift: true });
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Delete dataset" }));
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(opener);
  });

  it("has its actions last, the primary rightmost, with no violation [NFR-USE-002]", async () => {
    const user = userEvent.setup();
    const deleted = vi.fn();
    render(<WithDialog onDelete={deleted} />);
    await user.click(screen.getByRole("button", { name: "Delete…" }));
    const dialog = screen.getByRole("dialog");
    const buttons = [...dialog.querySelectorAll("button")].map((button) => button.textContent);
    expect(buttons).toEqual(["Cancel", "Delete dataset"]);
    expect(await axe(dialog)).toEqual([]);
    await user.click(screen.getByRole("button", { name: "Delete dataset" }));
    expect(deleted).toHaveBeenCalledOnce();
  });

  it("with nothing focusable inside, focus stays on the dialog [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    render(
      <Dialog title="Working" actions={null} onClose={vi.fn()}>
        <p>Please wait.</p>
      </Dialog>,
    );
    const dialog = screen.getByRole("dialog", { name: "Working" });
    expect(document.activeElement).toBe(dialog);
    await user.tab();
    expect(document.activeElement).toBe(dialog);
  });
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
          setOpen(!open);
        }}
      >
        Filter
      </button>
      <p>Elsewhere</p>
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
          <button type="button">Apply</button>
        </Popover>
      )}
    </>
  );
}

describe("Popover", () => {
  it("takes focus, closes on Escape back to its anchor, or on a click elsewhere [FR-NAV-008] [NFR-USE-002]", async () => {
    const user = userEvent.setup();
    render(<WithPopover />);
    await user.click(screen.getByRole("button", { name: "Filter" }));
    const popover = screen.getByRole("dialog", { name: "Filter rows" });
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Apply" }));
    expect(await axe(popover)).toEqual([]);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Filter" }));
    await user.click(screen.getByRole("button", { name: "Filter" }));
    await user.click(screen.getByText("Elsewhere"));
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("placement", () => {
  const viewport = { width: 1000, height: 800 };
  it("goes below its anchor, above when there is no room, and stays in the viewport [NFR-USE-002]", () => {
    const anchor = new DOMRect(950, 100, 40, 20);
    expect(placement(anchor, { width: 200, height: 100 }, viewport)).toEqual({
      top: 124,
      left: 800,
      side: "below",
    });
    const low = new DOMRect(10, 760, 40, 20);
    expect(placement(low, { width: 200, height: 100 }, viewport)).toEqual({
      top: 656,
      left: 10,
      side: "above",
    });
    // No room either way: below, as far as it goes.
    expect(placement(new DOMRect(0, 400, 10, 10), { width: 10, height: 900 }, viewport).side).toBe(
      "below",
    );
  });
});

function Panel({ storageKey }: { storageKey?: string }) {
  const [open, setOpen] = useState(true);
  return (
    <SidePanel
      title="Fields"
      side="left"
      open={open}
      onOpenChange={setOpen}
      collapseLabel="Hide fields"
      expandLabel="Show fields"
      resizeLabel="Resize fields"
      storageKey={storageKey}
    >
      <p>Region</p>
    </SidePanel>
  );
}

describe("SidePanel", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it("collapses and expands from the keyboard [FR-NAV-008] [NFR-USE-002]", async () => {
    const user = userEvent.setup();
    const { container } = render(<Panel />);
    expect(screen.getByRole("region", { name: "Fields" })).toBeTruthy();
    expect(await axe(container)).toEqual([]);
    await user.tab();
    await user.keyboard("{Enter}");
    expect(screen.queryByRole("region")).toBeNull();
    const expand = screen.getByRole("button", { name: "Show fields" });
    expect(expand.getAttribute("aria-expanded")).toBe("false");
    await user.click(expand);
    expect(screen.getByText("Region")).toBeTruthy();
  });

  // The arrows of the native range control are the browser's own: the gallery's browser test
  // presses them (visual.spec.ts). jsdom has no such behaviour, so values are set here.
  it("keeps its width within bounds and remembers it [FR-NAV-008]", () => {
    const first = render(<Panel storageKey="panel.fields" />);
    const control = screen.getByRole<HTMLInputElement>("slider", { name: "Resize fields" });
    expect(control.value).toBe(String(PANEL_WIDTH.initial));
    expect([control.min, control.max, control.step]).toEqual(
      [PANEL_WIDTH.min, PANEL_WIDTH.max, PANEL_WIDTH.step].map(String),
    );
    fireEvent.change(control, { target: { value: "312" } });
    expect(control.value).toBe("312");
    first.unmount();
    render(<Panel storageKey="panel.fields" />);
    expect(screen.getByRole<HTMLInputElement>("slider").value).toBe("312");
  });

  it("dragging the edge resizes; storage that fails is ignored [FR-NAV-008]", () => {
    const refuse = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("refused");
    });
    const { container } = render(
      <SidePanel
        title="Properties"
        side="right"
        open
        onOpenChange={vi.fn()}
        collapseLabel="Hide"
        expandLabel="Show"
        resizeLabel="Resize properties"
        storageKey="panel.properties"
      >
        <p>x</p>
      </SidePanel>,
    );
    const edge = container.querySelector<HTMLElement>(".dl-side-panel__handle");
    if (edge === null) {
      throw new Error("no edge");
    }
    edge.setPointerCapture = vi.fn();
    fireEvent.pointerDown(edge, { clientX: 500, pointerId: 1 });
    // A right panel widens when its edge moves left, and never past its maximum.
    fireEvent.pointerMove(edge, { clientX: 452 });
    expect(screen.getByRole<HTMLInputElement>("slider").value).toBe(
      String(PANEL_WIDTH.initial + 48),
    );
    // Between two steps, the nearest.
    fireEvent.pointerMove(edge, { clientX: 495 });
    expect(screen.getByRole<HTMLInputElement>("slider").value).toBe(String(PANEL_WIDTH.initial));
    fireEvent.pointerMove(edge, { clientX: -2000 });
    expect(screen.getByRole<HTMLInputElement>("slider").value).toBe(String(PANEL_WIDTH.max));
    fireEvent.pointerUp(edge);
    fireEvent.pointerMove(edge, { clientX: 500 });
    expect(screen.getByRole<HTMLInputElement>("slider").value).toBe(String(PANEL_WIDTH.max));
    refuse.mockRestore();
  });
});
