// A made-up vault: enough notes, types and awkward dates to exercise the timeline.
import type { RawNote, Schema } from "../src/model.ts";
import { dayNumber, toDate } from "../src/dates.ts";

export const NOW = dayNumber(2026, 11, 25);
export const schema: Schema = {
  exclude: ["templates", "inbox"],
  common: { layer: { kind: "enum", values: ["life", "work", "health", "knowledge", "world"] }, contexts: { kind: "links", target: "context" }, people: { kind: "links", target: "person" } },
  types: {
    note: { default_layer: "life" }, context: { default_layer: "life" }, person: { default_layer: "life" }, meeting: { default_layer: "work" },
    "ring-day": { default_layer: "health", columns: ["score"], fields: { score: { kind: "number" } } },
    "week-report": { default_layer: "health", columns: ["total"], fields: { total: { kind: "number" } } },
  },
};
let seed = 7;
const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
const iso = (n: number) => toDate(n).toISOString().slice(0, 10);

export function sample(size = 300): RawNote[] {
  seed = 7;
  const out: RawNote[] = [], add = (path: string, fm: Record<string, unknown>) => out.push({ path, name: path.split("/").pop()!.replace(/\.md$/, ""), fm });
  const layers = ["life", "work", "health", "knowledge", "world"], names = "Ada Bruno Chen Dario Elif Farid Greta Hana Inês Jonas Keiko Lars Mina Nora Omar Priya".split(" ");
  const ctx: [string, string, string, string, boolean?][] = [["Studio", "work", "2022-01", "ongoing"], ["Relaunch", "work", "2025-02", "2025-10"], ["Old job", "work", "2016-05", "2021-12"], ["Piano", "life", "2024-09", "ongoing"],
    ["Kyoto trip", "life", "2025-04-03", "2025-04-16"], ["Uncle's illness", "life", "2023-10", "2024-04", true], ["Bad knee", "health", "2024-05", "2024-12", true], ["Bubble", "knowledge", "2025-06", "ongoing"], ["Pandemic", "world", "2020-03", "2022-05", true], ["A year out", "world", "2018", ""]];
  for (const [n, layer, start, end, approx] of ctx) add(`contexts/${n}.md`, { type: "context", layer, start, end, approx: !!approx });
  names.forEach((n, i) => add(`people/${n}.md`, { type: "person", layer: i % 3 ? "life" : "work", ...(i % 2 ? {} : { start: iso(NOW - 200 * i - 40).slice(0, i % 4 ? 7 : 10) }) }));
  const words = "walk letter garden meeting lunch idea repair visit storm recipe budget swim song train mistake launch".split(" ");
  for (let i = 0; i < size; i++) {
    const d = Math.floor(NOW - rnd() ** 1.4 * 3900), layer = layers[Math.floor(rnd() * 5)], type = layer === "work" && rnd() < 0.5 ? "meeting" : "note", c = ctx[Math.floor(rnd() * ctx.length)];
    add(`notes/${iso(d)} The ${words[i % 16]} number ${i}.md`, { type, layer, start: rnd() < 0.08 ? iso(d).slice(0, 4) : iso(d) + (rnd() < 0.2 ? "T10:30" : ""), approx: rnd() < 0.2,
      ...(rnd() < 0.35 ? { contexts: [`[[${c[0]}]]`] } : {}), ...(rnd() < 0.4 ? { people: [`[[${names[Math.floor(rnd() * 16)]}]]`, ...(rnd() < 0.3 ? ["[[Someone new|S]]"] : [])] } : {}) });
  }
  for (let i = 0; i < 12; i++) add(`notes/Kyoto ${i}.md`, { type: "note", layer: i === 5 ? "health" : "life", start: iso(dayNumber(2025, 3, 3 + i)), contexts: ["[[Kyoto trip]]"], people: ["[[Priya]]"] });
  for (let i = 0; i < 400; i++) add(`ring/${iso(NOW - i)}.md`, { type: "ring-day", layer: "health", start: iso(NOW - i), score: 60 + Math.round(20 * Math.sin(i / 9) + rnd() * 15) });
  for (let i = 0; i < 4; i++) add(`reports/${i}.md`, { type: "week-report", layer: "health", start: iso(NOW - 7 * i - 4), end: iso(NOW - 7 * i + 2), total: i });
  add("notes/Ticket for later.md", { type: "note", layer: "life", start: "2027-03-02" });
  add("notes/No date.md", { type: "note", layer: "life" });
  add("notes/Bad date.md", { type: "note", layer: "life", start: "2025-02-31" });
  add("templates/note.md", { type: "note", layer: "life", start: "2026-01-01" });
  add("notes/<img src=x onerror=alert(1)>.md", { type: "note", layer: "life", start: iso(NOW - 1) });
  return out;
}
export const resolverFor = (notes: RawNote[]) => {
  const by = new Map(notes.map((n) => [n.name, n.path]));
  return (t: string) => by.get(t) ?? null;
};
