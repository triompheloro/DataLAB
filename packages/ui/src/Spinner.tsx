// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Spinner.css";

export interface SpinnerProps {
  /** What is loading, for assistive technology; without one, the spinner is decorative. */
  label?: string;
}

/** An indeterminate activity indicator; still when the user prefers reduced motion. */
export function Spinner({ label }: SpinnerProps) {
  return label === undefined ? (
    <span className="dl-spinner" aria-hidden="true" />
  ) : (
    <span className="dl-spinner" role="status" aria-label={label} />
  );
}
