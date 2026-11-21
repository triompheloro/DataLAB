// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Card.css";

import { type ReactNode, useId } from "react";

export interface CardProps {
  title?: string;
  /** The heading level of the title in the page's outline. */
  level?: 2 | 3 | 4;
  /** Buttons at the top right, for example a `⋯` menu. */
  actions?: ReactNode;
  children: ReactNode;
}

/** A container for a visual, a cell or a summary (design-system.md, "Card"). */
export function Card({ title, level = 3, actions, children }: CardProps) {
  const id = useId();
  const Heading = `h${String(level)}` as "h2" | "h3" | "h4";
  return (
    <section aria-labelledby={title !== undefined ? id : undefined} className="dl-card">
      {(title !== undefined || actions !== undefined) && (
        <header className="dl-card__header">
          {title !== undefined && (
            <Heading id={id} className="dl-card__title">
              {title}
            </Heading>
          )}
          {actions !== undefined && <div className="dl-card__actions">{actions}</div>}
        </header>
      )}
      <div className="dl-card__body">{children}</div>
    </section>
  );
}
