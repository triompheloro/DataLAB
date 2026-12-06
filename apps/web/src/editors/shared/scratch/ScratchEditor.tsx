// SPDX-License-Identifier: AGPL-3.0-or-later
// The test-only `scratch` document editor (WP-M1-39; #158, decision 20): a title and a list of
// items, built in the editor frame, so that shared editing, presence, undo and offline work are
// proved end to end before a real editor exists. It is bundled only in test builds
// (`DL_TEST_KINDS=scratch`; apps/web/vite.config.ts) and a build check asserts that no other
// build holds it (tools/tests/test_web_build.py).
import type { ExpressionSchema } from "@datalab/core-wasm";
import { Button, Checkbox, IconButton, Input, Skeleton } from "@datalab/ui";
import { type SyntheticEvent, useState } from "react";
import * as Y from "yjs";

import type { DocumentStore, Person } from "../../../doc/index.js";
import { useI18n } from "../../../i18n/context.js";
import type { VersionView } from "../EditorFrame.js";
import { EditorScreen } from "../EditorScreen.js";
import { ExpressionField } from "../ExpressionField.js";
import { useContent } from "../useDocument.js";
import "./Scratch.css";
import { setText } from "./text.js";

/** What the production-absence check looks for in a built bundle. */
export const SCRATCH_MARKER = "datalab-scratch-editor";
const KIND = "scratch";

/** What the formula field checks against: the expression input is exercised end to end here until
 * an editor uses it (WP-M2-08; the text is not part of the document). */
const FORMULA_SCHEMA: ExpressionSchema = {
  datasets: [
    {
      name: "Sales",
      columns: [
        { name: "Amount", type: "number" },
        { name: "Region", type: "text" },
      ],
    },
  ],
};

interface Item {
  readonly id: string;
  readonly text: string;
  readonly done: boolean;
}

interface Content {
  readonly title: string;
  readonly items: readonly Item[];
}

function readContent(store: DocumentStore): Content | null {
  const title = store.read(["title"]);
  const read = store.read(["items"]);
  // A document not yet loaded has no content: the browser has no copy and the server has not
  // answered. Writing into it would make a second `items` that replaces the server's.
  if (read === undefined) return null;
  const items = read as {
    order?: string[];
    items?: Record<string, Partial<Item>>;
  };
  const found = new Map(Object.entries(items.items ?? {}));
  return {
    title: typeof title === "string" ? title : "",
    items: (items.order ?? [])
      .filter((id, at, all) => found.has(id) && all.indexOf(id) === at)
      .map((id) => ({
        id,
        text: found.get(id)?.text ?? "",
        done: found.get(id)?.done === true,
      })),
  };
}

function records(content: Y.Map<unknown>): {
  order: Y.Array<string>;
  items: Y.Map<Y.Map<unknown>>;
} {
  const items = content.get("items") as Y.Map<unknown>;
  return {
    order: items.get("order") as Y.Array<string>,
    items: items.get("items") as Y.Map<Y.Map<unknown>>,
  };
}

function newId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(4));
  return `i_${Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("")}`;
}

/** The person's colour, 1 to 8: presence colours are the design system's data colours. */
function colourOf(person: Person): string {
  return person.color.replace("presence-", "");
}

function selectedItem(person: Person): string | undefined {
  const selection = person.selection as { item?: unknown } | undefined;
  return typeof selection?.item === "string" ? selection.item : undefined;
}

export function ScratchBody({
  store,
  readOnly,
  people,
}: {
  store: DocumentStore;
  readOnly: boolean;
  people: readonly Person[];
}) {
  const { t } = useI18n();
  useContent(store);
  const content = readContent(store);
  const [draft, setDraft] = useState("");
  const [formula, setFormula] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const select = (id: string | null) => {
    setSelected(id);
    store.setPresence({ selection: { kind: "cell", item: id } });
  };
  const add = (event: SyntheticEvent) => {
    event.preventDefault();
    const text = draft.trim();
    if (text === "" || readOnly) return;
    store.endUndoStep();
    store.transact((root) => {
      const { order, items } = records(root);
      const id = newId();
      const record = new Y.Map<unknown>();
      items.set(id, record);
      const body = new Y.Text();
      record.set("text", body);
      body.insert(0, text);
      record.set("done", false);
      record.set("props", new Y.Map());
      order.push([id]);
    });
    store.endUndoStep();
    setDraft("");
  };
  const change = (id: string, edit: (record: Y.Map<unknown>) => void) => {
    store.transact((root) => {
      const record = records(root).items.get(id);
      if (record !== undefined) edit(record);
    });
  };
  const remove = (id: string) => {
    store.endUndoStep();
    store.transact((root) => {
      const { order, items } = records(root);
      items.delete(id);
      const at = order.toArray().indexOf(id);
      if (at >= 0) order.delete(at, 1);
    });
    store.endUndoStep();
    if (selected === id) select(null);
  };
  if (content === null) return <Skeleton shape="block" label={t("editor.loading")} />;
  return (
    <div
      className="dl-scratch"
      data-editor={SCRATCH_MARKER}
      onPointerDown={() => {
        store.activity();
      }}
    >
      <Input
        label={t("editor.scratch.title")}
        value={content.title}
        readOnly={readOnly}
        onChange={(next) => {
          store.transact((root) => {
            setText(root.get("title") as Y.Text, next);
          });
        }}
        onFocus={() => {
          select(null);
        }}
      />
      <ExpressionField
        label={t("editor.scratch.formula")}
        value={formula}
        onChange={setFormula}
        schema={FORMULA_SCHEMA}
        context="row"
        owner="Sales"
        readOnly={readOnly}
      />
      <h2 className="dl-scratch__heading">{t("editor.scratch.items")}</h2>
      {content.items.length === 0 ? (
        <p>{t("editor.scratch.empty")}</p>
      ) : (
        <ul className="dl-scratch__list">
          {content.items.map((item) => {
            const here = people.filter((person) => selectedItem(person) === item.id);
            return (
              <li
                key={item.id}
                className="dl-scratch__item"
                data-selected-by={here.map((person) => person.userId).join(" ") || undefined}
                data-presence={here[0] === undefined ? undefined : colourOf(here[0])}
              >
                <Checkbox
                  label={t("editor.scratch.done", { item: item.text })}
                  checked={item.done}
                  disabled={readOnly}
                  onChange={(next) => {
                    store.endUndoStep();
                    change(item.id, (record) => {
                      record.set("done", next);
                    });
                    store.endUndoStep();
                  }}
                />
                <Input
                  label={t("editor.scratch.text", { item: item.text })}
                  value={item.text}
                  readOnly={readOnly}
                  onChange={(next) => {
                    change(item.id, (record) => {
                      setText(record.get("text") as Y.Text, next);
                    });
                  }}
                  onFocus={() => {
                    select(item.id);
                  }}
                />
                <IconButton
                  icon="delete"
                  label={t("editor.scratch.remove", { item: item.text })}
                  disabled={readOnly}
                  onClick={() => {
                    remove(item.id);
                  }}
                />
                {here.map((person) => (
                  <span key={person.userId} className="dl-scratch__marker">
                    {t("editor.scratch.selectedBy", { name: person.name ?? t("editor.someone") })}
                  </span>
                ))}
              </li>
            );
          })}
        </ul>
      )}
      <form className="dl-scratch__add" onSubmit={add}>
        <Input
          label={t("editor.scratch.newItem")}
          value={draft}
          readOnly={readOnly}
          onChange={setDraft}
        />
        <Button type="submit" icon="new" disabled={readOnly}>
          {t("editor.scratch.add")}
        </Button>
      </form>
    </div>
  );
}

export function ScratchToolbar({ store, readOnly }: { store: DocumentStore; readOnly: boolean }) {
  const { t } = useI18n();
  useContent(store);
  return (
    <>
      <IconButton
        icon="undo"
        label={t("editor.scratch.undo")}
        disabled={readOnly || !store.canUndo()}
        onClick={() => {
          store.undo();
        }}
      />
      <IconButton
        icon="redo"
        label={t("editor.scratch.redo")}
        disabled={readOnly || !store.canRedo()}
        onClick={() => {
          store.redo();
        }}
      />
    </>
  );
}

export function ScratchDetails({ store }: { store: DocumentStore }) {
  const { t } = useI18n();
  useContent(store);
  const count = readContent(store)?.items.length ?? 0;
  return (
    <dl className="dl-scratch__details">
      <dt>{t("editor.scratch.detailsKind")}</dt>
      <dd>{t("editor.scratch.detailsItems", { count })}</dd>
    </dl>
  );
}

interface Materialised {
  content?: { title?: unknown; items?: { id?: unknown; text?: unknown; done?: unknown }[] };
}

/** How the element at `anchor` differs: the diff names the element itself (it moved, was added or
 * removed) or one of its fields (`items/<id>/text`), which also outlines the element. */
export function changeOf(version: VersionView, anchor: string): string | undefined {
  const own = version.changes.get(anchor);
  if (own !== undefined) return own;
  for (const [path] of version.changes) {
    if (path.startsWith(`${anchor}/`)) return "changed";
  }
  return undefined;
}

/** A version of the document, read-only; what differs from the current one is outlined
 * (SCR-SHELL-06). */
export function ScratchVersion({ version }: { version: VersionView }) {
  const { t } = useI18n();
  const content = (version.content as Materialised).content ?? {};
  const title = typeof content.title === "string" ? content.title : "";
  const items = Array.isArray(content.items) ? content.items : [];
  return (
    <div className="dl-scratch" data-editor={SCRATCH_MARKER}>
      <h2 className="dl-scratch__heading" data-change={changeOf(version, "title")}>
        {title}
      </h2>
      {items.length === 0 ? (
        <p>{t("editor.scratch.empty")}</p>
      ) : (
        <ul className="dl-scratch__list">
          {items.map((item) => {
            const id = typeof item.id === "string" ? item.id : "";
            const text = typeof item.text === "string" ? item.text : "";
            return (
              <li
                key={id}
                className="dl-scratch__item"
                data-change={changeOf(version, `items/${id}`)}
              >
                <Checkbox
                  label={t("editor.scratch.done", { item: text })}
                  checked={item.done === true}
                  disabled
                  onChange={() => undefined}
                />
                <span>{text}</span>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

export function ScratchEditor() {
  const { t } = useI18n();
  return (
    <EditorScreen
      kind={KIND}
      renderVersion={(version) => <ScratchVersion version={version} />}
      toolbar={({ store, status }) => <ScratchToolbar store={store} readOnly={status.readOnly} />}
      panels={({ store }) => [
        {
          id: "details",
          label: t("editor.panel.details"),
          content: <ScratchDetails store={store} />,
        },
      ]}
    >
      {({ store, status, people }) => (
        <ScratchBody store={store} readOnly={status.readOnly} people={people} />
      )}
    </EditorScreen>
  );
}
