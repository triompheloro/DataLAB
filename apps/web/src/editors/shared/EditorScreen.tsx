// SPDX-License-Identifier: AGPL-3.0-or-later
// The screen of one document editor: loads the catalogue object of the address, opens the
// document on the shared-editing layer and puts the editor in the frame. A document the user may
// not see, or that is gone, looks like an address that does not exist (#85, decision 8).
import { EmptyState, Skeleton } from "@datalab/ui";
import { type ReactNode, useRef } from "react";
import { useParams } from "react-router";

import { ApiError } from "../../data/problem.js";
import { useProfile } from "../../data/profile.js";
import type { DocumentStore, Person, Status } from "../../doc/index.js";
import { useI18n } from "../../i18n/context.js";
import { EditorFrame, type Panel, type VersionView } from "./EditorFrame.js";
import { usePeople, useDocument, useStatus } from "./useDocument.js";
import { useObject } from "./useObject.js";
import { usePublishedContent } from "./versions.js";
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

const READING: Status = Object.freeze({
  connection: "connected",
  access: "read",
  readOnly: true,
  permissionLost: false,
  saved: true,
  reason: null,
  discarded: null,
  storageFailed: false,
  epoch: 0,
});

/** What a viewer sees: the published content, or why there is none. */
function Published({
  content,
  error,
  render,
}: {
  content: unknown;
  error: unknown;
  render: EditorScreenProps["renderVersion"];
}) {
  const { t } = useI18n();
  if (error instanceof ApiError && error.problem.status === 404) {
    return <EmptyState icon="history" message={t("editor.unpublished")} />;
  }
  if (error !== null) return <EmptyState icon="error" message={t("editor.failed.message")} />;
  if (content === undefined) return <Skeleton shape="block" label={t("editor.loading")} />;
  const view = { number: null, content, changes: new Map() };
  return render === undefined ? (
    <pre className="dl-frame__version">{JSON.stringify(content, null, 2)}</pre>
  ) : (
    render(view)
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
  // Viewers do not connect to the sync service: they read the published content (FR-COLLAB-010).
  // The way of reading is chosen once, as the access is: a permission lost later is the store's
  // to report, and the unsent changes stay on screen (#166).
  const chosen = useRef<{ id: string; viewer: boolean } | null>(null);
  if (object.data !== undefined && chosen.current?.id !== id) {
    chosen.current = { id, viewer: !editable };
  }
  const viewer = chosen.current?.id === id && chosen.current.viewer;
  const opened = useDocument(
    object.data === undefined || viewer ? null : id,
    kind,
    editable ? "write" : "read",
  );
  const status = useStatus(opened.store);
  const published = usePublishedContent(id, viewer);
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
  if (viewer) {
    return (
      <EditorFrame
        object={object.data}
        workspace={{ id: workspace.id, name: workspace.name, personal: workspace.is_personal }}
        store={null}
        status={READING}
        people={[]}
      >
        <Published content={published.data} error={published.error} render={renderVersion} />
      </EditorFrame>
    );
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
