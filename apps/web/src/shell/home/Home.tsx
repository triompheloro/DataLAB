// SPDX-License-Identifier: AGPL-3.0-or-later
// SCR-SHELL-02, the home page (FR-NAV-001): the documents the user opened last and their
// favourites, across workspaces, and what needs their attention. A new user, with neither,
// sees the first-use empty state.
import { Icon } from "@datalab/ui";
import "./Home.css";

import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";

import { api, call } from "../../data/api.js";
import { useProfile } from "../../data/profile.js";
import { useI18n } from "../../i18n/context.js";
import type { MessageKey } from "../../i18n/catalogue.js";
import { type CatalogueObject, keys } from "../browser/catalogue.js";
import { typeOf } from "../browser/types.js";
import { ErrorState } from "../states/ErrorState.js";
import { LoadingState } from "../states/LoadingState.js";
import { usePageTitle } from "../usePageTitle.js";

/** The documents last opened shown on the home page. */
const RECENT = 8;
const PAGE = 500;

function useRecent() {
  return useQuery({
    queryKey: ["catalogue", "recent"],
    queryFn: async () => (await call(() => api.GET("/api/v1/me/recent"))).items,
  });
}

function useFavouriteObjects() {
  return useQuery({
    queryKey: [...keys.favourites, "objects"],
    queryFn: async () => {
      const found: CatalogueObject[] = [];
      let cursor: string | undefined;
      do {
        const answer = await call(() =>
          api.GET("/api/v1/me/favourites", { params: { query: { limit: PAGE, cursor } } }),
        );
        found.push(...answer.items);
        cursor = answer.next_cursor ?? undefined;
      } while (cursor !== undefined);
      return found;
    },
  });
}

function greeting(now: Date): MessageKey {
  const hour = now.getHours();
  if (hour >= 5 && hour < 12) {
    return "home.morning";
  }
  return hour >= 12 && hour < 18 ? "home.afternoon" : "home.evening";
}

export function Home() {
  const { t, format } = useI18n();
  const profile = useProfile().data;
  const recent = useRecent();
  const favourites = useFavouriteObjects();
  usePageTitle(t("shell.home"));
  const now = new Date();
  const workspaceName = (id: string) =>
    profile?.workspaces.find((workspace) => workspace.id === id)?.name ?? "";
  const typeName = (value: CatalogueObject) => {
    const type = typeOf(value.type);
    return type === undefined ? t("search.otherTypes") : t(type.name);
  };

  let body;
  const error = recent.error ?? favourites.error;
  if (error !== null) {
    body = (
      <ErrorState
        error={error}
        onRetry={() => {
          void recent.refetch();
          void favourites.refetch();
        }}
      />
    );
  } else if (recent.data === undefined || favourites.data === undefined) {
    body = <LoadingState />;
  } else if (recent.data.length === 0 && favourites.data.length === 0) {
    // The first-use cards ("Upload a file", "Connect a database", "Explore the sample
    // workspace") appear with the screens they open; none is built yet.
    body = (
      <section className="dl-home__welcome" aria-labelledby="dl-home-welcome">
        <h2 id="dl-home-welcome">{t("home.welcome.title")}</h2>
        <p>{t("home.welcome.text")}</p>
      </section>
    );
  } else {
    body = (
      <>
        <section className="dl-home__recent" aria-labelledby="dl-home-recent">
          <h2 id="dl-home-recent">{t("home.recent")}</h2>
          {recent.data.length === 0 ? (
            <p className="dl-home__none">{t("home.noRecent")}</p>
          ) : (
            <ul className="dl-home__cards">
              {recent.data.slice(0, RECENT).map((value) => {
                const type = typeOf(value.type);
                return (
                  <li key={value.id} className="dl-home__card">
                    {type !== undefined && <Icon name={type.icon} />}
                    <Link className="dl-home__name" to={value.link}>
                      {value.name}
                    </Link>
                    <span className="dl-home__detail">{typeName(value)}</span>
                    <span className="dl-home__detail">
                      {[
                        workspaceName(value.workspace_id),
                        t("search.updated", {
                          when: format.relative(new Date(value.updated_at), now),
                        }),
                      ]
                        .filter((part) => part !== "")
                        .join(" · ")}
                    </span>
                  </li>
                );
              })}
            </ul>
          )}
        </section>
        <div className="dl-home__columns">
          <section aria-labelledby="dl-home-favourites">
            <h2 id="dl-home-favourites">{t("home.favourites")}</h2>
            {favourites.data.length === 0 ? (
              <p className="dl-home__none">{t("home.noFavourites")}</p>
            ) : (
              <ul className="dl-home__list">
                {favourites.data.map((value) => (
                  <li key={value.id}>
                    <Icon name="favourite" />
                    <Link className="dl-home__name" to={value.link}>
                      {value.name}
                    </Link>
                    <span className="dl-home__detail">{typeName(value)}</span>
                  </li>
                ))}
              </ul>
            )}
          </section>
          <section aria-labelledby="dl-home-attention">
            <h2 id="dl-home-attention">{t("home.attention")}</h2>
            <p className="dl-home__none">{t("home.noAttention")}</p>
          </section>
        </div>
      </>
    );
  }

  return (
    <div className="dl-home">
      <h1>{t(greeting(now), { name: profile?.display_name ?? "" })}</h1>
      {body}
    </div>
  );
}
