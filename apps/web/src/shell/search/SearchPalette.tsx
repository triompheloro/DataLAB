// SPDX-License-Identifier: AGPL-3.0-or-later
// SCR-SHELL-04, the search palette (FR-NAV-003): opened by Ctrl/Cmd+K over the current screen,
// the best matches grouped by type, 5 per group, with their workspace and folder, then the
// commands of the current screen. Enter on the query opens the full results page.
import { Dialog, Icon, type IconName, Input, Spinner } from "@datalab/ui";
import "./Search.css";
import { useId, useState } from "react";
import { useNavigate } from "react-router";

import { useProfile } from "../../data/profile.js";
import { useI18n } from "../../i18n/context.js";
import type { CatalogueObject } from "../browser/catalogue.js";
import { TYPES } from "../browser/types.js";
import { useScreenCommands } from "../commands.js";
import { ErrorState } from "../states/ErrorState.js";
import { useFolderNames, usePaletteSearch, useSettled } from "./search.js";

const PER_GROUP = 5;

interface Option {
  id: string;
  label: string;
  detail?: string;
  icon?: IconName;
  choose: () => void;
}

export interface SearchPaletteProps {
  onClose: () => void;
}

export function SearchPalette({ onClose }: SearchPaletteProps) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const id = useId();
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(-1);
  const text = query.trim();
  const settled = useSettled(text);
  const search = usePaletteSearch(settled);
  const commands = useScreenCommands();
  const workspaces = useProfile().data?.workspaces ?? [];
  const found = text === "" ? [] : (search.data ?? []);
  const folders = useFolderNames(
    found.flatMap((value) => (value.folder_id === null ? [] : [value.folder_id])),
  );

  const place = (value: CatalogueObject) =>
    [
      workspaces.find((workspace) => workspace.id === value.workspace_id)?.name,
      value.folder_id === null ? undefined : folders.get(value.folder_id),
    ]
      .filter((part) => part !== undefined)
      .join(" › ");
  const open = (link: string) => {
    onClose();
    void navigate(link);
  };

  const groups: { label: string; options: Option[] }[] = [];
  const known = new Set(TYPES.map((type) => type.type));
  for (const type of TYPES) {
    const matches = found.filter((value) => value.type === type.type).slice(0, PER_GROUP);
    if (matches.length > 0) {
      groups.push({
        label: t(type.name),
        options: matches.map((value) => ({
          id: value.id,
          label: value.name,
          detail: place(value),
          icon: type.icon,
          choose: () => {
            open(value.link);
          },
        })),
      });
    }
  }
  const others = found.filter((value) => !known.has(value.type)).slice(0, PER_GROUP);
  if (others.length > 0) {
    groups.push({
      label: t("search.otherTypes"),
      options: others.map((value) => ({
        id: value.id,
        label: value.name,
        detail: place(value),
        choose: () => {
          open(value.link);
        },
      })),
    });
  }
  const offered = commands.filter((command) =>
    command.label.toLowerCase().includes(text.toLowerCase()),
  );
  if (offered.length > 0) {
    groups.push({
      label: t("search.commands"),
      options: offered.map((command) => ({
        id: command.id,
        label: command.label,
        ...(command.icon === undefined ? {} : { icon: command.icon }),
        choose: () => {
          onClose();
          command.run();
        },
      })),
    });
  }
  const options = groups.flatMap((group) => group.options);
  const current = active >= 0 ? options.at(active) : undefined;
  const optionId = (index: number) => `${id}-option-${String(index)}`;
  // The query typed has its answer: what it shows is for this text, not the previous one.
  const answered = text !== "" && settled === text && !search.isFetching;
  const nothing = answered && search.data?.length === 0 && offered.length === 0;

  let index = -1;
  return (
    <Dialog title={t("search.palette.title")} actions={null} onClose={onClose}>
      <div className="dl-palette">
        <Input
          type="search"
          role="combobox"
          label={t("search.palette.label")}
          placeholder={t("search.palette.placeholder")}
          value={query}
          aria-expanded={options.length > 0}
          aria-controls={`${id}-list`}
          aria-autocomplete="list"
          aria-activedescendant={current === undefined ? undefined : optionId(active)}
          onChange={(value) => {
            setQuery(value);
            setActive(-1);
          }}
          onKeyDown={(event) => {
            if (event.key === "ArrowDown" || event.key === "ArrowUp") {
              event.preventDefault();
              // From the field (-1) through each option and back to the field.
              const last = options.length - 1;
              setActive((at) => {
                if (event.key === "ArrowDown") {
                  return at >= last ? -1 : at + 1;
                }
                return at <= -1 ? last : at - 1;
              });
            } else if (event.key === "Enter") {
              event.preventDefault();
              if (current !== undefined) {
                current.choose();
              } else if (text !== "") {
                open(`/search?${new URLSearchParams({ q: text }).toString()}`);
              }
            }
          }}
        />
        <div role="status" className="dl-palette__status">
          {text !== "" && !answered && search.error === null && (
            <Spinner label={t("search.searching")} />
          )}
          {nothing && t("search.nothing", { query: text })}
        </div>
        {search.error !== null && text !== "" && <ErrorState inline error={search.error} />}
        <div id={`${id}-list`} role="listbox" aria-label={t("search.palette.results")}>
          {groups.map((group, at) => (
            <div key={group.label} role="group" aria-labelledby={`${id}-group-${String(at)}`}>
              <div
                id={`${id}-group-${String(at)}`}
                role="presentation"
                className="dl-palette__group"
              >
                {group.label}
              </div>
              {group.options.map((option) => {
                index += 1;
                const at = index;
                return (
                  <div
                    key={option.id}
                    id={optionId(at)}
                    role="option"
                    aria-selected={at === active}
                    tabIndex={-1}
                    className="dl-palette__option"
                    onKeyDown={(event) => {
                      if (event.key === "Enter") {
                        event.preventDefault();
                        option.choose();
                      }
                    }}
                    onPointerDown={(event) => {
                      // Keep the focus in the field.
                      event.preventDefault();
                    }}
                    onClick={option.choose}
                  >
                    {option.icon !== undefined && <Icon name={option.icon} />}
                    <span className="dl-palette__name">{option.label}</span>
                    {option.detail !== undefined && option.detail !== "" && (
                      <span className="dl-palette__detail">{option.detail}</span>
                    )}
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      </div>
    </Dialog>
  );
}
