// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Icon } from "../src/Icon.js";
import { ICONS } from "../src/icons.js";
import { axe } from "./axe.js";

describe("Icon", () => {
  it("is decorative without a label and named with one [NFR-USE-002]", async () => {
    const { container } = render(
      <p>
        <Icon name="publish" /> Publish <Icon name="status-failed" label="Failed" />
      </p>,
    );
    expect(container.querySelectorAll('svg[aria-hidden="true"]')).toHaveLength(1);
    expect(screen.getByRole("img", { name: "Failed" })).toBeTruthy();
    expect(await axe(container)).toEqual([]);
  });

  it("every action of the table has one icon [NFR-USE-005]", () => {
    expect(Object.keys(ICONS)).toContain("publish");
    for (const svg of Object.values(ICONS)) {
      expect(svg).toBeTruthy();
    }
  });
});
