// SPDX-License-Identifier: AGPL-3.0-or-later
// The side bar (information-architecture.md, "Application shell"): Home and Favourites, the
// user's workspaces (personal last), with "New workspace" for those who may create one (#119),
// Jobs, and Platform administration for administrators.
// Collapsed, it shows icons, named by tooltips; under 768 px it is a drawer.
import { Button, Icon, type IconName, IconButton, Tooltip } from "@datalab/ui";
import { type Ref } from "react";
import { NavLink } from "react-router";

import type { Profile } from "../data/profile.js";
import { useI18n } from "../i18n/context.js";

export interface SideBarProps {
  profile: Profile;
  collapsed: boolean;
  onToggle: () => void;
  /** Opens the creation of a workspace; absent when the user may not create one. */
  onNewWorkspace?: (() => void) | undefined;
  /** In the drawer: closes it. */
  onClose?: () => void;
  ref?: Ref<HTMLElement>;
  id: string;
}

interface Entry {
  to: string;
  icon: IconName;
  label: string;
  end?: boolean;
}

export function SideBar({
  profile,
  collapsed,
  onToggle,
  onNewWorkspace,
  onClose,
  ref,
  id,
}: SideBarProps) {
  const { t, language } = useI18n();
  const order = new Intl.Collator(language);
  const workspaces = [...profile.workspaces].sort(
    (a, b) => Number(a.is_personal) - Number(b.is_personal) || order.compare(a.name, b.name),
  );
  const link = (entry: Entry) => {
    const anchor = (
      <NavLink to={entry.to} end={entry.end ?? false} className="dl-side__link" onClick={onClose}>
        <Icon name={entry.icon} />
        <span className={collapsed ? "dl-visually-hidden" : "dl-side__label"}>{entry.label}</span>
      </NavLink>
    );
    return (
      <li key={entry.to}>
        {collapsed ? (
          <Tooltip label={entry.label} describes={false}>
            {anchor}
          </Tooltip>
        ) : (
          anchor
        )}
      </li>
    );
  };
  const top: Entry[] = [
    { to: "/", icon: "home", label: t("shell.home"), end: true },
    { to: "/#favourites", icon: "favourite", label: t("shell.favourites") },
  ];
  const bottom: Entry[] = [{ to: "/jobs", icon: "jobs", label: t("shell.jobs") }];
  if (profile.is_platform_admin) {
    bottom.push({ to: "/admin/users", icon: "administration", label: t("shell.administration") });
  }
  return (
    <nav
      ref={ref}
      id={id}
      className={collapsed ? "dl-side dl-side--collapsed" : "dl-side"}
      aria-label={t("shell.navigation")}
    >
      <ul className="dl-side__list">{top.map(link)}</ul>
      <h2 className={collapsed ? "dl-visually-hidden" : "dl-side__heading"}>
        {t("shell.workspaces")}
      </h2>
      <ul className="dl-side__list dl-side__list--grow">
        {workspaces.map((workspace) =>
          link({
            to: `/w/${workspace.id}`,
            icon: "folder",
            label: workspace.is_personal ? t("shell.personal") : workspace.name,
          }),
        )}
      </ul>
      {onNewWorkspace !== undefined &&
        (collapsed ? (
          <IconButton
            variant="ghost"
            icon="new"
            label={t("workspace.create.open")}
            onClick={onNewWorkspace}
          />
        ) : (
          <Button variant="ghost" icon="new" onClick={onNewWorkspace}>
            {t("workspace.create.open")}
          </Button>
        ))}
      <ul className="dl-side__list">{bottom.map(link)}</ul>
      {onClose === undefined ? (
        <IconButton
          variant="ghost"
          icon="side-bar"
          label={t(collapsed ? "shell.expandSideBar" : "shell.collapseSideBar")}
          aria-expanded={!collapsed}
          aria-controls={id}
          onClick={onToggle}
        />
      ) : (
        <IconButton
          variant="ghost"
          icon="close"
          label={t("shell.closeNavigation")}
          onClick={onClose}
        />
      )}
    </nav>
  );
}
