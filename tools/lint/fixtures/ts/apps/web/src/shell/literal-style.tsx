// SPDX-License-Identifier: AGPL-3.0-or-later
// Negative fixture: literal styles in apps/web (WP-M1-15, acceptance criterion 6).
export const accent = "#1F5FD1";
export const shade = `rgb(0 0 0 / 0.5)`;
export const gap = "12px";
export const Banner = () => <p style={{ color: "red" }}>x</p>;
