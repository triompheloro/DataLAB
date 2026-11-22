// SPDX-License-Identifier: AGPL-3.0-or-later
// SCR-SHELL-04, the full results page of search (FR-NAV-003): every match of the query, filtered
// by type, workspace, owner and tag. The workspace filter is the server's; the others narrow the
// matches it returned. Matches on column names come with WP-M2-17.
import { Button, EmptyState, Icon, Input, Select } from "@datalab/ui";
import "./Search.css";

import { useState } from "react";
import { Link, useSearchParams } from "react-router";

import { useProfile } from "../../data/profile.js";
import { useI18n } from "../../i18n/context.js";
import { typeOf, TYPES } from "../browser/types.js";
import { ErrorState } from "../states/ErrorState.js";
import { LoadingState } from "../states/LoadingState.js";
import { usePageTitle } from "../usePageTitle.js";
import { useFolderNames, useOwnerNames, useSearch } from "./search.js";

const ANY = "";
const NO_FILTER = { type: ANY, owner: ANY, tag: ANY };

/** A new query, from the top bar, the palette or the history, starts a new page: its field
 * shows that query and no filter of the previous one applies. */
export function SearchResults() {
  const [params] = useSearchParams();
  const q = params.get("q") ?? "";
  return <ResultsPage key={q} q={q} />;
}

function ResultsPage({ q }: { q: string }) {
  const { t, format } = useI18n();
  const [params, setParams] = useSearchParams();
  const workspace = params.get("workspace") ?? ANY;
  const [draft, setDraft] = useState(q);
  const [filter, setFilter] = useState(NO_FILTER);
  const workspaces = useProfile().data?.workspaces ?? [];
  const search = useSearch(q, workspace === ANY ? null : workspace);
  const found = search.data ?? [];
  const folders = useFolderNames(
    found.flatMap((value) => (value.folder_id === null ? [] : [value.folder_id])),
  );
  const owners = useOwnerNames(found.map((value) => value.workspace_id));
  usePageTitle(t("search.title"));

  const go = (change: { q?: string; workspace?: string }) => {
    const next = { q, workspace, ...change };
    const wanted = new URLSearchParams();
    for (const [name, value] of Object.entries(next)) {
      if (value !== ANY) {
        wanted.set(name, value);
      }
    }
    setParams(wanted);
    setFilter(NO_FILTER);
  };
  const ownerName = (id: string) => owners.get(id) ?? t("browser.unknownOwner");
  const shown = found.filter(
    (value) =>
      (filter.type === ANY || value.type === filter.type) &&
      (filter.owner === ANY || value.owner_id === filter.owner) &&
      (filter.tag === ANY || value.tags.includes(filter.tag)),
  );
  const filtered = Object.values(filter).some((value) => value !== ANY) || workspace !== ANY;
  const now = new Date();

  let body;
  if (q.trim() === "") {
    body = <EmptyState icon="search" message={t("search.prompt")} />;
  } else if (search.error !== null) {
    body = (
      <ErrorState
        error={search.error}
        onRetry={() => {
          void search.refetch();
        }}
      />
    );
  } else if (search.data === undefined) {
    body = <LoadingState />;
  } else if (shown.length === 0) {
    body = filtered ? (
      <EmptyState
        icon="filter"
        message={t("search.noFilterMatch")}
        action={{
          label: t("browser.filter.clear"),
          onClick: () => {
            go({ workspace: ANY });
          },
        }}
      />
    ) : (
      <EmptyState icon="search" message={t("search.nothing", { query: q.trim() })} />
    );
  } else {
    body = (
      <ul className="dl-results" aria-label={t("search.results")}>
        {shown.map((value) => {
          const type = typeOf(value.type);
          const place = [
            workspaces.find((found) => found.id === value.workspace_id)?.name,
            value.folder_id === null ? undefined : folders.get(value.folder_id),
          ]
            .filter((part) => part !== undefined)
            .join(" › ");
          return (
            <li key={value.id} className="dl-results__item">
              {type !== undefined && <Icon name={type.icon} />}
              <div className="dl-results__main">
                <Link className="dl-results__name" to={value.link}>
                  {value.name}
                </Link>
                {value.description !== "" && (
                  <p className="dl-results__description">{value.description}</p>
                )}
                <p className="dl-results__detail">
                  {[
                    type === undefined ? t("search.otherTypes") : t(type.name),
                    place,
                    ownerName(value.owner_id),
                    t("search.updated", { when: format.relative(new Date(value.updated_at), now) }),
                  ]
                    .filter((part) => part !== "")
                    .join(" · ")}
                </p>
              </div>
            </li>
          );
        })}
      </ul>
    );
  }

  const ownerIds = [...new Set(found.map((value) => value.owner_id))];
  const tags = [...new Set(found.flatMap((value) => value.tags))].sort();
  return (
    <div className="dl-search">
      <h1>{t("search.title")}</h1>
      <form
        role="search"
        className="dl-search__query"
        onSubmit={(event) => {
          event.preventDefault();
          go({ q: draft.trim() });
        }}
      >
        <Input type="search" label={t("search.label")} value={draft} onChange={setDraft} />
        <Button type="submit" variant="secondary">
          {t("search.submit")}
        </Button>
      </form>
      {q.trim() !== "" && (
        <div className="dl-search__filters">
          <Select
            label={t("browser.filter.type")}
            value={filter.type}
            options={[
              { value: ANY, label: t("browser.filter.allTypes") },
              ...TYPES.map((type) => ({ value: type.type, label: t(type.name), icon: type.icon })),
            ]}
            onChange={(type) => {
              setFilter({ ...filter, type });
            }}
          />
          <Select
            label={t("search.workspace")}
            value={workspace}
            options={[
              { value: ANY, label: t("search.allWorkspaces") },
              ...workspaces.map((found) => ({ value: found.id, label: found.name })),
            ]}
            onChange={(chosen) => {
              go({ workspace: chosen });
            }}
          />
          <Select
            label={t("browser.filter.owner")}
            value={filter.owner}
            options={[
              { value: ANY, label: t("browser.filter.anyone") },
              ...ownerIds.map((id) => ({ value: id, label: ownerName(id) })),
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
        </div>
      )}
      {search.data !== undefined && q.trim() !== "" && (
        <p role="status" className="dl-search__count">
          {t("search.count", { count: shown.length })}
        </p>
      )}
      {body}
    </div>
  );
}
