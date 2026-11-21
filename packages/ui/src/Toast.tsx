// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Toast.css";

import { useEffect } from "react";

import { Button, IconButton } from "./Button.js";
import { classes } from "./classes.js";
import { Icon } from "./Icon.js";
import type { IconName } from "./icons.js";

export interface ToastMessage {
  id: string;
  kind: "info" | "success" | "error";
  text: string;
  /** For example `Undo` (design-system.md, "Toast"). */
  action?: { label: string; onClick: () => void };
}

export interface ToastRegionProps {
  /** The region's name, for example "Notifications". */
  label: string;
  toasts: readonly ToastMessage[];
  onDismiss: (id: string) => void;
  /** The name of each toast's close button. */
  dismissLabel: string;
}

/** How long a toast without action stays (design-system.md, "Toast"). */
export const TOAST_MS = 6000;

const ICONS: Record<ToastMessage["kind"], IconName> = {
  info: "info",
  success: "success",
  error: "error",
};

function Toast({
  toast,
  onDismiss,
  dismissLabel,
}: {
  toast: ToastMessage;
  onDismiss: (id: string) => void;
  dismissLabel: string;
}) {
  // An error, or a toast that holds an action, stays until it is dismissed.
  const stays = toast.kind === "error" || toast.action !== undefined;
  useEffect(() => {
    if (stays) {
      return undefined;
    }
    const timer = window.setTimeout(() => {
      onDismiss(toast.id);
    }, TOAST_MS);
    return () => {
      window.clearTimeout(timer);
    };
  }, [stays, toast.id, onDismiss]);
  return (
    <li className={classes("dl-toast", `dl-toast--${toast.kind}`)}>
      <Icon name={ICONS[toast.kind]} />
      <span className="dl-toast__text">{toast.text}</span>
      {toast.action !== undefined && (
        <Button
          variant="ghost"
          onClick={() => {
            toast.action?.onClick();
            onDismiss(toast.id);
          }}
        >
          {toast.action.label}
        </Button>
      )}
      <IconButton
        icon="close"
        label={dismissLabel}
        onClick={() => {
          onDismiss(toast.id);
        }}
      />
    </li>
  );
}

/** The results of background actions, announced politely; errors are announced at once. */
export function ToastRegion({ label, toasts, onDismiss, dismissLabel }: ToastRegionProps) {
  const errors = toasts.filter((toast) => toast.kind === "error");
  const others = toasts.filter((toast) => toast.kind !== "error");
  return (
    <section aria-label={label} className="dl-toast-region">
      <div role="alert">
        <ul className="dl-toast-region__list">
          {errors.map((toast) => (
            <Toast key={toast.id} toast={toast} onDismiss={onDismiss} dismissLabel={dismissLabel} />
          ))}
        </ul>
      </div>
      <div role="status">
        <ul className="dl-toast-region__list">
          {others.map((toast) => (
            <Toast key={toast.id} toast={toast} onDismiss={onDismiss} dismissLabel={dismissLabel} />
          ))}
        </ul>
      </div>
    </section>
  );
}
