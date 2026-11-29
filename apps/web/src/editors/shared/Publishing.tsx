// SPDX-License-Identifier: AGPL-3.0-or-later
// The publication controls of the document bar (information-architecture.md, "Editor frame";
// FR-VER-003): the state of the draft (`Draft`, `Published`, `Unpublished changes`), the
// `Publish` button, which lists the problems when the kind's validation refuses, and discarding
// the changes after a confirmation.
import { Button, Dialog, StatusChip } from "@datalab/ui";
import { useState } from "react";

import { ApiError } from "../../data/problem.js";
import { useI18n } from "../../i18n/context.js";
import type { Notify } from "./Banners.js";
import {
  CommandFailed,
  type DraftState,
  type Problem,
  useDiscard,
  usePublish,
} from "./versions.js";

export interface PublishingProps {
  documentId: string;
  state: DraftState | undefined;
  notify: Notify;
}

export function PublishingState({ state }: { state: DraftState | undefined }) {
  const { t } = useI18n();
  if (state === undefined) return null;
  if (state === "draft") return <StatusChip status="draft" label={t("editor.publish.draft")} />;
  if (state === "published") {
    return <StatusChip status="published" label={t("editor.publish.published")} />;
  }
  return <StatusChip status="stale" label={t("editor.publish.unpublished")} />;
}

export function PublishControls({ documentId, state, notify }: PublishingProps) {
  const { t } = useI18n();
  const publish = usePublish(documentId);
  const discard = useDiscard(documentId);
  const [problems, setProblems] = useState<Problem[] | null>(null);
  const [confirming, setConfirming] = useState(false);
  const run = () => {
    publish.mutate(undefined, {
      onSuccess: (done) => {
        if (done.problems.length > 0) {
          setProblems(done.problems);
        } else {
          notify({
            kind: "success",
            text:
              "refreshing" in done && done.refreshing
                ? t("editor.publish.refreshing")
                : t("editor.publish.done"),
          });
        }
      },
      onError: () => {
        notify({ kind: "error", text: t("editor.publish.failed") });
      },
    });
  };
  const confirm = () => {
    setConfirming(false);
    discard.mutate(undefined, {
      onSuccess: () => {
        notify({ kind: "success", text: t("editor.discard.done") });
      },
      onError: (error) => {
        if (error instanceof ApiError && error.problem.status === 404) {
          notify({ kind: "error", text: t("editor.discard.nothing") });
        } else if (error instanceof CommandFailed && error.pending) {
          notify({ kind: "info", text: t("editor.discard.pending") });
        } else {
          notify({ kind: "error", text: t("editor.discard.failed") });
        }
      },
    });
  };
  return (
    <>
      <PublishingState state={state} />
      {state === "unpublished" && (
        <Button
          variant="secondary"
          loading={discard.isPending}
          onClick={() => {
            setConfirming(true);
          }}
        >
          {t("editor.discard.action")}
        </Button>
      )}
      <Button icon="publish" loading={publish.isPending} onClick={run}>
        {t("editor.publish.action")}
      </Button>
      {problems !== null && (
        <Dialog
          title={t("editor.publish.refused")}
          onClose={() => {
            setProblems(null);
          }}
          actions={
            <Button
              onClick={() => {
                setProblems(null);
              }}
            >
              {t("editor.publish.understood")}
            </Button>
          }
        >
          <p>{t("editor.publish.problems")}</p>
          <ul className="dl-publish__problems">
            {problems.map((problem) => (
              <li key={`${problem.path}:${problem.code}`}>
                <code>{problem.path === "" ? "/" : problem.path}</code> — {problem.code}
              </li>
            ))}
          </ul>
        </Dialog>
      )}
      {confirming && (
        <Dialog
          title={t("editor.discard.title")}
          onClose={() => {
            setConfirming(false);
          }}
          actions={
            <>
              <Button
                variant="ghost"
                onClick={() => {
                  setConfirming(false);
                }}
              >
                {t("editor.discard.cancel")}
              </Button>
              <Button variant="danger" onClick={confirm}>
                {t("editor.discard.confirm")}
              </Button>
            </>
          }
        >
          <p>{t("editor.discard.message")}</p>
        </Dialog>
      )}
    </>
  );
}
