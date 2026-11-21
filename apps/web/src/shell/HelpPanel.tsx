// SPDX-License-Identifier: AGPL-3.0-or-later
// The shortcut help panel, opened with `?` or the help button (FR-NAV-008).
import { Button, Dialog } from "@datalab/ui";

import { useI18n } from "../i18n/context.js";
import { isMac, type Key, SHORTCUTS } from "./shortcuts.js";

export interface HelpPanelProps {
  onClose: () => void;
}

export function HelpPanel({ onClose }: HelpPanelProps) {
  const { t } = useI18n();
  const label = (key: Key) => {
    if ("letter" in key) {
      return key.letter;
    }
    if (key.named === "question") {
      return t("shortcuts.keys.question");
    }
    return t(isMac() ? "shortcuts.keys.command" : "shortcuts.keys.ctrl");
  };
  return (
    <Dialog
      title={t("shortcuts.title")}
      onClose={onClose}
      actions={<Button onClick={onClose}>{t("shortcuts.close")}</Button>}
    >
      <table className="dl-shortcuts">
        <thead>
          <tr>
            <th scope="col">{t("shortcuts.key")}</th>
            <th scope="col">{t("shortcuts.action")}</th>
          </tr>
        </thead>
        <tbody>
          {SHORTCUTS.map((shortcut) => {
            const [first = "", second = ""] = shortcut.keys.map(label);
            const keys =
              shortcut.sequence === true
                ? t("shortcuts.then", { first, second })
                : shortcut.keys.map(label).join("+");
            return (
              <tr key={shortcut.id}>
                <td>
                  <kbd>{keys}</kbd>
                </td>
                <td>{t(shortcut.description)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </Dialog>
  );
}
