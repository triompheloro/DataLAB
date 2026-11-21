// SPDX-License-Identifier: AGPL-3.0-or-later

const FOCUSABLE = [
  "a[href]",
  "button:not([disabled])",
  "input:not([disabled]):not([type='hidden'])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  "[tabindex]:not([tabindex='-1'])",
  "[contenteditable='true']",
].join(",");

/** The elements inside `root` that Tab reaches, in order. */
export function focusable(root: HTMLElement): HTMLElement[] {
  return [...root.querySelectorAll<HTMLElement>(FOCUSABLE)].filter(
    (element) => !element.closest("[hidden]") && !element.closest("[inert]"),
  );
}

/** The elements Tab stops on, in order: as `focusable`, but a group of radios is one stop, its
 * checked radio, or its first when none is checked. */
export function tabbable(root: HTMLElement): HTMLElement[] {
  const groups = new Map<string, HTMLInputElement[]>();
  for (const element of focusable(root)) {
    if (element instanceof HTMLInputElement && element.type === "radio" && element.name !== "") {
      groups.set(element.name, [...(groups.get(element.name) ?? []), element]);
    }
  }
  return focusable(root).filter((element) => {
    if (!(element instanceof HTMLInputElement) || element.type !== "radio" || element.name === "") {
      return true;
    }
    const group = groups.get(element.name) ?? [];
    const checked = group.find((radio) => radio.checked);
    return element === (checked ?? group[0]);
  });
}
