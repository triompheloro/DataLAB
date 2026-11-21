// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ReactNode } from "react";

import type { Theme } from "../src/tokens.js";
import { Code } from "./Code.js";
import { Controls } from "./Controls.js";
import { Editing } from "./Editing.js";
import { Feedback } from "./Feedback.js";
import { Foundations } from "./Foundations.js";
import { Overlays } from "./Overlays.js";

export const PAGES = [
  { name: "foundations", title: "Foundations", render: () => <Foundations /> },
  { name: "controls", title: "Controls", render: () => <Controls /> },
  { name: "overlays", title: "Overlays", render: () => <Overlays /> },
  { name: "feedback", title: "Feedback", render: () => <Feedback /> },
  { name: "editing", title: "Editing", render: () => <Editing /> },
  { name: "code", title: "Code", render: () => <Code /> },
] as const;

export type PageName = (typeof PAGES)[number]["name"];

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="gallery__section" aria-label={title}>
      <h2>{title}</h2>
      {children}
    </section>
  );
}

export function Gallery({ page, theme }: { page: PageName; theme: Theme }) {
  const current = PAGES.find((each) => each.name === page) ?? PAGES[0];
  const other = theme === "light" ? "dark" : "light";
  return (
    <div className="gallery">
      <nav className="gallery__nav" aria-label="Gallery pages">
        <strong>Design system</strong>
        <ul>
          {PAGES.map((each) => (
            <li key={each.name}>
              <a
                href={`?page=${each.name}&theme=${theme}`}
                aria-current={each.name === page ? "page" : undefined}
              >
                {each.title}
              </a>
            </li>
          ))}
        </ul>
        <a href={`?page=${page}&theme=${other}`}>
          {other === "dark" ? "Dark theme" : "Light theme"}
        </a>
      </nav>
      <main className="gallery__main">
        <h1>
          {current.title} — {theme === "light" ? "light" : "dark"} theme
        </h1>
        {current.render()}
      </main>
    </div>
  );
}
