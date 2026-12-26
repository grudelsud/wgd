// Dates are partial ISO strings (2019, 2019-03, 2019-03-12T10:00). Internally a moment is a
// number of days since 1970, so positions on the timeline are plain arithmetic.

export type Zoom = "day" | "week" | "month" | "quarter" | "year";
export const ZOOMS: Zoom[] = ["day", "week", "month", "quarter", "year"];
export const MONTHS = "January February March April May June July August September October November December".split(" ");
const SHORT = MONTHS.map((m) => m.slice(0, 3));
const WEEKDAYS = "Sun Mon Tue Wed Thu Fri Sat".split(" ");
const DATE = /^(\d{4})(?:-(\d{2})(?:-(\d{2})(?:T(\d{2}):(\d{2})(?::\d{2})?)?)?)?$/;

export const dayNumber = (y: number, m = 0, d = 1) => Date.UTC(y, m, d) / 864e5;
export const toDate = (n: number) => new Date(Math.floor(n) * 864e5);

export interface Span { lo: number; hi: number; at: number }

/** The first day, the day after the last, and where to place it. Null when it isn't a wgd date. */
export function parseDate(value: unknown): Span | null {
  const m = DATE.exec(String(value ?? "").trim());
  if (!m) return null;
  const y = +m[1], mo = m[2] ? +m[2] - 1 : 0, d = m[3] ? +m[3] : 1;
  const lo = dayNumber(y, mo, d);
  const back = toDate(lo);
  if (back.getUTCFullYear() !== y || back.getUTCMonth() !== mo || back.getUTCDate() !== d) return null;
  const hi = m[3] ? lo + 1 : m[2] ? dayNumber(y, mo + 1) : dayNumber(y + 1);
  return { lo, hi, at: m[4] ? lo + (+m[4] * 60 + +m[5]) / 1440 : lo + 0.5 };
}

export function formatDate(value: string): string {
  const m = DATE.exec(value);
  if (!m) return value;
  if (!m[2]) return m[1];
  if (!m[3]) return `${MONTHS[+m[2] - 1]} ${m[1]}`;
  return `${+m[3]} ${SHORT[+m[2] - 1]} ${m[1]}`;
}

export const formatDay = (n: number) => {
  const d = toDate(n);
  return `${d.getUTCDate()} ${SHORT[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
};

export const today = () => {
  const d = new Date();
  return dayNumber(d.getFullYear(), d.getMonth(), d.getDate());
};

export function periodStart(n: number, zoom: Zoom): number {
  const d = toDate(n), y = d.getUTCFullYear(), m = d.getUTCMonth();
  if (zoom === "day") return Math.floor(n);
  if (zoom === "week") return Math.floor(n) - ((d.getUTCDay() + 6) % 7);
  if (zoom === "month") return dayNumber(y, m);
  if (zoom === "quarter") return dayNumber(y, m - (m % 3));
  return dayNumber(y);
}

export function periodEnd(start: number, zoom: Zoom): number {
  const d = toDate(start), y = d.getUTCFullYear(), m = d.getUTCMonth();
  if (zoom === "day") return start + 1;
  if (zoom === "week") return start + 7;
  if (zoom === "month") return dayNumber(y, m + 1);
  if (zoom === "quarter") return dayNumber(y, m + 3);
  return dayNumber(y + 1);
}

export function periodName(start: number, zoom: Zoom): [string, string] {
  const d = toDate(start), y = d.getUTCFullYear(), m = d.getUTCMonth();
  if (zoom === "day") return [`${WEEKDAYS[d.getUTCDay()]} ${d.getUTCDate()}`, `${SHORT[m]} ${y}`];
  if (zoom === "week") return [`${d.getUTCDate()} ${SHORT[m]}`, `to ${formatDay(start + 6)}`];
  if (zoom === "month") return [SHORT[m], `${y}`];
  if (zoom === "quarter") return [`Q${m / 3 + 1}`, `${y}`];
  return [`${y}`, ""];
}
