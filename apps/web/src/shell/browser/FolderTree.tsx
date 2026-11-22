// SPDX-License-Identifier: AGPL-3.0-or-later
// The folder tree of a workspace (SCR-SHELL-03, "Left"): the workspace at the top, its folders
// below, each read when it is opened. Folders accept dropped folders; cut and paste moves them
// by keyboard (design-system.md, "Tree / list").
import { Tree, type TreeItem } from "@datalab/ui";
import { useQueries } from "@tanstack/react-query";
import { useState } from "react";

import { api, call } from "../../data/api.js";
import { asItem, type Folder, type Item, keys } from "./catalogue.js";

/** The workspace's own node: the root of its folders. */
export const ROOT = "root";

export interface FolderTreeProps {
  label: string;
  workspace: string;
  workspaceName: string;
  /** The folder shown, or the root. */
  current: string | null;
  onOpen: (folder: string | null) => void;
  onMove?: (items: Item[], into: string | null) => void;
  /** Folders that may not be chosen, for example the ones being moved. */
  excluded?: ReadonlySet<string>;
}

export function FolderTree({
  label,
  workspace,
  workspaceName,
  current,
  onOpen,
  onMove,
  excluded,
}: FolderTreeProps) {
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set([ROOT]));
  const opened = [...expanded];
  const children = useQueries({
    queries: opened.map((id) => {
      const parent = id === ROOT ? null : id;
      return {
        queryKey: keys.folders(workspace, parent),
        queryFn: async () => {
          const found = await call(() =>
            api.GET("/api/v1/folders", {
              params: {
                query: { workspace_id: workspace, parent_id: parent ?? undefined, limit: 500 },
              },
            }),
          );
          return found.items;
        },
      };
    }),
  });
  const byParent = new Map<string, Folder[]>();
  opened.forEach((id, index) => {
    const found = children.at(index)?.data;
    if (found !== undefined) {
      byParent.set(id, found);
    }
  });
  const known = new Map<string, Folder>();
  const build = (parent: string): TreeItem[] =>
    [...(byParent.get(parent) ?? [])]
      .filter((folder) => excluded?.has(folder.id) !== true)
      .sort((a, b) => a.name.localeCompare(b.name))
      .map((folder) => {
        known.set(folder.id, folder);
        return { id: folder.id, label: folder.name, icon: "folder", children: build(folder.id) };
      });
  const items: TreeItem[] = [
    { id: ROOT, label: workspaceName, icon: "folder", children: build(ROOT) },
  ];
  return (
    <Tree
      label={label}
      items={items}
      expanded={expanded}
      onExpandedChange={setExpanded}
      selected={new Set([current ?? ROOT])}
      onSelectedChange={(chosen) => {
        const [first] = chosen;
        if (first !== undefined) {
          onOpen(first === ROOT ? null : first);
        }
      }}
      onMove={
        onMove === undefined
          ? undefined
          : (ids, into) => {
              const moving = ids.flatMap((id) => {
                const folder = known.get(id);
                return folder === undefined ? [] : [asItem.folder(folder)];
              });
              if (moving.length > 0 && into !== null) {
                onMove(moving, into === ROOT ? null : into);
              }
            }
      }
    />
  );
}
