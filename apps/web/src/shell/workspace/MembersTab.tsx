// SPDX-License-Identifier: AGPL-3.0-or-later
// The Members tab of the workspace settings (SCR-ADM-01; FR-WS-023): people and groups with their
// role. An administrator adds them with a role, changes a role in place and removes them; the last
// administrator can be neither demoted nor removed, which is said before the server refuses. Others
// see the list only.
import { Button, EmptyState, Input, Select } from "@datalab/ui";
import { type SyntheticEvent, useState } from "react";

import { useI18n } from "../../i18n/context.js";
import type { MessageKey } from "../../i18n/catalogue.js";
import { useMembers } from "../browser/catalogue.js";
import {
  type Member,
  type Role,
  ROLES,
  useDirectory,
  useGroups,
  useMemberChanges,
} from "../sharing/sharing.js";
import { ErrorState } from "../states/ErrorState.js";
import { LoadingState } from "../states/LoadingState.js";

const ROLE_NAMES = new Map<Role, MessageKey>([
  ["viewer", "workspace.members.roles.viewer"],
  ["editor", "workspace.members.roles.editor"],
  ["administrator", "workspace.members.roles.administrator"],
]);
export const roleName = (role: Role): MessageKey =>
  ROLE_NAMES.get(role) ?? "workspace.members.roles.viewer";

function isRole(value: string): value is Role {
  return ROLES.some((role) => role === value);
}

export interface MembersTabProps {
  workspace: string;
  administrator: boolean;
}

export function MembersTab({ workspace, administrator }: MembersTabProps) {
  const { t, language } = useI18n();
  const members = useMembers(workspace);
  const { put, remove } = useMemberChanges(workspace);
  const [filter, setFilter] = useState("");
  const [done, setDone] = useState("");

  if (members.error !== null) {
    return (
      <ErrorState
        error={members.error}
        onRetry={() => {
          void members.refetch();
        }}
      />
    );
  }
  if (members.data === undefined) {
    return <LoadingState />;
  }
  const order = new Intl.Collator(language);
  const sorted = [...members.data].sort((a, b) => order.compare(a.name, b.name));
  const needle = filter.trim().toLocaleLowerCase(language);
  const shown = sorted.filter((member) => member.name.toLocaleLowerCase(language).includes(needle));
  const administrators = members.data.filter((member) => member.role === "administrator");
  // The one case the screen can tell: a single administrator, who is a person. Through groups,
  // the server counts their active members and refuses if none would remain.
  const last =
    administrators.length === 1 && administrators[0]?.principal_type === "user"
      ? administrators[0].principal_id
      : null;
  const failure = put.error ?? remove.error;

  const change = (member: Member, role: Role) => {
    setDone("");
    remove.reset();
    put.mutate(
      { principal: { id: member.principal_id, type: member.principal_type }, role },
      {
        onSuccess: () => {
          setDone(t("workspace.members.changed", { name: member.name, role: t(roleName(role)) }));
        },
      },
    );
  };

  return (
    <div className="dl-workspace-settings__section">
      {administrator && (
        <AddMember
          members={members.data}
          busy={put.isPending}
          onAdd={(principal, role, name) => {
            setDone("");
            remove.reset();
            put.mutate(
              { principal, role },
              {
                onSuccess: () => {
                  setDone(t("workspace.members.added", { name }));
                },
              },
            );
          }}
        />
      )}
      <Input
        label={t("workspace.members.filter")}
        type="search"
        value={filter}
        onChange={setFilter}
      />
      <p role="status" className="dl-workspace-settings__status">
        {done}
      </p>
      {failure !== null && (
        <ErrorState inline error={failure} fallbackTitle={t("workspace.members.failed")} />
      )}
      {last !== null && administrator && <p>{t("workspace.members.lastAdministrator")}</p>}
      {shown.length === 0 ? (
        <EmptyState icon="search" message={t("workspace.members.noMatch")} />
      ) : (
        <table className="dl-workspace-settings__table">
          <caption>{t("workspace.members.caption")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("workspace.members.name")}</th>
              <th scope="col">{t("workspace.members.type")}</th>
              <th scope="col">{t("workspace.members.role")}</th>
              {administrator && <th scope="col">{t("workspace.members.actions")}</th>}
            </tr>
          </thead>
          <tbody>
            {shown.map((member) => {
              const fixed = !administrator || member.principal_id === last;
              return (
                <tr key={member.principal_id}>
                  <td>{member.name}</td>
                  <td>
                    {t(
                      member.principal_type === "user"
                        ? "workspace.members.user"
                        : "workspace.members.group",
                    )}
                  </td>
                  <td>
                    {fixed ? (
                      t(roleName(member.role))
                    ) : (
                      <Select
                        label={t("workspace.members.roleOf", { name: member.name })}
                        value={member.role}
                        options={ROLES.map((role) => ({ value: role, label: t(roleName(role)) }))}
                        onChange={(value) => {
                          if (isRole(value) && value !== member.role) {
                            change(member, value);
                          }
                        }}
                      />
                    )}
                  </td>
                  {administrator && (
                    <td>
                      {member.principal_id !== last && (
                        <Button
                          variant="secondary"
                          loading={remove.isPending && remove.variables === member.principal_id}
                          aria-label={t("workspace.members.removeOne", { name: member.name })}
                          onClick={() => {
                            setDone("");
                            put.reset();
                            remove.mutate(member.principal_id, {
                              onSuccess: () => {
                                setDone(t("workspace.members.removed", { name: member.name }));
                              },
                            });
                          }}
                        >
                          {t("workspace.members.remove")}
                        </Button>
                      )}
                    </td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </div>
  );
}

interface AddMemberProps {
  members: readonly Member[];
  busy: boolean;
  onAdd: (principal: { id: string; type: "user" | "group" }, role: Role, name: string) => void;
}

/** People and groups the caller may know of who are not members yet, and the role to give. */
function AddMember({ members, busy, onAdd }: AddMemberProps) {
  const { t } = useI18n();
  const people = useDirectory();
  const groups = useGroups();
  const [chosen, setChosen] = useState<string | null>(null);
  const [role, setRole] = useState<Role>("viewer");
  const [tried, setTried] = useState(false);
  const present = new Set(members.map((member) => member.principal_id));
  const candidates = [
    ...(people.data ?? [])
      .filter((person) => person.status === "active" && !present.has(person.id))
      .map((person) => ({
        value: `user:${person.id}`,
        label: `${person.display_name} (${person.email})`,
        name: person.display_name,
      })),
    ...(groups.data ?? [])
      .filter((group) => !present.has(group.id))
      .map((group) => ({
        value: `group:${group.id}`,
        label: t("workspace.members.groupOption", { name: group.name }),
        name: group.name,
      })),
  ];
  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    setTried(true);
    const found = candidates.find((candidate) => candidate.value === chosen);
    if (found === undefined) {
      return;
    }
    const [type, id] = found.value.split(":");
    if ((type === "user" || type === "group") && id !== undefined) {
      onAdd({ id, type }, role, found.name);
      setChosen(null);
      setTried(false);
    }
  };
  return (
    <form className="dl-members__add" onSubmit={submit}>
      <Select
        label={t("workspace.members.add")}
        placeholder={t("workspace.members.addPlaceholder")}
        searchable
        value={chosen}
        options={candidates}
        onChange={setChosen}
        message={tried && chosen === null ? t("workspace.members.chooseSomeone") : undefined}
      />
      <Select
        label={t("workspace.members.role")}
        value={role}
        options={ROLES.map((found) => ({ value: found, label: t(roleName(found)) }))}
        onChange={(value) => {
          if (isRole(value)) {
            setRole(value);
          }
        }}
      />
      <Button variant="primary" type="submit" loading={busy}>
        {t("workspace.members.addAction")}
      </Button>
    </form>
  );
}
