// SPDX-License-Identifier: AGPL-3.0-or-later
// axe-core on a rendered tree: the automatic WCAG 2.2 AA rules (test-strategy.md, "Accessibility
// and translation tests"). Colour contrast is computed from the tokens instead (contrast.ts):
// jsdom does not lay out or paint.
import axeCore from "axe-core";

const RULES = { "color-contrast": { enabled: false } };

/** The violations of `node`, as rule identifiers and the elements they concern. */
export async function axe(node: Element): Promise<string[]> {
  const result = await axeCore.run(node, {
    runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
    rules: RULES,
  });
  return result.violations.map(
    (violation) =>
      `${violation.id}: ${violation.nodes.map((node_) => node_.target.join(" ")).join(", ")}`,
  );
}
