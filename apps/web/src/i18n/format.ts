// SPDX-License-Identifier: AGPL-3.0-or-later
// Numbers, dates, times and currencies by the user's regional format (NFR-USE-004; conventions.md,
// "User-facing text": never by hand). Every screen formats through these functions.

export interface Formatter {
  readonly region: string;
  number: (value: number, options?: { decimals?: number }) => string;
  percent: (value: number, options?: { decimals?: number }) => string;
  currency: (value: number, currency: string) => string;
  date: (value: Date) => string;
  time: (value: Date) => string;
  dateTime: (value: Date) => string;
  /** "2 h ago", "in 3 days": from `now`, in the largest whole unit. */
  relative: (value: Date, now: Date) => string;
}

const UNITS: readonly [Intl.RelativeTimeFormatUnit, number][] = [
  ["year", 365 * 24 * 3600],
  ["month", 30 * 24 * 3600],
  ["week", 7 * 24 * 3600],
  ["day", 24 * 3600],
  ["hour", 3600],
  ["minute", 60],
  ["second", 1],
];

/** The formatting functions of a regional format, written in `language` where words appear. */
export function formatter(region: string, language: string): Formatter {
  const decimals = (count: number | undefined) =>
    count === undefined ? {} : { minimumFractionDigits: count, maximumFractionDigits: count };
  const dateFormat = new Intl.DateTimeFormat(region, { dateStyle: "medium" });
  const timeFormat = new Intl.DateTimeFormat(region, { timeStyle: "short" });
  const dateTimeFormat = new Intl.DateTimeFormat(region, {
    dateStyle: "medium",
    timeStyle: "short",
  });
  const relativeFormat = new Intl.RelativeTimeFormat(language, { numeric: "auto", style: "short" });
  return {
    region,
    number: (value, options) =>
      new Intl.NumberFormat(region, decimals(options?.decimals)).format(value),
    percent: (value, options) =>
      new Intl.NumberFormat(region, { style: "percent", ...decimals(options?.decimals) }).format(
        value,
      ),
    currency: (value, currency) =>
      new Intl.NumberFormat(region, { style: "currency", currency }).format(value),
    date: (value) => dateFormat.format(value),
    time: (value) => timeFormat.format(value),
    dateTime: (value) => dateTimeFormat.format(value),
    relative: (value, now) => {
      const seconds = Math.round((value.getTime() - now.getTime()) / 1000);
      const [unit, size] = UNITS.find(([, length]) => Math.abs(seconds) >= length) ?? ["second", 1];
      return relativeFormat.format(Math.round(seconds / size), unit);
    },
  };
}
