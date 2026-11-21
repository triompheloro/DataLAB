// SPDX-License-Identifier: AGPL-3.0-or-later
// The pseudo-locale (test-strategy.md, "Pseudo-locale"; #85, decision 5): every letter accented,
// the text about 40% longer, and brackets around it, so that truncated text and text that does
// not come from the catalogues show at a glance. Placeholders `{name}` stay as they are.
const PLAIN = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ";
const MARKED = "àƀçđéƒĝĥîĵķļɱñöþǫŕšţûṽŵẋýžÀßÇÐÉƑĜĤÎĴĶĻṀÑÖÞǪŔŠŢÛṼŴẊÝŽ";
const ACCENTED = new Map<string, string>();
{
  const marked = MARKED.match(/./gu) ?? [];
  let index = 0;
  for (const letter of PLAIN) {
    ACCENTED.set(letter, marked.at(index) ?? letter);
    index += 1;
  }
}

export function pseudo(text: string): string {
  let inside = false;
  let accented = "";
  for (const char of text) {
    if (char === "{") {
      inside = true;
    } else if (char === "}") {
      inside = false;
    }
    accented += inside ? char : (ACCENTED.get(char) ?? char);
  }
  const padding = "·".repeat(Math.ceil(text.length * 0.4));
  return `[${accented}${padding}]`;
}
