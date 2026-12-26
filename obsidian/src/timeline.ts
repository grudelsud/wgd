// The timeline itself: drawing, the filters, the people selector and the details panel.
// Knows nothing about Obsidian; main.ts passes in what it needs through Host.

import { textOn } from "./color.ts";
import { formatDate, formatDay, MONTHS, periodName, periodStart, toDate, ZOOMS, type Zoom } from "./dates.ts";
import { layout, type Layout, type Place } from "./layout.ts";
import type { Context, Item, Model, Person } from "./model.ts";

export interface Host {
  open(path: string, newTab: boolean): void;
  hover(event: MouseEvent, target: HTMLElement, path: string): void;
  changed(): void;
}
export interface Saved {
  zoom: Zoom; hiddenLayers: string[]; hiddenContexts: string[]; hiddenTypes: string[];
  loose: boolean; lines: boolean; strips: boolean; collapse: boolean; focus: string | null;
}
export const DEFAULTS: Saved = {
  zoom: "month", hiddenLayers: [], hiddenContexts: [], hiddenTypes: [], loose: true, lines: true, strips: true, collapse: true, focus: null,
};
type Active = { kind: "item" | "context" | "person"; id: string } | null;
type Attrs = Record<string, string | number | boolean | undefined | null>;

const HEAD = 40, NEAR_DAYS = 21, NEAREST = 6, FAR = 150, SVG = "http://www.w3.org/2000/svg";
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const fold = (s: string) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const clamp = (v: number, a: number, b: number) => Math.max(a, Math.min(b, v));
const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

export class Timeline {
  state: Saved;
  private model: Model | null = null;
  private L: Layout | null = null;
  private doc: Document;
  private win: Window;
  private el: Record<"title" | "zoom" | "who" | "cog" | "pane" | "heads" | "canvas" | "under" | "over" | "still" | "scrub" | "filters" | "picker" | "info" | "empty", HTMLElement>;
  private svgs: SVGSVGElement[] = [];
  private live = new Map<string, HTMLElement>();
  private selected: Active = null;
  private hovered: Active = null;
  private related: { items: Set<string>; contexts: Set<string> } | null = null;
  private query = "";
  private order: "recent" | "most" | "name" = "recent";
  private frame = 0;
  private wheel = 0;
  private narrow = false;
  private placed = false;
  private sizes: ResizeObserver;

  constructor(private root: HTMLElement, private host: Host, saved: Partial<Saved> = {}) {
    this.state = { ...DEFAULTS, ...saved };
    this.doc = root.ownerDocument;
    this.win = this.doc.defaultView!;
    root.classList.add("wgd-tl");
    const h = this.h, bar = h("div", "bar"), main = h("div", "main"), actions = h("div", "actions");
    const e = (this.el = {
      title: h("div", "when"), zoom: h("div", "seg", { role: "group", "aria-label": "Zoom" }),
      who: this.button("btn", "People", { "data-do": "people" }), cog: this.button("btn", "Filters", { "data-do": "filters" }),
      pane: h("div", "pane", { tabindex: 0, "aria-label": "Timeline" }), heads: h("div", "heads"), canvas: h("div", "canvas"),
      under: h("div", "stick under"), over: h("div", "stick over"), still: h("div", "still"),
      scrub: h("div", "scrub", { "aria-hidden": "true" }), filters: h("div", "panel filters"), picker: h("div", "panel picker"),
      info: h("div", "panel info"), empty: h("div", "empty"),
    });
    for (const z of ZOOMS) e.zoom.append(this.button("", cap(z), { "data-zoom": z }));
    actions.append(e.zoom, this.button("btn", "Today", { "data-do": "today" }), e.who, e.cog);
    bar.append(e.title, actions);
    for (const s of [e.under, e.over]) { const svg = this.doc.createElementNS(SVG, "svg"); this.svgs.push(svg); s.append(svg); }
    e.canvas.append(e.under, e.over, e.still);
    e.pane.append(e.heads, e.canvas);
    main.append(e.pane, e.scrub, e.empty, e.filters, e.picker, e.info);
    root.replaceChildren(bar, main);
    for (const p of [e.filters, e.picker, e.info, e.empty]) p.hidden = true;
    this.events();
    this.sizes = new ResizeObserver(() => this.resize());
    this.sizes.observe(e.pane);
  }

  destroy() {
    this.sizes.disconnect();
    if (this.frame) this.win.cancelAnimationFrame(this.frame);
    this.root.replaceChildren();
  }

  setModel(model: Model) {
    this.model = model;
    if (this.selected && !this.lookup(this.selected)) this.selected = null;
    this.hovered = null;
    this.keepDate(() => {});
    if (!this.el.filters.hidden) this.drawFilters();
    if (!this.el.picker.hidden) this.drawPeople();
    this.drawInfo();
  }

  message(text: string) { this.el.empty.textContent = text; this.el.empty.hidden = !text; }

  // --- small DOM helpers: text always goes in as text, never as markup ---

  private h = (tag: string, cls = "", attrs: Attrs = {}, ...kids: (Node | string)[]): HTMLElement => {
    const e = this.doc.createElement(tag);
    if (cls) e.className = cls;
    for (const [k, v] of Object.entries(attrs)) if (v !== undefined && v !== null && v !== false) e.setAttribute(k, String(v));
    e.append(...kids);
    return e;
  };
  // Not <button>: themes style those heavily, and its content can't hold a sticky label.
  private button = (cls: string, label: string | Node, attrs: Attrs = {}) => this.h("div", cls, { role: "button", tabindex: 0, ...attrs }, label);
  private color = (layer: string) => this.model?.colors.get(layer) ?? `var(--wgd-${Math.max(0, this.model?.layers.indexOf(layer) ?? 0) % 8})`;
  private tint(layer: string) {
    const own = this.model?.colors.get(layer);
    return `--c:${this.color(layer)}${own ? `;--on:${textOn(own)}` : ""}`;
  }
  private svg(tag: string, attrs: Attrs) {
    const e = this.doc.createElementNS(SVG, tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v));
    return e;
  }

  // --- what is visible ---

  private showsContext = (c: Context) => !this.state.hiddenLayers.includes(c.layer) && !this.state.hiddenContexts.includes(c.id);
  private shows = (i: Item) => {
    const s = this.state, m = this.model!;
    if (s.hiddenLayers.includes(i.layer) || s.hiddenTypes.includes(i.type)) return false;
    if (i.ctx.length ? !i.ctx.some((c) => !s.hiddenContexts.includes(c)) : !s.loose) return false;
    if (!this.query) return true;
    return fold([i.title, ...i.people.map((p) => m.personById.get(p)?.name ?? ""), ...i.ctx.map((c) => m.contextById.get(c)?.name ?? "")].join(" ")).includes(this.query);
  };
  private lookup(a: Active) {
    const m = this.model!;
    return a && (a.kind === "item" ? m.itemById : a.kind === "context" ? m.contextById : m.personById).get(a.id);
  }
  private samePeople = (t: Item) => {
    const seen = new Set<Item>();
    for (const p of t.people) for (const o of this.model!.personById.get(p)?.items ?? []) if (o !== t && this.shows(o)) seen.add(o);
    return [...seen].sort((a, b) => Math.abs(a.at - t.at) - Math.abs(b.at - t.at)).slice(0, NEAREST);
  };

  // --- drawing ---

  private resize() {
    const w = this.el.pane.clientWidth;
    if (!w) return;
    this.narrow = w < 680;
    this.root.classList.toggle("narrow", this.narrow);
    this.keepDate(() => {});
  }

  /** Change something and redraw, keeping the note nearest the anchor, or failing that its date, where it is. */
  private keepDate(change: () => void, offset?: number) {
    const pane = this.el.pane, old = this.L, off = offset ?? pane.clientHeight * 0.3;
    const at = pane.scrollTop + off, day = old ? old.dayAt(at) : 0;
    let near: Place | undefined;
    for (const q of old?.order ?? []) if (!near || Math.abs(q.y - at) < Math.abs(near.y - at)) near = q;
    if (near && Math.abs(near.y - at) > pane.clientHeight / 2) near = undefined;
    const atToday = !old || !this.placed || (offset === undefined && Math.abs(pane.scrollTop - this.todayY()) < 4);
    change();
    this.render();
    if (!this.L) return;
    const same = near && this.L.places.get(near.item.id);
    pane.scrollTop = atToday ? this.todayY() : same ? same.y - (near!.y - at) - off : this.L.yOf(day) - off;
    this.placed = true;
    this.draw();
    this.host.changed();
  }

  private todayY() {
    const L = this.L, m = this.model;
    if (!L || !m) return 0;
    const p = L.periods.find((q) => q.a <= m.now)!;
    return p === L.periods[0] ? 0 : p.y;
  }

  private render() {
    const m = this.model, width = this.el.pane.clientWidth;
    if (!m || !width) return;
    const s = this.state, h = this.h, e = this.el;
    const L = (this.L = layout({
      model: m, items: m.items.filter(this.shows), contexts: m.contexts.filter(this.showsContext), width, zoom: s.zoom, narrow: this.narrow,
      layers: m.layers.filter((l) => !s.hiddenLayers.includes(l)), focus: s.focus, collapse: s.collapse, strips: s.strips,
    }));
    e.canvas.style.height = `${L.height}px`;
    e.canvas.style.setProperty("--gutter", `${L.gutter}px`);
    e.heads.replaceChildren(...L.columns.map((c) => this.button(c.slim ? "slim" : "", cap(c.layer), {
      "data-layer": c.layer, "aria-label": cap(c.layer), style: `${this.tint(c.layer)};left:${c.x}px;width:${c.w}px`,
    })));
    const still: HTMLElement[] = L.columns.map((c) => h("div", "col", { style: `${this.tint(c.layer)};left:${c.x}px;width:${c.w}px` }));
    for (const b of L.bars) {
      const c = b.ctx, bar = this.button(`cx${c.approx ? " fuzzy" : ""}`, "", { "data-context": c.id, "aria-label": c.name, title: `${c.name}, ${this.range(c)}`,
        style: `${this.tint(c.layer)};left:${b.x}px;top:${b.y}px;width:${b.w}px;height:${b.h}px` });
      if (b.w > 10 && b.h > 40) bar.append(h("span", "", {}, `${c.name}, ${this.range(c)}`));
      still.push(bar);
    }
    const now = L.yOf(m.now + 1);
    if (L.periods[0].b > m.now + 1 && now > 0) still.push(h("div", "now", { style: `top:${now}px` }));
    e.still.replaceChildren(...still);
    for (const n of this.live.values()) n.remove();
    this.live.clear();
    for (const b of Array.from(e.zoom.children)) b.setAttribute("aria-pressed", String((b as HTMLElement).dataset.zoom === s.zoom));
    this.drawScrub();
    this.relate();
  }

  private range(x: { start: string; end: string; approx: boolean }) {
    const from = formatDate(x.start), to = x.end === "ongoing" ? "now" : x.end && x.end !== x.start ? formatDate(x.end) : "";
    return `${x.approx ? "around " : ""}${from}${to ? ` to ${to}` : ""}`;
  }

  private redraw = () => { if (!this.frame) this.frame = this.win.requestAnimationFrame(() => { this.frame = 0; this.draw(); }); };

  /** Draws only what is on screen, plus a margin, so a vault of thousands of notes scrolls smoothly. */
  private draw() {
    const L = this.L, m = this.model;
    if (!L || !m) return;
    const pane = this.el.pane, top = pane.scrollTop, view = pane.clientHeight - HEAD, lo = top - view * 0.5, hi = top + view * 1.5;
    const want = new Set<string>();
    const put = (key: string, make: () => HTMLElement) => {
      want.add(key);
      if (!this.live.has(key)) { const n = make(); this.live.set(key, n); this.el.canvas.append(n); }
    };
    for (const p of L.periods) {
      if (p.y + p.h < lo) continue;
      if (p.y > hi) break;
      put(`p${p.a}`, () => {
        const style = `top:${p.y}px;height:${p.h}px`;
        if (p.quiet) return this.h("div", "period quiet", { style }, this.h("span", "", {}, this.narrow ? `${p.quiet} quiet` : `${p.quiet} quiet ${this.state.zoom}${p.quiet > 1 ? "s" : ""}`));
        const [name, sub] = periodName(periodStart(p.a, this.state.zoom), this.state.zoom), node = this.h("div", "period", { style }, this.h("div", "name", {}, name, this.h("small", "", {}, sub)));
        if (this.state.zoom === "quarter" || this.state.zoom === "year") for (const c of L.columns) {
          const n = c.slim ? 0 : p.items.filter((i) => i.layer === c.layer).length;
          if (n) node.append(this.h("span", "count", { style: `left:${c.itemX}px` }, String(n)));
        }
        return node;
      });
    }
    const shown: Place[] = [];
    for (const q of L.order) {
      if (q.y + q.h < lo) continue;
      if (q.y > hi) break;
      shown.push(q);
      put(q.item.id, () => this.note(q));
    }
    for (const [k, n] of this.live) if (!want.has(k)) { n.remove(); this.live.delete(k); }
    this.mark();
    this.lines(shown, top, view);
    const d = toDate(Math.min(L.dayAt(top + 4), L.periods[0].b - 1));
    this.el.title.textContent = Math.abs(top - this.todayY()) < 8 ? "Today" : this.state.zoom === "day" || this.state.zoom === "week" ? formatDay(d.getTime() / 864e5) : `${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
    const thumb = this.el.scrub.querySelector<HTMLElement>(".thumb"), track = this.el.scrub.clientHeight;
    if (thumb) { thumb.style.top = `${(top / L.height) * track}px`; thumb.style.height = `${Math.min(1, pane.clientHeight / L.height) * track}px`; }
  }

  private note(q: Place) {
    const t = q.item, who = t.people.map((p) => this.model!.personById.get(p)?.name).filter(Boolean).join(", ");
    const n = this.button(`it ${q.shape}${t.approx ? " fuzzy" : ""}${t.isPerson ? " person" : ""}`, "", { "data-item": t.id, "aria-label": `${t.title}, ${this.range(t)}`,
      style: `${this.tint(t.layer)};left:${q.x}px;top:${q.y}px;width:${q.w}px;height:${q.h}px` });
    if (q.shape !== "card") n.title = `${t.title}, ${this.range(t)}`;
    if (q.shape === "row") n.textContent = t.title;
    if (q.shape === "card") n.append(this.h("strong", "", {}, t.title), this.h("small", "", {}, this.range(t) + (who && !t.isPerson ? `, ${who}` : "")));
    return n;
  }

  private active() { return this.hovered ?? this.selected; }

  /** Works out what belongs with the active note, context or person; everything else fades. */
  private relate() {
    const a = this.active(), m = this.model;
    if (!a || !m) { this.related = null; return; }
    const items = new Set<string>(), contexts = new Set<string>();
    if (a.kind === "item") {
      const t = m.itemById.get(a.id);
      if (t) {
        items.add(t.id);
        t.ctx.forEach((c) => contexts.add(c));
        this.samePeople(t).forEach((o) => items.add(o.id));
        for (const o of m.items) if (o.ctx.some((c) => contexts.has(c))) items.add(o.id);
      }
    } else if (a.kind === "person") {
      for (const o of m.personById.get(a.id)?.items ?? []) { items.add(o.id); o.ctx.forEach((c) => contexts.add(c)); }
    } else {
      contexts.add(a.id);
      for (const o of m.items) if (o.ctx.includes(a.id)) items.add(o.id);
    }
    this.related = { items, contexts };
  }

  private mark() {
    const r = this.related, a = this.active();
    this.el.canvas.classList.toggle("focused", !!r);
    for (const n of this.live.values()) if (n.dataset.item) {
      n.classList.toggle("rel", !!r?.items.has(n.dataset.item));
      n.classList.toggle("on", a?.kind === "item" && a.id === n.dataset.item);
    }
    for (const n of Array.from(this.el.still.querySelectorAll<HTMLElement>(".cx"))) n.classList.toggle("rel", !!r?.contexts.has(n.dataset.context!));
  }

  private lines(shown: Place[], top: number, view: number) {
    const L = this.L!, m = this.model!, a = this.active(), under: Element[] = [], over: Element[] = [];
    const bars = new Map(L.bars.map((b) => [b.ctx.id, b])), color = this.color;
    if (this.state.strips) for (const feed of m.feeds) {
      const c = L.columns.find((k) => k.layer === feed.layer);
      if (!c || c.slim) continue;
      const step = this.state.zoom === "year" ? 7 : this.state.zoom === "quarter" ? 3 : 1, from = Math.floor(L.dayAt(top + view)) - step, to = Math.min(m.now, Math.ceil(L.dayAt(top)));
      for (let d = Math.floor(from / step) * step; d <= to; d += step) {
        const v: number[] = [];
        for (let k = 0; k < step; k++) { const n = feed.values.get(d + k); if (n !== undefined) v.push(n); }
        if (!v.length) continue;
        const y = L.yOf(d + step), tall = L.yOf(d) - y, w = 3 + ((v.reduce((p, n) => p + n, 0) / v.length - feed.min) / (feed.max - feed.min || 1)) * 13;
        under.push(this.svg("rect", { x: c.x + c.w - 4 - w, y: y - top, width: w, height: Math.max(0.6, tall - (tall > 3 ? 1 : 0)), fill: color(feed.layer), opacity: 0.5 }));
      }
    }
    const draw = new Set(shown);
    if (a) for (const id of this.related?.items ?? []) { const q = L.places.get(id); if (q && (a.id === id || (a.kind === "context" && q.item.ctx.includes(a.id)))) draw.add(q); }
    for (const q of draw) for (const id of q.item.ctx) {
      const b = bars.get(id), hot = !!a && (a.id === q.item.id || a.id === id);
      if (!b || (!this.state.lines && !hot)) continue;
      const cy = q.y + q.h / 2, by = clamp(cy, b.y + 4, b.y + b.h - 4);
      if (!hot && Math.abs(by - cy) > FAR) continue;   // written long before or after its context: only on hover
      const right = b.x < q.x, x1 = right ? b.x + b.w : b.x, x2 = right ? q.x : q.x + q.w, dx = (x2 - x1) / 2;
      const cross = b.ctx.layer !== q.item.layer, into = hot && cross ? over : under, stroke = color(b.ctx.layer);
      into.push(this.svg("path", { d: `M${x1} ${by - top}C${x1 + dx} ${by - top} ${x2 - dx} ${cy - top} ${x2} ${cy - top}`, fill: "none", stroke, "stroke-width": hot ? 2.5 : cross ? 1.6 : 1.2, opacity: hot ? 1 : a ? 0.1 : cross ? 0.75 : 0.45 }));
      if (cross) into.push(this.svg("circle", { cx: x2, cy: cy - top, r: 3, fill: stroke, opacity: hot ? 1 : a ? 0.1 : 0.8 }));
    }
    if (a?.kind === "person") {
      const list = (m.personById.get(a.id)?.items ?? []).map((t) => L.places.get(t.id)).filter((q): q is Place => !!q).sort((p, q) => p.y - q.y || p.x - q.x);
      const at = (q: Place) => [q.x + (q.shape === "dot" ? q.w / 2 : q.w - 9), q.y + q.h / 2 - top];
      list.forEach((q, i) => {
        const [x1, y1] = at(q);
        if (i < list.length - 1) {
          const [x2, y2] = at(list[i + 1]), k = Math.max(12, (y2 - y1) / 2);
          if (y2 > -50 && y1 < view + 50) over.push(this.svg("path", { d: `M${x1} ${y1}C${x1} ${y1 + k} ${x2} ${y2 - k} ${x2} ${y2}`, class: "thread" }));
        }
        if (y1 > -20 && y1 < view + 20) over.push(this.svg("circle", { cx: x1, cy: y1, r: 4.5, class: "knot" }));
      });
    }
    const t = a?.kind === "item" ? m.itemById.get(a.id) : null, from = t && L.places.get(t.id);
    if (t && from) for (const o of this.samePeople(t)) {
      const q = L.places.get(o.id);
      if (!q) continue;
      const y1 = from.y + from.h / 2 - top, y2 = q.y + q.h / 2 - top, x1 = from.x + from.w, x2 = q.x + q.w, bend = Math.min(L.width - 6, Math.max(x1, x2) + Math.min(70, 18 + Math.abs(y2 - y1) * 0.12));
      over.push(this.svg("path", { d: `M${x1} ${y1}C${bend} ${y1} ${bend} ${y2} ${x2} ${y2}`, class: "shared" }), this.svg("circle", { cx: x2, cy: y2, r: 3, class: "knot" }));
    }
    [under, over].forEach((kids, i) => {
      this.svgs[i].setAttribute("width", String(L.width));
      this.svgs[i].setAttribute("height", String(Math.max(0, view)));
      this.svgs[i].replaceChildren(...kids);
    });
  }

  private drawScrub() {
    const L = this.L!, track = this.el.scrub.clientHeight, kids: HTMLElement[] = [this.h("div", "thumb")], size = Math.max(1, Math.floor(track / 5));
    const bins = new Array<number>(size).fill(0);
    for (const q of L.order) bins[Math.min(size - 1, Math.floor((q.y / L.height) * size))]++;
    const most = Math.max(1, ...bins);
    bins.forEach((n, i) => n && kids.push(this.h("i", "", { style: `top:${i * 5}px;width:${3 + (n / most) * 10}px` })));
    const last = toDate(L.periods.at(-1)!.a).getUTCFullYear();
    let prev = -99;
    for (let y = toDate(L.periods[0].b - 1).getUTCFullYear(); y >= last; y--) {
      const at = (L.yOf(Math.min(L.periods[0].b, Date.UTC(y + 1, 0, 1) / 864e5)) / L.height) * track + 9;
      if (at - prev > 17) { kids.push(this.h("span", "", { style: `top:${at}px` }, String(y))); prev = at; }
    }
    this.el.scrub.replaceChildren(...kids);
  }

  // --- panels ---

  private panel(which: "filters" | "picker" | "info" | null) {
    this.el.filters.hidden = which !== "filters";
    this.el.picker.hidden = which !== "picker";
    if (which !== "info") this.el.info.hidden = true;
    this.el.cog.setAttribute("aria-expanded", String(which === "filters"));
    this.el.who.setAttribute("aria-expanded", String(which === "picker"));
  }

  private entry(t: Item) {
    return this.button("entry", this.h("span", "", {}, t.title, this.h("small", "", {}, this.range(t))), { "data-goto": t.id, style: this.tint(t.layer) });
  }
  private contextEntry(c: Context, note = "") {
    return this.button("entry", this.h("span", "", {}, c.name, ...(note ? [this.h("small", "", {}, note)] : [])), { "data-context": c.id, style: this.tint(c.layer) });
  }
  private section(title: string, kids: HTMLElement[]) { return kids.length ? [this.h("h4", "", {}, title), ...kids] : []; }

  private select(a: Active) {
    this.selected = a;
    this.hovered = null;
    const p = a?.kind === "person" ? this.model!.personById.get(a.id) : null;
    this.el.who.textContent = p ? p.name : "People";
    this.el.who.classList.toggle("on", !!p);
    this.relate();
    this.drawInfo();
    this.draw();
  }

  private drawInfo() {
    const a = this.selected, m = this.model, box = this.el.info, found = a && m && this.lookup(a);
    if (!a || !m || !found) { box.hidden = true; return; }
    const h = this.h, head = (title: string, sub: string, path: string | null) => [
      this.button("close", "×", { "data-do": "close", "aria-label": "Close" }), h("h3", "", {}, title), h("p", "", {}, sub),
      ...(path ? [this.button("btn open", "Open note", { "data-open": path })] : []),
    ];
    let kids: HTMLElement[];
    if (a.kind === "item") {
      const t = found as Item;
      const on = m.contexts.filter((c) => c.from <= t.at && c.to > t.at || t.ctx.includes(c.id)).sort((p, q) => Number(t.ctx.includes(q.id)) - Number(t.ctx.includes(p.id)));
      const near = m.items.filter((o) => o !== t && o.layer !== t.layer && Math.abs(o.at - t.at) <= NEAR_DAYS && this.shows(o)).sort((p, q) => Math.abs(p.at - t.at) - Math.abs(q.at - t.at)).slice(0, NEAREST);
      const who = t.people.map((p) => m.personById.get(p)!).filter(Boolean);
      kids = [...head(t.title, `${cap(this.range(t))}, ${t.layer}, ${t.type}`, t.id)];
      if (who.length) kids.push(h("div", "chips", {}, ...who.map((p) => this.button("chip", p.name, { "data-person": p.id }))));
      kids.push(...this.section("What was going on", on.map((c) => this.contextEntry(c, t.ctx.includes(c.id) ? "this note belongs to it" : ""))),
        ...this.section("Within three weeks, in other layers", near.map((o) => this.entry(o))),
        ...this.section("Nearest notes with the same people", this.samePeople(t).map((o) => this.entry(o))));
    } else if (a.kind === "person") {
      const p = found as Person, notes = p.items.filter((i) => !i.isPerson || i.id !== p.id), shared = new Set(notes.flatMap((n) => n.ctx));
      const met = p.start ? `Met ${p.approx ? "around " : ""}${formatDate(p.start)}. ` : "No date for when you met. ";
      const count = notes.length ? `${plural(notes.length, "note")}, from ${formatDate(notes.at(-1)!.start)} to ${formatDate(notes[0].start)}.` : "No dated notes mention them yet.";
      kids = [...head(p.name, met + count, p.hasNote ? p.id : null),
        ...this.section("Contexts you shared", m.contexts.filter((c) => shared.has(c.id)).map((c) => this.contextEntry(c))), ...this.section("Notes", notes.map((n) => this.entry(n)))];
    } else {
      const c = found as Context, notes = m.items.filter((i) => i.ctx.includes(c.id));
      kids = [...head(c.name, `${cap(this.range(c))}, ${c.layer}`, c.id), ...this.section(plural(notes.length, "note"), notes.map((n) => this.entry(n)))];
    }
    box.replaceChildren(...kids);
    this.panel("info");
    box.hidden = false;
    box.scrollTop = 0;
  }

  private check(label: string, on: boolean, kind: string, value: string, layer?: string) {
    const input = this.h("input", "", { type: "checkbox", "data-check": kind, "data-value": value }) as HTMLInputElement;
    input.checked = on;
    return this.h("label", "", layer ? { style: this.tint(layer) } : {}, input, label);
  }

  private drawFilters() {
    const s = this.state, m = this.model!, h = this.h, group = (title: string, open: boolean, ...kids: HTMLElement[]) => h("details", "", { open: open ? "" : null }, h("summary", "", {}, title), ...kids);
    const search = h("input", "", { type: "search", placeholder: "Search titles, people, contexts", "aria-label": "Search", "data-search": "notes" }) as HTMLInputElement;
    search.value = this.query;
    const ctxs = [...m.contexts].sort((a, b) => m.layers.indexOf(a.layer) - m.layers.indexOf(b.layer) || b.to - a.to);
    this.el.filters.replaceChildren(search,
      group("Layers", true, ...m.layers.map((l) => this.check(cap(l), !s.hiddenLayers.includes(l), "hiddenLayers", l, l))),
      group("Contexts", true, h("input", "", { type: "search", placeholder: "Find a context", "aria-label": "Find a context", "data-search": "contexts" }),
        h("div", "two", {}, this.button("link", "All", { "data-do": "all" }), this.button("link", "None", { "data-do": "none" })),
        ...ctxs.map((c) => this.check(c.name, !s.hiddenContexts.includes(c.id), "hiddenContexts", c.id, c.layer)), this.check("Notes without a context", s.loose, "flag", "loose")),
      group("Types", false, ...m.types.map((t) => this.check(cap(t), !s.hiddenTypes.includes(t), "hiddenTypes", t))),
      group("Display", true, this.check("Always show context lines", s.lines, "flag", "lines"), this.check("Collapse quiet periods", s.collapse, "flag", "collapse"),
        ...(m.feeds.length ? [this.check(`Daily strips (${m.feeds.map((f) => f.metric.replace(/_/g, " ")).join(", ")})`, s.strips, "flag", "strips")] : [])),
      ...(m.undated ? [h("p", "muted", {}, `${plural(m.undated, "note")} without a usable start date ${m.undated === 1 ? "isn't" : "aren't"} shown.`)] : []),
      ...(m.unknownLayer ? [h("p", "muted", {}, `${plural(m.unknownLayer, "note")} ${m.unknownLayer === 1 ? "uses" : "use"} a layer the schema doesn't list, and ${m.unknownLayer === 1 ? "is" : "are"} shown in another column.`)] : []));
  }

  private openPeople() {
    const h = this.h, orders = { recent: "Recent", most: "Most notes", name: "Name" };
    this.select(null);
    this.el.picker.replaceChildren(h("input", "", { type: "search", placeholder: "Find a person", "aria-label": "Find a person", "data-search": "people" }),
      h("div", "seg", { role: "group", "aria-label": "Order" }, ...Object.entries(orders).map(([k, v]) => this.button("", v, { "data-order": k }))), h("div", "list"));
    this.drawPeople();
    this.panel("picker");
    this.el.picker.querySelector("input")!.focus();
  }

  private drawPeople() {
    const m = this.model!, L = this.L!, pane = this.el.pane, box = this.el.picker, q = fold(box.querySelector("input")!.value.trim());
    const from = L.dayAt(pane.scrollTop + pane.clientHeight - HEAD), to = L.dayAt(pane.scrollTop), first = m.items.at(-1)?.at ?? m.now, span = Math.max(1, Math.max(m.now, m.items[0]?.at ?? 0) - first);
    const latest = (p: Person) => p.items[0]?.at ?? -Infinity, names = (a: Person, b: Person) => a.name.localeCompare(b.name);
    const by = { recent: (a: Person, b: Person) => (latest(a) === latest(b) ? 0 : latest(b) - latest(a)) || names(a, b), most: (a: Person, b: Person) => b.items.length - a.items.length || names(a, b), name: names }[this.order];
    const list = m.people.filter((p) => fold(p.name).includes(q)).sort(by), here = q ? [] : list.filter((p) => p.items.some((i) => i.at <= to && i.at >= from)).slice(0, NEAREST);
    const row = (p: Person) => {
      const svg = this.svg("svg", { viewBox: "0 0 200 7", preserveAspectRatio: "none", "aria-hidden": "true" });
      svg.append(this.svg("path", { d: "M0 3.5H200", class: "track" }), ...p.items.map((t) => this.svg("rect", { x: 198 - ((t.at - first) / span) * 198, y: 0, width: 2, height: 7, fill: this.color(t.layer) })));
      return this.button("who", this.h("span", "", {}, p.name, this.h("small", "", {}, plural(p.items.filter((i) => i.id !== p.id).length, "note"))), { "data-person": p.id }).appendChild(svg).parentElement!;
    };
    for (const b of Array.from(box.querySelectorAll<HTMLElement>("[data-order]"))) b.setAttribute("aria-pressed", String(b.dataset.order === this.order));
    box.querySelector(".list")!.replaceChildren(...(here.length ? [this.h("h4", "", {}, "On screen now"), ...here.map(row), this.h("h4", "", {}, `Everyone, ${list.length}`)] : []),
      ...(list.length ? list.map(row) : [this.h("p", "muted", {}, "No one by that name.")]));
  }

  private showPerson(id: string) {
    this.panel(null);
    this.select({ kind: "person", id });
    const L = this.L!, pane = this.el.pane, top = pane.scrollTop, list = this.model!.personById.get(id)!.items.map((i) => L.places.get(i.id)).filter((q): q is Place => !!q);
    if (!list.length || list.some((q) => q.y >= top && q.y < top + pane.clientHeight - HEAD)) return;
    this.scrollTo(list.sort((a, b) => Math.abs(a.y - top) - Math.abs(b.y - top))[0]);
  }

  private scrollTo(q: Place | undefined) {
    if (!q) return;
    const calm = this.win.matchMedia("(prefers-reduced-motion: reduce)").matches;
    this.el.pane.scrollTo({ top: q.y - this.el.pane.clientHeight * 0.35, behavior: calm ? "auto" : "smooth" });
  }

  // --- input ---

  private events() {
    const { root, el } = this;
    root.addEventListener("click", (e) => this.click(e));
    root.addEventListener("auxclick", (e) => { const id = (e.target as Element).closest<HTMLElement>("[data-item]")?.dataset.item; if (id && e.button === 1) this.host.open(id, true); });
    root.addEventListener("dblclick", (e) => { const n = (e.target as Element).closest<HTMLElement>(".canvas [data-item], .canvas [data-context]"); if (n) this.host.open((n.dataset.item ?? n.dataset.context)!, true); });
    root.addEventListener("keydown", (e) => this.key(e));
    root.addEventListener("input", (e) => {
      const input = e.target as HTMLInputElement, what = input.dataset.search, q = fold(input.value.trim());
      if (what === "notes") this.keepDate(() => (this.query = q));
      else if (what === "people") this.drawPeople();
      else if (what === "contexts") for (const n of Array.from(el.filters.querySelectorAll<HTMLElement>("[data-check=hiddenContexts]"))) n.parentElement!.hidden = !fold(n.parentElement!.textContent!).includes(q);
    });
    root.addEventListener("change", (e) => {
      const input = e.target as HTMLInputElement, { check, value } = input.dataset;
      if (!check || value === undefined) return;
      this.keepDate(() => {
        if (check === "flag") this.state[value as "loose" | "lines" | "strips" | "collapse"] = input.checked;
        else { const k = check as "hiddenLayers" | "hiddenContexts" | "hiddenTypes"; this.state[k] = input.checked ? this.state[k].filter((v) => v !== value) : [...this.state[k], value]; }
      });
    });
    el.pane.addEventListener("scroll", this.redraw, { passive: true });
    el.pane.addEventListener("wheel", (e) => {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      this.wheel += e.deltaY;
      if (Math.abs(this.wheel) < 40) return;
      const step = Math.sign(this.wheel);
      this.wheel = 0;
      this.zoomBy(step, e.clientY - el.pane.getBoundingClientRect().top - HEAD);
    }, { passive: false });
    const over = (e: MouseEvent | null) => {
      const n = e && (e.target as Element).closest<HTMLElement>("[data-item],[data-context]");
      const next: Active = !n ? null : n.dataset.item ? { kind: "item", id: n.dataset.item } : { kind: "context", id: n.dataset.context! };
      if (e && n?.dataset.item) this.host.hover(e, n, n.dataset.item);
      if (next?.id === this.hovered?.id) return;
      this.hovered = next;
      this.relate();
      this.redraw();
    };
    if (this.win.matchMedia("(hover: hover)").matches) {
      el.canvas.addEventListener("mouseover", over);
      el.canvas.addEventListener("mouseleave", () => over(null));
    }
    const scrub = (e: PointerEvent) => { const r = el.scrub.getBoundingClientRect(); if (this.L) el.pane.scrollTop = ((e.clientY - r.top) / r.height) * this.L.height - el.pane.clientHeight / 2; };
    el.scrub.addEventListener("pointerdown", (e) => { el.scrub.setPointerCapture(e.pointerId); scrub(e); });
    el.scrub.addEventListener("pointermove", (e) => { if (e.buttons) scrub(e); });
  }

  private zoomBy(step: number, at?: number) {
    const z = ZOOMS[clamp(ZOOMS.indexOf(this.state.zoom) + step, 0, ZOOMS.length - 1)];
    if (z !== this.state.zoom) this.keepDate(() => (this.state.zoom = z), at);
  }

  private click(e: MouseEvent) {
    const n = (e.target as Element).closest<HTMLElement>("[role=button]");
    if (!this.model || !this.L) return;
    if (!n) { if ((e.target as Element).closest(".canvas")) { this.select(null); this.panel(null); } return; }
    const d = n.dataset, m = this.model;
    if (d.item && (e.metaKey || e.ctrlKey)) return this.host.open(d.item, true);
    if (d.item) { const t = m.itemById.get(d.item)!; return this.select(t.isPerson ? { kind: "person", id: t.id } : { kind: "item", id: t.id }); }
    if (d.context) return this.select({ kind: "context", id: d.context });
    if (d.person) return this.showPerson(d.person);
    if (d.goto) { this.select({ kind: "item", id: d.goto }); return this.scrollTo(this.L.places.get(d.goto)); }
    if (d.open) return this.host.open(d.open, true);
    if (d.zoom) return this.keepDate(() => (this.state.zoom = d.zoom as Zoom));
    if (d.layer) return this.keepDate(() => (this.state.focus = this.state.focus === d.layer && !this.narrow ? null : d.layer!));
    if (d.order) { this.order = d.order as typeof this.order; return this.drawPeople(); }
    if (d.do === "today") this.el.pane.scrollTo({ top: this.todayY() });
    else if (d.do === "close") this.select(null);
    else if (d.do === "people") { if (this.el.picker.hidden) this.openPeople(); else this.panel(null); }
    else if (d.do === "filters") { if (this.el.filters.hidden) { this.select(null); this.drawFilters(); this.panel("filters"); } else this.panel(null); }
    else if (d.do === "all" || d.do === "none") { this.keepDate(() => (this.state.hiddenContexts = d.do === "all" ? [] : m.contexts.map((c) => c.id))); this.drawFilters(); }
  }

  private key(e: KeyboardEvent) {
    const t = e.target as HTMLElement, typing = t.matches("input"), people = !this.el.picker.hidden && this.el.picker.contains(t);
    if (e.key === "Escape") { this.panel(null); this.select(null); this.el.pane.focus(); return; }
    if (people) {
      const rows = Array.from(this.el.picker.querySelectorAll<HTMLElement>(".who")), i = rows.indexOf(t);
      if (e.key === "Enter" && typing) { e.preventDefault(); if (rows[0]) this.showPerson(rows[0].dataset.person!); return; }
      if (e.key === "ArrowDown") { e.preventDefault(); rows[Math.min(rows.length - 1, i + 1)]?.focus(); return; }
      if (e.key === "ArrowUp") { e.preventDefault(); (i > 0 ? rows[i - 1] : this.el.picker.querySelector("input")!).focus(); return; }
    }
    if (typing) return;
    if ((e.key === "Enter" || e.key === " ") && t.matches("[role=button]")) { e.preventDefault(); t.click(); return; }
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === "-") this.zoomBy(1);
    else if (e.key === "+" || e.key === "=") this.zoomBy(-1);
  }
}
