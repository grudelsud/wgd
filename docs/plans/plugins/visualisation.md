# plan: visualisation

Groundwork: requirements, research and a proposed layout. The first version of the plugin is built, in `obsidian/`, and is being tried on a real vault. It isn't released.

An Obsidian plugin that shows the vault as a timeline and a connected graph at once: a graph that evolves through time.

## what it should do

From [about](../../about.md) and [implementation](../../implementation.md):

- zoom in and out of time
- switch layers and contexts on and off
- show the results of a query, and how the notes are connected through time
- show what is shared with whom
- show rich text and images in the nodes

For the first version (2026-12-25):

- read-only
- a vertical timeline: today at the top, scrolling down goes back in time, like Google Photos
- day, week, month, quarter and year resolution
- connections between elements are visible
- a simple control panel, like the one in Obsidian's graph view, to switch contexts and layers on and off

## what the schema already gives it

- `start`, `end` and `approx` place items on the timeline
- `layer` switches layers on and off
- `contexts` and `people` become graph edges
- `visibility` and `shared_with` say what is shared with whom

## research (2026-12-25)

No tool found combines a Google Photos-style vertical scroll with connections between items. The pieces exist separately.

| reference | worth borrowing | doesn't fit |
|---|---|---|
| [The Museum of the World](https://experiments.withgoogle.com/the-museum-of-the-world) (British Museum and Google; no longer online, seen in a screenshot) | time on one axis, one coloured column per continent on the other, items as dots, a small panel of themes to filter by | 3D perspective: far items shrink and labels are lost |
| [tau](https://github.com/easyontheice/tau), Obsidian plugin, MIT, canvas | vertical, continuous zoom, spans as ribbons, curved, stepped and dashed links between notes | oldest at the top in its screenshot, items placed by hand, long diagonal links that cross everything |
| [Git commit graphs](https://pvigier.github.io/2019/05/06/commit-graph-drawing-algorithms.html) | connections as parallel vertical lanes, reused when they end, beside a newest-first list | one row per item, no sense of duration |
| [Immich, how to scroll like Google Photos](https://ark.sudovanilla.org/Infrastructure/immich/src/commit/d31b35873f357d2a58a68fef58b27c07e3e9fa4c/web/how-to-scroll-like-google.md) | month sections with a height estimated from how much they contain, and a scrollbar built from those heights | no connections |
| [TimeSets](https://vis4sense.github.io/timesets/paper.pdf) | groups as coloured areas; dense events trimmed, then aggregated. In a 30-person study it was more accurate than a line-based method (KelpFusion), and no faster | horizontal |
| [Vertical arc diagram](https://d3-graph-gallery.com/graph/arc_vertical.html) | curved links beside a vertical list | unreadable with many links |
| [TimelineLayout](https://github.com/pengd0t/TimelineLayout), Obsidian plugin | a zig-zag gap for skipped empty time | cards placed by hand on a Canvas, no links |

Also:

- [Timelines Revisited](https://timelinesrevisited.github.io) surveys 263 timelines. It separates a chronological scale (distance is time) from a sequential one (distance is order), and suggests moving between them.
- [Ten online timeline designs](https://www.tiki-toki.com/blog/entry/ten-amazing-online-timeline-designs/): besides the Museum, Histography (dots that open into panels) and Evolution of the Web (hovering one branch fades the others) are the useful ones.
- [A study of uncertain time intervals](https://www.pubmed.gov/26529717/) recommends a lighter colour for the uncertain part when people judge bounds and durations (read in a search summary only).
- Not read, because the sites refused: [Building the Google Photos web UI](https://medium.com/google-design/45b714dfbed1), and [Continuum](https://eprints.soton.ac.uk/263818/), on relationships across periods and zoom levels.
- Obsidian lets plugins [register a Bases view](https://docs.obsidian.md/plugins/guides/bases-view) (API since 1.10.0).

Earlier notes on other tools are in [implementation](../../implementation.md).

## proposed layout

```
          life         work        health      knowledge     world
 today ┌──────────┬────────────┬────────────┬───────────┬────────────┐
  Dec  │ ■ note   │ ┃ new job  │ ░          │           │ ┃ Ukraine  │
  2026 │ ■ note ──┼─┨          │ ░          │ ■ bookmark│ ┃ war      │
       ├──────────┼─┃──────────┼─░──────────┼───────────┼─┃──────────┤
  Nov  │          │ ┃ ■ note   │ ░ ■ note   │           │ ┃ ■ note   │
  2026 │ ■ note   │ ╵          │ ░          │ ■ note ───┼─┨          │
```

- **Time runs down, layers run across.** Every note has exactly one layer and there are only five, so each note has one place. Hiding a layer gives its width to the others.
- **Contexts are bars inside their own layer's column**, from `start` to `end`. They can't be the columns: there can be any number of them, and a note can have several or none.
- **Connections go from a note to its context's bar.** One that crosses columns shows something from one part of life touching another. Contexts show theirs lightly; links through people and between notes appear on hover or selection, and the rest fades.
- **Zoom changes the detail:** cards by day and week, titles by month, dots, contexts and counts by quarter and year.
- **Daily feeds are condensed** into a strip in their column (`░`), because one feed alone adds 365 notes a year.
- **Fuzzy dates** get a lighter end.
- **Control panel:** search, layers, contexts, types and display.

## decided with the prototype (2026-12-25)

- **Height follows content**, to be confirmed on real notes. By true time, a busy fortnight drifted about two months from its dates. The busiest column in a period sets where each date sits, and the other columns follow, so dates line up across layers.
- **Month is the default zoom.**
- **People have their own selector**, outside the control panel, because a vault can hold hundreds. In the prototype it's a searchable picker: people in the notes on screen first, then everyone by most recent, most notes or name, each with a small strip of when they appear and in which layers.

Proposed, not confirmed yet:

- **People are threads, not columns or bars.** Selecting a person draws a line through every note that lists them, across layers. A `person` note with a `start` also appears as a marker, "Met …", in its layer's column. One without a `start` has no marker, and is reached from a note or the people selector.
- **The contexts list has a search**, because it grows too.
- **Narrow panes** show one column in full and shrink the others to dots; tapping a header switches.

## first version (2026-12-25)

A view of its own, built in this repo and linked into a vault while it's being worked on. It reads the schema and the notes' frontmatter, never their text, and writes nothing to the vault. It has the five zooms, layer columns, context bars, the control panel, the people selector and a details panel that opens the note.

What a real vault changed (about 310 notes, 12 contexts, 52 people and 560 days of Oura, 2003 to 2027):

- Sized by content, the month view is about 12 screens. The tallest month fills half of one.
- A type with a number field and mostly consecutive days becomes a strip, whatever it's called.
- Notes can be in the future, so a line marks today and the view opens there.
- Half the people have no start date, so the selector is the only way to reach them.
- Few notes cross layers (7 of the 149 with a context), so those lines are rare. Lines to a context far from the note's date show only on hover.
- Work has four contexts at once at its busiest, which leaves little width for titles. Widening the column helps.

## open decisions

- Whether it moves to its own repo when released. Obsidian's community directory expects `manifest.json` at the root and tags without a `v`.
- Whether to offer a Bases view later, which would come with Obsidian's own filters.
- What the year view shows. Dots say how busy a year was, not what mattered, and nothing in the schema marks a note as important.
- How long-running contexts are drawn, so that a job or a war lasting years doesn't dominate its column.
