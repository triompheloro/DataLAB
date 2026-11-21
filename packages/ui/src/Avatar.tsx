// SPDX-License-Identifier: AGPL-3.0-or-later
import "./Avatar.css";

import { ratio } from "./contrast.js";
import { TOKENS } from "./tokens.js";
import { Tooltip } from "./Tooltip.js";

export interface AvatarProps {
  /** The person's name, shown as a tooltip and read by assistive technology. */
  name: string;
  /** A stable identifier: the same person always has the same colour. */
  id: string;
}

const COLOURS = TOKENS.data.light.length;

/** The data colour (1 to 8) of `id` (design-system.md, "Data colours"). */
export function colourOf(id: string): number {
  let hash = 0;
  for (const char of id) {
    hash = (hash * 31 + (char.codePointAt(0) ?? 0)) >>> 0;
  }
  return (hash % COLOURS) + 1;
}

const GRAPHEMES = new Intl.Segmenter(undefined, { granularity: "grapheme" });

/** The initials of a name: the first letter of its first two words. */
export function initials(name: string): string {
  const words = name
    .trim()
    .split(/\s+/u)
    .filter((word) => word !== "");
  return words
    .slice(0, 2)
    .map((word) => {
      const [first] = GRAPHEMES.segment(word);
      return first?.segment.toLocaleUpperCase() ?? "";
    })
    .join("");
}

/** The text colour on data colour `index`: black or white, whichever contrasts more. The last
 * colour differs by theme (black in light, white in dark) and takes the surface colour. */
export function textOn(index: number): string {
  if (index === COLOURS) {
    return "var(--bg-surface)";
  }
  const background = TOKENS.data.light[index - 1] ?? "#000000";
  return ratio(background, "#000000") >= ratio(background, "#FFFFFF") ? "#000000" : "#FFFFFF";
}

/** A person's initials on their colour, with their name as tooltip. It is a button, as a
 * toggletip: Tab reaches it and its focus shows the name, for keyboard users too. */
export function Avatar({ name, id }: AvatarProps) {
  const index = colourOf(id);
  return (
    <Tooltip label={name} describes={false}>
      <button
        type="button"
        className="dl-avatar"
        style={{ background: `var(--data-${String(index)})`, color: textOn(index) }}
      >
        <span aria-hidden="true">{initials(name)}</span>
        <span className="dl-visually-hidden">{name}</span>
      </button>
    </Tooltip>
  );
}

export interface PresenceProps {
  /** The people present, in the order to show them. */
  people: readonly { id: string; name: string }[];
  /** The group's name, for example "People here". */
  label: string;
  /** The name of the `+n` mark, for example "3 more: …". */
  moreLabel: (count: number, names: readonly string[]) => string;
}

export const PRESENCE_SHOWN = 4;

/** Up to 4 avatars, then `+n` (design-system.md, "Avatar / presence"). */
export function Presence({ people, label, moreLabel }: PresenceProps) {
  const shown = people.slice(0, PRESENCE_SHOWN);
  const rest = people.slice(PRESENCE_SHOWN);
  const more = moreLabel(
    rest.length,
    rest.map((person) => person.name),
  );
  return (
    <ul aria-label={label} className="dl-presence">
      {shown.map((person) => (
        <li key={person.id}>
          <Avatar id={person.id} name={person.name} />
        </li>
      ))}
      {rest.length > 0 && (
        <li>
          <Tooltip label={more} describes={false}>
            <button type="button" className="dl-avatar dl-avatar--more">
              <span aria-hidden="true">+{rest.length}</span>
              <span className="dl-visually-hidden">{more}</span>
            </button>
          </Tooltip>
        </li>
      )}
    </ul>
  );
}
