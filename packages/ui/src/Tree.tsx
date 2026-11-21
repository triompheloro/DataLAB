// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Tree.css";

import { type DragEvent, type KeyboardEvent, type MouseEvent, useRef, useState } from "react";

import { classes } from "./classes.js";
import { Icon } from "./Icon.js";
import type { IconName } from "./icons.js";

export interface TreeItem {
  id: string;
  label: string;
  icon?: IconName;
  /** Present, even empty, for an item that can hold others (a folder). */
  children?: readonly TreeItem[];
  disabled?: boolean;
}

export interface TreeProps {
  /** The tree's accessible name. */
  label: string;
  items: readonly TreeItem[];
  expanded: ReadonlySet<string>;
  onExpandedChange: (expanded: Set<string>) => void;
  selected: ReadonlySet<string>;
  onSelectedChange: (selected: Set<string>) => void;
  /** Opening an item: double click or Enter. */
  onOpen?: (id: string) => void;
  /** Moving items into a container, or to the top level when `into` is null. Given, items can be
   * dragged, and cut (Ctrl+X) and pasted (Ctrl+V) from the keyboard (design-system.md,
   * "Drag and drop"). */
  onMove?: (ids: string[], into: string | null) => void;
}

interface Row {
  item: TreeItem;
  level: number;
  parent: string | null;
}

function rows(
  items: readonly TreeItem[],
  expanded: ReadonlySet<string>,
  level = 1,
  parent: string | null = null,
): Row[] {
  return items.flatMap((item) => [
    { item, level, parent },
    ...(item.children !== undefined && expanded.has(item.id)
      ? rows(item.children, expanded, level + 1, item.id)
      : []),
  ]);
}

/** Whether the item `ancestor` holds `id`, at any depth. */
function holds(items: readonly TreeItem[], ancestor: string, id: string): boolean {
  const find = (list: readonly TreeItem[]): TreeItem | undefined =>
    list.reduce<TreeItem | undefined>(
      (found, item) => found ?? (item.id === ancestor ? item : find(item.children ?? [])),
      undefined,
    );
  const inside = (list: readonly TreeItem[]): boolean =>
    list.some((item) => item.id === id || inside(item.children ?? []));
  return inside(find(items)?.children ?? []);
}

/** Folders and their items (WAI-ARIA tree pattern). Click selects, Ctrl or Cmd adds, Shift
 * extends, Escape clears (design-system.md, "Interaction rules"). */
export function Tree({
  label,
  items,
  expanded,
  onExpandedChange,
  selected,
  onSelectedChange,
  onOpen,
  onMove,
}: TreeProps) {
  const visible = rows(items, expanded);
  const [focused, setFocused] = useState<string | undefined>(visible[0]?.item.id);
  const [anchor, setAnchor] = useState<string | undefined>(undefined);
  const [cut, setCut] = useState<string[]>([]);
  const [target, setTarget] = useState<string | null | undefined>(undefined);
  const tree = useRef<HTMLDivElement>(null);
  const current = visible.find((row) => row.item.id === focused) ?? visible[0];

  const focus = (id: string) => {
    setFocused(id);
    tree.current?.querySelector<HTMLElement>(`[data-id="${CSS.escape(id)}"]`)?.focus();
  };
  const toggle = (id: string, open: boolean) => {
    const next = new Set(expanded);
    if (open) {
      next.add(id);
    } else {
      next.delete(id);
    }
    onExpandedChange(next);
  };
  const select = (id: string, mode: "only" | "add" | "range") => {
    if (mode === "only") {
      onSelectedChange(new Set([id]));
      setAnchor(id);
    } else if (mode === "add") {
      const next = new Set(selected);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      onSelectedChange(next);
      setAnchor(id);
    } else {
      const ids = visible.map((row) => row.item.id);
      const from = ids.indexOf(anchor ?? id);
      const to = ids.indexOf(id);
      onSelectedChange(new Set(ids.slice(Math.min(from, to), Math.max(from, to) + 1)));
    }
  };
  const isContainer = (row: Row | undefined) => row?.item.children !== undefined;
  /** Whether the cut items may go into `into`: never into one of them or what they hold. */
  const accepts = (into: string | null) =>
    cut.length > 0 && (into === null || !cut.some((id) => id === into || holds(items, id, into)));
  const paste = (into: string | null) => {
    if (onMove !== undefined && accepts(into)) {
      onMove(cut, into);
      setCut([]);
    }
  };

  const keys = (event: KeyboardEvent<HTMLDivElement>, row: Row) => {
    const index = visible.indexOf(row);
    const id = row.item.id;
    const modifier = event.ctrlKey || event.metaKey;
    const moveTo = (next: Row | undefined) => {
      if (next !== undefined) {
        focus(next.item.id);
        if (event.shiftKey) {
          select(next.item.id, "range");
        }
      }
    };
    if (event.key === "ArrowDown") {
      moveTo(visible[index + 1]);
    } else if (event.key === "ArrowUp") {
      moveTo(visible[index - 1]);
    } else if (event.key === "Home") {
      moveTo(visible[0]);
    } else if (event.key === "End") {
      moveTo(visible.at(-1));
    } else if (event.key === "ArrowRight" && isContainer(row)) {
      if (expanded.has(id)) {
        moveTo(visible[index + 1]?.parent === id ? visible[index + 1] : undefined);
      } else {
        toggle(id, true);
      }
    } else if (event.key === "ArrowLeft") {
      if (isContainer(row) && expanded.has(id)) {
        toggle(id, false);
      } else if (row.parent !== null) {
        focus(row.parent);
      }
    } else if (event.key === " ") {
      select(id, modifier ? "add" : event.shiftKey ? "range" : "only");
    } else if (event.key === "Enter") {
      select(id, "only");
      onOpen?.(id);
    } else if (event.key === "Escape") {
      onSelectedChange(new Set());
      setAnchor(undefined);
      setCut([]);
    } else if (modifier && event.key.toLowerCase() === "x" && onMove !== undefined) {
      setCut(selected.has(id) ? [...selected] : [id]);
    } else if (modifier && event.key.toLowerCase() === "v" && onMove !== undefined) {
      paste(isContainer(row) ? id : row.parent);
    } else {
      return;
    }
    event.preventDefault();
  };

  const click = (event: MouseEvent<HTMLElement>, row: Row) => {
    event.stopPropagation();
    focus(row.item.id);
    // A click on the arrow opens or closes the folder; anywhere else on the row selects.
    const twisty = (event.target as Element).closest(".dl-tree__twisty");
    if (twisty !== null && isContainer(row)) {
      toggle(row.item.id, !expanded.has(row.item.id));
      return;
    }
    select(row.item.id, event.ctrlKey || event.metaKey ? "add" : event.shiftKey ? "range" : "only");
  };
  const drag = {
    start: (event: DragEvent<HTMLElement>, id: string) => {
      event.stopPropagation();
      setCut(selected.has(id) ? [...selected] : [id]);
      event.dataTransfer.effectAllowed = "move";
    },
    over: (event: DragEvent<HTMLElement>, row: Row) => {
      const into = isContainer(row) ? row.item.id : row.parent;
      if (accepts(into)) {
        event.preventDefault();
        event.stopPropagation();
        setTarget(into);
      }
    },
    drop: (event: DragEvent<HTMLElement>) => {
      event.preventDefault();
      event.stopPropagation();
      paste(target ?? null);
      setTarget(undefined);
    },
    end: () => {
      setTarget(undefined);
    },
  };

  const render = (items_: readonly TreeItem[], level: number) =>
    items_.map((item) => {
      const row = visible.find((each) => each.item.id === item.id);
      if (row === undefined) {
        return null;
      }
      const container = item.children !== undefined;
      const open = container && expanded.has(item.id);
      return (
        <div
          key={item.id}
          data-id={item.id}
          role="treeitem"
          aria-level={level}
          aria-expanded={container ? open : undefined}
          aria-selected={selected.has(item.id)}
          aria-disabled={item.disabled === true || undefined}
          tabIndex={item.id === current?.item.id ? 0 : -1}
          className={classes(
            "dl-tree__item",
            cut.includes(item.id) && "dl-tree__item--cut",
            target === item.id && "dl-tree__item--target",
          )}
          draggable={onMove !== undefined && item.disabled !== true}
          onKeyDown={(event) => {
            if (event.target === event.currentTarget) {
              keys(event, row);
            }
          }}
          onClick={(event) => {
            click(event, row);
          }}
          onDoubleClick={(event) => {
            event.stopPropagation();
            onOpen?.(item.id);
          }}
          onFocus={(event) => {
            if (event.target === event.currentTarget) {
              setFocused(item.id);
            }
          }}
          onDragStart={(event) => {
            drag.start(event, item.id);
          }}
          onDragOver={(event) => {
            drag.over(event, row);
          }}
          onDrop={drag.drop}
          onDragEnd={drag.end}
        >
          <span
            className="dl-tree__row"
            style={{ paddingLeft: `${String((level - 1) * 1.25 + 0.25)}rem` }}
          >
            <span className="dl-tree__twisty" aria-hidden="true">
              {container && <Icon name={open ? "collapse" : "expand"} />}
            </span>
            {item.icon !== undefined && <Icon name={item.icon} />}
            <span className="dl-tree__label">{item.label}</span>
          </span>
          {open && item.children !== undefined && item.children.length > 0 && (
            <div role="group" className="dl-tree__group">
              {render(item.children, level + 1)}
            </div>
          )}
        </div>
      );
    });

  return (
    <div ref={tree} role="tree" aria-label={label} aria-multiselectable="true" className="dl-tree">
      {render(items, 1)}
    </div>
  );
}
