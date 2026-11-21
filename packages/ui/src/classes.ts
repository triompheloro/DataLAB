// SPDX-License-Identifier: AGPL-3.0-or-later

/** The class names that apply, separated by spaces. */
export function classes(...names: (string | false | null | undefined)[]): string {
  return names.filter((name): name is string => typeof name === "string" && name !== "").join(" ");
}
