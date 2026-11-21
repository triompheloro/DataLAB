// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Button, IconButton } from "../src/Button.js";
import { axe } from "./axe.js";

afterEach(cleanup);

describe("Button", () => {
  it.each(["primary", "secondary", "ghost", "danger"] as const)(
    "the %s variant is a named button with no violation [NFR-USE-002]",
    async (variant) => {
      const { container } = render(
        <Button variant={variant} icon="publish">
          Publish
        </Button>,
      );
      expect(screen.getByRole("button", { name: "Publish" }).className).toContain(variant);
      expect(await axe(container)).toEqual([]);
    },
  );

  it("is pressed with Enter and Space, never when disabled [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    const pressed = vi.fn();
    render(
      <>
        <Button onClick={pressed}>Run</Button>
        <Button onClick={pressed} disabled>
          Stop
        </Button>
      </>,
    );
    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Run" }));
    await user.keyboard("{Enter}");
    await user.keyboard(" ");
    expect(pressed).toHaveBeenCalledTimes(2);
    await user.tab();
    expect(document.activeElement).toBe(document.body);
    await user.click(screen.getByRole("button", { name: "Stop" }));
    expect(pressed).toHaveBeenCalledTimes(2);
  });

  it("while loading keeps its label, says it is busy and cannot be pressed [NFR-USE-002]", async () => {
    const user = userEvent.setup();
    const pressed = vi.fn();
    render(
      <Button loading onClick={pressed}>
        Publish
      </Button>,
    );
    const button = screen.getByRole("button", { name: "Publish" });
    expect(button.getAttribute("aria-busy")).toBe("true");
    expect(button.hasAttribute("disabled")).toBe(true);
    await user.click(button);
    expect(pressed).not.toHaveBeenCalled();
  });

  it("is a submit button only when asked [FR-NAV-008]", () => {
    render(
      <form>
        <Button>Cancel</Button>
        <Button type="submit">Save</Button>
      </form>,
    );
    expect(screen.getByRole("button", { name: "Cancel" }).getAttribute("type")).toBe("button");
    expect(screen.getByRole("button", { name: "Save" }).getAttribute("type")).toBe("submit");
  });
});

describe("IconButton", () => {
  it("has its label as name and as tooltip on hover and focus [NFR-USE-002]", async () => {
    const user = userEvent.setup();
    const { container } = render(<IconButton icon="more" label="More actions" />);
    const button = screen.getByRole("button", { name: "More actions" });
    expect(screen.queryByRole("tooltip")).toBeNull();
    await user.tab();
    expect(document.activeElement).toBe(button);
    expect(screen.getByRole("tooltip").textContent).toBe("More actions");
    expect(await axe(container)).toEqual([]);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("tooltip")).toBeNull();
    await user.hover(button);
    expect(screen.getByRole("tooltip")).toBeTruthy();
    await user.unhover(button);
    // It waits a moment for the pointer to reach it, then goes.
    await waitFor(() => {
      expect(screen.queryByRole("tooltip")).toBeNull();
    });
  });
});
