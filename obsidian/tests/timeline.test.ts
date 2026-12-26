import assert from "node:assert/strict";
import { test } from "node:test";
import { dayNumber, formatDate, parseDate, periodEnd, periodStart, ZOOMS } from "../src/dates.ts";
import { layout, type LayoutOptions } from "../src/layout.ts";
import { buildModel, type RawNote } from "../src/model.ts";
import { textOn } from "../src/color.ts";
import { NOW, resolverFor, sample, schema } from "./sample.ts";

const notes = sample(), model = buildModel(notes, schema, resolverFor(notes), NOW);
const lay = (o: Partial<LayoutOptions> = {}) => layout({ model, items: model.items, contexts: model.contexts, layers: model.layers, width: 1100, zoom: "month", narrow: false, focus: null, collapse: true, strips: true, ...o });

test("partial dates cover the span their precision implies", () => {
  assert.deepEqual(parseDate("2024"), { lo: dayNumber(2024), hi: dayNumber(2025), at: dayNumber(2024) + 0.5 });
  assert.equal(parseDate("2024-02")!.hi, dayNumber(2024, 2));
  assert.equal(parseDate(2019)!.lo, dayNumber(2019), "Obsidian gives a bare year as a number");
  assert.ok(parseDate("2024-03-12T09:00")!.at < parseDate("2024-03-12T18:00")!.at);
  for (const bad of ["2025-02-31", "2025-13", "ongoing", "", null, "12/03/2024"]) assert.equal(parseDate(bad), null, String(bad));
  assert.equal(formatDate("2024-03-12T09:00"), "12 Mar 2024");
});

test("periods tile time at every zoom", () => {
  for (const z of ZOOMS) for (let d = dayNumber(2023, 11, 20); d < dayNumber(2025, 0, 10); d++) {
    const a = periodStart(d, z);
    assert.ok(a <= d && d < periodEnd(a, z));
    assert.equal(periodStart(a, z), a);
    assert.equal(periodStart(periodEnd(a, z), z), periodEnd(a, z));
  }
});

test("the model follows the schema and skips what can't be placed", () => {
  assert.equal(model.undated, 2);
  assert.ok(!model.items.some((i) => i.id.startsWith("templates/")));
  assert.deepEqual(model.feeds.map((f) => [f.type, f.metric, f.values.size]), [["ring-day", "score", 400]], "daily notes become a strip, weekly reports don't");
  assert.ok(!model.items.some((i) => i.type === "ring-day") && model.items.some((i) => i.type === "week-report"));
  assert.equal(model.items.find((i) => i.id.includes("number 1."))!.title, "The letter number 1", "a leading date is dropped from the title");
});

test("people come from person notes and from mentions", () => {
  const bruno = model.people.find((p) => p.name === "Bruno")!, someone = model.people.find((p) => p.name === "Someone new")!;
  assert.equal(bruno.start, "");
  assert.ok(!model.items.some((i) => i.id === bruno.id), "no marker without a start date");
  assert.ok(!someone.hasNote && someone.items.length > 0);
  assert.ok(model.items.find((i) => i.id === "people/Ada.md")!.isPerson);
});

test("renamed context and person types still work", () => {
  const s = { ...schema, common: { ...schema.common, contexts: { target: "chapter" }, people: { target: "friend" } }, types: { note: {}, chapter: {}, friend: {} } };
  const raw: RawNote[] = [{ path: "c.md", name: "c", fm: { type: "chapter", start: 2020 } }, { path: "f.md", name: "f", fm: { type: "friend" } }, { path: "n.md", name: "n", fm: { type: "note", start: "2020-05", contexts: "[[c]]", people: ["[[f]]"] } }];
  const m = buildModel(raw, s, resolverFor(raw), NOW);
  assert.equal(m.contexts.length, 1);
  assert.equal(m.personById.get("f.md")!.items.length, 1);
  assert.deepEqual(m.itemById.get("n.md")!.ctx, ["c.md"]);
});

for (const zoom of ZOOMS) for (const [name, o] of Object.entries<Partial<LayoutOptions>>({ wide: {}, narrow: { width: 340, narrow: true }, focused: { focus: "work" }, open: { collapse: false } }))
  test(`layout holds together: ${zoom}, ${name}`, () => {
    const L = lay({ zoom, ...o });
    assert.equal(L.places.size, model.items.length);
    L.order.forEach((p, i) => {
      for (let j = i + 1; j < L.order.length && L.order[j].y < p.y + p.h; j++) {
        const q = L.order[j];
        assert.ok(p.x + p.w <= q.x + 0.01 || q.x + q.w <= p.x + 0.01 || q.y >= p.y + p.h - 0.01, `${p.item.id} overlaps ${q.item.id}`);
      }
      const period = L.periods.find((k) => k.a <= p.item.day && p.item.day < k.b)!;
      assert.ok(p.y >= period.y && p.y + p.h <= period.y + period.h, `${p.item.id} leaves its period`);
    });
    for (const layer of model.layers) {
      const col = L.order.filter((p) => p.layer === layer && p.shape !== "dot");
      for (let i = 1; i < col.length; i++) assert.ok(col[i - 1].item.at >= col[i].item.at, "newest first");
    }
    let prev = Infinity;
    for (let y = 0; y < L.height - 60; y += 37) { const d = L.dayAt(y); assert.ok(d <= prev + 1e-9, "scrolling down goes back in time"); prev = d; }
    for (let d = NOW; d > NOW - 3000; d -= 7) assert.ok(Math.abs(L.dayAt(L.yOf(d)) - d) < 1e-6, `round trip for day ${d}`);
  });

test("a short context lines up with its notes", () => {
  const L = lay(), bar = L.bars.find((b) => b.ctx.name === "Kyoto trip")!, own = L.order.filter((p) => p.item.ctx.includes(bar.ctx.id) && p.layer === "life" && p.item.title.startsWith("Kyoto"));
  assert.equal(own.length, 11);
  for (const p of own) assert.ok(p.y + p.h / 2 >= bar.y && p.y + p.h / 2 <= bar.y + bar.h);
});

test("thousands of notes lay out quickly", () => {
  const many = sample(10000), m = buildModel(many, schema, resolverFor(many), NOW), t = performance.now();
  layout({ model: m, items: m.items, contexts: m.contexts, layers: m.layers, width: 1100, zoom: "month", narrow: false, focus: null, collapse: true, strips: true });
  assert.ok(performance.now() - t < 500);
});

test("an empty vault still lays out", () => {
  const m = buildModel([], schema, () => null, NOW);
  assert.ok(layout({ model: m, items: [], contexts: [], layers: m.layers, width: 800, zoom: "month", narrow: false, focus: null, collapse: true, strips: true }).height > 0);
});

test("layers come from the schema, and a removed one never hides a note", () => {
  const s = { common: { layer: { values: ["family", "work", "garden"], colors: { garden: "#3a8f4d", work: "red;x", family: null } } }, types: { note: { default_layer: "life" }, plant: { default_layer: "garden" }, context: { default_layer: "life" } } };
  const raw: RawNote[] = [["a", "note", "work"], ["b", "plant", undefined], ["c", "plant", "life"], ["d", "note", "life"], ["e", "context", "life"]].map(([n, type, layer]) => ({ path: `${n}.md`, name: n!, fm: { type, layer, start: "2026-05" } }));
  const m = buildModel(raw, s, () => null, NOW), L = lay({ model: m, items: m.items, contexts: m.contexts, layers: m.layers });
  assert.deepEqual(L.columns.map((c) => c.layer), ["family", "work", "garden"]);
  assert.deepEqual(Object.fromEntries(m.items.map((i) => [i.title, i.layer])), { a: "work", b: "garden", c: "garden", d: "family" });
  assert.equal(L.places.size, 4);
  assert.equal(L.bars.length, 1);
  assert.equal(m.unknownLayer, 3);
  assert.deepEqual([...m.colors], [["garden", "#3a8f4d"]], "only hex colours are used");
});

test("text stays readable on a chosen colour", () => {
  assert.equal(textOn("#ffe066"), "#1b1c18");
  assert.equal(textOn("#123"), "#fff");
});
