// SPDX-License-Identifier: AGPL-3.0-or-later
// The creation of a workspace (FR-WS-022): a name and a description. The creator becomes its
// administrator and lands in it.
import { Button, Dialog, Input } from "@datalab/ui";
import { useId, useState } from "react";
import { useNavigate } from "react-router";

import { useI18n } from "../../i18n/context.js";
import { ErrorState } from "../states/ErrorState.js";
import { useCreateWorkspace } from "./workspace.js";

export function NewWorkspaceDialog({ onClose }: { onClose: () => void }) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const create = useCreateWorkspace();
  const form = useId();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [tried, setTried] = useState(false);
  const empty = name.trim() === "";
  const submit = () => {
    setTried(true);
    if (empty) {
      return;
    }
    create.mutate(
      { name: name.trim(), description: description.trim() },
      {
        onSuccess: (created) => {
          onClose();
          void navigate(`/w/${created.id}`);
        },
      },
    );
  };
  return (
    <Dialog
      title={t("workspace.create.title")}
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>
            {t("states.cancel")}
          </Button>
          {/* The form's submit button, so that Enter in any field creates. */}
          <Button variant="primary" type="submit" form={form} loading={create.isPending}>
            {t("workspace.create.action")}
          </Button>
        </>
      }
    >
      <form
        id={form}
        className="dl-workspace-create"
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <Input
          label={t("workspace.create.name")}
          value={name}
          maxLength={200}
          onChange={setName}
          message={tried && empty ? t("workspace.create.nameRequired") : undefined}
        />
        <Input
          label={t("workspace.create.description")}
          value={description}
          maxLength={2000}
          onChange={setDescription}
        />
      </form>
      {create.error !== null && (
        <ErrorState inline error={create.error} fallbackTitle={t("workspace.create.failed")} />
      )}
    </Dialog>
  );
}
