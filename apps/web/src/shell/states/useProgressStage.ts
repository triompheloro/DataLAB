// SPDX-License-Identifier: AGPL-3.0-or-later
// What a waiting screen shows, by how long it has waited (design-system.md, "Interaction rules",
// Loading; NFR-USE-007; #85, decision 10).
import { useEffect, useState } from "react";

/** `none` under 300 ms, `placeholder` (skeleton or spinner) to 1 s, `progress` (with text) after,
 * `cancellable` after 10 s. */
export type ProgressStage = "none" | "placeholder" | "progress" | "cancellable";

export const STAGES: readonly [ProgressStage, number][] = [
  ["placeholder", 300],
  ["progress", 1000],
  ["cancellable", 10_000],
];

export function useProgressStage(): ProgressStage {
  const [stage, setStage] = useState<ProgressStage>("none");
  useEffect(() => {
    const timers = STAGES.map(([next, after]) =>
      setTimeout(() => {
        setStage(next);
      }, after),
    );
    return () => {
      for (const timer of timers) {
        clearTimeout(timer);
      }
    };
  }, []);
  return stage;
}
