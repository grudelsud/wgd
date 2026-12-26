# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

wgd ("when grand*a died") is a personal lifelog built on Obsidian. It holds notes, people, contexts and health data (the Oura feed and weekly health checks), music listening (Spotify and weekly listening notes), and later bookmarks and photos, all on a timeline, and lets the user query them as a graph that evolves through time.

- `docs/about.md` is the product vision.
- `docs/implementation.md` is the technical direction and the prior art already reviewed.
- `docs/README.md` is the index of the plans and their state: `docs/plans/core.md` for the schema and managing content, and one file per plugin (feed, report or view) in `docs/plans/plugins/`. Keep the index's state column current. `about.md` and `implementation.md` are the user's own free-form notes; don't restructure them.

**This repo is the tool, never the content.** It is a Claude Code plugin named `wgd` that gets installed into a separate Obsidian vault. Never create vault content (notes, people, contexts) in this repo. Test vaults go in temp directories.

## Commands

```bash
uv run --with pytest --with pyyaml pytest tests/                 # all tests
uv run --with pytest --with pyyaml pytest tests/ -k apply        # a single test
claude plugin validate .                                         # check the plugin manifest

cd obsidian && npm ci                                            # the Obsidian plugin: set up once
npm run dev                                                      # rebuild main.js on every change
npm run build && npm test                                        # type-check, bundle, test

# use the plugin on a vault, running from inside the vault
claude --plugin-dir ~/Projects/personal/wgd                      # dev: loads skills from this repo
claude plugin marketplace add ~/Projects/personal/wgd && claude plugin install wgd@wgd --scope project
```

CI (`.github/workflows/tests.yml`) runs the tests on Ubuntu and macOS for every push and pull request.

To release, bump `version` in `.claude-plugin/plugin.json` and push to main. `.github/workflows/release.yml` runs the tests, then tags `v<version>` and publishes a GitHub release listing the commits since the previous tag (commits starting `CI:` are left out). Commit subjects are the release notes, so write them for users.

Each script under `scripts/` is a uv inline script (PyYAML) that takes the vault path as its first argument, e.g. `uv run scripts/validate.py <vault>`. To try the Oura feed without network or credentials, put records in a test vault's `.wgd/cache/oura/<day>.json` and run `oura.py <vault> --from-cache`. For music, run `music.py <vault> --import <folder>` on a test export, or put plays in `.wgd/cache/music/export/<day>.jsonl`, then `listening.py <vault> --write`; `music.py` itself is stdlib only, so the launchd collector can run a copy of it.

## Architecture

- **The vault owns its schema.** `/wgd:init` copies `defaults/schema.yaml` to `<vault>/.wgd/schema.yaml`. From then on the vault's copy is the source of truth, and `/wgd:add-type` and `/wgd:discover` extend it. The intended order for a vault with content is init → discover → (tidy) → backfill → tidy. Nothing in `scripts/` hardcodes types or fields, except that a feed or report script names the one type it owns (`oura-day`, `health-check`, `listening-week`, `playlist`); everything else reads the vault's schema through `wgdlib.load_schema` and `wgdlib.fields_for`, which merges the common fields with a type's overrides.
- **Generated files**: `scripts/render.py` produces these from the schema, and re-running it is safe:
  - `templates/<type>.md`
  - `views/Everything.base`: an Obsidian Base with a timeline, an ongoing view and one view per type, showing the type's `columns` if it lists them, otherwise all its own fields. wgd owns this file and overwrites it when the schema changes, because Obsidian rewrites `.base` YAML itself and markers wouldn't survive. Users customise by copying it; other files in `views/` (and later the visualisation plugin's files) are theirs
  - the type folders
  - the block between `<!-- wgd:schema:start/end -->` in the vault's `CONTRIBUTING.md`
  - the block between `<!-- wgd:start … -->` and `<!-- wgd:end -->` in the vault's `CLAUDE.md`

  Content outside those markers belongs to the user and is kept.
- **Skills and scripts**: skills (`skills/*/SKILL.md`) hold the judgement: classifying, inferring dates, talking to the user. Scripts hold everything deterministic:
  - `validate.py`: notes against the schema
  - `inventory.py`: backfill facts, including file birth times cached in `.wgd/cache/`
  - `apply.py`: merges frontmatter, moves notes with `git mv`, rewrites path-qualified links
  - `query.py`: filters by frontmatter, links, text and time overlap
  - `tidy.py`: files attachments under `attachments/<note name>/`, rewrites links that would break, prunes empty folders; `--due` counts `capture:` commits since the last `wgd: tidy`
  - `survey.py`: collects the signals `/wgd:discover` uses to propose types (folders, keys and values, tags, headings, link targets)
  - `init.py`: installs wgd into a vault
  - `oura.py`: the Oura feed. Signs in with OAuth (tokens in `~/.config/wgd/oura.json`, credentials from the vault's `.env`), caches raw API records per day in `.wgd/cache/oura/`, adds the `oura-day` type from `defaults/types/` to the vault's schema, and writes one note per day. It owns that type's fields and the `<!-- wgd:oura:start/end -->` block; the rest of a note is the user's
  - `oauth.py`: shared by the feeds: `.env` settings, the loopback sign-in (PKCE when there is no client secret), token files in `~/.config/wgd/` that keep the refresh token when a refresh doesn't return one
  - `music.py`: Spotify plays. PKCE sign-in with `SPOTIFY_CLIENT_ID` (Personal tier: only endpoints in the Personal OpenAPI spec; 429 with `QUOTA_EXCEEDED` stops without retrying). Caches plays per UTC day in `.wgd/cache/music/{export,api}/`; the data export is the history of record and recently-played plays count only after its last play. Drops podcasts, audiobooks and private-session plays. Recently played holds 50 tracks, so `--install-collector` runs `--collect` hourly from launchd, from a copy in `~/.config/wgd/collector/`; gaps are logged in `gaps.jsonl`. Writes no notes
  - `listening.py`: weekly figures for `/wgd:music-week` from the music cache, in the machine's time zone. With `--write` it adds the `listening-week` type and regenerates the type's fields and the `<!-- wgd:music:start/end -->` block; `--week A..B` backfills a range
  - `playlist.py`: `/wgd:playlist`. `--resolve` searches Spotify for a JSON draft of tracks and scores each hit (title, artist, version words such as live or remix), writing match, confidence and alternatives back into the draft; `--create` makes a private playlist (`public: false`, 100 tracks per request) and writes a `playlist` note with the prompt and tracklist. Never edits or deletes existing playlists
  - `health.py`: weekly figures for `/wgd:health-check`. A tracker is any health-layer type with number fields, and its metrics are the numeric `columns`, so new feeds are picked up without changes. With `--write` it adds the `health-check` type and regenerates the `<!-- wgd:health:start/end -->` block (tables and mermaid `xychart-beta` charts) in the week's note; the summary above it is written by the skill

  Skills that own a type ship it in `defaults/types/` and add it to the vault's schema with `render.add_type`.

  Skills find the scripts as `<skill base dir>/../../scripts`.
- **The Obsidian plugin** (`obsidian/`, id `wgd-timeline`) is separate from the Claude Code plugin and has its own version in `manifest.json`. It is read-only: it reads `.wgd/schema.yaml` and frontmatter through Obsidian's cache, never note bodies. `dates.ts`, `model.ts`, `layout.ts` and `color.ts` are pure and tested with `node --test`; `timeline.ts` draws and knows nothing about Obsidian; `main.ts` connects the two. Types and layers come from the schema, so don't name any in the code. For development, link the folder into a vault as `.obsidian/plugins/wgd-timeline`; `main.js`, `data.json` and `node_modules` are gitignored.
- **Git is the revision log.** Every skill that writes ends with a commit in the vault, and a backfill commits once per batch so it can be reverted.
- **Dates** are partial ISO strings (`2019`, `2019-03`, `2019-03-12T10:00`), and the length of the string gives the precision. YAML is loaded with timestamps turned off (`wgdlib._StrLoader`) so dates stay strings the way Obsidian writes them. `query.py` compares spans by padding partial dates to their lowest and highest possible moments.
- **Frontmatter is flat** (scalars and lists only), because Obsidian Properties and Bases can't handle nested objects. Links in frontmatter are quoted `"[[Name]]"`.

## Domain rules

- Time granularity is mixed and fuzzy (`approx`, `end: ongoing`). A context such as "Ukraine war" spans time and groups dated notes.
- `visibility: sealed` (encrypted) is reserved. The validator rejects it and skills must never read sealed note bodies.
- Queries answer with context (what was happening around it, who was involved), not just a date.
- Health checks compare a week only with the person's own history (previous weeks and baseline). They never diagnose or give medical advice.
- Feeds write `source: <feed>` notes of a type the feed ships and owns. Credentials never go in the vault's git: `.env` is gitignored.
- Deferred: feeds other than Oura and Spotify (and Oura's heart-rate samples), music discoveries and exploration (`docs/plans/plugins/music.md`, 0.4.0), ListenBrainz (0.5.0), photos, changing or removing a type, backfill of non-markdown files.
