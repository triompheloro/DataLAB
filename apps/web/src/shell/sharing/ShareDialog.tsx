// SPDX-License-Identifier: AGPL-3.0-or-later
// SCR-SHELL-05, the Share dialog of a folder or an object (FR-WS-032): give people and groups of
// the workspace a level, and see who has access with the origin of each line. Origins come only
// from what can be read exactly (#126): the owner, the direct grants, the grants of each enclosing
// folder the caller may read (or a line naming the folder when they may not), and the workspace
// roles. Only direct grants are changed here; the others link to where they are set.
import { Button, Dialog, Select } from "@datalab/ui";
import "./Share.css";
import { type SyntheticEvent, useState } from "react";
import { Link } from "react-router";

import { useI18n } from "../../i18n/context.js";
import type { MessageKey } from "../../i18n/catalogue.js";
import { type Item, useMembers, usePath } from "../browser/catalogue.js";
import { ErrorState } from "../states/ErrorState.js";
import { LoadingState } from "../states/LoadingState.js";
import { roleName } from "../workspace/MembersTab.js";
import {
  type Grant,
  type Level,
  LEVELS,
  ROLE_LEVEL,
  ROLES,
  useDirectory,
  useFolderGrants,
  useGroups,
  useGrants,
  useSetGrants,
} from "./sharing.js";

const LEVEL_NAMES = new Map<Level, MessageKey>([
  ["view", "share.levels.view"],
  ["edit", "share.levels.edit"],
  ["manage", "share.levels.manage"],
]);
const levelName = (level: Level): MessageKey => LEVEL_NAMES.get(level) ?? "share.levels.view";

function isLevel(value: string): value is Level {
  return LEVELS.some((level) => level === value);
}

export interface ShareDialogProps {
  item: Item;
  workspace: { id: string; name: string; personal: boolean };
  onClose: () => void;
}

export function ShareDialog({ item, workspace, onClose }: ShareDialogProps) {
  const { t, language } = useI18n();
  const target = { kind: item.kind, id: item.id } as const;
  const grants = useGrants(target);
  const members = useMembers(workspace.id);
  const directory = useDirectory();
  const groups = useGroups();
  const parent: string | null =
    item.kind === "folder" ? (item.value.parent_id ?? null) : (item.value.folder_id ?? null);
  const path = usePath(parent);
  const folders = parent === null ? [] : (path.data ?? []);
  const inherited = useFolderGrants(folders.map((folder) => folder.id));
  const set = useSetGrants(target);
  const [done, setDone] = useState("");

  const failure =
    grants.error ?? members.error ?? path.error ?? inherited.find((found) => found.error)?.error;
  const loading =
    grants.data === undefined ||
    members.data === undefined ||
    (parent !== null && path.data === undefined) ||
    inherited.some((found) => found.data === undefined);

  const names = new Map<string, string>();
  for (const person of directory.data ?? []) {
    names.set(person.id, person.display_name);
  }
  for (const group of groups.data ?? []) {
    names.set(group.id, group.name);
  }
  for (const member of members.data ?? []) {
    names.set(member.principal_id, member.name);
  }
  const nameOf = (id: string) => names.get(id) ?? t("share.unknown");
  const kindOf = (grant: Grant) =>
    grant.principal_type === "group"
      ? t("share.group", { name: nameOf(grant.principal_id) })
      : nameOf(grant.principal_id);

  const replace = (items: Grant[], message: string) => {
    if (grants.data === undefined) {
      return;
    }
    setDone("");
    set.mutate(
      { items, etag: grants.data.etag },
      {
        onSuccess: () => {
          setDone(message);
        },
      },
    );
  };

  let body;
  if (failure !== null && failure !== undefined) {
    body = (
      <ErrorState
        error={failure}
        onRetry={() => {
          void grants.refetch();
          void members.refetch();
          void path.refetch();
          for (const found of inherited) {
            void found.refetch();
          }
        }}
      />
    );
  } else if (loading) {
    body = <LoadingState />;
  } else {
    const direct = grants.data.items;
    const granted = new Set(direct.map((grant) => grant.principal_id));
    const order = new Intl.Collator(language);
    const candidates = members.data
      .filter((member) => !granted.has(member.principal_id))
      .sort((a, b) => order.compare(a.name, b.name))
      .map((member) => ({
        value: `${member.principal_type}:${member.principal_id}`,
        label:
          member.principal_type === "group" ? t("share.group", { name: member.name }) : member.name,
      }));
    // Highest level first, as the lines above them.
    const roles = [...ROLES]
      .reverse()
      .filter((role) => members.data.some((member) => member.role === role));
    body = (
      <>
        <AddGrant
          candidates={candidates}
          busy={set.isPending}
          onAdd={(grant) => {
            replace([...direct, grant], t("share.added", { name: nameOf(grant.principal_id) }));
          }}
        />
        <p role="status" className="dl-share__status">
          {done}
        </p>
        {set.error !== null && (
          <ErrorState inline error={set.error} fallbackTitle={t("share.failed")} />
        )}
        <h3 className="dl-share__heading">{t("share.who")}</h3>
        <ul className="dl-share__list">
          {item.kind === "object" && (
            <li className="dl-share__line">
              <span>{nameOf(item.value.owner_id)}</span>
              <span>{t("share.owner")}</span>
            </li>
          )}
          {direct.map((grant) => (
            <li key={grant.principal_id} className="dl-share__line">
              <span>{kindOf(grant)}</span>
              <Select
                label={t("share.levelOf", { name: nameOf(grant.principal_id) })}
                value={grant.level}
                options={LEVELS.map((level) => ({ value: level, label: t(levelName(level)) }))}
                onChange={(value) => {
                  if (isLevel(value) && value !== grant.level) {
                    replace(
                      direct.map((found) =>
                        found.principal_id === grant.principal_id
                          ? { ...found, level: value }
                          : found,
                      ),
                      t("share.changed", { name: nameOf(grant.principal_id) }),
                    );
                  }
                }}
              />
              <span className="dl-share__origin">{t("share.direct")}</span>
              <Button
                variant="secondary"
                aria-label={t("share.removeOne", { name: nameOf(grant.principal_id) })}
                onClick={() => {
                  replace(
                    direct.filter((found) => found.principal_id !== grant.principal_id),
                    t("share.removed", { name: nameOf(grant.principal_id) }),
                  );
                }}
              >
                {t("share.remove")}
              </Button>
            </li>
          ))}
          {folders.map((folder, index) => {
            const found = inherited.at(index)?.data;
            const where = `/w/${workspace.id}/f/${folder.id}`;
            if (found === null || found === undefined) {
              return (
                <li key={folder.id} className="dl-share__line">
                  <Link to={where}>{t("share.setOnFolder", { folder: folder.name })}</Link>
                </li>
              );
            }
            return found.items.map((grant) => (
              <li key={`${folder.id}:${grant.principal_id}`} className="dl-share__line">
                <span>{kindOf(grant)}</span>
                <span>{t(levelName(grant.level))}</span>
                <Link to={where} className="dl-share__origin">
                  {t("share.fromFolder", { folder: folder.name })}
                </Link>
              </li>
            ));
          })}
          {!workspace.personal &&
            roles.map((role) => (
              <li key={role} className="dl-share__line">
                <span>{t("share.roleLine", { role: t(roleName(role)) })}</span>
                <span>
                  {/* A viewer's role gives view on published versions only (authorization.md). */}
                  {role === "viewer"
                    ? t("share.levels.viewPublished")
                    : t(levelName(ROLE_LEVEL.get(role) ?? "view"))}
                </span>
                <Link to={`/w/${workspace.id}/settings/members`} className="dl-share__origin">
                  {t("share.fromWorkspace")}
                </Link>
              </li>
            ))}
        </ul>
      </>
    );
  }

  const link = item.kind === "folder" ? `/w/${workspace.id}/f/${item.id}` : item.value.link;
  return (
    <Dialog
      title={t("share.title", { name: item.name })}
      onClose={onClose}
      actions={
        <>
          <Button
            variant="secondary"
            icon="copy"
            onClick={() => {
              void navigator.clipboard
                .writeText(new URL(link, window.location.origin).href)
                .then(() => {
                  setDone(t("share.copied"));
                });
            }}
          >
            {t("share.copy")}
          </Button>
          <Button variant="primary" onClick={onClose}>
            {t("share.done")}
          </Button>
        </>
      }
    >
      <div className="dl-share">{body}</div>
    </Dialog>
  );
}

interface AddGrantProps {
  candidates: { value: string; label: string }[];
  busy: boolean;
  onAdd: (grant: Grant) => void;
}

function AddGrant({ candidates, busy, onAdd }: AddGrantProps) {
  const { t } = useI18n();
  const [chosen, setChosen] = useState<string | null>(null);
  const [level, setLevel] = useState<Level>("view");
  const [tried, setTried] = useState(false);
  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    setTried(true);
    const [type, id] = (chosen ?? "").split(":");
    if ((type === "user" || type === "group") && id !== undefined && id !== "") {
      onAdd({ principal_id: id, principal_type: type, level });
      setChosen(null);
      setTried(false);
    }
  };
  return (
    <form className="dl-share__add" onSubmit={submit}>
      <Select
        label={t("share.add")}
        placeholder={t("share.addPlaceholder")}
        searchable
        value={chosen}
        options={candidates}
        onChange={setChosen}
        message={tried && chosen === null ? t("share.chooseSomeone") : undefined}
      />
      <Select
        label={t("share.level")}
        value={level}
        options={LEVELS.map((found) => ({ value: found, label: t(levelName(found)) }))}
        onChange={(value) => {
          if (isLevel(value)) {
            setLevel(value);
          }
        }}
      />
      <Button variant="secondary" type="submit" loading={busy}>
        {t("share.addAction")}
      </Button>
    </form>
  );
}
