// SPDX-License-Identifier: AGPL-3.0-or-later
import { SegmentedControl } from "./SegmentedControl.js";

export type FormCodePosition = "form" | "split" | "code";

export interface FormCodeSwitchProps {
  value: FormCodePosition;
  onChange: (value: FormCodePosition) => void;
  /** The names of the switch and its three positions, in the user's language. */
  labels: { switch: string; form: string; split: string; code: string };
  /** A step written by hand: only `code`; the reason says why the others are off. */
  codeOnly?: { reason: string };
}

const POSITIONS: readonly FormCodePosition[] = ["form", "split", "code"];

/** The three-position switch at the top right of every graphical step or cell
 * (information-architecture.md, "Form / code switch"). */
export function FormCodeSwitch({ value, onChange, labels, codeOnly }: FormCodeSwitchProps) {
  return (
    <SegmentedControl
      label={labels.switch}
      value={codeOnly === undefined ? value : "code"}
      onChange={(next) => {
        const position = POSITIONS.find((each) => each === next);
        if (position !== undefined) {
          onChange(position);
        }
      }}
      options={POSITIONS.map((position) => ({
        value: position,
        label:
          position === "form" ? labels.form : position === "split" ? labels.split : labels.code,
        icon: position === "code" ? "code" : undefined,
        disabled: codeOnly !== undefined && position !== "code",
        reason: codeOnly !== undefined && position !== "code" ? codeOnly.reason : undefined,
      }))}
    />
  );
}
