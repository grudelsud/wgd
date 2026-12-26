// Turns notes' frontmatter into what the timeline draws. Pure: no Obsidian, no DOM.
// Types and layers come from the vault's schema; nothing here names a type a user could rename.

import { parseDate, today } from "./dates.ts";

export interface RawNote { path: string; name: string; fm: Record<string, unknown> }
export interface Schema {
  exclude?: string[];
  common?: Record<string, { kind?: string; values?: string[]; target?: string; colors?: Record<string, unknown> | null } | null>;
  types?: Record<string, { default_layer?: string; columns?: string[]; fields?: Record<string, { kind?: string } | null> } | null>;
}
export interface Item {
  id: string; title: string; type: string; layer: string; start: string; end: string; approx: boolean;
  day: number; at: number; ctx: string[]; people: string[]; isPerson: boolean;
}
export interface Context { id: string; name: string; layer: string; start: string; end: string; approx: boolean; from: number; to: number }
export interface Person { id: string; name: string; hasNote: boolean; start: string; approx: boolean; items: Item[] }
export interface Feed { type: string; metric: string; layer: string; values: Map<number, number>; min: number; max: number }
export interface Model {
  layers: string[]; items: Item[]; contexts: Context[]; people: Person[]; feeds: Feed[]; types: string[];
  undated: number; unknownLayer: number; colors: Map<string, string>; now: number; itemById: Map<string, Item>; contextById: Map<string, Context>; personById: Map<string, Person>;
}
/** Resolves a link target to a note path, the way Obsidian does. */
export type Resolve = (target: string, from: string) => string | null;

const HEX = /^#(?:[0-9a-f]{3}|[0-9a-f]{6})$/i;
const LINK = /^\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]$/;
const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : v == null || v === "" ? [] : [v]);
const text = (v: unknown) => (v == null ? "" : String(v).trim());

export const isExcluded = (path: string, schema: Schema) =>
  path.split("/").some((p) => p.startsWith(".")) ||
  (schema.exclude ?? []).some((e) => { const x = e.replace(/^\/|\/$/g, ""); return path === x || path.startsWith(x + "/"); });

/** A type is drawn as a strip when it has a number to show and most of its notes sit on consecutive days. */
function feedMetric(type: string, notes: { day: number }[], schema: Schema): string | null {
  const spec = schema.types?.[type];
  const metric = (spec?.columns ?? Object.keys(spec?.fields ?? {})).find((c) => spec?.fields?.[c]?.kind === "number");
  if (!metric || notes.length < 14) return null;
  const days = [...new Set(notes.map((n) => n.day))].sort((a, b) => a - b);
  const next = days.filter((d, i) => i && d - days[i - 1] === 1).length;
  return days.length === notes.length && next >= days.length * 0.6 ? metric : null;
}

export function buildModel(notes: RawNote[], schema: Schema, resolve: Resolve, now = today()): Model {
  const ctxType = schema.common?.contexts?.target ?? "context", personType = schema.common?.people?.target ?? "person";
  const layers = (schema.common?.layer?.values ?? []).map(text).filter(Boolean);
  if (!layers.length) layers.push("life");
  const known = (v: unknown) => (layers.includes(text(v)) ? text(v) : null);
  const colors = new Map<string, string>();
  for (const [layer, c] of Object.entries(schema.common?.layer?.colors ?? {})) if (HEX.test(text(c))) colors.set(layer, text(c));
  const contexts: Context[] = [], people = new Map<string, Person>(), dated: { item: Item; fm: Record<string, unknown> }[] = [];
  let undated = 0, unknownLayer = 0;
  const links = (v: unknown, from: string) => {
    const out: string[] = [];
    for (const x of list(v)) {
      const m = LINK.exec(text(x)), target = m ? m[1].trim() : text(x);
      if (target) out.push(resolve(target, from) ?? target);
    }
    return [...new Set(out)];
  };
  for (const { path, name, fm } of notes) {
    const type = text(fm.type);
    if (!type || !schema.types || !(type in schema.types) || isExcluded(path, schema)) continue;
    // A layer the schema no longer lists falls back to one it does, so the note is never lost.
    const layer = known(fm.layer) ?? known(schema.types[type]?.default_layer) ?? layers[0], stray = !!text(fm.layer) && !known(fm.layer);
    const start = text(fm.start), end = text(fm.end), approx = fm.approx === true, span = parseDate(start);
    if (type === ctxType) {
      if (!span) { undated++; continue; }
      const last = parseDate(end);
      if (stray) unknownLayer++;
      contexts.push({ id: path, name, layer, start, end, approx, from: span.lo, to: end === "ongoing" ? Math.max(now + 1, span.hi) : Math.max(last?.hi ?? span.hi, span.lo + 1) });
      continue;
    }
    const isPerson = type === personType;
    if (isPerson) people.set(path, { id: path, name, hasNote: true, start: span ? start : "", approx, items: [] });
    if (!span) { if (!isPerson) undated++; continue; }
    if (stray) unknownLayer++;
    const who = links(fm.people, path);
    if (isPerson && !who.includes(path)) who.unshift(path);
    const title = isPerson ? `Met ${name}` : name.replace(/^\d{4}-\d{2}-\d{2}[\s_–-]+(?=\S)/, "");
    dated.push({ fm, item: { id: path, title, type, layer, start, end, approx, day: span.lo, at: span.at, ctx: links(fm.contexts, path), people: who, isPerson } });
  }
  const byType = Map.groupBy(dated, (d) => d.item.type), feeds: Feed[] = [], items: Item[] = [];
  for (const [type, group] of byType) {
    const metric = feedMetric(type, group.map((g) => g.item), schema);
    if (!metric) { items.push(...group.map((g) => g.item)); continue; }
    const values = new Map<number, number>();
    for (const g of group) if (typeof g.fm[metric] === "number") values.set(g.item.day, g.fm[metric]);
    const all = [...values.values()];
    feeds.push({ type, metric, layer: group[0].item.layer, values, min: Math.min(...all), max: Math.max(...all) });
  }
  items.sort((a, b) => b.at - a.at || a.id.localeCompare(b.id));
  const contextById = new Map(contexts.map((c) => [c.id, c]));
  for (const it of items) {
    it.ctx = it.ctx.filter((c) => contextById.has(c));
    for (const p of it.people) {
      if (!people.has(p)) people.set(p, { id: p, name: p.split("/").pop()!.replace(/\.md$/, ""), hasNote: false, start: "", approx: false, items: [] });
      people.get(p)!.items.push(it);
    }
  }
  const all = [...people.values()].sort((a, b) => a.name.localeCompare(b.name));
  return {
    layers, items, contexts, people: all, feeds, undated, unknownLayer, colors, now, contextById,
    types: [...new Set(items.map((i) => i.type))].sort(),
    itemById: new Map(items.map((i) => [i.id, i])), personById: new Map(all.map((p) => [p.id, p])),
  };
}
