// SPDX-License-Identifier: AGPL-3.0-or-later
// The Users section of the platform administration (SCR-ADM-05; FR-WS-020, -021): every user with
// their origin, groups, last sign-in and status. An administrator invites a user and is shown
// their temporary password once; deactivates one after reading what it ends; reactivates one; and
// gives every object of one to another active user. Deleting a user comes with the privacy work
// package (#132).
import { Button, Dialog, EmptyState, Input, Select } from "@datalab/ui";
import { useId, useState } from "react";

import { useI18n } from "../../i18n/context.js";
import { ErrorState } from "../states/ErrorState.js";
import { LoadingState } from "../states/LoadingState.js";
import { type DirectoryUser, useInvite, useReassign, useStatusChange, useUsers } from "./admin.js";

/** The shape the server accepts; it decides the rest. */
const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/u;

export function UsersSection() {
  const { t, format, language } = useI18n();
  const users = useUsers();
  const status = useStatusChange();
  const [filter, setFilter] = useState("");
  const [done, setDone] = useState("");
  const [inviting, setInviting] = useState(false);
  const [deactivating, setDeactivating] = useState<DirectoryUser | null>(null);
  const [reassigning, setReassigning] = useState<DirectoryUser | null>(null);

  // Once listed, a failed refresh is said inline: an open dialog, and a password shown once,
  // stay where they are.
  if (users.data === undefined && users.error !== null) {
    return (
      <ErrorState
        error={users.error}
        onRetry={() => {
          void users.refetch();
        }}
      />
    );
  }
  if (users.data === undefined) {
    return <LoadingState />;
  }
  const order = new Intl.Collator(language);
  const needle = filter.trim().toLocaleLowerCase(language);
  const shown = [...users.data]
    .sort((a, b) => order.compare(a.display_name, b.display_name))
    .filter((user) =>
      `${user.display_name} ${user.email}`.toLocaleLowerCase(language).includes(needle),
    );
  const reactivate = (user: DirectoryUser) => {
    setDone("");
    status.mutate(
      { id: user.id, active: true },
      {
        onSuccess: () => {
          setDone(t("admin.users.reactivated", { name: user.display_name }));
        },
      },
    );
  };

  return (
    <div className="dl-admin__section">
      <div className="dl-admin__bar">
        <Input label={t("admin.users.filter")} type="search" value={filter} onChange={setFilter} />
        <Button
          variant="primary"
          icon="new"
          onClick={() => {
            setDone("");
            setInviting(true);
          }}
        >
          {t("admin.users.invite")}
        </Button>
      </div>
      <p role="status" className="dl-admin__status">
        {done}
      </p>
      {users.error !== null && (
        <ErrorState
          inline
          error={users.error}
          onRetry={() => {
            void users.refetch();
          }}
        />
      )}
      {deactivating === null && status.error !== null && (
        <ErrorState inline error={status.error} fallbackTitle={t("admin.users.statusFailed")} />
      )}
      {shown.length === 0 ? (
        <EmptyState icon="search" message={t("admin.users.noMatch")} />
      ) : (
        <div className="dl-admin__scroll">
          <table className="dl-admin__table">
            <caption>{t("admin.users.caption")}</caption>
            <thead>
              <tr>
                <th scope="col">{t("admin.users.name")}</th>
                <th scope="col">{t("admin.users.email")}</th>
                <th scope="col">{t("admin.users.origin")}</th>
                <th scope="col">{t("admin.users.groups")}</th>
                <th scope="col">{t("admin.users.lastSignIn")}</th>
                <th scope="col">{t("admin.users.status")}</th>
                <th scope="col">{t("admin.users.actions")}</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((user) => {
                const details = user.administration;
                const groups = details?.groups.map((group) => group.name) ?? [];
                const active = user.status === "active";
                return (
                  <tr key={user.id}>
                    <td>{user.display_name}</td>
                    <td>{user.email}</td>
                    <td>
                      {details !== null &&
                        t(
                          details.origin === "local"
                            ? "admin.users.local"
                            : "admin.users.federated",
                        )}
                    </td>
                    <td>{groups.length === 0 ? t("admin.users.noGroups") : groups.join(", ")}</td>
                    <td>
                      {details?.last_sign_in_at == null
                        ? t("admin.users.never")
                        : format.dateTime(new Date(details.last_sign_in_at))}
                    </td>
                    <td>{t(active ? "admin.users.active" : "admin.users.deactivated")}</td>
                    <td>
                      <div className="dl-admin__actions">
                        {active ? (
                          <Button
                            variant="secondary"
                            aria-label={t("admin.users.deactivateOne", { name: user.display_name })}
                            onClick={() => {
                              setDone("");
                              status.reset();
                              setDeactivating(user);
                            }}
                          >
                            {t("admin.users.deactivate")}
                          </Button>
                        ) : (
                          <Button
                            variant="secondary"
                            loading={status.isPending && status.variables.id === user.id}
                            aria-label={t("admin.users.reactivateOne", { name: user.display_name })}
                            onClick={() => {
                              reactivate(user);
                            }}
                          >
                            {t("admin.users.reactivate")}
                          </Button>
                        )}
                        <Button
                          variant="secondary"
                          aria-label={t("admin.users.reassignOne", { name: user.display_name })}
                          onClick={() => {
                            setDone("");
                            setReassigning(user);
                          }}
                        >
                          {t("admin.users.reassign")}
                        </Button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {inviting && (
        <InviteDialog
          onClose={() => {
            setInviting(false);
          }}
          onInvited={(name) => {
            setDone(t("admin.users.invited", { name }));
          }}
        />
      )}
      {deactivating !== null && (
        <Dialog
          title={t("admin.users.deactivateTitle", { name: deactivating.display_name })}
          onClose={() => {
            status.reset();
            setDeactivating(null);
          }}
          actions={
            <>
              <Button
                onClick={() => {
                  status.reset();
                  setDeactivating(null);
                }}
              >
                {t("states.cancel")}
              </Button>
              <Button
                variant="danger"
                loading={status.isPending}
                onClick={() => {
                  const { id, display_name: name } = deactivating;
                  status.mutate(
                    { id, active: false },
                    {
                      onSuccess: () => {
                        setDeactivating(null);
                        setDone(t("admin.users.deactivatedOne", { name }));
                      },
                    },
                  );
                }}
              >
                {t("admin.users.deactivate")}
              </Button>
            </>
          }
        >
          <p>{t("admin.users.deactivateConsequences")}</p>
          {status.error !== null && (
            <ErrorState inline error={status.error} fallbackTitle={t("admin.users.statusFailed")} />
          )}
        </Dialog>
      )}
      {reassigning !== null && (
        <ReassignDialog
          user={reassigning}
          users={users.data}
          onClose={() => {
            setReassigning(null);
          }}
          onDone={setDone}
        />
      )}
    </div>
  );
}

interface InviteDialogProps {
  onClose: () => void;
  onInvited: (name: string) => void;
}

/** The new account's email and name; then, once, its temporary password. */
function InviteDialog({ onClose, onInvited }: InviteDialogProps) {
  const { t } = useI18n();
  const invite = useInvite();
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [tried, setTried] = useState(false);
  const [copied, setCopied] = useState(false);
  const form = useId();
  const created = invite.data;

  if (created !== undefined) {
    // A dialog of its own, so that it takes the focus and its title is announced.
    return (
      <Dialog
        key="created"
        title={t("admin.users.invitedTitle", { name: created.user.display_name })}
        onClose={onClose}
        actions={
          <Button variant="primary" onClick={onClose}>
            {t("admin.done")}
          </Button>
        }
      >
        <p>{t("admin.users.passwordOnce")}</p>
        <Input
          label={t("admin.users.password")}
          value={created.temporary_password}
          readOnly
          onChange={() => undefined}
        />
        <Button
          icon="copy"
          onClick={() => {
            void navigator.clipboard.writeText(created.temporary_password).then(() => {
              setCopied(true);
            });
          }}
        >
          {t("admin.users.copyPassword")}
        </Button>
        <p role="status">{copied ? t("admin.users.passwordCopied") : ""}</p>
      </Dialog>
    );
  }

  const emailMessage =
    tried && !EMAIL.test(email.trim()) ? t("admin.users.emailRequired") : undefined;
  const nameMessage = tried && name.trim() === "" ? t("admin.users.nameRequired") : undefined;
  const submit = () => {
    setTried(true);
    if (!EMAIL.test(email.trim()) || name.trim() === "") {
      return;
    }
    invite.mutate(
      { email: email.trim(), display_name: name.trim() },
      {
        onSuccess: (answer) => {
          onInvited(answer.user.display_name);
        },
      },
    );
  };
  return (
    <Dialog
      key="form"
      title={t("admin.users.invite")}
      onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>{t("states.cancel")}</Button>
          {/* The form's submit button, so that Enter in either field invites. */}
          <Button variant="primary" type="submit" form={form} loading={invite.isPending}>
            {t("admin.users.inviteAction")}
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
        {invite.error !== null && (
          <ErrorState inline error={invite.error} fallbackTitle={t("admin.users.inviteFailed")} />
        )}
        <Input
          label={t("admin.users.email")}
          value={email}
          maxLength={254}
          autoComplete="off"
          onChange={setEmail}
          message={emailMessage}
        />
        <Input
          label={t("admin.users.name")}
          value={name}
          maxLength={200}
          autoComplete="off"
          onChange={setName}
          message={nameMessage}
        />
      </form>
    </Dialog>
  );
}

interface ReassignDialogProps {
  user: DirectoryUser;
  users: readonly DirectoryUser[];
  onClose: () => void;
  onDone: (message: string) => void;
}

/** Every object of `user` to another active user, who must belong to each workspace concerned. */
function ReassignDialog({ user, users, onClose, onDone }: ReassignDialogProps) {
  const { t, language } = useI18n();
  const reassign = useReassign();
  const [owner, setOwner] = useState<string | null>(null);
  const [tried, setTried] = useState(false);
  const order = new Intl.Collator(language);
  const candidates = users
    .filter((found) => found.status === "active" && found.id !== user.id)
    .sort((a, b) => order.compare(a.display_name, b.display_name))
    .map((found) => ({ value: found.id, label: `${found.display_name} (${found.email})` }));
  const submit = () => {
    setTried(true);
    const chosen = users.find((found) => found.id === owner);
    if (chosen === undefined) {
      return;
    }
    reassign.mutate(
      { id: user.id, owner: chosen.id },
      {
        onSuccess: (answer) => {
          onDone(
            t("admin.users.reassigned", {
              count: answer.count,
              name: user.display_name,
              owner: chosen.display_name,
            }),
          );
          onClose();
        },
      },
    );
  };
  return (
    <Dialog
      title={t("admin.users.reassignTitle", { name: user.display_name })}
      onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>{t("states.cancel")}</Button>
          <Button variant="primary" loading={reassign.isPending} onClick={submit}>
            {t("admin.users.reassignAction")}
          </Button>
        </>
      }
    >
      <div className="dl-admin__form">
        <p>{t("admin.users.reassignText", { name: user.display_name })}</p>
        {reassign.error !== null && (
          <ErrorState
            inline
            error={reassign.error}
            fallbackTitle={t("admin.users.reassignFailed")}
          />
        )}
        <Select
          label={t("admin.users.newOwner")}
          placeholder={t("admin.users.choose")}
          searchable
          value={owner}
          options={candidates}
          onChange={setOwner}
          message={tried && owner === null ? t("admin.users.ownerRequired") : undefined}
        />
      </div>
    </Dialog>
  );
}
