// SPDX-License-Identifier: AGPL-3.0-or-later
import { measure } from "../src/contrast.js";
import { Icon } from "../src/Icon.js";
import { type IconName, ICONS } from "../src/icons.js";
import { TOKENS } from "../src/tokens.js";
import { Section } from "./Gallery.js";

const COLOURS = Object.keys(TOKENS.colour) as (keyof typeof TOKENS.colour)[];
const TEXT_SIZES = Object.keys(TOKENS.text);

export function Foundations() {
  return (
    <>
      <Section title="Colour tokens">
        <div className="gallery__row">
          {COLOURS.map((name) => (
            <div key={name} className="gallery__swatch">
              <span className="gallery__chip" style={{ background: `var(--${name})` }} />
              <code>{name}</code>
            </div>
          ))}
        </div>
      </Section>
      <Section title="Data colours">
        <div className="gallery__row">
          {TOKENS.data.light.map((_, index) => (
            <div key={index} className="gallery__swatch">
              <span
                className="gallery__chip"
                style={{ background: `var(--data-${String(index + 1)})` }}
              />
              <code>data-{index + 1}</code>
            </div>
          ))}
        </div>
      </Section>
      <Section title="Typography">
        {TEXT_SIZES.map((name) => (
          <p
            key={name}
            style={{ margin: 0, font: `var(--weight-regular) var(--${name}) var(--font-ui)` }}
          >
            {name}: The quick brown fox jumps over the lazy dog, 1 234,56 €
          </p>
        ))}
        <p style={{ margin: 0, font: "var(--weight-regular) var(--text-md) var(--font-mono)" }}>
          font-mono: SUM([Amount]) / 1_000
        </p>
      </Section>
      <Section title="Icons">
        <ul className="gallery__icons">
          {(Object.keys(ICONS) as IconName[]).map((name) => (
            <li key={name}>
              <Icon name={name} />
              {name}
            </li>
          ))}
        </ul>
      </Section>
      <Section title="Measured contrast">
        <p style={{ margin: 0 }}>
          Every pair, measured from the tokens in both themes (WCAG 2.2 AA: text 4.5:1, borders and
          focus 3:1; disabled text and decorative borders exempt).
        </p>
        <table className="gallery__table">
          <thead>
            <tr>
              <th scope="col">Foreground</th>
              <th scope="col">Background</th>
              <th scope="col">Need</th>
              <th scope="col">Light</th>
              <th scope="col">Dark</th>
            </tr>
          </thead>
          <tbody>
            {measure("light").map((light, index) => {
              const dark = measure("dark").at(index);
              const shown = (value: number | undefined, passes: boolean | undefined) =>
                `${(value ?? 0).toFixed(2)}:1${passes === false ? " — fails" : ""}`;
              return (
                <tr key={`${light.foreground}-${light.background}`}>
                  <td>
                    <code>{light.foreground}</code>
                  </td>
                  <td>
                    <code>{light.background}</code>
                  </td>
                  <td>{light.required === null ? "exempt" : `${String(light.required)}:1`}</td>
                  <td className="gallery__number">{shown(light.ratio, light.passes)}</td>
                  <td className="gallery__number">{shown(dark?.ratio, dark?.passes)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </Section>
    </>
  );
}
