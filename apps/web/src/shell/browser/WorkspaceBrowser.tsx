// SPDX-License-Identifier: AGPL-3.0-or-later
// SCR-SHELL-03, the workspace browser (FR-NAV-002, -004, -005): the folder tree on the left, the
// items of the folder on the right, with filters, sorting, two views, a row menu, a bulk bar, and
// the changes of other users as they happen (realtime.md, "Watching").
import {
  Button,
  EmptyState,
  IconButton,
  type MenuEntry,
  MenuButton,
  SegmentedControl,
  Select,
  ToastRegion,
  type ToastMessage,
  Input,
} from "@datalab/ui";
import "./Browser.css";

import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router";

import { connectEvents } from "../../data/events.js";
import { ApiError, isNotFound } from "../../data/problem.js";
import { useProfile } from "../../data/profile.js";
import { useI18n } from "../../i18n/context.js";
import { useCommands } from "../commands.js";
import { ErrorState } from "../states/ErrorState.js";
import { LoadingState } from "../states/LoadingState.js";
import { NotFound } from "../states/NotFound.js";
import { usePageTitle } from "../usePageTitle.js";
import {
  asItem,
  type Item,
  may,
  useChanges,
  useFavourites,
  useFolders,
  useMembers,
  useObjects,
  usePath,
} from "./catalogue.js";
import { DetailsPanel } from "./DetailsPanel.js";
import { ShareDialog } from "../sharing/ShareDialog.js";
import { DeleteFolderDialog, MoveDialog, NameDialog } from "./Dialogs.js";
import { FolderTree, ROOT } from "./FolderTree.js";
import { DRAG_TYPE, ItemView, type Sort } from "./ItemView.js";
import { TYPES } from "./types.js";

type Dialog =
  | { kind: "newFolder" }
  | { kind: "rename"; item: Item }
  | { kind: "move"; items: Item[] }
  | { kind: "delete"; items: Item[] }
  | { kind: "share"; item: Item }
  | null;

const ANY = "";

function compare(sort: Sort, owner: (id: string) => string) {
  const value = (item: Item): string => {
    if (sort.by === "type") {
      return item.kind === "folder" ? "" : item.value.type;
    }
    if (sort.by === "owner") {
      return item.kind === "folder" ? "" : owner(item.value.owner_id);
    }
    if (sort.by === "updated") {
      return item.kind === "folder" ? "" : item.value.updated_at;
    }
    return item.name;
  };
  return (a: Item, b: Item) => {
    // Folders first, whatever the order (the usual file browser habit).
    if (a.kind !== b.kind) {
      return a.kind === "folder" ? -1 : 1;
    }
    const order = value(a).localeCompare(value(b)) || a.name.localeCompare(b.name);
    return sort.ascending ? order : -order;
  };
}

export function WorkspaceBrowser() {
  const { t } = useI18n();
  const navigate = useNavigate();
  const params = useParams();
  const workspaceId = params.workspace ?? "";
  const folderId = params.folder ?? null;
  const profile = useProfile();
  const workspace = profile.data?.workspaces.find((found) => found.id === workspaceId);
  const folders = useFolders(workspaceId, folderId);
  const objects = useObjects(workspaceId, folderId);
  const path = usePath(folderId);
  const favourites = useFavourites();
  const members = useMembers(workspaceId);
  const changes = useChanges();

  const [filter, setFilter] = useState({ name: "", type: ANY, owner: ANY, tag: ANY });
  const [sort, setSort] = useState<Sort>({ by: "name", ascending: true });
  const [view, setView] = useState<"list" | "grid">("list");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [dialog, setDialog] = useState<Dialog>(null);
  const [details, setDetails] = useState<string | null>(null);
  const [toasts, setToasts] = useState<ToastMessage[]>([]);

  const here = path.data?.at(-1);
  const title = folderId === null ? (workspace?.name ?? "") : (here?.name ?? "");
  usePageTitle(title);

  // Another user's change in this folder, or to what the user may see, reloads it.
  const { reload } = changes;
  useEffect(() => {
    const reloadAll = () => {
      void reload();
    };
    return connectEvents(
      { workspace_id: [workspaceId], object_id: folderId === null ? [] : [folderId] },
      { "object.changed": reloadAll, "permission.changed": reloadAll, system: reloadAll },
    );
  }, [workspaceId, folderId, reload]);
  useEffect(() => {
    setSelected(new Set());
    setDetails(null);
  }, [workspaceId, folderId]);
  // design-system.md, "Selection": Escape clears it, when no dialog or menu has it.
  useEffect(() => {
    const clear = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !event.defaultPrevented && dialog === null) {
        setSelected(new Set());
      }
    };
    document.addEventListener("keydown", clear);
    return () => {
      document.removeEventListener("keydown", clear);
    };
  }, [dialog]);

  const notify = (toast: Omit<ToastMessage, "id">) => {
    setToasts((shown) => [...shown, { ...toast, id: crypto.randomUUID() }]);
  };
  const failed = (error: unknown) => {
    const title = error instanceof ApiError ? error.problem.title : undefined;
    notify({ kind: "error", text: title ?? t("browser.failed") });
  };

  // Creating needs edit on the place: the workspace at its root, the folder inside one.
  const creates =
    folderId === null
      ? workspace?.role === "editor" || workspace?.role === "administrator"
      : here?.my_permission === "edit" || here?.my_permission === "manage";
  const { reset } = changes.createFolder;
  // The palette offers what the New menu offers (SCR-SHELL-04).
  useCommands(
    useMemo(
      () =>
        creates
          ? [
              {
                id: "browser.newFolder",
                label: t("browser.newFolder"),
                icon: "new" as const,
                run: () => {
                  reset();
                  setDialog({ kind: "newFolder" });
                },
              },
            ]
          : [],
      [creates, t, reset],
    ),
  );

  if (folders.error !== null || objects.error !== null || path.error !== null) {
    const error = folders.error ?? objects.error ?? path.error;
    if (isNotFound(error)) {
      return <NotFound />;
    }
    return (
      <ErrorState
        error={error}
        onRetry={() => {
          void reload();
        }}
      />
    );
  }
  if (workspace === undefined || folders.data === undefined || objects.data === undefined) {
    return <LoadingState />;
  }

  const names = new Map((members.data ?? []).map((member) => [member.principal_id, member.name]));
  const ownerName = (id: string) => names.get(id) ?? t("browser.unknownOwner");
  const everything = [...folders.data.map(asItem.folder), ...objects.data.map(asItem.object)];
  const tags = [...new Set(objects.data.flatMap((value) => value.tags))].sort();
  const shown = everything
    .filter((item) => {
      if (!item.name.toLowerCase().includes(filter.name.trim().toLowerCase())) {
        return false;
      }
      const object = item.kind === "object" ? item.value : null;
      if (
        filter.type !== ANY &&
        (filter.type === "folder" ? object !== null : object?.type !== filter.type)
      ) {
        return false;
      }
      if (filter.owner !== ANY && object?.owner_id !== filter.owner) {
        return false;
      }
      return filter.tag === ANY || object?.tags.includes(filter.tag) === true;
    })
    .sort(compare(sort, ownerName));
  const filtered = Object.values(filter).some((value) => value !== ANY);
  const chosen = shown.filter((item) => selected.has(item.id));
  const link = (item: Item) =>
    item.kind === "folder" ? `/w/${workspaceId}/f/${item.id}` : item.value.link;
  const detailed = objects.data.find((value) => value.id === details);

  const menu = (item: Item): MenuEntry[] => {
    const entries: MenuEntry[] = [{ id: "open", label: t("browser.menu.open") }];
    if (may(item, "rename")) {
      entries.push({ id: "rename", label: t("browser.menu.rename"), icon: "rename" });
    }
    if (may(item, "move")) {
      entries.push({ id: "move", label: t("browser.menu.move"), icon: "move" });
    }
    if (may(item, "share")) {
      entries.push({ id: "share", label: t("browser.menu.share"), icon: "share" });
    }
    if (item.kind === "object") {
      const on = favourites.data?.has(item.id) === true;
      entries.push(
        {
          id: on ? "unfavourite" : "favourite",
          label: t(on ? "browser.menu.unfavourite" : "browser.menu.favourite"),
          icon: "favourite",
        },
        { id: "details", label: t("browser.menu.details"), icon: "info" },
      );
    }
    if (may(item, "delete")) {
      entries.push(
        { separator: true, id: "deleting" },
        { id: "delete", label: t("browser.menu.delete"), icon: "delete", danger: true },
      );
    }
    return entries;
  };

  const remove = (items: Item[]) => {
    if (items.some((item) => item.kind === "folder")) {
      setDialog({ kind: "delete", items });
      return;
    }
    changes.remove.mutate(items, {
      onSuccess: () => {
        setSelected(new Set());
        const ids = items.map((item) => item.id);
        notify({
          kind: "success",
          text: t("browser.deleted", { count: items.length }),
          action: {
            label: t("browser.undo"),
            onClick: () => {
              changes.restore.mutate(ids, { onError: failed });
            },
          },
        });
      },
      onError: failed,
    });
  };
  const move = (items: Item[], into: string | null) => {
    changes.move.mutate(
      { items, into },
      {
        onSuccess: () => {
          setDialog(null);
          setSelected(new Set());
          notify({ kind: "success", text: t("browser.moved", { count: items.length }) });
        },
        onError: (error) => {
          if (dialog === null) {
            failed(error);
          }
        },
      },
    );
  };
  const act = (item: Item, action: string) => {
    if (action === "open") {
      void navigate(link(item));
    } else if (action === "rename") {
      changes.rename.reset();
      setDialog({ kind: "rename", item });
    } else if (action === "move") {
      changes.move.reset();
      setDialog({ kind: "move", items: [item] });
    } else if (action === "favourite" || action === "unfavourite") {
      changes.favourite.mutate({ id: item.id, on: action === "favourite" }, { onError: failed });
    } else if (action === "share") {
      setDialog({ kind: "share", item });
    } else if (action === "details") {
      setDetails(item.id);
    } else if (action === "delete") {
      remove([item]);
    }
  };
  const byId = new Map(everything.map((item) => [item.id, item]));

  const newMenu = creates
    ? [{ id: "folder", label: t("browser.types.folder"), icon: "folder" as const }]
    : [];
  const openNew = () => {
    reset();
    setDialog({ kind: "newFolder" });
  };

  return (
    <div className="dl-browser">
      <header className="dl-browser__header">
        <nav aria-label={t("browser.breadcrumb")}>
          <ol className="dl-browser__crumbs">
            <li>
              <a
                href={`/w/${workspaceId}`}
                aria-current={folderId === null ? "page" : undefined}
                onClick={(event) => {
                  event.preventDefault();
                  void navigate(`/w/${workspaceId}`);
                }}
              >
                {workspace.name}
              </a>
            </li>
            {(path.data ?? []).map((step) => (
              <li key={step.id}>
                <a
                  href={`/w/${workspaceId}/f/${step.id}`}
                  aria-current={step.id === folderId ? "page" : undefined}
                  onClick={(event) => {
                    event.preventDefault();
                    void navigate(`/w/${workspaceId}/f/${step.id}`);
                  }}
                >
                  {step.name}
                </a>
              </li>
            ))}
          </ol>
        </nav>
        <h1 className="dl-browser__title">{title}</h1>
        {newMenu.length > 0 && (
          <MenuButton
            label={t("browser.new")}
            icon="new"
            variant="primary"
            items={newMenu}
            onSelect={openNew}
          />
        )}
        {workspace.role === "administrator" && (
          <IconButton
            variant="ghost"
            icon="settings"
            label={t("workspace.settings.open")}
            onClick={() => {
              void navigate(`/w/${workspaceId}/settings/members`);
            }}
          />
        )}
      </header>
      <div className="dl-browser__filters" role="search" aria-label={t("browser.filters")}>
        <Input
          label={t("browser.filter.name")}
          type="search"
          value={filter.name}
          onChange={(name) => {
            setFilter({ ...filter, name });
          }}
        />
        <Select
          label={t("browser.filter.type")}
          value={filter.type}
          options={[
            { value: ANY, label: t("browser.filter.allTypes") },
            { value: "folder", label: t("browser.types.folder"), icon: "folder" },
            ...TYPES.map((type) => ({ value: type.type, label: t(type.name), icon: type.icon })),
          ]}
          onChange={(type) => {
            setFilter({ ...filter, type });
          }}
        />
        <Select
          label={t("browser.filter.owner")}
          value={filter.owner}
          options={[
            { value: ANY, label: t("browser.filter.anyone") },
            ...(members.data ?? [])
              .filter((member) => member.principal_type === "user")
              .map((member) => ({ value: member.principal_id, label: member.name })),
          ]}
          onChange={(owner) => {
            setFilter({ ...filter, owner });
          }}
        />
        <Select
          label={t("browser.filter.tag")}
          value={filter.tag}
          options={[
            { value: ANY, label: t("browser.filter.anyTag") },
            ...tags.map((tag) => ({ value: tag, label: tag })),
          ]}
          onChange={(tag) => {
            setFilter({ ...filter, tag });
          }}
        />
        <SegmentedControl
          label={t("browser.view.label")}
          value={view}
          options={[
            { value: "list", label: t("browser.view.list"), icon: "menu" },
            { value: "grid", label: t("browser.view.grid"), icon: "grid" },
          ]}
          onChange={(chosenView) => {
            setView(chosenView === "grid" ? "grid" : "list");
          }}
        />
      </div>
      <div className="dl-browser__body">
        <aside
          className="dl-browser__tree"
          aria-label={t("browser.folders")}
          // Items of the list dropped on a folder of the tree (SCR-SHELL-03, "Folders accept
          // drops"); before the tree's own handling, which moves only its own folders.
          onDragOverCapture={(event) => {
            if (event.dataTransfer.types.includes(DRAG_TYPE)) {
              event.preventDefault();
            }
          }}
          onDropCapture={(event) => {
            const ids = event.dataTransfer.getData(DRAG_TYPE);
            const into = (event.target as Element).closest("[data-id]")?.getAttribute("data-id");
            if (ids === "" || into === null || into === undefined) {
              return;
            }
            event.preventDefault();
            event.stopPropagation();
            const place = into === ROOT ? null : into;
            const items = (JSON.parse(ids) as string[]).flatMap((id) => {
              const item = byId.get(id);
              return item !== undefined && id !== place && may(item, "move") ? [item] : [];
            });
            if (items.length > 0) {
              move(items, place);
            }
          }}
        >
          <FolderTree
            label={t("browser.folders")}
            workspace={workspaceId}
            workspaceName={workspace.name}
            current={folderId}
            onOpen={(folder) => {
              void navigate(
                folder === null ? `/w/${workspaceId}` : `/w/${workspaceId}/f/${folder}`,
              );
            }}
            onMove={(items, into) => {
              move(
                items.filter((item) => may(item, "move")),
                into,
              );
            }}
          />
        </aside>
        <section className="dl-browser__content" aria-label={t("browser.content")}>
          {chosen.length > 0 && (
            <div className="dl-browser__bulk" role="toolbar" aria-label={t("browser.bulk.label")}>
              <span>{t("browser.bulk.selected", { count: chosen.length })}</span>
              {chosen.every((item) => may(item, "move")) && (
                <Button
                  variant="secondary"
                  icon="move"
                  onClick={() => {
                    changes.move.reset();
                    setDialog({ kind: "move", items: chosen });
                  }}
                >
                  {t("browser.menu.move")}
                </Button>
              )}
              {chosen.every((item) => may(item, "delete")) && (
                <Button
                  variant="secondary"
                  icon="delete"
                  onClick={() => {
                    remove(chosen);
                  }}
                >
                  {t("browser.menu.delete")}
                </Button>
              )}
              <Button
                variant="ghost"
                onClick={() => {
                  setSelected(new Set());
                }}
              >
                {t("browser.bulk.clear")}
              </Button>
            </div>
          )}
          {everything.length === 0 ? (
            <EmptyState
              icon="folder"
              message={t("browser.empty")}
              action={
                creates
                  ? { label: t("browser.newFolder"), icon: "new", onClick: openNew }
                  : undefined
              }
            />
          ) : shown.length === 0 ? (
            <EmptyState
              icon="filter"
              message={t("browser.noMatch")}
              action={{
                label: t("browser.filter.clear"),
                onClick: () => {
                  setFilter({ name: "", type: ANY, owner: ANY, tag: ANY });
                },
              }}
            />
          ) : (
            <ItemView
              items={shown}
              view={view}
              sort={sort}
              onSort={setSort}
              selected={selected}
              onSelect={setSelected}
              favourites={favourites.data ?? new Set()}
              ownerName={ownerName}
              link={link}
              menu={menu}
              onAction={act}
              onDrop={(ids, into) => {
                const items = ids.flatMap((id) => {
                  const item = byId.get(id);
                  return item !== undefined && may(item, "move") ? [item] : [];
                });
                if (items.length > 0) {
                  move(items, into);
                }
              }}
            />
          )}
          <p className="dl-browser__count" aria-live="polite">
            {filtered
              ? t("browser.countFiltered", { count: shown.length, total: everything.length })
              : t("browser.count", { count: everything.length })}
          </p>
        </section>
        {detailed !== undefined && (
          <DetailsPanel
            value={detailed}
            ownerName={ownerName(detailed.owner_id)}
            onClose={() => {
              setDetails(null);
            }}
          />
        )}
      </div>
      {dialog?.kind === "newFolder" && (
        <NameDialog
          title={t("browser.newFolder")}
          action={t("browser.create")}
          initial=""
          busy={changes.createFolder.isPending}
          error={changes.createFolder.error}
          onClose={() => {
            setDialog(null);
          }}
          onSubmit={(name) => {
            changes.createFolder.mutate(
              { workspace: workspaceId, parent: folderId, name },
              {
                onSuccess: () => {
                  setDialog(null);
                },
              },
            );
          }}
        />
      )}
      {dialog?.kind === "rename" && (
        <NameDialog
          title={t("browser.renameTitle", { name: dialog.item.name })}
          action={t("browser.menu.rename")}
          initial={dialog.item.name}
          busy={changes.rename.isPending}
          error={changes.rename.error}
          onClose={() => {
            setDialog(null);
          }}
          onSubmit={(name) => {
            changes.rename.mutate(
              { item: dialog.item, name },
              {
                onSuccess: () => {
                  setDialog(null);
                },
              },
            );
          }}
        />
      )}
      {dialog?.kind === "move" && (
        <MoveDialog
          count={dialog.items.length}
          workspace={workspaceId}
          workspaceName={workspace.name}
          excluded={
            new Set(dialog.items.filter((item) => item.kind === "folder").map((item) => item.id))
          }
          busy={changes.move.isPending}
          error={changes.move.error}
          onClose={() => {
            setDialog(null);
          }}
          onMove={(into) => {
            move(dialog.items, into);
          }}
        />
      )}
      {dialog?.kind === "share" && (
        <ShareDialog
          item={dialog.item}
          workspace={{ id: workspaceId, name: workspace.name, personal: workspace.is_personal }}
          onClose={() => {
            setDialog(null);
          }}
        />
      )}
      {dialog?.kind === "delete" && (
        <DeleteFolderDialog
          count={dialog.items.length}
          busy={changes.remove.isPending}
          error={changes.remove.error}
          onClose={() => {
            setDialog(null);
          }}
          onDelete={() => {
            changes.remove.mutate(dialog.items, {
              onSuccess: () => {
                setDialog(null);
                setSelected(new Set());
                notify({
                  kind: "success",
                  text: t("browser.deletedForGood", { count: dialog.items.length }),
                });
              },
            });
          }}
        />
      )}
      <ToastRegion
        label={t("browser.toasts")}
        toasts={toasts}
        dismissLabel={t("browser.dismiss")}
        onDismiss={(id) => {
          setToasts((shown_) => shown_.filter((toast) => toast.id !== id));
        }}
      />
    </div>
  );
}
