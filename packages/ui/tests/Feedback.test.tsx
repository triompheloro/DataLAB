// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
import { act, cleanup, render, screen } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Avatar, colourOf, initials, Presence, textOn } from "../src/Avatar.js";
import { Banner } from "../src/Banner.js";
import { Button } from "../src/Button.js";
import { Card } from "../src/Card.js";
import { colour, ratio } from "../src/contrast.js";
import { EmptyState } from "../src/EmptyState.js";
import { Progress } from "../src/Progress.js";
import { Skeleton } from "../src/Skeleton.js";
import { Badge, type Status, StatusChip } from "../src/StatusChip.js";
import { TOAST_MS, ToastRegion } from "../src/Toast.js";
import { TOKENS } from "../src/tokens.js";
import { axe } from "./axe.js";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("ToastRegion", () => {
  it("a result goes after 6 s; one with an action or an error stays [NFR-USE-002]", () => {
    vi.useFakeTimers();
    const dismissed = vi.fn();
    const undo = vi.fn();
    render(
      <ToastRegion
        label="Notifications"
        dismissLabel="Dismiss"
        onDismiss={dismissed}
        toasts={[
          { id: "a", kind: "success", text: "Dataset published." },
          {
            id: "b",
            kind: "info",
            text: "Folder deleted.",
            action: { label: "Undo", onClick: undo },
          },
          { id: "c", kind: "error", text: "The job failed." },
        ]}
      />,
    );
    act(() => {
      vi.advanceTimersByTime(TOAST_MS - 1);
    });
    expect(dismissed).not.toHaveBeenCalled();
    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(dismissed.mock.calls).toEqual([["a"]]);
    act(() => {
      vi.advanceTimersByTime(60_000);
    });
    expect(dismissed.mock.calls).toEqual([["a"]]);
  });

  it("errors are alerts, others status; Undo and dismiss work by keyboard [FR-NAV-008] [NFR-USE-002]", async () => {
    const user = userEvent.setup();
    const dismissed = vi.fn();
    const undo = vi.fn();
    const { container } = render(
      <ToastRegion
        label="Notifications"
        dismissLabel="Dismiss"
        onDismiss={dismissed}
        toasts={[
          {
            id: "b",
            kind: "info",
            text: "Folder deleted.",
            action: { label: "Undo", onClick: undo },
          },
          { id: "c", kind: "error", text: "The job failed." },
        ]}
      />,
    );
    expect(screen.getByRole("alert").textContent).toContain("The job failed.");
    expect(screen.getByRole("status").textContent).toContain("Folder deleted.");
    expect(await axe(container)).toEqual([]);
    await user.click(screen.getByRole("button", { name: "Undo" }));
    expect(undo).toHaveBeenCalledOnce();
    expect(dismissed).toHaveBeenLastCalledWith("b");
    const [first] = screen.getAllByRole("button", { name: "Dismiss" });
    first?.focus();
    await user.keyboard("{Enter}");
    expect(dismissed).toHaveBeenLastCalledWith("c");
  });
});

describe("Banner, Card, EmptyState", () => {
  it.each(["info", "warning", "danger"] as const)(
    "the %s banner is a status with an icon [NFR-USE-002]",
    async (kind) => {
      const { container } = render(
        <Banner kind={kind} action={<Button>Reconnect</Button>}>
          You are offline: changes are kept on this device.
        </Banner>,
      );
      expect(screen.getByRole("status").textContent).toContain("offline");
      expect(container.querySelector("svg")).toBeTruthy();
      expect(await axe(container)).toEqual([]);
    },
  );

  it("a card is a region named by its title; an empty state offers its one action [NFR-USE-002] [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    const create = vi.fn();
    const { container } = render(
      <main>
        <h1>Workspace</h1>
        <Card title="Sales by region" level={2} actions={<Button>Open</Button>}>
          <p>Chart</p>
        </Card>
        <Card>
          <p>No title</p>
        </Card>
        <EmptyState
          icon="folder"
          message="This folder holds dashboards, sheets and notebooks."
          action={{ label: "New", onClick: create, icon: "new" }}
        />
        <EmptyState message="Nothing to show." />
      </main>,
    );
    expect(
      screen.getByRole("region", { name: "Sales by region" }).querySelector("h2"),
    ).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "New" }));
    expect(create).toHaveBeenCalledOnce();
    expect(await axe(container)).toEqual([]);
  });
});

describe("StatusChip and Badge", () => {
  const STATUSES: Status[] = [
    "draft",
    "published",
    "running",
    "queued",
    "succeeded",
    "failed",
    "stale",
    "stopped",
  ];
  it("each status shows its icon and its word, never colour alone [NFR-USE-002] [NFR-USE-005]", async () => {
    const { container } = render(
      <p>
        {STATUSES.map((status) => (
          <StatusChip key={status} status={status} label={status.toUpperCase()} />
        ))}
        <Badge>3</Badge>
        <Badge label="3 comments">3</Badge>
      </p>,
    );
    for (const status of STATUSES) {
      const chip = screen.getByText(status.toUpperCase());
      expect(chip.querySelector("svg")).toBeTruthy();
    }
    expect(screen.getByText("3 comments")).toBeTruthy();
    expect(await axe(container)).toEqual([]);
  });
});

describe("Avatar and Presence", () => {
  it("initials, a stable colour and a name [NFR-USE-002]", async () => {
    expect(initials("Ada  Lovelace King")).toBe("AL");
    expect(initials("émile")).toBe("É");
    expect(initials("  ")).toBe("");
    expect(colourOf("user-1")).toBe(colourOf("user-1"));
    expect(
      new Set(["a", "b", "c", "d", "e", "f", "g", "h", "i", "j"].map(colourOf)).size,
    ).toBeGreaterThan(3);
    const { container } = render(<Avatar id="u1" name="Ada Lovelace" />);
    expect(
      screen.getByRole("button", { name: "Ada Lovelace" }).querySelector("[aria-hidden]")
        ?.textContent,
    ).toBe("AL");
    expect(await axe(container)).toEqual([]);
  });

  it.each(["light", "dark"] as const)(
    "the initials contrast with every data colour in the %s theme [NFR-USE-002]",
    (theme) => {
      (theme === "light" ? TOKENS.data.light : TOKENS.data.dark).forEach((background, index) => {
        const text = textOn(index + 1);
        const shown = text === "var(--bg-surface)" ? colour("bg-surface", theme) : text;
        expect(ratio(background, shown)).toBeGreaterThanOrEqual(4.5);
      });
    },
  );

  it("shows up to 4 people then +n, all named and reached by keyboard [NFR-USE-002] [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    const people = ["Ada", "Bo", "Cy", "Di", "Ed", "Flo"].map((name) => ({ id: name, name }));
    const { container } = render(
      <Presence
        label="People here"
        people={people}
        moreLabel={(count, names) => `${String(count)} more: ${names.join(", ")}`}
      />,
    );
    expect(screen.getAllByRole("button")).toHaveLength(5);
    expect(
      screen.getByRole("button", { name: "2 more: Ed, Flo" }).querySelector("[aria-hidden]")
        ?.textContent,
    ).toBe("+2");
    await user.hover(screen.getByRole("button", { name: "Ada" }));
    expect(screen.getByRole("tooltip").textContent).toBe("Ada");
    // Keyboard users reach every name too.
    await user.unhover(screen.getByRole("button", { name: "Ada" }));
    await user.tab();
    await user.tab();
    expect(screen.getByRole("tooltip").textContent).toBe("Bo");
    expect(await axe(container)).toEqual([]);
  });
});

describe("Progress and Skeleton", () => {
  it("a determinate bar has its value; an indeterminate one has none; cancel is offered [NFR-USE-002] [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    const cancel = vi.fn();
    const { container } = render(
      <>
        <Progress
          label="Uploading"
          value={3}
          max={10}
          text="3 of 10 files"
          onCancel={cancel}
          cancelLabel="Cancel upload"
        />
        <Progress label="Refreshing" />
        <Progress label="Over" value={20} max={10} />
      </>,
    );
    const [known, unknown] = screen.getAllByRole("progressbar");
    expect(known?.getAttribute("aria-valuenow")).toBe("3");
    expect(known?.getAttribute("aria-valuetext")).toBe("3 of 10 files");
    expect(unknown?.hasAttribute("aria-valuenow")).toBe(false);
    expect(screen.getByRole("progressbar", { name: "Uploading" })).toBe(known);
    await user.click(screen.getByRole("button", { name: "Cancel upload" }));
    expect(cancel).toHaveBeenCalledOnce();
    expect(await axe(container)).toEqual([]);
  });

  it.each(["text", "block", "circle"] as const)(
    "a %s skeleton is one status, its shapes unread [NFR-USE-002]",
    async (shape) => {
      const { container } = render(
        <Skeleton shape={shape} lines={4} label="Loading the dashboard" />,
      );
      expect(screen.getByRole("status", { name: "Loading the dashboard" }).children).toHaveLength(
        shape === "text" ? 4 : 1,
      );
      expect(await axe(container)).toEqual([]);
    },
  );
});
