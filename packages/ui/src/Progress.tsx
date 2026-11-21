// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Progress.css";

import { useId } from "react";

import { IconButton } from "./Button.js";
import { classes } from "./classes.js";

export interface ProgressProps {
  /** What is in progress. */
  label: string;
  /** Done so far, out of `max`; without it, the progress is indeterminate. */
  value?: number;
  max?: number;
  /** The progress in words, for example "3 of 10 files". */
  text?: string;
  /** Offered past 10 seconds (design-system.md, "Loading"). */
  onCancel?: () => void;
  cancelLabel?: string;
}

/** A progress bar, determinate when the total is known; with cancel. */
export function Progress({ label, value, max = 100, text, onCancel, cancelLabel }: ProgressProps) {
  const id = useId();
  const known = value !== undefined;
  const share = known ? Math.min(1, Math.max(0, value / max)) : 0;
  return (
    <div className="dl-progress">
      <div className="dl-progress__line">
        <span id={`${id}-label`} className="dl-progress__label">
          {label}
        </span>
        {text !== undefined && <span className="dl-progress__text">{text}</span>}
      </div>
      <div className="dl-progress__line">
        <div
          role="progressbar"
          aria-labelledby={`${id}-label`}
          aria-valuemin={known ? 0 : undefined}
          aria-valuemax={known ? max : undefined}
          aria-valuenow={known ? value : undefined}
          aria-valuetext={text}
          className={classes("dl-progress__track", !known && "dl-progress__track--indeterminate")}
        >
          <div
            className="dl-progress__bar"
            style={known ? { width: `${String(share * 100)}%` } : undefined}
          />
        </div>
        {onCancel !== undefined && cancelLabel !== undefined && (
          <IconButton icon="cancel" label={cancelLabel} onClick={onCancel} />
        )}
      </div>
    </div>
  );
}
