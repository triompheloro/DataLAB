// SPDX-License-Identifier: AGPL-3.0-or-later
// The frame every document editor sits in (information-architecture.md, "Editor frame"; NFR-USE-005):
// the same controls in the same places in every editor. The document bar holds the way back, the
// title (click to rename), the save state, the people present and Share; then the banners of the
// document's state, the editor's toolbar with the form/code switch, the main area, the right
// panel and the status bar. History and comments plug into the right panel (WP-M1-22, WP-M7-11);
// publishing into the document bar (WP-M1-22).
import {
  Button,
  IconButton,
  Input,
  Presence,
  SidePanel,
  Tabs,
  type ToastMessage,
  ToastRegion,
} from "@datalab/ui";
import { type ReactNode, type SyntheticEvent, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";

import type { ConnectionState, DocumentStore, Person, Status } from "../../doc/index.js";
import type { MessageKey } from "../../i18n/catalogue.js";
import { useI18n } from "../../i18n/context.js";
import { Banners, type Notify } from "./Banners.js";
import "./Frame.css";
import { useEditorServices } from "./services.js";
import { type EditorObject, may, useFolderPath, useRenameObject } from "./useObject.js";

export interface Panel {
  id: string;
  label: string;
  content: ReactNode;
}

export interface EditorFrameProps {
  object: EditorObject;
  workspace: { id: string; name: string; personal: boolean };
  store: DocumentStore | null;
  status: Status;
  people: readonly Person[];
  /** The editor's own actions, at the left of the toolbar. */
  toolbar?: ReactNode;
  /** The form/code switch slot, at the right of the toolbar. */
  codeSwitch?: ReactNode;
  /** The right panel's tabs: details, history, comments. */
  panels?: readonly Panel[];
  children: ReactNode;
}

const SAVE_KEYS = new Map<ConnectionState, MessageKey>([
  ["connecting", "editor.save.connecting"],
  ["reconnecting", "editor.save.reconnecting"],
  ["offline", "editor.save.offline"],
  ["closed", "editor.save.closed"],
]);

const CONNECTION_KEYS = new Map<ConnectionState, MessageKey>([
  ["connecting", "editor.connection.connecting"],
  ["connected", "editor.connection.connected"],
  ["reconnecting", "editor.connection.reconnecting"],
  ["offline", "editor.connection.offline"],
  ["closed", "editor.connection.closed"],
]);

/** The save state shown in the document bar (FR-COLLAB-006): saved, saving or offline. */
export function saveKey(status: Status): MessageKey {
  if (status.connection === "connected") {
    return status.saved ? "editor.save.saved" : "editor.save.saving";
  }
  return SAVE_KEYS.get(status.connection) ?? "editor.save.closed";
}

function Title({ object, notify }: { object: EditorObject; notify: Notify }) {
  const { t } = useI18n();
  const rename = useRenameObject();
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(object.name);
  const allowed = may(object, "rename");
  const field = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (editing) field.current?.focus();
  }, [editing]);
  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    const wanted = name.trim();
    setEditing(false);
    if (wanted === "" || wanted === object.name) return;
    rename.mutate(
      { object, name: wanted },
      {
        onError: () => {
          notify({ kind: "error", text: t("editor.renameFailed") });
        },
      },
    );
  };
  if (editing) {
    return (
      <form className="dl-frame__rename" onSubmit={submit}>
        <Input
          label={t("editor.name")}
          value={name}
          onChange={setName}
          maxLength={200}
          ref={field}
          onKeyDown={(event) => {
            if (event.key === "Escape") setEditing(false);
          }}
        />
        <Button type="submit">{t("editor.renameSubmit")}</Button>
        <Button
          variant="ghost"
          onClick={() => {
            setEditing(false);
          }}
        >
          {t("editor.renameCancel")}
        </Button>
      </form>
    );
  }
  return (
    <div className="dl-frame__title">
      <h1 className="dl-frame__name">{object.name}</h1>
      {allowed && (
        <IconButton
          icon="rename"
          label={t("editor.rename")}
          onClick={() => {
            setName(object.name);
            setEditing(true);
          }}
        />
      )}
    </div>
  );
}

export function EditorFrame({
  object,
  workspace,
  store,
  status,
  people,
  toolbar,
  codeSwitch,
  panels = [],
  children,
}: EditorFrameProps) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const folder = object.folder_id ?? null;
  const path = useFolderPath(folder);
  const services = useEditorServices();
  const home = folder === null ? `/w/${workspace.id}` : `/w/${workspace.id}/f/${folder}`;
  const [sharing, setSharing] = useState(false);
  const [panelOpen, setPanelOpen] = useState(true);
  const [toasts, setToasts] = useState<ToastMessage[]>([]);
  const notify: Notify = (toast) => {
    setToasts((shown) => [...shown, { ...toast, id: crypto.randomUUID() }]);
  };
  const [tab, setTab] = useState(panels[0]?.id ?? "");
  const go = (address: string) => (event: SyntheticEvent) => {
    event.preventDefault();
    void navigate(address);
  };
  const present = people.map((person) => ({
    id: person.userId,
    name: person.name ?? t("editor.someone"),
  }));
  const shown = panels.find((panel) => panel.id === tab) ?? panels[0];
  return (
    <div className="dl-frame">
      <div role="group" className="dl-frame__bar" aria-label={t("editor.bar")}>
        <nav className="dl-frame__crumbs" aria-label={t("editor.location")}>
          <ol>
            <li>
              <a href={`/w/${workspace.id}`} onClick={go(`/w/${workspace.id}`)}>
                {workspace.name}
              </a>
            </li>
            {(path.data ?? []).map((step) => (
              <li key={step.id}>
                <a
                  href={`/w/${workspace.id}/f/${step.id}`}
                  onClick={go(`/w/${workspace.id}/f/${step.id}`)}
                >
                  {step.name}
                </a>
              </li>
            ))}
            <li>
              <span aria-current="page">{object.name}</span>
            </li>
          </ol>
        </nav>
        <IconButton
          icon="back"
          label={t("editor.back")}
          onClick={() => {
            void navigate(home);
          }}
        />
        <Title key={object.etag} object={object} notify={notify} />
        <span role="status" className="dl-frame__save">
          {t(saveKey(status))}
        </span>
        <div className="dl-frame__actions">
          <Presence
            people={present}
            label={t("editor.people")}
            moreLabel={(count, names) => t("editor.peopleMore", { count, names: names.join(", ") })}
          />
          {services !== null && may(object, "share") && (
            <Button
              variant="secondary"
              icon="share"
              onClick={() => {
                setSharing(true);
              }}
            >
              {t("editor.share")}
            </Button>
          )}
        </div>
      </div>
      <Banners store={store} status={status} notify={notify} />
      <div className="dl-frame__toolbar" role="toolbar" aria-label={t("editor.toolbar")}>
        {toolbar}
        {codeSwitch !== undefined && <div className="dl-frame__toolbar-end">{codeSwitch}</div>}
      </div>
      <div className="dl-frame__body">
        <div className="dl-frame__main">{children}</div>
        {shown !== undefined && (
          <SidePanel
            title={t("editor.panel.label")}
            side="right"
            open={panelOpen}
            onOpenChange={setPanelOpen}
            collapseLabel={t("editor.panel.collapse")}
            expandLabel={t("editor.panel.expand")}
            resizeLabel={t("editor.panel.resize")}
            storageKey="dl-editor-right-panel"
          >
            <Tabs
              label={t("editor.panel.label")}
              variant="panel"
              tabs={panels.map((panel) => ({ id: panel.id, label: panel.label }))}
              selected={shown.id}
              onChange={setTab}
            >
              {shown.content}
            </Tabs>
          </SidePanel>
        )}
      </div>
      <div role="group" className="dl-frame__status" aria-label={t("editor.connection.label")}>
        <span>{t(CONNECTION_KEYS.get(status.connection) ?? "editor.connection.closed")}</span>
      </div>
      <ToastRegion
        label={t("editor.notices")}
        toasts={toasts}
        dismissLabel={t("editor.banner.dismiss")}
        onDismiss={(id) => {
          setToasts((shown) => shown.filter((toast) => toast.id !== id));
        }}
      />
      {sharing && services !== null && (
        <services.Share
          object={object}
          workspace={workspace}
          onClose={() => {
            setSharing(false);
          }}
        />
      )}
    </div>
  );
}
