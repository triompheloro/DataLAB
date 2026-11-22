// SPDX-License-Identifier: AGPL-3.0-or-later
// The details of an object: name, description, tags, owner, dates and its stable link
// (FR-NAV-005), which survives rename and move.
import { Badge, SidePanel } from "@datalab/ui";

import { useI18n } from "../../i18n/context.js";
import type { CatalogueObject } from "./catalogue.js";
import { typeOf } from "./types.js";

export interface DetailsPanelProps {
  value: CatalogueObject;
  ownerName: string;
  onClose: () => void;
}

export function DetailsPanel({ value, ownerName, onClose }: DetailsPanelProps) {
  const { t, format } = useI18n();
  const type = typeOf(value.type);
  const link = `${window.location.origin}${value.link}`;
  return (
    <SidePanel
      title={t("browser.details.title", { name: value.name })}
      side="right"
      open
      onOpenChange={(open) => {
        if (!open) {
          onClose();
        }
      }}
      collapseLabel={t("browser.details.close")}
      expandLabel={t("browser.details.open")}
      resizeLabel={t("browser.details.resize")}
      storageKey="dl-browser-details"
    >
      <dl className="dl-browser__details">
        <dt>{t("browser.columns.type")}</dt>
        <dd>{type === undefined ? value.type : t(type.name)}</dd>
        <dt>{t("browser.details.description")}</dt>
        <dd>{value.description === "" ? t("browser.details.noDescription") : value.description}</dd>
        <dt>{t("browser.details.tags")}</dt>
        <dd>
          {value.tags.length === 0
            ? t("browser.details.noTags")
            : value.tags.map((tag) => <Badge key={tag}>{tag}</Badge>)}
        </dd>
        <dt>{t("browser.columns.owner")}</dt>
        <dd>{ownerName}</dd>
        <dt>{t("browser.details.created")}</dt>
        <dd>{format.dateTime(new Date(value.created_at))}</dd>
        <dt>{t("browser.columns.updated")}</dt>
        <dd>{format.dateTime(new Date(value.updated_at))}</dd>
        <dt>{t("browser.details.link")}</dt>
        <dd>
          <a href={value.link}>{link}</a>
        </dd>
      </dl>
    </SidePanel>
  );
}
