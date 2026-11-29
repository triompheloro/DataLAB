// SPDX-License-Identifier: AGPL-3.0-or-later
// The screen of one document editor: loads the catalogue object of the address, opens the
// document on the shared-editing layer and puts the editor in the frame. A document the user may
// not see, or that is gone, looks like an address that does not exist (#85, decision 8).
import { EmptyState, Skeleton } from "@datalab/ui";
import { type ReactNode } from "react";
import { useParams } from "react-router";

import { useProfile } from "../../data/profile.js";
import type { DocumentStore, Person, Status } from "../../doc/index.js";
import { useI18n } from "../../i18n/context.js";
import { EditorFrame, type Panel, type VersionView } from "./EditorFrame.js";
import { usePeople, useDocument, useStatus } from "./useDocument.js";
import { useObject } from "./useObject.js";
import { usePageTitle } from "./usePageTitle.js";

export interface EditorContext {
  readonly store: DocumentStore;
  readonly status: Status;
  readonly people: readonly Person[];
}

export interface EditorScreenProps {
  /** The document kind of the editor, as the document core names it. */
  kind: string;
  /** The editor's own parts, given the open document. */
  toolbar?: (context: EditorContext) => ReactNode;
  panels?: (context: EditorContext) => readonly Panel[];
  /** How a version of the document looks, read-only; see `EditorFrameProps`. */
  renderVersion?: (version: VersionView) => ReactNode;
  children: (context: EditorContext) => ReactNode;
}

/** A document that cannot be shown: gone, not visible, or not openable. */
function Gone({ title, message }: { title: string; message: string }) {
  usePageTitle(title);
  return (
    <section className="dl-state" aria-labelledby="dl-editor-state">
      <h1 id="dl-editor-state" className="dl-state__title">
        {title}
      </h1>
      <EmptyState icon="search" message={message} />
    </section>
  );
}

export function EditorScreen({
  kind,
  toolbar,
  panels,
  renderVersion,
  children,
}: EditorScreenProps) {
  const { t } = useI18n();
  const { id = "", workspace: workspaceId = "" } = useParams();
  const profile = useProfile();
  const object = useObject(id);
  const editable = object.data?.my_permission === "edit" || object.data?.my_permission === "manage";
  // Nothing is opened before the catalogue says what the user may do with the document.
  const opened = useDocument(
    object.data === undefined ? null : id,
    kind,
    editable ? "write" : "read",
  );
  const status = useStatus(opened.store);
  const people = usePeople(opened.store);
  usePageTitle(object.data?.name ?? t("editor.loading"));
  const workspace = profile.data?.workspaces.find((found) => found.id === workspaceId);
  if (object.isError || (object.data !== undefined && object.data.workspace_id !== workspaceId)) {
    return <Gone title={t("editor.notFound.title")} message={t("editor.notFound.message")} />;
  }
  if (object.data === undefined || workspace === undefined) {
    return <Skeleton shape="block" label={t("editor.loading")} />;
  }
  if (opened.failed) {
    return <Gone title={t("editor.failed.title")} message={t("editor.failed.message")} />;
  }
  if (status.reason === "not_found") {
    return <Gone title={t("editor.notFound.title")} message={t("editor.notFound.message")} />;
  }
  const context = opened.store === null ? null : { store: opened.store, status, people };
  return (
    <EditorFrame
      object={object.data}
      workspace={{ id: workspace.id, name: workspace.name, personal: workspace.is_personal }}
      store={opened.store}
      status={status}
      people={people}
      toolbar={context === null ? undefined : toolbar?.(context)}
      panels={context === null ? undefined : panels?.(context)}
      renderVersion={renderVersion}
    >
      {context === null ? (
        <Skeleton shape="block" label={t("editor.loading")} />
      ) : (
        children(context)
      )}
    </EditorFrame>
  );
}
