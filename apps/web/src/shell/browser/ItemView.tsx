// SPDX-License-Identifier: AGPL-3.0-or-later
// The items of a folder, as a list or a grid (SCR-SHELL-03): a click on the name opens, the
// checkbox selects, `⋯` and right-click open the same menu. Items can be dragged onto a folder of
// the list; the Move dialog is the keyboard way (design-system.md, "Drag and drop").
import { Checkbox, Icon, Menu, type MenuEntry, MenuButtonIcon } from "@datalab/ui";
import { type DragEvent, useRef, useState } from "react";
import { Link } from "react-router";

import { useI18n } from "../../i18n/context.js";
import type { Item } from "./catalogue.js";
import { typeOf } from "./types.js";

export type Sort = { by: "name" | "type" | "owner" | "updated"; ascending: boolean };

export interface ItemViewProps {
  items: readonly Item[];
  view: "list" | "grid";
  sort: Sort;
  onSort: (sort: Sort) => void;
  selected: ReadonlySet<string>;
  onSelect: (selected: Set<string>) => void;
  favourites: ReadonlySet<string>;
  ownerName: (id: string) => string;
  link: (item: Item) => string;
  menu: (item: Item) => MenuEntry[];
  onAction: (item: Item, action: string) => void;
  /** Items dropped on a folder of the list. */
  onDrop?: (ids: string[], into: string) => void;
}

/** What a drag of items carries: their identifiers. */
export const DRAG_TYPE = "application/x-datalab-items";

function ContextMenu({
  item,
  at,
  entries,
  onAction,
  onClose,
}: {
  item: Item;
  at: HTMLElement;
  entries: MenuEntry[];
  onAction: (item: Item, action: string) => void;
  onClose: () => void;
}) {
  const { t } = useI18n();
  const anchor = useRef<HTMLElement | null>(at);
  return (
    <Menu
      label={t("browser.actions", { name: item.name })}
      items={entries}
      anchor={anchor}
      onSelect={(id) => {
        onAction(item, id);
      }}
      onClose={onClose}
    />
  );
}

export function ItemView(props: ItemViewProps) {
  const { t, format } = useI18n();
  const { items, selected, onSelect, sort, onSort } = props;
  const [context, setContext] = useState<{ item: Item; at: HTMLElement } | null>(null);
  const [target, setTarget] = useState<string | null>(null);
  const now = new Date();

  const toggle = (id: string, on: boolean) => {
    const next = new Set(selected);
    if (on) {
      next.add(id);
    } else {
      next.delete(id);
    }
    onSelect(next);
  };
  const typeName = (item: Item) => {
    if (item.kind === "folder") {
      return t("browser.types.folder");
    }
    const found = typeOf(item.value.type);
    return found === undefined ? item.value.type : t(found.name);
  };
  const icon = (item: Item) =>
    item.kind === "folder" ? "folder" : (typeOf(item.value.type)?.icon ?? "table");
  const owner = (item: Item) =>
    item.kind === "object" ? props.ownerName(item.value.owner_id) : "";
  const updated = (item: Item) => {
    if (item.kind === "folder") {
      return null;
    }
    const at = new Date(item.value.updated_at);
    return (
      <time dateTime={item.value.updated_at} title={format.dateTime(at)}>
        {format.relative(at, now)}
      </time>
    );
  };
  const drag = {
    start: (event: DragEvent, item: Item) => {
      const ids = selected.has(item.id) ? [...selected] : [item.id];
      event.dataTransfer.setData(DRAG_TYPE, JSON.stringify(ids));
      event.dataTransfer.effectAllowed = "move";
    },
    over: (event: DragEvent, item: Item) => {
      if (item.kind === "folder" && props.onDrop !== undefined) {
        event.preventDefault();
        setTarget(item.id);
      }
    },
    drop: (event: DragEvent, item: Item) => {
      event.preventDefault();
      setTarget(null);
      const ids = JSON.parse(event.dataTransfer.getData(DRAG_TYPE) || "[]") as string[];
      const moving = ids.filter((id) => id !== item.id);
      if (moving.length > 0) {
        props.onDrop?.(moving, item.id);
      }
    },
  };
  const rowProps = (item: Item) => ({
    draggable: props.onDrop !== undefined,
    onDragStart: (event: DragEvent) => {
      drag.start(event, item);
    },
    onDragOver: (event: DragEvent) => {
      drag.over(event, item);
    },
    onDragLeave: () => {
      setTarget(null);
    },
    onDrop: (event: DragEvent) => {
      drag.drop(event, item);
    },
    onContextMenu: (event: React.MouseEvent<HTMLElement>) => {
      event.preventDefault();
      setContext({ item, at: event.currentTarget });
    },
  });
  const name = (item: Item) => (
    <Link className="dl-browser__name" to={props.link(item)}>
      <Icon name={icon(item)} />
      <span>{item.name}</span>
      {props.favourites.has(item.id) && (
        <span className="dl-browser__star">
          <Icon name="favourite" label={t("browser.favourite")} />
        </span>
      )}
    </Link>
  );
  const select = (item: Item) => (
    <Checkbox
      label={t("browser.select", { name: item.name })}
      checked={selected.has(item.id)}
      onChange={(on) => {
        toggle(item.id, on);
      }}
    />
  );
  const actions = (item: Item) => (
    <MenuButtonIcon
      label={t("browser.actions", { name: item.name })}
      icon="more"
      items={props.menu(item)}
      onSelect={(id) => {
        props.onAction(item, id);
      }}
    />
  );
  const header = (by: Sort["by"], label: string) => {
    const active = sort.by === by;
    return (
      <th
        scope="col"
        aria-sort={active ? (sort.ascending ? "ascending" : "descending") : undefined}
      >
        <button
          type="button"
          className="dl-browser__sort"
          onClick={() => {
            onSort({ by, ascending: active ? !sort.ascending : true });
          }}
        >
          {label}
          {active && <Icon name={sort.ascending ? "sort-ascending" : "sort-descending"} />}
        </button>
      </th>
    );
  };
  const all = items.length > 0 && items.every((item) => selected.has(item.id));
  const some = items.some((item) => selected.has(item.id));

  return (
    <>
      {props.view === "list" ? (
        <table className="dl-browser__table">
          <caption className="dl-visually-hidden">{t("browser.content")}</caption>
          <thead>
            <tr>
              <th scope="col">
                <Checkbox
                  label={t("browser.selectAll")}
                  checked={all}
                  indeterminate={some && !all}
                  onChange={(on) => {
                    onSelect(on ? new Set(items.map((item) => item.id)) : new Set());
                  }}
                />
              </th>
              {header("name", t("browser.columns.name"))}
              {header("type", t("browser.columns.type"))}
              {header("owner", t("browser.columns.owner"))}
              {header("updated", t("browser.columns.updated"))}
              <th scope="col">
                <span className="dl-visually-hidden">{t("browser.columns.actions")}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr
                key={item.id}
                className={target === item.id ? "dl-browser__target" : undefined}
                aria-selected={selected.has(item.id)}
                {...rowProps(item)}
              >
                <td>{select(item)}</td>
                <td>{name(item)}</td>
                <td>{typeName(item)}</td>
                <td>{owner(item)}</td>
                <td>{updated(item)}</td>
                <td>{actions(item)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <ul className="dl-browser__grid" aria-label={t("browser.content")}>
          {items.map((item) => (
            <li
              key={item.id}
              className={
                target === item.id ? "dl-browser__card dl-browser__target" : "dl-browser__card"
              }
              {...rowProps(item)}
            >
              <div className="dl-browser__card-top">
                {select(item)}
                {actions(item)}
              </div>
              {name(item)}
              <span className="dl-browser__meta">
                {typeName(item)}
                {item.kind === "object" && <> · {owner(item)}</>}
              </span>
            </li>
          ))}
        </ul>
      )}
      {context !== null && (
        <ContextMenu
          item={context.item}
          at={context.at}
          entries={props.menu(context.item)}
          onAction={props.onAction}
          onClose={() => {
            setContext(null);
          }}
        />
      )}
    </>
  );
}
