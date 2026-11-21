// SPDX-License-Identifier: AGPL-3.0-or-later
// Negative fixture: visible text written in apps/web instead of the translation files.
export function Bad({ count }: { count: number }) {
  return (
    <div>
      <button type="button" aria-label="Close">
        Delete dataset
      </button>
      <span title={`Items: ${String(count)}`}>{count}</span>
      <p>{"Literal child"}</p>
      <p>{count > 1 ? "Many" : "One"}</p>
      <button type="button" aria-label={count > 1 ? "Open" : "Close"} />
    </div>
  );
}
