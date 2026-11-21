// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, it } from "vitest";

import { Tabs } from "../src/Tabs.js";
import { axe } from "./axe.js";

afterEach(cleanup);

function Page({ variant }: { variant: "page" | "panel" }) {
  const [selected, setSelected] = useState("general");
  return (
    <Tabs
      label="Settings"
      variant={variant}
      tabs={[
        { id: "general", label: "General" },
        { id: "members", label: "Members", icon: "share" },
        { id: "archive", label: "Archive", disabled: true },
        { id: "audit", label: "Audit" },
      ]}
      selected={selected}
      onChange={setSelected}
    >
      <p>Content of {selected}</p>
    </Tabs>
  );
}

describe("Tabs", () => {
  it.each(["page", "panel"] as const)(
    "the %s tabs move with arrows, Home and End, skipping disabled tabs [FR-NAV-008]",
    async (variant) => {
      const user = userEvent.setup();
      render(<Page variant={variant} />);
      await user.tab();
      expect(document.activeElement).toBe(screen.getByRole("tab", { name: "General" }));
      await user.keyboard("{ArrowRight}");
      expect(screen.getByRole("tab", { name: "Members" }).getAttribute("aria-selected")).toBe(
        "true",
      );
      expect(screen.getByRole("tabpanel").textContent).toBe("Content of members");
      await user.keyboard("{ArrowRight}");
      expect(document.activeElement).toBe(screen.getByRole("tab", { name: "Audit" }));
      await user.keyboard("{ArrowRight}");
      expect(document.activeElement).toBe(screen.getByRole("tab", { name: "General" }));
      await user.keyboard("{End}");
      expect(document.activeElement).toBe(screen.getByRole("tab", { name: "Audit" }));
      await user.keyboard("{Home}{ArrowLeft}");
      expect(document.activeElement).toBe(screen.getByRole("tab", { name: "Audit" }));
      // Tab leaves the tab list: only the selected tab is in the tab order.
      await user.tab();
      expect(document.activeElement).toBe(document.body);
    },
  );

  it("the panel is named by its tab, with no violation [NFR-USE-002]", async () => {
    const user = userEvent.setup();
    const { container } = render(<Page variant="page" />);
    expect(screen.getByRole("tabpanel", { name: "General" })).toBeTruthy();
    await user.click(screen.getByRole("tab", { name: "Audit" }));
    expect(screen.getByRole("tabpanel", { name: "Audit" })).toBeTruthy();
    expect(screen.getByRole("tablist", { name: "Settings" })).toBeTruthy();
    expect(await axe(container)).toEqual([]);
  });
});
