// SPDX-License-Identifier: AGPL-3.0-or-later
// The persistent states of an open document, said in words (design-system.md, "Banner"):
// - offline, with the changes kept (FR-COLLAB-006);
// - read-only, whether by access, by a permission lost during the session or by the size of the
//   unsent changes (#166, decisions 4 and 8): the unsent changes stay available for copy;
// - waiting for the server's copy after a refused change (#168);
// - changes discarded, with the reason (#166, decision 9).
import { Banner, Button, type ToastMessage } from "@datalab/ui";

import type { DocumentStore, Status } from "../../doc/index.js";
import { useI18n } from "../../i18n/context.js";
import type { MessageKey } from "../../i18n/catalogue.js";

const DISCARDED = new Map<NonNullable<Status["discarded"]>, MessageKey>([
  ["rejected", "editor.banner.rejected"],
  ["conflict", "editor.banner.conflict"],
  ["invalid", "editor.banner.invalid"],
]);

/** The unsent changes as text a person can paste elsewhere and keep: the document update, in
 * base64. */
export function unsentAsText(store: DocumentStore): string | null {
  const unsent = store.unsentChanges();
  if (unsent === null) return null;
  let binary = "";
  for (const byte of unsent) binary += String.fromCodePoint(byte);
  return btoa(binary);
}

/** Shows a short message in the frame (a toast). */
export type Notify = (toast: Omit<ToastMessage, "id">) => void;

export interface BannersProps {
  store: DocumentStore | null;
  status: Status;
  notify: Notify;
}

export function Banners({ store, status, notify }: BannersProps) {
  const { t } = useI18n();
  const copy = () => {
    const text = store === null ? null : unsentAsText(store);
    if (text === null) return;
    navigator.clipboard.writeText(text).then(
      () => {
        notify({ kind: "success", text: t("editor.banner.copied") });
      },
      () => {
        notify({ kind: "error", text: t("editor.banner.copyFailed") });
      },
    );
  };
  const keepsUnsent = store?.unsentChanges() != null;
  const copyAction = keepsUnsent ? (
    <Button variant="secondary" icon="copy" onClick={copy}>
      {t("editor.banner.copyUnsent")}
    </Button>
  ) : undefined;
  const discarded = status.discarded === null ? undefined : DISCARDED.get(status.discarded);
  const waiting =
    status.readOnly &&
    status.access === "write" &&
    !status.permissionLost &&
    status.reason === null;
  const viewer = status.readOnly && status.access === "read" && !status.permissionLost;
  return (
    <div className="dl-frame__banners">
      {status.connection === "offline" && (
        <Banner kind="warning">{t("editor.banner.offline")}</Banner>
      )}
      {viewer && <Banner kind="info">{t("editor.banner.viewer")}</Banner>}
      {status.permissionLost && (
        <Banner kind="warning" action={copyAction}>
          {t("editor.banner.permissionLost")}
        </Banner>
      )}
      {status.reason === "too_large" && (
        <Banner kind="warning" action={copyAction}>
          {t("editor.banner.tooLarge")}
        </Banner>
      )}
      {waiting && <Banner kind="info">{t("editor.banner.waiting")}</Banner>}
      {status.reason === "reload_required" && (
        <Banner
          kind="warning"
          action={
            <Button
              variant="secondary"
              icon="refresh"
              onClick={() => {
                window.location.reload();
              }}
            >
              {t("editor.banner.reloadAction")}
            </Button>
          }
        >
          {t("editor.banner.reload")}
        </Banner>
      )}
      {status.storageFailed && <Banner kind="warning">{t("editor.banner.storage")}</Banner>}
      {discarded !== undefined && (
        <Banner
          kind="warning"
          action={
            <Button
              variant="secondary"
              onClick={() => {
                store?.dismissDiscarded();
              }}
            >
              {t("editor.banner.dismiss")}
            </Button>
          }
        >
          {t(discarded)}
        </Banner>
      )}
    </div>
  );
}
