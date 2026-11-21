// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Select.css";

import { type KeyboardEvent, useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { classes } from "./classes.js";
import { describedBy, Field } from "./Field.js";
import { useFloating } from "./floating.js";
import { Icon } from "./Icon.js";
import type { IconName } from "./icons.js";

export interface SelectOption {
  value: string;
  label: string;
  /** For example the type icon of a column (design-system.md, "Select / combobox"). */
  icon?: IconName;
  disabled?: boolean;
}

interface Common {
  label: string;
  options: readonly SelectOption[];
  /** Typing filters the options. */
  searchable?: boolean;
  placeholder?: string;
  description?: string;
  /** The validation message: the select is invalid while there is one. */
  message?: string;
  disabled?: boolean;
  readOnly?: boolean;
  id?: string;
}

export interface SingleSelectProps extends Common {
  multiple?: false;
  value: string | null;
  onChange: (value: string) => void;
}

export interface MultipleSelectProps extends Common {
  multiple: true;
  value: readonly string[];
  onChange: (value: string[]) => void;
}

export type SelectProps = SingleSelectProps | MultipleSelectProps;

function chosen(props: SelectProps): readonly string[] {
  if (props.multiple === true) {
    return props.value;
  }
  return props.value === null ? [] : [props.value];
}

/** A choice among options, one or several, searchable or not (WAI-ARIA combobox pattern). */
export function Select(props: SelectProps) {
  const { label, options, searchable = false, placeholder, description, message } = props;
  const { disabled = false, readOnly = false } = props;
  const own = useId();
  const id = props.id ?? own;
  const listbox = `${id}-listbox`;
  const anchor = useRef<HTMLDivElement>(null);
  const floating = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const style = useFloating(anchor, floating, open);
  const selected = chosen(props);
  const shown = options.filter(
    (option) => !searchable || option.label.toLowerCase().includes(query.toLowerCase()),
  );
  const enabled = shown.filter((option) => option.disabled !== true);
  const current = enabled[Math.min(active, enabled.length - 1)];
  const summary = options
    .filter((option) => selected.includes(option.value))
    .map((option) => option.label)
    .join(", ");

  useEffect(() => {
    if (!open) {
      return undefined;
    }
    const outside = (event: PointerEvent) => {
      const target = event.target as Node;
      if (!floating.current?.contains(target) && !anchor.current?.contains(target)) {
        setOpen(false);
        setQuery("");
      }
    };
    document.addEventListener("pointerdown", outside);
    return () => {
      document.removeEventListener("pointerdown", outside);
    };
  }, [open]);

  const show = (at: "first" | "last" | "selected") => {
    if (disabled || readOnly) {
      return;
    }
    const index =
      at === "first"
        ? 0
        : at === "last"
          ? enabled.length - 1
          : Math.max(
              0,
              enabled.findIndex((option) => selected.includes(option.value)),
            );
    setActive(index);
    setOpen(true);
  };
  const close = () => {
    setOpen(false);
    setQuery("");
  };
  const pick = (option: SelectOption) => {
    if (option.disabled === true) {
      return;
    }
    if (props.multiple === true) {
      const next = props.value.includes(option.value)
        ? props.value.filter((value) => value !== option.value)
        : [...props.value, option.value];
      props.onChange(next);
    } else {
      props.onChange(option.value);
      close();
    }
  };
  const keys = (event: KeyboardEvent<HTMLElement>) => {
    const count = enabled.length;
    if (!open) {
      const opens: Record<string, "first" | "last" | "selected"> = {
        ArrowDown: "selected",
        ArrowUp: "selected",
        Home: "first",
        End: "last",
        ...(searchable ? {} : { Enter: "selected", " ": "selected" }),
      };
      const at = opens[event.key];
      if (at !== undefined) {
        event.preventDefault();
        show(at);
      }
      return;
    }
    const moves: Record<string, number> = {
      ArrowDown: Math.min(active + 1, count - 1),
      ArrowUp: Math.max(active - 1, 0),
      Home: 0,
      End: count - 1,
    };
    const move = moves[event.key];
    if (move !== undefined) {
      event.preventDefault();
      setActive(move);
    } else if (event.key === "Enter" || (event.key === " " && !searchable)) {
      event.preventDefault();
      if (current !== undefined) {
        pick(current);
      }
    } else if (event.key === "Escape") {
      event.preventDefault();
      close();
    } else if (event.key === "Tab") {
      close();
    }
  };
  const common = {
    id,
    role: "combobox" as const,
    "aria-expanded": open,
    "aria-controls": listbox,
    "aria-haspopup": "listbox" as const,
    "aria-activedescendant":
      open && current !== undefined
        ? `${id}-option-${String(options.indexOf(current))}`
        : undefined,
    "aria-invalid": message !== undefined || undefined,
    "aria-readonly": readOnly || undefined,
    "aria-describedby": describedBy(id, description, message),
    onKeyDown: keys,
    onClick: () => {
      if (open) {
        close();
      } else {
        show("selected");
      }
    },
  };
  return (
    <Field id={id} label={label} description={description} message={message}>
      <div
        ref={anchor}
        className={classes(
          "dl-control",
          "dl-select",
          message !== undefined && "dl-control--invalid",
          readOnly && "dl-control--read-only",
          disabled && "dl-control--disabled",
        )}
      >
        {searchable ? (
          <input
            {...common}
            className="dl-select__value dl-select__search"
            aria-autocomplete="list"
            value={open ? query : summary}
            placeholder={summary === "" ? placeholder : summary}
            disabled={disabled}
            readOnly={readOnly}
            onChange={(event) => {
              setQuery(event.target.value);
              setActive(0);
              setOpen(true);
            }}
          />
        ) : (
          <div
            {...common}
            aria-labelledby={`${id}-label`}
            aria-disabled={disabled || undefined}
            tabIndex={disabled ? -1 : 0}
            className="dl-select__value"
          >
            {summary === "" ? (
              <span className="dl-select__placeholder">{placeholder}</span>
            ) : (
              summary
            )}
          </div>
        )}
        <Icon name="menu" />
      </div>
      {open &&
        createPortal(
          <div
            ref={floating}
            id={listbox}
            role="listbox"
            aria-labelledby={`${id}-label`}
            aria-multiselectable={props.multiple === true || undefined}
            className="dl-select__listbox"
            style={style}
          >
            {shown.map((option) => {
              const isSelected = selected.includes(option.value);
              return (
                <div
                  key={option.value}
                  id={`${id}-option-${String(options.indexOf(option))}`}
                  role="option"
                  aria-selected={isSelected}
                  aria-disabled={option.disabled === true || undefined}
                  className={classes(
                    "dl-select__option",
                    option.value === current?.value && "dl-select__option--active",
                  )}
                  tabIndex={-1}
                  onMouseDown={(event) => {
                    // Focus stays in the combobox; the pointer chooses at once.
                    event.preventDefault();
                    pick(option);
                  }}
                >
                  <span className="dl-select__check">{isSelected && <Icon name="check" />}</span>
                  {option.icon !== undefined && <Icon name={option.icon} />}
                  {option.label}
                </div>
              );
            })}
            {shown.length === 0 && <div className="dl-select__none">—</div>}
          </div>,
          document.body,
        )}
    </Field>
  );
}
