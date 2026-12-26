// Places everything on the page. Height follows content: a period is as tall as its busiest
// column, and that column decides where each date sits, so dates line up across layers.

import { periodEnd, periodStart, type Zoom } from "./dates.ts";
import type { Context, Item, Model } from "./model.ts";

export type Shape = "card" | "row" | "dot";
export interface Column { layer: string; x: number; w: number; slim: boolean; itemX: number; itemW: number }
export interface Period { a: number; b: number; y: number; h: number; items: Item[]; quiet: number; anchors: [number, number][] }
export interface Bar { ctx: Context; x: number; w: number; y: number; h: number }
export interface Place { item: Item; x: number; y: number; w: number; h: number; shape: Shape; layer: string }
export interface Layout {
  periods: Period[]; columns: Column[]; bars: Bar[]; places: Map<string, Place>; order: Place[]; height: number; width: number; gutter: number;
  yOf(day: number): number; dayAt(y: number): number;
}
export interface LayoutOptions {
  model: Model; items: Item[]; contexts: Context[]; layers: string[]; width: number; zoom: Zoom; narrow: boolean;
  focus: string | null; collapse: boolean; strips: boolean;
}

export const SIZE: Record<Shape, number> = { card: 64, row: 25, dot: 15 };
const PAD = 7, BAR = 19, QUIET = 34;
const clamp = (v: number, a: number, b: number) => Math.max(a, Math.min(b, v));

export function layout(o: LayoutOptions): Layout {
  const { model, zoom, narrow, width } = o, gutter = narrow ? 66 : 104;
  const focus = o.focus && o.layers.includes(o.focus) ? o.focus : narrow ? o.layers[0] ?? null : null;
  const free = Math.max(0, width - gutter), slimW = narrow ? 26 : 58;

  const bars: Bar[] = [];
  let x = gutter;
  const columns = o.layers.map((layer): Column => {
    const slim = focus !== null && layer !== focus;
    const w = slim ? slimW : focus !== null ? free - slimW * (o.layers.length - 1) : free / o.layers.length;
    const col: Column = { layer, x, w, slim, itemX: 0, itemW: 0 };
    x += w;
    // Lanes work like a git graph: a context takes the first lane that is free when it ends.
    const lanes: number[] = [], bw = slim ? 5 : BAR;
    for (const ctx of o.contexts.filter((c) => c.layer === layer).sort((p, q) => q.to - p.to || p.from - q.from)) {
      let n = lanes.findIndex((from) => from >= ctx.to);
      if (n < 0) n = lanes.length;
      lanes[n] = ctx.from;
      bars.push({ ctx, x: col.x + 4 + n * (bw + 3), w: bw, y: 0, h: 0 });
    }
    const strip = o.strips && !slim && model.feeds.some((f) => f.layer === layer) ? 24 : 8;
    col.itemX = slim ? Math.min(col.x + PAD + lanes.length * (bw + 3), col.x + w - 13) : col.x + PAD + lanes.length * (bw + 3);
    col.itemW = slim ? 11 : Math.max(24, col.x + w - col.itemX - strip);
    return col;
  });
  const wide: Shape = zoom === "day" || zoom === "week" ? "card" : zoom === "month" ? "row" : "dot";
  const shapeOf = (c: Column): Shape => (c.slim ? "dot" : wide);
  const perRow = (c: Column) => Math.max(1, Math.floor(c.itemW / SIZE.dot));
  const counted = (c: Column) => shapeOf(c) === "dot" && !c.slim;

  // Periods run from the newest thing (today, or a note in the future) back to the oldest.
  const newest = o.items.reduce((m, i) => Math.max(m, i.day), model.now);
  const oldest = Math.min(model.now, ...o.items.map((i) => i.day), ...o.contexts.map((c) => c.from));
  const periods: Period[] = [];
  let i = 0;
  for (let a = periodStart(newest, zoom); ; a = periodStart(a - 1, zoom)) {
    const items: Item[] = [];
    while (i < o.items.length && o.items[i].day >= a) items.push(o.items[i++]);
    const last = periods.at(-1), hasNow = a <= model.now && model.now < periodEnd(a, zoom);
    if (o.collapse && !items.length && !hasNow) {
      if (last?.quiet) { last.quiet++; last.a = a; } else periods.push({ a, b: periodEnd(a, zoom), y: 0, h: 0, items, quiet: 1, anchors: [] });
    } else periods.push({ a, b: periodEnd(a, zoom), y: 0, h: 0, items, quiet: 0, anchors: [] });
    if (a <= oldest) break;
  }

  const places = new Map<string, Place>(), order: Place[] = [];
  let y = 0;
  for (const p of periods) {
    p.y = y;
    const by = new Map(columns.map((c) => [c, p.items.filter((t) => t.layer === c.layer)]));
    if (p.quiet) p.h = QUIET;
    else {
      let need = 0;
      for (const [c, list] of by) {
        const shape = shapeOf(c), rows = shape === "dot" ? Math.ceil(list.length / perRow(c)) : list.length;
        need = Math.max(need, rows * SIZE[shape] + (counted(c) && list.length ? 20 : 0));
      }
      p.h = Math.max(zoom === "year" ? 110 : zoom === "quarter" ? 72 : 46, need + 2 * PAD);
      const lead = [...by].filter(([c]) => shapeOf(c) !== "dot").sort((q, r) => r[1].length - q[1].length)[0];
      if (lead?.[1].length) {
        const [c, list] = lead, h = SIZE[shapeOf(c)], spare = p.h - 2 * PAD - list.length * h;
        const before = list.length === 1 ? spare * clamp((p.b - list[0].at) / (p.b - p.a), 0, 1) : 0;
        p.anchors = list.map((t, j) => [t.at, p.y + PAD + before + j * h + h / 2]);
      }
    }
    for (const [c, list] of by) {
      const shape = shapeOf(c), h = SIZE[shape], per = perRow(c);
      let free = p.y + PAD;
      list.forEach((item, j) => {
        let px = c.itemX, py: number;
        if (shape === "dot") { px += (j % per) * h; py = p.y + PAD + (counted(c) ? 20 : 0) + Math.floor(j / per) * h; }
        else { py = Math.max(free, Math.min(within(p, item.at) - h / 2, p.y + p.h - PAD - (list.length - j) * h)); free = py + h; }
        const place: Place = { item, x: px, y: py, w: shape === "dot" ? 13 : c.itemW, h: h - (shape === "dot" ? 2 : 4), shape, layer: c.layer };
        places.set(item.id, place);
        order.push(place);
      });
    }
    y += p.h;
  }
  order.sort((p, q) => p.y - q.y || p.x - q.x);

  const find = (test: (p: Period) => boolean) => {
    let lo = 0, hi = periods.length - 1;
    while (lo < hi) { const mid = (lo + hi) >> 1; if (test(periods[mid])) hi = mid; else lo = mid + 1; }
    return periods[lo];
  };
  const yOf = (day: number) => within(find((p) => p.a <= day), day);
  const dayAt = (at: number) => {
    const p = find((q) => q.y + q.h > at), k = points(p);
    for (let n = 1; n < k.length; n++) if (at <= k[n][1]) {
      const [d0, y0] = k[n - 1], [d1, y1] = k[n];
      return y1 === y0 ? d1 : d0 - clamp((at - y0) / (y1 - y0), 0, 1) * (d0 - d1);
    }
    return p.a;
  };
  for (const b of bars) { b.y = yOf(b.ctx.to); b.h = Math.max(8, yOf(b.ctx.from) - b.y); }
  return { periods, columns, bars, places, order, height: y + 60, width, gutter, yOf, dayAt };
}

const points = (p: Period): [number, number][] => [[p.b, p.y], ...p.anchors, [p.a, p.y + p.h]];

/** Where a day sits inside its period, between the notes that anchor it. */
function within(p: Period, day: number): number {
  const k = points(p);
  if (day >= p.b) return p.y;
  for (let n = 1; n < k.length; n++) if (day >= k[n][0]) {
    const [d0, y0] = k[n - 1], [d1, y1] = k[n];
    return d0 === d1 ? y1 : y0 + clamp((d0 - day) / (d0 - d1), 0, 1) * (y1 - y0);
  }
  return p.y + p.h;
}
