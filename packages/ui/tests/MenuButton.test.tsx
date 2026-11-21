// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { MenuEntry } from "../src/Menu.js";
import { MenuButton } from "../src/MenuButton.js";
import { SplitButton } from "../src/SplitButton.js";
import { axe } from "./axe.js";

afterEach(cleanup);

const ITEMS: MenuEntry[] = [
  { id: "sheet", label: "Sheet", icon: "grid" },
  { id: "dashboard", label: "Dashboard", icon: "chart", disabled: true },
  { separator: true, id: "s" },
  { id: "notebook", label: "Notebook", icon: "notebook", shortcut: "N" },
];

describe("MenuButton", () => {
  it("opens with the keyboard, moves with arrows and chooses with Enter [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    const chosen = vi.fn();
    render(<MenuButton label="New" icon="new" items={ITEMS} onSelect={chosen} />);
    const button = screen.getByRole("button", { name: "New" });
    expect(button.getAttribute("aria-expanded")).toBe("false");
    await user.tab();
    await user.keyboard("{ArrowDown}");
    expect(button.getAttribute("aria-expanded")).toBe("true");
    expect(document.activeElement?.textContent).toBe("Sheet");
    // The disabled item is skipped; the menu wraps round.
    await user.keyboard("{ArrowDown}");
    expect(document.activeElement?.textContent).toContain("Notebook");
    await user.keyboard("{ArrowDown}");
    expect(document.activeElement?.textContent).toBe("Sheet");
    await user.keyboard("{End}{Enter}");
    expect(chosen).toHaveBeenCalledWith("notebook");
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(button);
  });

  it("Escape closes and returns focus; ArrowUp starts at the last item [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    render(<MenuButton label="New" items={ITEMS} onSelect={vi.fn()} />);
    await user.tab();
    await user.keyboard("{ArrowUp}");
    expect(document.activeElement?.textContent).toContain("Notebook");
    await user.keyboard("{Home}");
    expect(document.activeElement?.textContent).toBe("Sheet");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "New" }));
  });

  it("is a named menu of menu items with no violation [NFR-USE-002]", async () => {
    const user = userEvent.setup();
    const { container } = render(<MenuButton label="New" items={ITEMS} onSelect={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: "New" }));
    const menu = screen.getByRole("menu", { name: "New" });
    expect(screen.getByRole("button", { name: "New" }).getAttribute("aria-controls")).toBe(menu.id);
    expect(screen.getAllByRole("menuitem")).toHaveLength(3);
    expect(screen.getByRole("menuitem", { name: "Dashboard" }).getAttribute("aria-disabled")).toBe(
      "true",
    );
    expect(await axe(container)).toEqual([]);
    expect(await axe(menu)).toEqual([]);
  });

  it("a click on a disabled item does nothing; a click elsewhere closes [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    const chosen = vi.fn();
    render(
      <>
        <MenuButton label="New" items={ITEMS} onSelect={chosen} />
        <p>Elsewhere</p>
      </>,
    );
    await user.click(screen.getByRole("button", { name: "New" }));
    await user.click(screen.getByRole("menuitem", { name: "Dashboard" }));
    expect(chosen).not.toHaveBeenCalled();
    await user.click(screen.getByText("Elsewhere"));
    expect(screen.queryByRole("menu")).toBeNull();
    await user.click(screen.getByRole("button", { name: "New" }));
    await user.click(screen.getByRole("menuitem", { name: "Sheet" }));
    expect(chosen).toHaveBeenCalledWith("sheet");
  });

  it("Tab closes the menu without choosing [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    const chosen = vi.fn();
    render(<MenuButton label="New" items={ITEMS} onSelect={chosen} />);
    await user.click(screen.getByRole("button", { name: "New" }));
    await user.keyboard(" ");
    expect(chosen).toHaveBeenCalledWith("sheet");
    await user.click(screen.getByRole("button", { name: "New" }));
    await user.tab();
    expect(screen.queryByRole("menu")).toBeNull();
  });
});

describe("SplitButton", () => {
  it("runs the main action and opens its menu separately [FR-NAV-008] [NFR-USE-002]", async () => {
    const user = userEvent.setup();
    const main = vi.fn();
    const chosen = vi.fn();
    const { container } = render(
      <SplitButton
        label="Publish"
        variant="primary"
        onClick={main}
        menuLabel="More ways to publish"
        items={[{ id: "schedule", label: "Schedule" }]}
        onSelect={chosen}
      />,
    );
    await user.click(screen.getByRole("button", { name: "Publish" }));
    expect(main).toHaveBeenCalledOnce();
    await user.tab();
    await user.keyboard("{ArrowDown}{Enter}");
    expect(chosen).toHaveBeenCalledWith("schedule");
    expect(document.activeElement).toBe(
      screen.getByRole("button", { name: "More ways to publish" }),
    );
    expect(await axe(container)).toEqual([]);
  });
});
