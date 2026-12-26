# docs

- [about.md](about.md) and [implementation.md](implementation.md) are free-form notes: the vision and the technical direction. They're inspiration for the plans, not plans themselves.
- `plans/` says what is built and what comes next.

## plans

| plan | covers | state |
|---|---|---|
| [core](plans/core.md) | schema, init, capture, ask, backfill, tidy | built (0.1.0) |
| [oura](plans/plugins/oura.md) | daily notes from the Oura ring | built (0.2.0) |
| [health check](plans/plugins/health-check.md) | weekly report across health trackers | built (0.2.0) |
| [music](plans/plugins/music.md) | Spotify listening and playlists, discovery, ListenBrainz | listening and playlists built (0.3.0); discovery open |
| [visualisation](plans/plugins/visualisation.md) | timeline and graph inside Obsidian | first version built, being tried on a real vault |

Ideas without a plan: LinkedIn connections, photos.

## where things go

- **Core** is whatever every vault needs: the content schema, setting up a vault, and managing and querying its content.
- **A plugin** adds one source, report or view on top of core, and has one file in `plans/plugins/`. Feeds and reports ship inside the wgd Claude Code plugin; the visualisation will be an Obsidian plugin.
- A new plugin gets a file when there's something to write down, and a row in the table above. Until then it's a line under ideas.
