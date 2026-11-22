// SPDX-License-Identifier: AGPL-3.0-or-later
// The application shell around every screen (information-architecture.md, "Application shell";
// FR-NAV-008): skip link, top bar, side bar or drawer, banners, content, and the shell's dialogs.
import "./Shell.css";

import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";

import type { Profile } from "../data/profile.js";
import { useI18n } from "../i18n/context.js";
import { HelpPanel } from "./HelpPanel.js";
import { CONTENT_ID, Main } from "./Main.js";
import { PreferencesDialog } from "./PreferencesDialog.js";
import { SearchPalette } from "./search/SearchPalette.js";
import { SideBar } from "./SideBar.js";
import { NewWorkspaceDialog } from "./workspace/NewWorkspaceDialog.js";
import { NetworkError } from "../data/problem.js";
import { ErrorState } from "./states/ErrorState.js";
import { OfflineBanner } from "./states/OfflineBanner.js";
import { SessionDialogs } from "./states/SessionDialogs.js";
import { TopBar } from "./TopBar.js";
import { useNarrow } from "./useNarrow.js";
import { useShortcuts } from "./useShortcuts.js";

const COLLAPSED_KEY = "datalab.sideBar.collapsed";
const SIDE_ID = "dl-side";

function remembered(): boolean {
  try {
    return window.localStorage.getItem(COLLAPSED_KEY) === "true";
  } catch {
    return false;
  }
}

function remember(collapsed: boolean): void {
  try {
    window.localStorage.setItem(COLLAPSED_KEY, String(collapsed));
  } catch {
    // Not kept: the side bar opens expanded next time.
  }
}

export interface LayoutProps {
  profile: Profile;
}

export function Layout({ profile }: LayoutProps) {
  const { t } = useI18n();
  const navigate = useNavigate();
  const narrow = useNarrow();
  const [collapsed, setCollapsed] = useState(remembered);
  const [drawer, setDrawer] = useState(false);
  const [dialog, setDialog] = useState<"help" | "preferences" | "search" | "newWorkspace" | null>(
    null,
  );
  const [failure, setFailure] = useState<unknown>(null);
  const search = useRef<HTMLInputElement>(null);
  const drawerButton = useRef<HTMLButtonElement>(null);
  const side = useRef<HTMLElement>(null);

  const toggle = () => {
    setCollapsed((now) => {
      remember(!now);
      return !now;
    });
  };
  const closeDrawer = (restore: boolean) => {
    setDrawer(false);
    if (restore) {
      drawerButton.current?.focus();
    }
  };

  useShortcuts((id) => {
    if (id === "help") {
      setDialog("help");
    } else if (id === "search") {
      setDialog("search");
    } else if (id === "home") {
      void navigate("/");
    } else if (narrow) {
      setDrawer((now) => !now);
    } else {
      toggle();
    }
  });

  // The drawer: focus moves into it; Escape or a click outside closes it.
  useEffect(() => {
    if (!drawer) {
      return undefined;
    }
    side.current?.querySelector<HTMLElement>("a, button")?.focus();
    const keys = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !event.defaultPrevented) {
        event.preventDefault();
        closeDrawer(true);
      }
    };
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && !(side.current?.contains(event.target) ?? false)) {
        closeDrawer(false);
      }
    };
    document.addEventListener("keydown", keys);
    document.addEventListener("pointerdown", outside);
    return () => {
      document.removeEventListener("keydown", keys);
      document.removeEventListener("pointerdown", outside);
    };
  }, [drawer]);
  useEffect(() => {
    if (!narrow) {
      setDrawer(false);
    }
  }, [narrow]);

  const showSide = !narrow || drawer;
  return (
    <div
      className={[
        "dl-shell",
        narrow ? "dl-shell--narrow" : collapsed ? "dl-shell--collapsed" : "",
      ].join(" ")}
    >
      <a className="dl-skip" href={`#${CONTENT_ID}`}>
        {t("shell.skip")}
      </a>
      <TopBar
        profile={profile}
        searchRef={search}
        onHelp={() => {
          setDialog("help");
        }}
        onPreferences={() => {
          setDialog("preferences");
        }}
        onError={(error: unknown) => {
          // Without an answer, the offline banner already says why.
          setFailure(error instanceof NetworkError ? null : error);
        }}
        {...(narrow
          ? {
              drawer: {
                open: drawer,
                controls: SIDE_ID,
                ref: drawerButton,
                onOpen: () => {
                  setDrawer(true);
                },
              },
            }
          : {})}
      />
      {showSide && (
        <SideBar
          ref={side}
          id={SIDE_ID}
          profile={profile}
          collapsed={!narrow && collapsed}
          onToggle={toggle}
          // The server lets platform administrators create workspaces by default; the client
          // cannot read the setting, so others see no entry (#119).
          onNewWorkspace={
            profile.is_platform_admin
              ? () => {
                  // The drawer's button takes the focus back, for the dialog to return it there.
                  if (narrow) {
                    closeDrawer(true);
                  }
                  setDialog("newWorkspace");
                }
              : undefined
          }
          {...(narrow
            ? {
                onClose: () => {
                  closeDrawer(true);
                },
              }
            : {})}
        />
      )}
      <div className="dl-body">
        <OfflineBanner />
        {failure !== null && (
          <ErrorState inline error={failure} fallbackTitle={t("shell.user.signOutFailed")} />
        )}
        <Main />
      </div>
      {dialog === "help" && (
        <HelpPanel
          onClose={() => {
            setDialog(null);
          }}
        />
      )}
      {dialog === "search" && (
        <SearchPalette
          onClose={() => {
            setDialog(null);
          }}
        />
      )}
      {dialog === "preferences" && (
        <PreferencesDialog
          profile={profile}
          onClose={() => {
            setDialog(null);
          }}
        />
      )}
      {dialog === "newWorkspace" && (
        <NewWorkspaceDialog
          onClose={() => {
            setDialog(null);
          }}
        />
      )}
      <SessionDialogs />
    </div>
  );
}
