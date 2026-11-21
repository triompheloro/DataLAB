// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Icon } from "../src/Icon.js";
import { Input } from "../src/Input.js";
import { axe } from "./axe.js";

afterEach(cleanup);

function Controlled({ onChange }: { onChange: (value: string) => void }) {
  const [value, setValue] = useState("");
  return (
    <Input
      label="Name"
      value={value}
      onChange={(next) => {
        setValue(next);
        onChange(next);
      }}
    />
  );
}

describe("Input", () => {
  it.each(["text", "number", "password", "search"] as const)(
    "a %s input is labelled with no violation [NFR-USE-002]",
    async (type) => {
      const { container } = render(
        <Input
          label="Amount"
          type={type}
          value=""
          onChange={vi.fn()}
          prefix={<Icon name="search" />}
          suffix="EUR"
        />,
      );
      expect(screen.getByLabelText("Amount").getAttribute("type")).toBe(type);
      expect(screen.getByText("EUR")).toBeTruthy();
      expect(await axe(container)).toEqual([]);
    },
  );

  it("is typed into from the keyboard [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    const changed = vi.fn();
    render(<Controlled onChange={changed} />);
    await user.tab();
    await user.keyboard("Sales");
    expect(screen.getByLabelText<HTMLInputElement>("Name").value).toBe("Sales");
    expect(changed).toHaveBeenLastCalledWith("Sales");
  });

  it("shows its validation message below, linked to the input [NFR-USE-002]", async () => {
    const { container } = render(
      <Input
        label="Port"
        value="99999"
        onChange={vi.fn()}
        description="From 1 to 65535"
        message="The port is too large."
      />,
    );
    const input = screen.getByLabelText("Port");
    expect(input.getAttribute("aria-invalid")).toBe("true");
    expect(
      screen.getByRole("textbox", { description: "From 1 to 65535 The port is too large." }),
    ).toBe(input);
    expect(await axe(container)).toEqual([]);
  });

  it("read-only and disabled inputs take no change [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    const changed = vi.fn();
    render(
      <>
        <Input label="Read only" value="a" onChange={changed} readOnly />
        <Input label="Disabled" value="b" onChange={changed} disabled />
      </>,
    );
    await user.type(screen.getByLabelText("Read only"), "x");
    await user.type(screen.getByLabelText("Disabled"), "x");
    expect(changed).not.toHaveBeenCalled();
  });
});
