// SPDX-License-Identifier: AGPL-3.0-or-later
// The API tokens tab of the user settings (SCR-SHELL-09; FR-WS-007): the user's personal tokens,
// their creation with scopes and an expiry, and their revocation. A new token's value is shown
// once, in the dialog that follows its creation; closing it drops the value for good.
import { Button, Checkbox, Dialog, EmptyState, Input, Select } from "@datalab/ui";
import { useState } from "react";

import { useProfile } from "../../data/profile.js";
import { useI18n } from "../../i18n/context.js";
import type { MessageKey } from "../../i18n/catalogue.js";
import { ErrorState } from "../states/ErrorState.js";
import { LoadingState } from "../states/LoadingState.js";
import {
  type Scope,
  SCOPES,
  type Token,
  useCreateToken,
  useRevokeToken,
  useTokens,
} from "./settings.js";

const ANY = "";
/** The expiries offered, in days: the server refuses more than a year. */
const EXPIRIES = [7, 30, 90, 365] as const;
const DAY = 24 * 3600 * 1000;

const SCOPE_NAMES = new Map<Scope, MessageKey>([
  ["read", "settings.tokens.scopes.read"],
  ["write", "settings.tokens.scopes.write"],
  ["run", "settings.tokens.scopes.run"],
  ["admin", "settings.tokens.scopes.admin"],
]);
const scopeName = (scope: Scope): MessageKey =>
  SCOPE_NAMES.get(scope) ?? "settings.tokens.scopes.read";

function CreateDialog({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  const create = useCreateToken();
  const me = useProfile().data;
  const workspaces = me?.workspaces ?? [];
  // The server gives the `admin` scope to platform administrators only.
  const offered = SCOPES.filter((scope) => scope !== "admin" || me?.is_platform_admin === true);
  const [name, setName] = useState("");
  const [scopes, setScopes] = useState<Set<Scope>>(new Set(["read"]));
  const [workspace, setWorkspace] = useState(ANY);
  const [days, setDays] = useState("30");
  const [range, setRange] = useState("");
  const [tried, setTried] = useState(false);
  const [copied, setCopied] = useState(false);
  const created = create.data;

  if (created !== undefined) {
    // A dialog of its own, so that it takes the focus and its title is announced.
    return (
      <Dialog
        key="created"
        title={t("settings.tokens.createdTitle")}
        onClose={onClose}
        actions={
          <Button variant="primary" onClick={onClose}>
            {t("settings.tokens.done")}
          </Button>
        }
      >
        <p>{t("settings.tokens.once")}</p>
        <Input
          label={t("settings.tokens.value")}
          value={created.value}
          readOnly
          onChange={() => undefined}
        />
        <Button
          icon="copy"
          onClick={() => {
            void navigator.clipboard.writeText(created.value).then(() => {
              setCopied(true);
            });
          }}
        >
          {t("settings.tokens.copy")}
        </Button>
        <p role="status">{copied ? t("settings.tokens.copied") : ""}</p>
      </Dialog>
    );
  }

  const nameMessage = tried && name.trim() === "" ? t("settings.tokens.nameRequired") : undefined;
  const scopeMessage = tried && scopes.size === 0 ? t("settings.tokens.scopeRequired") : undefined;
  const submit = () => {
    setTried(true);
    if (name.trim() === "" || scopes.size === 0) {
      return;
    }
    create.mutate({
      name: name.trim(),
      scopes: SCOPES.filter((scope) => scopes.has(scope)),
      workspace_id: workspace === ANY ? null : workspace,
      expires_at: new Date(Date.now() + Number(days) * DAY).toISOString(),
      allowed_range: range.trim() === "" ? null : range.trim(),
    });
  };
  return (
    <Dialog
      key="form"
      title={t("settings.tokens.create")}
      onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>{t("settings.tokens.cancel")}</Button>
          <Button variant="primary" loading={create.isPending} onClick={submit}>
            {t("settings.tokens.createAction")}
          </Button>
        </>
      }
    >
      <form
        className="dl-settings__form"
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        {create.error !== null && (
          <ErrorState inline error={create.error} fallbackTitle={t("settings.tokens.failed")} />
        )}
        <Input
          label={t("settings.tokens.name")}
          value={name}
          maxLength={100}
          onChange={setName}
          {...(nameMessage === undefined ? {} : { message: nameMessage })}
        />
        <fieldset className="dl-settings__scopes">
          <legend>{t("settings.tokens.scopesLabel")}</legend>
          {offered.map((scope) => (
            <Checkbox
              key={scope}
              label={t(scopeName(scope))}
              checked={scopes.has(scope)}
              onChange={(on) => {
                const next = new Set(scopes);
                if (on) {
                  next.add(scope);
                } else {
                  next.delete(scope);
                }
                setScopes(next);
              }}
            />
          ))}
          {scopeMessage !== undefined && <p className="dl-settings__invalid">{scopeMessage}</p>}
        </fieldset>
        <Select
          label={t("settings.tokens.workspace")}
          value={workspace}
          options={[
            { value: ANY, label: t("settings.tokens.anyWorkspace") },
            ...workspaces.map((found) => ({ value: found.id, label: found.name })),
          ]}
          onChange={setWorkspace}
        />
        <Select
          label={t("settings.tokens.expiry")}
          value={days}
          options={EXPIRIES.map((count) => ({
            value: String(count),
            label: t("settings.tokens.days", { count }),
          }))}
          onChange={setDays}
        />
        <Input
          label={t("settings.tokens.range")}
          description={t("settings.tokens.rangeHelp")}
          value={range}
          onChange={setRange}
        />
      </form>
    </Dialog>
  );
}

export function TokensTab() {
  const { t, format } = useI18n();
  const tokens = useTokens();
  const revoke = useRevokeToken();
  const workspaces = useProfile().data?.workspaces ?? [];
  const [creating, setCreating] = useState(false);
  const [revoking, setRevoking] = useState<Token | null>(null);
  const [done, setDone] = useState("");

  let body;
  if (tokens.error !== null) {
    body = (
      <ErrorState
        error={tokens.error}
        onRetry={() => {
          void tokens.refetch();
        }}
      />
    );
  } else if (tokens.data === undefined) {
    body = <LoadingState />;
  } else if (tokens.data.length === 0) {
    body = <EmptyState icon="lock" message={t("settings.tokens.none")} />;
  } else {
    body = (
      <table className="dl-settings__table">
        <caption>{t("settings.tokens.caption")}</caption>
        <thead>
          <tr>
            <th scope="col">{t("settings.tokens.name")}</th>
            <th scope="col">{t("settings.tokens.scopesLabel")}</th>
            <th scope="col">{t("settings.tokens.workspace")}</th>
            <th scope="col">{t("settings.tokens.expires")}</th>
            <th scope="col">{t("settings.tokens.lastUsed")}</th>
            <th scope="col">{t("settings.tokens.actions")}</th>
          </tr>
        </thead>
        <tbody>
          {tokens.data.map((token) => (
            <tr key={token.id}>
              <td>{token.name}</td>
              <td>{token.scopes.map((scope) => t(scopeName(scope))).join(", ")}</td>
              <td>
                {token.workspace_id === null
                  ? t("settings.tokens.anyWorkspace")
                  : (workspaces.find((found) => found.id === token.workspace_id)?.name ??
                    t("settings.tokens.otherWorkspace"))}
              </td>
              <td>{format.date(new Date(token.expires_at))}</td>
              <td>
                {token.last_used_at === null
                  ? t("settings.tokens.neverUsed")
                  : format.date(new Date(token.last_used_at))}
              </td>
              <td>
                <Button
                  variant="secondary"
                  aria-label={t("settings.tokens.revokeOne", { name: token.name })}
                  onClick={() => {
                    revoke.reset();
                    setRevoking(token);
                  }}
                >
                  {t("settings.tokens.revoke")}
                </Button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    );
  }

  return (
    <div className="dl-settings__section">
      <div className="dl-settings__actions">
        <Button
          variant="primary"
          icon="new"
          onClick={() => {
            setDone("");
            setCreating(true);
          }}
        >
          {t("settings.tokens.create")}
        </Button>
      </div>
      <p role="status" className="dl-settings__status">
        {done}
      </p>
      {body}
      {creating && (
        <CreateDialog
          onClose={() => {
            setCreating(false);
          }}
        />
      )}
      {revoking !== null && (
        <Dialog
          title={t("settings.tokens.revokeTitle", { name: revoking.name })}
          onClose={() => {
            setRevoking(null);
          }}
          actions={
            <>
              <Button
                onClick={() => {
                  setRevoking(null);
                }}
              >
                {t("settings.tokens.cancel")}
              </Button>
              <Button
                variant="danger"
                loading={revoke.isPending}
                onClick={() => {
                  const { id, name } = revoking;
                  revoke.mutate(id, {
                    onSuccess: () => {
                      setRevoking(null);
                      setDone(t("settings.tokens.revoked", { name }));
                    },
                  });
                }}
              >
                {t("settings.tokens.revokeAction")}
              </Button>
            </>
          }
        >
          {revoke.error !== null && (
            <ErrorState inline error={revoke.error} fallbackTitle={t("settings.tokens.failed")} />
          )}
          <p>{t("settings.tokens.revokeWarning")}</p>
        </Dialog>
      )}
    </div>
  );
}
