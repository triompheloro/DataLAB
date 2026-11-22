// SPDX-License-Identifier: AGPL-3.0-or-later
// The object types of the browser, their icons and names (information-architecture.md, "Object
// types").
import type { IconName } from "@datalab/ui";

import type { MessageKey } from "../../i18n/catalogue.js";

export const TYPES: readonly { type: string; icon: IconName; name: MessageKey }[] = [
  { type: "connection", icon: "plug", name: "browser.types.connection" },
  { type: "dataset", icon: "table", name: "browser.types.dataset" },
  { type: "data_model", icon: "diagram", name: "browser.types.data_model" },
  { type: "sheet", icon: "grid", name: "browser.types.sheet" },
  { type: "dashboard", icon: "chart", name: "browser.types.dashboard" },
  { type: "notebook", icon: "notebook", name: "browser.types.notebook" },
  { type: "experiment", icon: "flask", name: "browser.types.experiment" },
  { type: "registered_model", icon: "cube", name: "browser.types.registered_model" },
];

export function typeOf(type: string) {
  return TYPES.find((found) => found.type === type);
}
