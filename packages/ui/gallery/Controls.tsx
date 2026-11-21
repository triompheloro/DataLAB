// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";

import { Button, IconButton } from "../src/Button.js";
import { Checkbox } from "../src/Checkbox.js";
import { Icon } from "../src/Icon.js";
import { Input } from "../src/Input.js";
import { MenuButton } from "../src/MenuButton.js";
import { RadioGroup } from "../src/RadioGroup.js";
import { SegmentedControl } from "../src/SegmentedControl.js";
import { Select } from "../src/Select.js";
import { SplitButton } from "../src/SplitButton.js";
import { Tabs } from "../src/Tabs.js";
import { Toggle } from "../src/Toggle.js";
import { Section } from "./Gallery.js";

const NOTHING = () => undefined;
const NEW_ITEMS = [
  { id: "dashboard", label: "Dashboard", icon: "chart" as const },
  { id: "notebook", label: "Notebook", icon: "notebook" as const, shortcut: "Ctrl+Alt+N" },
  { separator: true as const, id: "s" },
  { id: "folder", label: "Folder", icon: "folder" as const },
  { id: "import", label: "Import (disabled)", disabled: true },
];
const COLUMNS = [
  { value: "region", label: "Region", icon: "type-text" as const },
  { value: "amount", label: "Amount", icon: "type-number" as const },
  { value: "date", label: "Order date", icon: "type-date" as const },
  { value: "paid", label: "Paid", icon: "type-boolean" as const, disabled: true },
];

export function Controls() {
  const [text, setText] = useState("Sales 2026");
  const [single, setSingle] = useState<string | null>("amount");
  const [many, setMany] = useState<string[]>(["region", "date"]);
  const [checked, setChecked] = useState(true);
  const [radio, setRadio] = useState<string | null>("monthly");
  const [toggle, setToggle] = useState(true);
  const [segment, setSegment] = useState("table");
  const [tab, setTab] = useState("data");
  const [panelTab, setPanelTab] = useState("fields");
  return (
    <>
      <Section title="Button">
        <div className="gallery__row">
          <Button variant="primary" icon="publish">
            Publish
          </Button>
          <Button>Secondary</Button>
          <Button variant="ghost" icon="filter">
            Ghost
          </Button>
          <Button variant="danger" icon="delete">
            Delete
          </Button>
          <Button variant="primary" loading>
            Publishing
          </Button>
          <Button disabled>Disabled</Button>
          <IconButton icon="settings" label="Settings" />
          <IconButton icon="more" label="More actions" variant="secondary" />
          <IconButton icon="delete" label="Delete (disabled)" disabled />
        </div>
      </Section>
      <Section title="Split button and menu button">
        <div className="gallery__row">
          <SplitButton
            label="New"
            icon="new"
            variant="primary"
            onClick={NOTHING}
            menuLabel="More new items"
            items={NEW_ITEMS}
            onSelect={NOTHING}
          />
          <SplitButton
            label="Run"
            icon="run"
            onClick={NOTHING}
            menuLabel="Run options"
            items={NEW_ITEMS}
            onSelect={NOTHING}
            disabled
          />
          <MenuButton label="Export" icon="download" items={NEW_ITEMS} onSelect={NOTHING} />
          <MenuButton label="View" variant="ghost" items={NEW_ITEMS} onSelect={NOTHING} />
        </div>
      </Section>
      <Section title="Input">
        <div className="gallery__row">
          <div className="gallery__column">
            <Input
              label="Name"
              value={text}
              onChange={setText}
              description="Shown in the workspace."
            />
            <Input label="Rows" type="number" value="1000" onChange={NOTHING} suffix="rows" />
            <Input label="Password" type="password" value="secret" onChange={NOTHING} />
          </div>
          <div className="gallery__column">
            <Input
              label="Search"
              type="search"
              value=""
              placeholder="Search datasets"
              onChange={NOTHING}
              prefix={<Icon name="search" />}
            />
            <Input label="Invalid" value="12,5,," onChange={NOTHING} message="Enter one number." />
            <Input label="Read-only" value="sales_2026" onChange={NOTHING} readOnly />
            <Input label="Disabled" value="—" onChange={NOTHING} disabled />
          </div>
        </div>
      </Section>
      <Section title="Select and combobox">
        <div className="gallery__row">
          <div className="gallery__column">
            <Select label="Column" options={COLUMNS} value={single} onChange={setSingle} />
            <Select
              label="Columns"
              multiple
              searchable
              options={COLUMNS}
              value={many}
              onChange={setMany}
            />
          </div>
          <div className="gallery__column">
            <Select
              label="Invalid"
              options={COLUMNS}
              value={null}
              placeholder="Choose a column"
              onChange={NOTHING}
              message="Choose a column."
            />
            <Select
              label="Read-only"
              options={COLUMNS}
              value="region"
              onChange={NOTHING}
              readOnly
            />
            <Select label="Disabled" options={COLUMNS} value="date" onChange={NOTHING} disabled />
          </div>
        </div>
      </Section>
      <Section title="Checkbox, radio, toggle">
        <div className="gallery__row">
          <div className="gallery__column">
            <Checkbox label="Include headers" checked={checked} onChange={setChecked} />
            <Checkbox label="Some rows selected" checked={false} indeterminate onChange={NOTHING} />
            <Checkbox
              label="Invalid"
              checked={false}
              onChange={NOTHING}
              message="Accept to continue."
            />
            <Checkbox label="Read-only" checked onChange={NOTHING} readOnly />
            <Checkbox label="Disabled" checked={false} onChange={NOTHING} disabled />
          </div>
          <div className="gallery__column">
            <RadioGroup
              label="Refresh"
              value={radio}
              onChange={setRadio}
              options={[
                { value: "daily", label: "Daily" },
                { value: "monthly", label: "Monthly" },
                { value: "never", label: "Never (disabled)", disabled: true },
              ]}
            />
            <RadioGroup
              label="Read-only"
              value="a"
              onChange={NOTHING}
              readOnly
              options={[
                { value: "a", label: "A" },
                { value: "b", label: "B" },
              ]}
            />
          </div>
          <div className="gallery__column">
            <Toggle label="Dark theme follows the system" checked={toggle} onChange={setToggle} />
            <Toggle label="Read-only" checked onChange={NOTHING} readOnly />
            <Toggle label="Disabled" checked={false} onChange={NOTHING} disabled />
          </div>
        </div>
      </Section>
      <Section title="Segmented control">
        <div className="gallery__row">
          <SegmentedControl
            label="View"
            value={segment}
            onChange={setSegment}
            options={[
              { value: "table", label: "Table", icon: "table" },
              { value: "chart", label: "Chart", icon: "chart" },
              { value: "pivot", label: "Pivot", disabled: true, reason: "Add a measure first." },
            ]}
          />
          <SegmentedControl
            label="Disabled"
            value="a"
            onChange={NOTHING}
            disabled
            options={[
              { value: "a", label: "On" },
              { value: "b", label: "Off" },
            ]}
          />
        </div>
      </Section>
      <Section title="Tabs">
        <Tabs
          label="Dataset"
          selected={tab}
          onChange={setTab}
          tabs={[
            { id: "data", label: "Data", icon: "table" },
            { id: "history", label: "History", icon: "history" },
            { id: "access", label: "Access (disabled)", disabled: true },
          ]}
        >
          <p>The {tab} tab.</p>
        </Tabs>
        <div className="gallery__wide">
          <Tabs
            label="Panel"
            variant="panel"
            selected={panelTab}
            onChange={setPanelTab}
            tabs={[
              { id: "fields", label: "Fields" },
              { id: "format", label: "Format" },
            ]}
          >
            <p>The {panelTab} panel.</p>
          </Tabs>
        </div>
      </Section>
    </>
  );
}
