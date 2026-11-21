// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Tabs.css";

import { type KeyboardEvent, type ReactNode, useId, useRef } from "react";

import { classes } from "./classes.js";
import { Icon } from "./Icon.js";
import type { IconName } from "./icons.js";

export interface Tab {
  id: string;
  label: string;
  icon?: IconName;
  disabled?: boolean;
}

export interface TabsProps {
  /** The name of the set of tabs. */
  label: string;
  tabs: readonly Tab[];
  selected: string;
  onChange: (id: string) => void;
  /** `page` for the sections of a screen, `panel` inside a panel (design-system.md, "Tabs"). */
  variant?: "page" | "panel";
  /** The content of the selected tab. */
  children: ReactNode;
}

/** Tabs and the panel of the selected one (WAI-ARIA tabs pattern, selection follows focus). */
export function Tabs({ label, tabs, selected, onChange, variant = "page", children }: TabsProps) {
  const id = useId();
  const list = useRef<HTMLDivElement>(null);
  const enabled = tabs.filter((tab) => tab.disabled !== true);
  const keys = (event: KeyboardEvent<HTMLButtonElement>) => {
    const index = enabled.findIndex((tab) => tab.id === selected);
    const count = enabled.length;
    const moves: Record<string, number> = {
      ArrowRight: (index + 1) % count,
      ArrowLeft: (index - 1 + count) % count,
      Home: 0,
      End: count - 1,
    };
    const move = moves[event.key];
    const tab = move === undefined ? undefined : enabled.at(move);
    if (tab !== undefined) {
      event.preventDefault();
      onChange(tab.id);
      list.current?.querySelector<HTMLElement>(`[data-id="${CSS.escape(tab.id)}"]`)?.focus();
    }
  };
  const tabId = (tab: string) => `${id}-tab-${String(tabs.findIndex((each) => each.id === tab))}`;
  return (
    <div className={classes("dl-tabs", `dl-tabs--${variant}`)}>
      <div ref={list} role="tablist" aria-label={label} className="dl-tabs__list">
        {tabs.map((tab) => (
          <button
            key={tab.id}
            id={tabId(tab.id)}
            data-id={tab.id}
            type="button"
            role="tab"
            aria-selected={tab.id === selected}
            aria-controls={`${id}-panel`}
            tabIndex={tab.id === selected ? 0 : -1}
            disabled={tab.disabled}
            className="dl-tabs__tab"
            onClick={() => {
              onChange(tab.id);
            }}
            onKeyDown={keys}
          >
            {tab.icon !== undefined && <Icon name={tab.icon} />}
            {tab.label}
          </button>
        ))}
      </div>
      <div
        id={`${id}-panel`}
        role="tabpanel"
        aria-labelledby={tabId(selected)}
        className="dl-tabs__panel"
      >
        {children}
      </div>
    </div>
  );
}
