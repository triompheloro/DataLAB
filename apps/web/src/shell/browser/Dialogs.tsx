// SPDX-License-Identifier: AGPL-3.0-or-later
// The dialogs of the workspace browser: a name (new folder, rename), a place to move to, and the
// confirmation of a folder's deletion, which cannot be undone (design-system.md,
// "Confirmation").
import { Button, Dialog, Input } from "@datalab/ui";
import { useState } from "react";

import { useI18n } from "../../i18n/context.js";
import { ErrorState } from "../states/ErrorState.js";
import { FolderTree } from "./FolderTree.js";

export interface NameDialogProps {
  title: string;
  action: string;
  initial: string;
  busy: boolean;
  error: unknown;
  onSubmit: (name: string) => void;
  onClose: () => void;
}

export function NameDialog({
  title,
  action,
  initial,
  busy,
  error,
  onSubmit,
  onClose,
}: NameDialogProps) {
  const { t } = useI18n();
  const [name, setName] = useState(initial);
  const [tried, setTried] = useState(false);
  const empty = name.trim() === "";
  const submit = () => {
    setTried(true);
    if (!empty) {
      onSubmit(name.trim());
    }
  };
  return (
    <Dialog
      title={title}
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>
            {t("states.cancel")}
          </Button>
          <Button variant="primary" loading={busy} onClick={submit}>
            {action}
          </Button>
        </>
      }
    >
      <form
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <Input
          label={t("browser.name")}
          value={name}
          maxLength={200}
          onChange={setName}
          message={tried && empty ? t("browser.nameRequired") : undefined}
        />
      </form>
      {error !== null && error !== undefined && (
        <ErrorState inline error={error} fallbackTitle={t("browser.failed")} />
      )}
    </Dialog>
  );
}

export interface MoveDialogProps {
  count: number;
  workspace: string;
  workspaceName: string;
  excluded: ReadonlySet<string>;
  busy: boolean;
  error: unknown;
  onMove: (into: string | null) => void;
  onClose: () => void;
}

export function MoveDialog(props: MoveDialogProps) {
  const { t } = useI18n();
  const [into, setInto] = useState<string | null>(null);
  return (
    <Dialog
      title={t("browser.move.title", { count: props.count })}
      onClose={props.onClose}
      actions={
        <>
          <Button variant="secondary" onClick={props.onClose}>
            {t("states.cancel")}
          </Button>
          <Button
            variant="primary"
            loading={props.busy}
            onClick={() => {
              props.onMove(into);
            }}
          >
            {t("browser.move.here")}
          </Button>
        </>
      }
    >
      <FolderTree
        label={t("browser.move.place")}
        workspace={props.workspace}
        workspaceName={props.workspaceName}
        current={into}
        onOpen={setInto}
        excluded={props.excluded}
      />
      {props.error !== null && props.error !== undefined && (
        <ErrorState inline error={props.error} fallbackTitle={t("browser.failed")} />
      )}
    </Dialog>
  );
}

export interface DeleteFolderDialogProps {
  /** The items to delete, folders among them. */
  count: number;
  busy: boolean;
  error: unknown;
  onDelete: () => void;
  onClose: () => void;
}

export function DeleteFolderDialog(props: DeleteFolderDialogProps) {
  const { t } = useI18n();
  return (
    <Dialog
      title={t("browser.deleteFolder.title", { count: props.count })}
      onClose={props.onClose}
      actions={
        <>
          <Button variant="secondary" onClick={props.onClose}>
            {t("states.cancel")}
          </Button>
          <Button variant="danger" loading={props.busy} onClick={props.onDelete}>
            {t("browser.deleteFolder.confirm", { count: props.count })}
          </Button>
        </>
      }
    >
      <p>{t("browser.deleteFolder.message")}</p>
      {props.error !== null && props.error !== undefined && (
        <ErrorState inline error={props.error} fallbackTitle={t("browser.failed")} />
      )}
    </Dialog>
  );
}
