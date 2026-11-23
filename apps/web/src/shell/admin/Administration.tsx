// SPDX-License-Identifier: AGPL-3.0-or-later
// SCR-ADM-05, the platform administration: one tab per section, each at its own address
// (`/admin/{section}`). Only the sections built so far have a tab; the others' addresses show "not
// found" until their work packages build them (#147). To anyone but a platform administrator the
// whole area is "not found", as an address they may not see.
import { Tabs } from "@datalab/ui";
import "./Admin.css";

import { useLocation, useNavigate } from "react-router";

import { useProfile } from "../../data/profile.js";
import type { MessageKey } from "../../i18n/catalogue.js";
import { useI18n } from "../../i18n/context.js";
import { LoadingState } from "../states/LoadingState.js";
import { NotFound } from "../states/NotFound.js";
import { usePageTitle } from "../usePageTitle.js";
import { GroupsSection } from "./GroupsSection.js";
import { UsersSection } from "./UsersSection.js";
import { WorkspacesSection } from "./WorkspacesSection.js";

/** The sections built so far, in the order of SCR-ADM-05. */
const SECTIONS = ["users", "groups", "workspaces"] as const;
type Section = (typeof SECTIONS)[number];
const NAMES = new Map<Section, MessageKey>([
  ["users", "admin.users.title"],
  ["groups", "admin.groups.title"],
  ["workspaces", "admin.workspaces.title"],
]);
const nameOf = (section: Section): MessageKey => NAMES.get(section) ?? "admin.users.title";

export function Administration() {
  const profile = useProfile().data;
  const { pathname } = useLocation();
  const section = SECTIONS.find((found) => found === pathname.split("/").at(-1));
  if (profile === undefined) {
    return <LoadingState />;
  }
  if (!profile.is_platform_admin || section === undefined) {
    return <NotFound />;
  }
  return <Area section={section} />;
}

function Area({ section }: { section: Section }) {
  const { t } = useI18n();
  const navigate = useNavigate();
  usePageTitle(`${t(nameOf(section))} · ${t("admin.title")}`);
  return (
    <div className="dl-admin">
      <h1>{t("admin.title")}</h1>
      <Tabs
        label={t("admin.sections")}
        tabs={SECTIONS.map((id) => ({ id, label: t(nameOf(id)) }))}
        selected={section}
        onChange={(id) => {
          void navigate(`/admin/${id}`);
        }}
      >
        {section === "users" && <UsersSection />}
        {section === "groups" && <GroupsSection />}
        {section === "workspaces" && <WorkspacesSection />}
      </Tabs>
    </div>
  );
}
