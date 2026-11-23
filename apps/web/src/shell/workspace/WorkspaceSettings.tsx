// SPDX-License-Identifier: AGPL-3.0-or-later
// SCR-ADM-01, the workspace settings: one tab per section, each at its own address
// (`/w/{workspace}/settings/{section}`). Only the sections built so far have a tab; the others'
// addresses show "not found" until their work packages build them (#119).
import { Tabs } from "@datalab/ui";
import "./Workspace.css";

import { useLocation, useNavigate, useParams } from "react-router";

import { useProfile } from "../../data/profile.js";
import type { MessageKey } from "../../i18n/catalogue.js";
import { useI18n } from "../../i18n/context.js";
import { NotFound } from "../states/NotFound.js";
import { usePageTitle } from "../usePageTitle.js";
import { MembersTab } from "./MembersTab.js";
import { RecycleBin } from "./RecycleBin.js";

/** The sections built so far, in the order of SCR-ADM-01. */
const SECTIONS = ["members", "bin"] as const;
type Section = (typeof SECTIONS)[number];
const NAMES = new Map<Section, MessageKey>([
  ["members", "workspace.settings.members"],
  ["bin", "workspace.settings.bin"],
]);
const nameOf = (section: Section): MessageKey => NAMES.get(section) ?? "workspace.settings.bin";

export function WorkspaceSettings() {
  const { t } = useI18n();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const workspaceId = useParams().workspace ?? "";
  const workspace = useProfile().data?.workspaces.find((found) => found.id === workspaceId);
  const section = SECTIONS.find((found) => found === pathname.split("/").at(-1));
  const name = workspace?.is_personal === true ? t("shell.personal") : (workspace?.name ?? "");
  usePageTitle(`${t(nameOf(section ?? "bin"))} · ${name}`);

  // The scope of the address already showed "not found" to a non-member.
  if (workspace === undefined || section === undefined) {
    return <NotFound />;
  }
  return (
    <div className="dl-workspace-settings">
      <h1>{t("workspace.settings.title", { workspace: name })}</h1>
      <Tabs
        label={t("workspace.settings.sections")}
        tabs={SECTIONS.map((id) => ({ id, label: t(nameOf(id)) }))}
        selected={section}
        onChange={(id) => {
          void navigate(`/w/${workspaceId}/settings/${id}`);
        }}
      >
        {section === "members" ? (
          <MembersTab workspace={workspaceId} administrator={workspace.role === "administrator"} />
        ) : (
          <RecycleBin workspace={workspaceId} role={workspace.role} />
        )}
      </Tabs>
    </div>
  );
}
