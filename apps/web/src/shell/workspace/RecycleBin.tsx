// SPDX-License-Identifier: AGPL-3.0-or-later
// The Recycle bin tab of the workspace settings (SCR-ADM-01; FR-VER-004): the deleted objects with
// their deletion date and the days left before they are deleted for good, to restore or to delete
// now. An administrator sees all of them, an editor those they own, a viewer none (#119).
import { Button, Dialog, EmptyState } from "@datalab/ui";
import { useState } from "react";

import type { Workspace } from "../../data/profile.js";
import { useI18n } from "../../i18n/context.js";
import { ErrorState } from "../states/ErrorState.js";
import { LoadingState } from "../states/LoadingState.js";
import { type BinItem, usePurge, useRecycleBin, useRestore } from "./workspace.js";

const DAY = 24 * 60 * 60 * 1000;

export interface RecycleBinProps {
  workspace: string;
  role: Workspace["role"];
}

export function RecycleBin({ workspace, role }: RecycleBinProps) {
  if (role === "viewer") {
    return <NoPermission />;
  }
  return <Bin workspace={workspace} administrator={role === "administrator"} />;
}

function NoPermission() {
  const { t } = useI18n();
  return <EmptyState icon="lock" message={t("workspace.bin.noPermission")} />;
}

function Bin({ workspace, administrator }: { workspace: string; administrator: boolean }) {
  const { t, format } = useI18n();
  const items = useRecycleBin(workspace);
  const restore = useRestore(workspace);
  const purge = usePurge(workspace);
  const [done, setDone] = useState("");
  const [purging, setPurging] = useState<BinItem | null>(null);
  const now = Date.now();

  if (items.error !== null) {
    return (
      <ErrorState
        error={items.error}
        onRetry={() => {
          void items.refetch();
        }}
      />
    );
  }
  if (items.data === undefined) {
    return <LoadingState />;
  }
  const failure = restore.error ?? (purging === null ? purge.error : null);
  return (
    <div className="dl-workspace-settings__section">
      <p>{t(administrator ? "workspace.bin.intro" : "workspace.bin.introOwn")}</p>
      <p role="status" className="dl-workspace-settings__status">
        {done}
      </p>
      {failure !== null && (
        <ErrorState inline error={failure} fallbackTitle={t("workspace.bin.failed")} />
      )}
      {items.data.length === 0 ? (
        <EmptyState icon="delete" message={t("workspace.bin.empty")} />
      ) : (
        <table className="dl-workspace-settings__table">
          <caption>{t("workspace.bin.caption")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("workspace.bin.name")}</th>
              <th scope="col">{t("workspace.bin.deleted")}</th>
              <th scope="col">{t("workspace.bin.daysLeft")}</th>
              <th scope="col">{t("workspace.bin.actions")}</th>
            </tr>
          </thead>
          <tbody>
            {items.data.map((item) => {
              const days = Math.max(0, Math.ceil((Date.parse(item.purge_at) - now) / DAY));
              return (
                <tr key={item.id}>
                  <td>{item.name}</td>
                  <td>{format.date(new Date(item.deleted_at))}</td>
                  <td>{t("workspace.bin.days", { count: days })}</td>
                  <td className="dl-workspace-settings__actions">
                    <Button
                      variant="secondary"
                      loading={restore.isPending && restore.variables === item.id}
                      aria-label={t("workspace.bin.restoreOne", { name: item.name })}
                      onClick={() => {
                        setDone("");
                        purge.reset();
                        restore.mutate(item.id, {
                          onSuccess: () => {
                            setDone(t("workspace.bin.restored", { name: item.name }));
                          },
                        });
                      }}
                    >
                      {t("workspace.bin.restore")}
                    </Button>
                    <Button
                      variant="secondary"
                      aria-label={t("workspace.bin.purgeOne", { name: item.name })}
                      onClick={() => {
                        setDone("");
                        restore.reset();
                        purge.reset();
                        setPurging(item);
                      }}
                    >
                      {t("workspace.bin.purge")}
                    </Button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {purging !== null && (
        <Dialog
          title={t("workspace.bin.purgeTitle", { name: purging.name })}
          onClose={() => {
            setPurging(null);
          }}
          actions={
            <>
              <Button
                variant="secondary"
                onClick={() => {
                  setPurging(null);
                }}
              >
                {t("states.cancel")}
              </Button>
              <Button
                variant="danger"
                loading={purge.isPending}
                onClick={() => {
                  const { name } = purging;
                  purge.mutate(purging.id, {
                    onSuccess: () => {
                      setPurging(null);
                      setDone(t("workspace.bin.purged", { name }));
                    },
                  });
                }}
              >
                {t("workspace.bin.purgeConfirm")}
              </Button>
            </>
          }
        >
          <p>{t("workspace.bin.purgeMessage")}</p>
          {purge.error !== null && (
            <ErrorState inline error={purge.error} fallbackTitle={t("workspace.bin.failed")} />
          )}
        </Dialog>
      )}
    </div>
  );
}
