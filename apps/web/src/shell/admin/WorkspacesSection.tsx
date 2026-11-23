// SPDX-License-Identifier: AGPL-3.0-or-later
// The Workspaces section of the platform administration (SCR-ADM-05; FR-WS-022): who may create
// workspaces, and every workspace with its administrators and number of members. A platform
// administrator sees no workspace's content (NFR-SEC-041); size, activity and quotas come with
// M7.
import { Button, EmptyState, RadioGroup } from "@datalab/ui";
import { useState } from "react";

import type { MessageKey } from "../../i18n/catalogue.js";
import { useI18n } from "../../i18n/context.js";
import { ErrorState } from "../states/ErrorState.js";
import { LoadingState } from "../states/LoadingState.js";
import {
  useAdminWorkspaces,
  usePlatformSettings,
  useWorkspaceCreation,
  type WorkspaceCreation,
} from "./admin.js";

const CHOICES: readonly WorkspaceCreation[] = ["everyone", "platform_admins"];
const CHOICE_NAMES = new Map<WorkspaceCreation, MessageKey>([
  ["everyone", "admin.workspaces.everyone"],
  ["platform_admins", "admin.workspaces.platformAdmins"],
]);
const EFFECTS = new Map<WorkspaceCreation, MessageKey>([
  ["everyone", "admin.workspaces.everyoneEffect"],
  ["platform_admins", "admin.workspaces.platformAdminsEffect"],
]);

function isChoice(value: string): value is WorkspaceCreation {
  return CHOICES.some((choice) => choice === value);
}

export function WorkspacesSection() {
  return (
    <div className="dl-admin__section">
      <CreationSetting />
      <WorkspaceList />
    </div>
  );
}

/** The setting, with the effect of the choice stated before it is saved. */
function CreationSetting() {
  const { t } = useI18n();
  const settings = usePlatformSettings();
  const change = useWorkspaceCreation();
  const [wanted, setWanted] = useState<WorkspaceCreation | null>(null);
  const [done, setDone] = useState("");

  if (settings.data === undefined && settings.error !== null) {
    return (
      <ErrorState
        inline
        error={settings.error}
        onRetry={() => {
          void settings.refetch();
        }}
      />
    );
  }
  if (settings.data === undefined) {
    return <LoadingState />;
  }
  const { etag, workspace_creation: current } = settings.data;
  const shown = wanted ?? current;
  return (
    <form
      className="dl-admin__form"
      onSubmit={(event) => {
        event.preventDefault();
        setDone("");
        change.mutate(
          { value: shown, etag },
          {
            onSuccess: () => {
              setWanted(null);
              setDone(t("admin.workspaces.saved"));
            },
          },
        );
      }}
    >
      <h2>{t("admin.workspaces.creation")}</h2>
      <RadioGroup
        label={t("admin.workspaces.creationLabel")}
        options={CHOICES.map((choice) => ({
          value: choice,
          label: t(CHOICE_NAMES.get(choice) ?? "admin.workspaces.everyone"),
        }))}
        value={shown}
        onChange={(value) => {
          if (isChoice(value)) {
            setDone("");
            change.reset();
            setWanted(value);
          }
        }}
      />
      <p>{t(EFFECTS.get(shown) ?? "admin.workspaces.everyoneEffect")}</p>
      {change.error !== null && (
        <ErrorState inline error={change.error} fallbackTitle={t("admin.workspaces.failed")} />
      )}
      <div className="dl-admin__actions">
        <Button
          variant="primary"
          type="submit"
          loading={change.isPending}
          disabled={shown === current}
        >
          {t("admin.workspaces.save")}
        </Button>
      </div>
      <p role="status" className="dl-admin__status">
        {done}
      </p>
    </form>
  );
}

function WorkspaceList() {
  const { t, language, format } = useI18n();
  const workspaces = useAdminWorkspaces();

  let body;
  if (workspaces.data === undefined && workspaces.error !== null) {
    body = (
      <ErrorState
        inline
        error={workspaces.error}
        onRetry={() => {
          void workspaces.refetch();
        }}
      />
    );
  } else if (workspaces.data === undefined) {
    body = <LoadingState />;
  } else if (workspaces.data.length === 0) {
    body = <EmptyState icon="folder" message={t("admin.workspaces.none")} />;
  } else {
    const order = new Intl.Collator(language);
    const sorted = [...workspaces.data].sort(
      (a, b) => Number(a.is_personal) - Number(b.is_personal) || order.compare(a.name, b.name),
    );
    body = (
      <div className="dl-admin__scroll">
        <table className="dl-admin__table">
          <caption>{t("admin.workspaces.caption")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("admin.workspaces.name")}</th>
              <th scope="col">{t("admin.workspaces.kind")}</th>
              <th scope="col">{t("admin.workspaces.administrators")}</th>
              <th scope="col">{t("admin.workspaces.members")}</th>
            </tr>
          </thead>
          <tbody>
            {sorted.map((workspace) => (
              <tr key={workspace.id}>
                <td>{workspace.name}</td>
                <td>
                  {t(
                    workspace.is_personal ? "admin.workspaces.personal" : "admin.workspaces.shared",
                  )}
                </td>
                <td>
                  {workspace.administrators
                    .map((found) =>
                      found.principal_type === "group"
                        ? t("admin.workspaces.group", { name: found.name })
                        : found.name,
                    )
                    .join(", ")}
                </td>
                <td>{format.number(workspace.member_count)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }
  return (
    <section className="dl-admin__form" aria-labelledby="dl-admin-workspaces">
      <h2 id="dl-admin-workspaces">{t("admin.workspaces.list")}</h2>
      {body}
    </section>
  );
}
