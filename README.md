# wgd

"when grand*a died". You get old, you look back, and you can't remember whether that thing happened before or after grandma got ill, or who you were with, or what you were doing at work back then. wgd is a lifelog that tries to answer that.

It's a Claude Code plugin that turns an Obsidian vault into a timeline. Notes, people and contexts (e.g. "Ukraine war", 2022-02 to ongoing) get typed frontmatter with fuzzy dates. You can then ask questions and get context back, not just a date. A second plugin, for Obsidian itself, draws it all as a timeline you can scroll:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/timeline-dark.png">
  <img alt="The timeline by month. Time runs down the page, with a column each for life, work, health, knowledge and world. Contexts such as a trip or a job are vertical bars, and lines connect them to notes in other columns." src="docs/images/timeline-light.png">
</picture>

<sub>Sample data: none of these notes are real.</sub>

Why I'm doing it is in [docs/about.md](docs/about.md), and how it works is in [docs/implementation.md](docs/implementation.md).

> Candidly: most of the code and docs here, this README included, were written by Claude (Claude Code) from my notes and direction, then tested on my own vault. Read it with that in mind.

## what it does

- **your vault, your schema**: types and fields live in `.wgd/schema.yaml` inside the vault, and you can add your own (recipe, trip, meal...)
- **time is fuzzy**: dates can be `2019`, `2019-03` or `2019-03-12T10:00`, flagged `approx`, or `end: ongoing`
- **plain Obsidian**: flat frontmatter, `[[links]]`, templates, and a Base (`views/Everything.base`) with a timeline, what's ongoing, and one view per type
- **git is the history**: every skill that writes ends with a commit, so you can always revert

## skills

| skill | |
|---|---|
| `/wgd:init` | install into a vault (empty or not); re-run after editing the schema |
| `/wgd:discover` | look at what's already in the vault and propose types |
| `/wgd:add-type` | add a single type |
| `/wgd:capture` | a memory, a quick tag ("restless legs last night"), a URL, or whatever is in `inbox/` |
| `/wgd:backfill` | bring existing notes in line, batch by batch, one commit each |
| `/wgd:tidy` | file attachments next to their notes, fix links, drop empty folders |
| `/wgd:ask` | "when did I meet X and how do I know them?" |
| `/wgd:oura` | import your Oura ring data, one note per day, and keep it in sync |
| `/wgd:health-check` | a weekly health note: tracker status, trends against your own baseline, charts, and what else was going on |
| `/wgd:music-sync` | import your Spotify listening: recent plays, the data export, and an optional hourly collector |
| `/wgd:music-week` | a weekly listening note: hours, top artists, what's new, and what else was going on |
| `/wgd:playlist` | a private Spotify playlist from a tracklist, a web page, a description or your own listening |

## install

There are two parts: the Claude Code plugin, which structures and fills the vault, and the timeline, which shows it. The timeline needs a vault set up by the first.

### the Claude Code plugin

You need [Claude Code](https://claude.com/claude-code), [uv](https://docs.astral.sh/uv/) and git. Obsidian is optional, but it's the point.

From inside your vault:

```bash
claude plugin marketplace add grudelsud/wgd
claude plugin install wgd@wgd --scope project
claude
```

then `/wgd:init`. If the vault already has content, go init → discover → tidy → backfill → tidy. Backfill moves things around, so make sure the vault is committed first (init sets up git if it isn't).

### the timeline, in Obsidian

It isn't released yet, so you build it from this repo. You need git and [Node.js](https://nodejs.org) 22 or later.

```bash
git clone https://github.com/grudelsud/wgd.git
cd wgd/obsidian
npm ci && npm run build

VAULT=~/path/to/your/vault
mkdir -p "$VAULT/.obsidian/plugins/wgd-timeline"
cp main.js manifest.json styles.css "$VAULT/.obsidian/plugins/wgd-timeline/"
```

In Obsidian, go to Settings → Community plugins, turn community plugins on if they're off, refresh the list and enable **wgd timeline**. Then click the calendar icon in the left ribbon, or run the command "Open timeline". It only reads your vault, and never the text of your notes. [How to use it](obsidian/README.md).

## develop

The repo is the tool, never the content: test vaults go in temp directories.

```bash
claude --plugin-dir ~/path/to/wgd                         # run from a vault, loads skills from your checkout
uv run --with pytest --with pyyaml pytest tests/           # tests
claude plugin validate .

cd obsidian && npm ci && npm run build && npm test         # the timeline
```

Skills (`skills/*/SKILL.md`) do the judgement, and the scripts in `scripts/` do everything deterministic. More in [CLAUDE.md](CLAUDE.md).

## not yet

A released version of the timeline, music discovery, feeds other than Oura and Spotify, photos, encrypted (`sealed`) notes, and changing or removing a type. See [the plans](docs/README.md).

## licence

[MIT](LICENSE)
