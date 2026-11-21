// SPDX-License-Identifier: AGPL-3.0-or-later
// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { userEvent } from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Checkbox } from "../src/Checkbox.js";
import { RadioGroup } from "../src/RadioGroup.js";
import { SegmentedControl } from "../src/SegmentedControl.js";
import { Toggle } from "../src/Toggle.js";
import { axe } from "./axe.js";

afterEach(cleanup);

describe("Checkbox", () => {
  it("toggles with Space; indeterminate and invalid states are announced [FR-NAV-008] [NFR-USE-002]", async () => {
    const user = userEvent.setup();
    function Box() {
      const [checked, setChecked] = useState(false);
      return <Checkbox label="Include headers" checked={checked} onChange={setChecked} />;
    }
    const { container } = render(
      <>
        <Box />
        <Checkbox
          label="All columns"
          checked={false}
          indeterminate
          onChange={vi.fn()}
          message="Pick at least one."
        />
      </>,
    );
    await user.tab();
    await user.keyboard(" ");
    expect(
      screen.getByRole<HTMLInputElement>("checkbox", { name: "Include headers" }).checked,
    ).toBe(true);
    const partial = screen.getByRole<HTMLInputElement>("checkbox", { name: "All columns" });
    expect(partial.indeterminate).toBe(true);
    expect(partial.getAttribute("aria-invalid")).toBe("true");
    expect(await axe(container)).toEqual([]);
  });

  it("read-only and disabled take no change [FR-NAV-008]", async () => {
    const user = userEvent.setup();
    const changed = vi.fn();
    render(
      <>
        <Checkbox label="Locked" checked onChange={changed} readOnly />
        <Checkbox label="Off" checked={false} onChange={changed} disabled />
      </>,
    );
    await user.click(screen.getByRole("checkbox", { name: "Locked" }));
    await user.click(screen.getByRole("checkbox", { name: "Off" }));
    expect(changed).not.toHaveBeenCalled();
  });
});

describe("RadioGroup", () => {
  it("arrows move the choice inside a named group [FR-NAV-008] [NFR-USE-002]", async () => {
    const user = userEvent.setup();
    function Group() {
      const [value, setValue] = useState<string | null>("csv");
      return (
        <RadioGroup
          label="Format"
          options={[
            { value: "csv", label: "CSV" },
            { value: "parquet", label: "Parquet" },
            { value: "xlsx", label: "Excel", disabled: true },
          ]}
          value={value}
          onChange={setValue}
        />
      );
    }
    const { container } = render(<Group />);
    expect(screen.getByRole("radiogroup", { name: "Format" })).toBeTruthy();
    await user.tab();
    await user.keyboard("{ArrowDown}");
    expect(screen.getByRole<HTMLInputElement>("radio", { name: "Parquet" }).checked).toBe(true);
    expect(await axe(container)).toEqual([]);
  });

  it("read-only keeps its value; an invalid group says why [NFR-USE-002]", async () => {
    const user = userEvent.setup();
    const changed = vi.fn();
    render(
      <RadioGroup
        label="Format"
        options={[
          { value: "a", label: "A" },
          { value: "b", label: "B" },
        ]}
        value="a"
        onChange={changed}
        readOnly
        message="Required."
      />,
    );
    await user.click(screen.getByRole("radio", { name: "B" }));
    expect(changed).not.toHaveBeenCalled();
    expect(screen.getByRole("radiogroup", { name: "Format" }).getAttribute("aria-invalid")).toBe(
      "true",
    );
  });
});

describe("Toggle", () => {
  it("is a switch that changes with Space or Enter [FR-NAV-008] [NFR-USE-002]", async () => {
    const user = userEvent.setup();
    function Setting() {
      const [on, setOn] = useState(false);
      return <Toggle label="Comfortable density" checked={on} onChange={setOn} />;
    }
    const { container } = render(
      <>
        <Setting />
        <Toggle label="Locked" checked onChange={vi.fn()} readOnly />
        <Toggle label="Off" checked={false} onChange={vi.fn()} disabled />
      </>,
    );
    const toggle = screen.getByRole("switch", { name: "Comfortable density" });
    await user.tab();
    await user.keyboard(" ");
    expect(toggle.getAttribute("aria-checked")).toBe("true");
    await user.keyboard("{Enter}");
    expect(toggle.getAttribute("aria-checked")).toBe("false");
    await user.click(screen.getByRole("switch", { name: "Locked" }));
    expect(screen.getByRole("switch", { name: "Locked" }).getAttribute("aria-checked")).toBe(
      "true",
    );
    expect(await axe(container)).toEqual([]);
  });
});

describe("SegmentedControl", () => {
  it("chooses one of 2 to 4 options with arrows [FR-NAV-008] [NFR-USE-002]", async () => {
    const user = userEvent.setup();
    function Switch() {
      const [value, setValue] = useState("form");
      return (
        <SegmentedControl
          label="View"
          options={[
            { value: "form", label: "Form" },
            { value: "split", label: "Split" },
            { value: "code", label: "Code", icon: "code" },
          ]}
          value={value}
          onChange={setValue}
        />
      );
    }
    const { container } = render(<Switch />);
    await user.tab();
    await user.keyboard("{ArrowRight}");
    expect(screen.getByRole<HTMLInputElement>("radio", { name: "Split" }).checked).toBe(true);
    expect(screen.getByRole("group", { name: "View" })).toBeTruthy();
    expect(await axe(container)).toEqual([]);
  });

  it("a disabled option gives its reason; fewer than 2 or more than 4 options is refused [NFR-USE-002]", () => {
    render(
      <SegmentedControl
        label="View"
        options={[
          {
            value: "form",
            label: "Form",
            disabled: true,
            reason: "This step was written by hand and has no form",
          },
          { value: "code", label: "Code" },
        ]}
        value="code"
        onChange={vi.fn()}
      />,
    );
    expect(
      screen.getByRole("radio", {
        name: "Form",
        description: "This step was written by hand and has no form",
      }),
    ).toBeTruthy();
    expect(() =>
      render(
        <SegmentedControl
          label="x"
          options={[{ value: "a", label: "A" }]}
          value="a"
          onChange={vi.fn()}
        />,
      ),
    ).toThrow(RangeError);
  });
});
