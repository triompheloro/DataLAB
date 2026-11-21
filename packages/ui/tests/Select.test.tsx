// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Select, type SelectOption } from "../src/Select.js";
import { axe } from "./axe.js";

afterEach(cleanup);

const COLUMNS: SelectOption[] = [
  { value: "region", label: "Region", icon: "type-text" },
  { value: "amount", label: "Amount", icon: "type-number" },
  { value: "closed", label: "Closed", icon: "type-boolean", disabled: true },
  { value: "order date", label: "Order date", icon: "type-date" },
];

function Single({ searchable = false }: { searchable?: boolean }) {
  const [value, setValue] = useState<string | null>(null);
  return (
    <Select
      label="Column"
      options={COLUMNS}
      value={value}
      onChange={setValue}
      searchable={searchable}
      placeholder="Pick a column"
    />
  );
}

function Multiple() {
  const [value, setValue] = useState<string[]>([]);
  return <Select multiple label="Columns" options={COLUMNS} value={value} onChange={setValue} />;
}

describe("Select", () => {
  it("opens, moves and chooses with the keyboard [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    render(<Single />);
    const box = screen.getByRole("combobox", { name: "Column" });
    await user.tab();
    expect(document.activeElement).toBe(box);
    await user.keyboard("{ArrowDown}");
    expect(box.getAttribute("aria-expanded")).toBe("true");
    const listbox = screen.getByRole("listbox", { name: "Column" });
    expect(box.getAttribute("aria-controls")).toBe(listbox.id);
    // The disabled option is passed over.
    await user.keyboard("{ArrowDown}{ArrowDown}");
    expect(
      document.getElementById(box.getAttribute("aria-activedescendant") ?? "")?.textContent,
    ).toBe("Order date");
    await user.keyboard("{Enter}");
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(box.textContent).toBe("Order date");
    await user.keyboard(" ");
    expect(screen.getByRole("option", { name: "Order date" }).getAttribute("aria-selected")).toBe(
      "true",
    );
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("filters while typing when searchable [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    render(<Single searchable />);
    const box = screen.getByRole("combobox", { name: "Column" });
    await user.click(box);
    await user.keyboard("am");
    expect(screen.getAllByRole("option").map((option) => option.textContent)).toEqual(["Amount"]);
    await user.keyboard("{Enter}");
    expect(screen.getByRole<HTMLInputElement>("combobox").value).toBe("Amount");
    await user.keyboard("zz");
    expect(screen.queryAllByRole("option")).toEqual([]);
    await user.keyboard("{Escape}");
    expect(screen.getByRole<HTMLInputElement>("combobox").value).toBe("Amount");
  });

  it("keeps several values when multiple, and stays open [FR-NAV-008] [NFR-USE-002]", async () => {
    const user = userEvent.setup();
    const { container } = render(<Multiple />);
    await user.tab();
    await user.keyboard("{Enter}{Enter}{ArrowDown}{Enter}");
    const listbox = screen.getByRole("listbox");
    expect(listbox.getAttribute("aria-multiselectable")).toBe("true");
    expect(screen.getByRole("combobox").textContent).toBe("Region, Amount");
    await user.keyboard("{Home}{Enter}");
    expect(screen.getByRole("combobox").textContent).toBe("Amount");
    expect(await axe(container)).toEqual([]);
    expect(await axe(listbox)).toEqual([]);
    await user.click(screen.getByRole("option", { name: "Closed" }));
    expect(screen.getByRole("combobox").textContent).toBe("Amount");
  });

  it("a click outside closes; disabled and read-only never open [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    render(
      <>
        <Single />
        <Select label="Locked" options={COLUMNS} value="region" onChange={vi.fn()} readOnly />
        <Select
          label="Off"
          options={COLUMNS}
          value={null}
          onChange={vi.fn()}
          disabled
          message="Choose a source first."
        />
        <p>Elsewhere</p>
      </>,
    );
    await user.click(screen.getByRole("combobox", { name: "Column" }));
    await user.click(screen.getByRole("option", { name: "Region" }));
    expect(screen.getByRole("combobox", { name: "Column" }).textContent).toBe("Region");
    await user.click(screen.getByRole("combobox", { name: "Column" }));
    await user.click(screen.getByText("Elsewhere"));
    expect(screen.queryByRole("listbox")).toBeNull();
    await user.click(screen.getByRole("combobox", { name: "Locked" }));
    await user.click(screen.getByRole("combobox", { name: "Off" }));
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(screen.getByRole("combobox", { name: "Off" }).getAttribute("aria-invalid")).toBe("true");
  });
});
