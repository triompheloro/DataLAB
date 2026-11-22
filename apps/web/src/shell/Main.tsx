// SPDX-License-Identifier: AGPL-3.0-or-later
// The content region: the target of the skip link, and where focus goes after each navigation,
// so that a keyboard or screen reader user starts at the new screen (FR-NAV-008). A tab of the
// screen that changed the address keeps the focus: the user is moving through the tabs.
import { useEffect, useRef } from "react";
import { Outlet, useLocation } from "react-router";

export const CONTENT_ID = "dl-content";

export function Main() {
  const main = useRef<HTMLElement>(null);
  const { pathname, search } = useLocation();
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    const active = document.activeElement;
    if (active?.getAttribute("role") === "tab" && main.current?.contains(active) === true) {
      return;
    }
    const heading = main.current?.querySelector<HTMLElement>("h1");
    if (heading !== null && heading !== undefined) {
      heading.tabIndex = -1;
      heading.focus();
    } else {
      main.current?.focus();
    }
  }, [pathname, search]);
  return (
    <main ref={main} id={CONTENT_ID} className="dl-main" tabIndex={-1}>
      <Outlet />
    </main>
  );
}
