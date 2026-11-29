// SPDX-License-Identifier: AGPL-3.0-or-later
// The History panel (SCR-SHELL-06; FR-VER-001, FR-VER-002): the versions grouped by day, each with
// its time, its authors and its name, a `Published` chip on the one viewers read; and, while a
// version is compared with the current document, the list of what differs. The banner above the
// version shown read-only is `VersionBanner`.
import { Banner, Button, EmptyState, Skeleton, StatusChip } from "@datalab/ui";
import { Fragment } from "react";

import { ApiError } from "../../data/problem.js";
import { useI18n } from "../../i18n/context.js";
import type { MessageKey } from "../../i18n/catalogue.js";
import { type Change, useAuthors, useComparison, type Version, useVersions } from "./versions.js";

export interface Viewing {
  readonly number: number;
  readonly at: Date;
  readonly compare: boolean;
}

const CHANGE_KEYS = new Map<Change["change"], MessageKey>([
  ["added", "editor.history.changeAdded"],
  ["removed", "editor.history.changeRemoved"],
  ["changed", "editor.history.changeChanged"],
]);

interface Day {
  readonly label: string;
  readonly versions: Version[];
}

export interface HistoryPanelProps {
  documentId: string;
  viewing: Viewing | null;
  onView: (view: Viewing) => void;
}

export function HistoryPanel({ documentId, viewing, onView }: HistoryPanelProps) {
  const { t, format } = useI18n();
  const versions = useVersions(documentId, true);
  const authors = useAuthors(true);
  const comparison = useComparison(documentId, viewing?.number ?? null, viewing?.compare === true);
  if (versions.isPending) {
    return <Skeleton shape="text" lines={4} label={t("editor.history.loading")} />;
  }
  if (versions.isError) {
    const denied = versions.error instanceof ApiError && versions.error.problem.status === 403;
    return denied ? (
      <EmptyState icon="lock" message={t("editor.history.denied")} />
    ) : (
      <EmptyState
        icon="error"
        message={t("editor.history.failed")}
        action={{
          label: t("editor.history.retry"),
          onClick: () => {
            void versions.refetch();
          },
        }}
      />
    );
  }
  const items = versions.data.pages.flatMap((page) => page.items);
  if (items.length === 0) {
    return <EmptyState icon="history" message={t("editor.history.empty")} />;
  }
  const published = versions.data.pages[0]?.published_number ?? null;
  const days: Day[] = [];
  for (const version of items) {
    const label = format.date(new Date(version.at));
    const last = days.at(-1);
    if (last?.label === label) last.versions.push(version);
    else days.push({ label, versions: [version] });
  }
  const names = authors.data ?? new Map<string, string>();
  return (
    <div className="dl-history">
      {viewing?.compare === true && (
        <section className="dl-history__changes" aria-labelledby="dl-history-changes">
          <h3 id="dl-history-changes" className="dl-history__day">
            {t("editor.history.changes")}
          </h3>
          {comparison.isPending && (
            <Skeleton shape="text" lines={2} label={t("editor.history.comparing")} />
          )}
          {comparison.isError && <p role="alert">{t("editor.history.compareFailed")}</p>}
          {comparison.data?.changes.length === 0 && <p>{t("editor.history.noChanges")}</p>}
          {comparison.data !== undefined && comparison.data.changes.length > 0 && (
            <ul className="dl-history__list">
              {comparison.data.changes.map((change) => (
                <li key={change.path} className="dl-history__change" data-change={change.change}>
                  <code>{change.path}</code>
                  <span>{t(CHANGE_KEYS.get(change.change) ?? "editor.history.changeChanged")}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
      {days.map((day) => (
        <Fragment key={day.label}>
          <h3 className="dl-history__day">{day.label}</h3>
          <ul className="dl-history__list">
            {day.versions.map((version) => {
              const who = version.authors.map(
                (id) => names.get(id) ?? t("editor.history.unknownAuthor"),
              );
              const at = new Date(version.at);
              const selected = viewing?.number === version.number;
              return (
                <li key={version.number}>
                  <button
                    type="button"
                    className="dl-history__version"
                    aria-pressed={selected}
                    onClick={() => {
                      onView({ number: version.number, at, compare: false });
                    }}
                  >
                    <span className="dl-history__time">{format.time(at)}</span>
                    {version.name !== null && (
                      <strong className="dl-history__name">{version.name}</strong>
                    )}
                    <span className="dl-history__authors">
                      {who.length === 0 ? t("editor.history.noAuthor") : who.join(", ")}
                    </span>
                    {version.number === published && (
                      <StatusChip status="published" label={t("editor.history.published")} />
                    )}
                  </button>
                </li>
              );
            })}
          </ul>
        </Fragment>
      ))}
      {versions.hasNextPage && (
        <Button
          variant="secondary"
          loading={versions.isFetchingNextPage}
          onClick={() => {
            void versions.fetchNextPage();
          }}
        >
          {t("editor.history.more")}
        </Button>
      )}
    </div>
  );
}

export interface VersionBannerProps {
  viewing: Viewing;
  busy: boolean;
  onRestore: () => void;
  onCompare: () => void;
  onClose: () => void;
}

/** "Viewing version of 12 March 14:02", with what can be done with it. */
export function VersionBanner({
  viewing,
  busy,
  onRestore,
  onCompare,
  onClose,
}: VersionBannerProps) {
  const { t, format } = useI18n();
  return (
    <Banner
      kind="info"
      action={
        <>
          <Button variant="secondary" loading={busy} onClick={onRestore}>
            {t("editor.history.restore")}
          </Button>
          <Button variant="secondary" aria-pressed={viewing.compare} onClick={onCompare}>
            {viewing.compare ? t("editor.history.compareStop") : t("editor.history.compare")}
          </Button>
          <Button variant="ghost" onClick={onClose}>
            {t("editor.history.close")}
          </Button>
        </>
      }
    >
      {t("editor.history.viewing", { at: format.dateTime(viewing.at) })}
    </Banner>
  );
}
