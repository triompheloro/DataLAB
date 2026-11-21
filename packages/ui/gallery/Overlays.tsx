// SPDX-License-Identifier: AGPL-3.0-or-later
import { useRef, useState } from "react";

import { Button, IconButton } from "../src/Button.js";
import { Dialog } from "../src/Dialog.js";
import { Input } from "../src/Input.js";
import { Menu } from "../src/Menu.js";
import { Popover } from "../src/Popover.js";
import { SidePanel } from "../src/SidePanel.js";
import { Tooltip } from "../src/Tooltip.js";
import { Section } from "./Gallery.js";

const ACTIONS = [
  { id: "rename", label: "Rename", icon: "rename" as const, shortcut: "F2" },
  { id: "copy", label: "Duplicate", icon: "copy" as const },
  { id: "move", label: "Move to…", icon: "move" as const },
  { separator: true as const, id: "s" },
  { id: "delete", label: "Delete", icon: "delete" as const, danger: true },
];

function Panel({ side, open: initial }: { side: "left" | "right"; open: boolean }) {
  const [open, setOpen] = useState(initial);
  const title = side === "left" ? "Fields" : "Properties";
  return (
    <SidePanel
      title={title}
      side={side}
      open={open}
      onOpenChange={setOpen}
      collapseLabel={`Hide ${title.toLowerCase()}`}
      expandLabel={`Show ${title.toLowerCase()}`}
      resizeLabel={`Width of ${title.toLowerCase()}`}
      storageKey={`gallery.${side}`}
    >
      <p>Region, Amount, Order date</p>
    </SidePanel>
  );
}

export function Overlays() {
  const [dialog, setDialog] = useState(false);
  const [popover, setPopover] = useState(false);
  const [menu, setMenu] = useState(false);
  const [name, setName] = useState("Sales");
  const popoverAnchor = useRef<HTMLButtonElement>(null);
  const menuAnchor = useRef<HTMLButtonElement>(null);
  return (
    <>
      <Section title="Dialog">
        <div className="gallery__row">
          <Button
            variant="danger"
            onClick={() => {
              setDialog(true);
            }}
          >
            Delete dataset…
          </Button>
        </div>
        {dialog && (
          <Dialog
            title="Delete the dataset Sales?"
            onClose={() => {
              setDialog(false);
            }}
            actions={
              <>
                <Button
                  onClick={() => {
                    setDialog(false);
                  }}
                >
                  Cancel
                </Button>
                <Button
                  variant="danger"
                  onClick={() => {
                    setDialog(false);
                  }}
                >
                  Delete dataset
                </Button>
              </>
            }
          >
            <p>The dataset, its history and the 3 dashboards built on it lose their data.</p>
          </Dialog>
        )}
      </Section>
      <Section title="Popover">
        <div className="gallery__row">
          <Button
            ref={popoverAnchor}
            icon="filter"
            aria-expanded={popover}
            onClick={() => {
              setPopover(!popover);
            }}
          >
            Filter
          </Button>
        </div>
        {popover && (
          <Popover
            label="Filter rows"
            anchor={popoverAnchor}
            onClose={(restore) => {
              setPopover(false);
              if (restore) {
                popoverAnchor.current?.focus();
              }
            }}
          >
            <div className="gallery__column">
              <Input label="Region contains" value={name} onChange={setName} />
              <Button variant="primary">Apply</Button>
            </div>
          </Popover>
        )}
      </Section>
      <Section title="Menu">
        <div className="gallery__row">
          <Button
            ref={menuAnchor}
            icon="more"
            aria-haspopup="menu"
            aria-expanded={menu}
            onClick={() => {
              setMenu(!menu);
            }}
          >
            Actions
          </Button>
        </div>
        {menu && (
          <Menu
            label="Actions"
            items={ACTIONS}
            anchor={menuAnchor}
            onSelect={() => {
              setMenu(false);
            }}
            onClose={(restore) => {
              setMenu(false);
              if (restore) {
                menuAnchor.current?.focus();
              }
            }}
          />
        )}
      </Section>
      <Section title="Tooltip">
        <div className="gallery__row">
          <IconButton icon="share" label="Share" />
          <Tooltip label="Last refreshed 21 Nov 2026, 10:00">
            <Button icon="refresh">Refresh</Button>
          </Tooltip>
        </div>
      </Section>
      <Section title="Side panel">
        <div className="gallery__stage">
          <Panel side="left" open />
          <div className="gallery__stage-main">Editor</div>
          <Panel side="right" open={false} />
        </div>
      </Section>
    </>
  );
}
