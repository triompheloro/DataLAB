// SPDX-License-Identifier: AGPL-3.0-or-later
// The Groups section of the platform administration (SCR-ADM-05; FR-WS-020): local groups and
// groups from the identity provider, with their members. An administrator creates, renames and
// deletes a local group and changes its members. A group from the identity provider is changed
// there: its membership is shown, read-only.
import { Button, Dialog, EmptyState, Input, Select } from "@datalab/ui";
import { useId, useState } from "react";

import { useI18n } from "../../i18n/context.js";
import { ErrorState } from "../states/ErrorState.js";
import { LoadingState } from "../states/LoadingState.js";
import { type Group, useGroupChanges, useGroupMembers, useGroups, useUsers } from "./admin.js";

type Open =
  | { kind: "create" }
  | { kind: "rename"; group: Group }
  | { kind: "delete"; group: Group }
  | { kind: "members"; group: Group };

export function GroupsSection() {
  const { t, language } = useI18n();
  const groups = useGroups();
  const [open, setOpen] = useState<Open | null>(null);
  const [done, setDone] = useState("");
  const close = () => {
    setOpen(null);
  };

  if (groups.data === undefined && groups.error !== null) {
    return (
      <ErrorState
        error={groups.error}
        onRetry={() => {
          void groups.refetch();
        }}
      />
    );
  }
  if (groups.data === undefined) {
    return <LoadingState />;
  }
  const order = new Intl.Collator(language);
  const sorted = [...groups.data].sort((a, b) => order.compare(a.name, b.name));

  return (
    <div className="dl-admin__section">
      <div className="dl-admin__bar">
        <p>{t("admin.groups.text")}</p>
        <Button
          variant="primary"
          icon="new"
          onClick={() => {
            setDone("");
            setOpen({ kind: "create" });
          }}
        >
          {t("admin.groups.create")}
        </Button>
      </div>
      <p role="status" className="dl-admin__status">
        {done}
      </p>
      {groups.error !== null && <ErrorState inline error={groups.error} />}
      {sorted.length === 0 ? (
        <EmptyState icon="administration" message={t("admin.groups.none")} />
      ) : (
        <div className="dl-admin__scroll">
          <table className="dl-admin__table">
            <caption>{t("admin.groups.caption")}</caption>
            <thead>
              <tr>
                <th scope="col">{t("admin.groups.name")}</th>
                <th scope="col">{t("admin.groups.origin")}</th>
                <th scope="col">{t("admin.groups.actions")}</th>
              </tr>
            </thead>
            <tbody>
              {sorted.map((group) => (
                <tr key={group.id}>
                  <td>{group.name}</td>
                  <td>
                    {t(group.origin === "local" ? "admin.users.local" : "admin.users.federated")}
                  </td>
                  <td>
                    <div className="dl-admin__actions">
                      <Button
                        variant="secondary"
                        aria-label={t("admin.groups.membersOf", { name: group.name })}
                        onClick={() => {
                          setDone("");
                          setOpen({ kind: "members", group });
                        }}
                      >
                        {t("admin.groups.members")}
                      </Button>
                      {group.origin === "local" && (
                        <>
                          <Button
                            variant="secondary"
                            aria-label={t("admin.groups.renameOne", { name: group.name })}
                            onClick={() => {
                              setDone("");
                              setOpen({ kind: "rename", group });
                            }}
                          >
                            {t("admin.groups.rename")}
                          </Button>
                          <Button
                            variant="secondary"
                            aria-label={t("admin.groups.deleteOne", { name: group.name })}
                            onClick={() => {
                              setDone("");
                              setOpen({ kind: "delete", group });
                            }}
                          >
                            {t("admin.groups.delete")}
                          </Button>
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {open?.kind === "create" && <NameDialog onClose={close} onDone={setDone} />}
      {open?.kind === "rename" && (
        <NameDialog group={open.group} onClose={close} onDone={setDone} />
      )}
      {open?.kind === "delete" && (
        <DeleteDialog group={open.group} onClose={close} onDone={setDone} />
      )}
      {open?.kind === "members" && <MembersDialog group={open.group} onClose={close} />}
    </div>
  );
}

interface NameDialogProps {
  /** The group to rename; none to create one. */
  group?: Group;
  onClose: () => void;
  onDone: (message: string) => void;
}

function NameDialog({ group, onClose, onDone }: NameDialogProps) {
  const { t } = useI18n();
  const { create, rename } = useGroupChanges();
  const change = group === undefined ? create : rename;
  const [name, setName] = useState(group?.name ?? "");
  const [tried, setTried] = useState(false);
  const form = useId();
  const empty = name.trim() === "";
  const submit = () => {
    setTried(true);
    if (empty) {
      return;
    }
    const wanted = name.trim();
    if (group === undefined) {
      create.mutate(wanted, {
        onSuccess: () => {
          onDone(t("admin.groups.created", { name: wanted }));
          onClose();
        },
      });
    } else {
      rename.mutate(
        { id: group.id, name: wanted },
        {
          onSuccess: () => {
            onDone(t("admin.groups.renamed", { name: wanted }));
            onClose();
          },
        },
      );
    }
  };
  return (
    <Dialog
      title={
        group === undefined
          ? t("admin.groups.create")
          : t("admin.groups.renameOne", { name: group.name })
      }
      onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>{t("states.cancel")}</Button>
          {/* The form's submit button, so that Enter in the field saves. */}
          <Button variant="primary" type="submit" form={form} loading={change.isPending}>
            {t(group === undefined ? "admin.groups.createAction" : "admin.groups.renameAction")}
          </Button>
        </>
      }
    >
      <form
        id={form}
        className="dl-admin__form"
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        {change.error !== null && (
          <ErrorState inline error={change.error} fallbackTitle={t("admin.groups.failed")} />
        )}
        <Input
          label={t("admin.groups.name")}
          value={name}
          maxLength={200}
          autoComplete="off"
          onChange={setName}
          message={tried && empty ? t("admin.users.nameRequired") : undefined}
        />
      </form>
    </Dialog>
  );
}

interface DeleteDialogProps {
  group: Group;
  onClose: () => void;
  onDone: (message: string) => void;
}

function DeleteDialog({ group, onClose, onDone }: DeleteDialogProps) {
  const { t } = useI18n();
  const { remove } = useGroupChanges();
  return (
    <Dialog
      title={t("admin.groups.deleteTitle", { name: group.name })}
      onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>{t("states.cancel")}</Button>
          <Button
            variant="danger"
            loading={remove.isPending}
            onClick={() => {
              remove.mutate(group.id, {
                onSuccess: () => {
                  onDone(t("admin.groups.deleted", { name: group.name }));
                  onClose();
                },
              });
            }}
          >
            {t("admin.groups.deleteAction")}
          </Button>
        </>
      }
    >
      <p>{t("admin.groups.deleteConsequences")}</p>
      {remove.error !== null && (
        <ErrorState inline error={remove.error} fallbackTitle={t("admin.groups.failed")} />
      )}
    </Dialog>
  );
}

interface MembersDialogProps {
  group: Group;
  onClose: () => void;
}

/** A group's members; a local group's are added and removed here. */
function MembersDialog({ group, onClose }: MembersDialogProps) {
  const { t, language } = useI18n();
  const members = useGroupMembers(group.id);
  const people = useUsers();
  const { membership } = useGroupChanges();
  const [chosen, setChosen] = useState<string | null>(null);
  const [tried, setTried] = useState(false);
  const [done, setDone] = useState("");
  const local = group.origin === "local";
  const order = new Intl.Collator(language);
  const present = new Set((members.data ?? []).map((member) => member.id));
  const candidates = (people.data ?? [])
    .filter((person) => person.status === "active" && !present.has(person.id))
    .sort((a, b) => order.compare(a.display_name, b.display_name))
    .map((person) => ({ value: person.id, label: `${person.display_name} (${person.email})` }));

  let list;
  if (members.data === undefined && members.error !== null) {
    list = (
      <ErrorState
        inline
        error={members.error}
        onRetry={() => {
          void members.refetch();
        }}
      />
    );
  } else if (members.data === undefined) {
    list = <LoadingState />;
  } else if (members.data.length === 0) {
    list = <p>{t("admin.groups.noMembers")}</p>;
  } else {
    list = (
      <table className="dl-admin__table">
        <caption>{t("admin.groups.membersOf", { name: group.name })}</caption>
        <thead>
          <tr>
            <th scope="col">{t("admin.users.name")}</th>
            <th scope="col">{t("admin.users.email")}</th>
            {local && <th scope="col">{t("admin.groups.actions")}</th>}
          </tr>
        </thead>
        <tbody>
          {[...members.data]
            .sort((a, b) => order.compare(a.display_name, b.display_name))
            .map((member) => (
              <tr key={member.id}>
                <td>{member.display_name}</td>
                <td>{member.email}</td>
                {local && (
                  <td>
                    <Button
                      variant="secondary"
                      aria-label={t("admin.groups.removeOne", { name: member.display_name })}
                      loading={
                        membership.isPending &&
                        !membership.variables.add &&
                        membership.variables.user === member.id
                      }
                      onClick={() => {
                        setDone("");
                        membership.mutate(
                          { group: group.id, user: member.id, add: false },
                          {
                            onSuccess: () => {
                              setDone(t("admin.groups.removed", { name: member.display_name }));
                            },
                          },
                        );
                      }}
                    >
                      {t("admin.groups.remove")}
                    </Button>
                  </td>
                )}
              </tr>
            ))}
        </tbody>
      </table>
    );
  }

  return (
    <Dialog
      title={t("admin.groups.membersOf", { name: group.name })}
      onClose={onClose}
      actions={
        <Button variant="primary" onClick={onClose}>
          {t("admin.done")}
        </Button>
      }
    >
      <div className="dl-admin__form">
        {!local && <p>{t("admin.groups.federated")}</p>}
        {local && (
          <form
            className="dl-admin__bar"
            onSubmit={(event) => {
              event.preventDefault();
              setTried(true);
              const found = (people.data ?? []).find((person) => person.id === chosen);
              if (found === undefined) {
                return;
              }
              setDone("");
              membership.mutate(
                { group: group.id, user: found.id, add: true },
                {
                  onSuccess: () => {
                    setChosen(null);
                    setTried(false);
                    setDone(t("admin.groups.added", { name: found.display_name }));
                  },
                },
              );
            }}
          >
            <Select
              label={t("admin.groups.add")}
              placeholder={t("admin.users.choose")}
              searchable
              value={chosen}
              options={candidates}
              onChange={setChosen}
              message={tried && chosen === null ? t("admin.groups.chooseSomeone") : undefined}
            />
            <Button
              variant="secondary"
              type="submit"
              loading={membership.isPending && membership.variables.add}
            >
              {t("admin.groups.addAction")}
            </Button>
          </form>
        )}
        <p role="status" className="dl-admin__status">
          {done}
        </p>
        {membership.error !== null && (
          <ErrorState inline error={membership.error} fallbackTitle={t("admin.groups.failed")} />
        )}
        {list}
      </div>
    </Dialog>
  );
}
