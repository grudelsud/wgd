# plan: music

A music feed for wgd, built like [Oura](oura.md): scripts own the types and a generated block in each note, and skills hold the judgement. It ships inside the wgd plugin, because it needs `wgdlib`, `render.add_type`, `query.py` and the vault's schema.

| release | what | source |
|---|---|---|
| 0.3.0 listen and playlists (built) | import plays, weekly listening note, playlists | Spotify: data export + Web API |
| 0.4.0 discover (approach open) | discoveries, exploration | Spotify Web API, web search |
| 0.5.0 ListenBrainz | complete play history, old Last.fm scrobbles, recommendations | ListenBrainz |

Podcasts are left out everywhere. Last.fm is parked: its API key needs a paid account.

## the `music/` folder

```
music/weeks/{yyyy}/        listening-week     one note per ISO week, generated
music/discoveries/         music-discovery    an artist, album or track to explore, and what came of it
music/playlists/           playlist           a playlist wgd made, with the prompt behind it
```

`music-discovery` comes with 0.4.0. All three types have layer `life`, so `/wgd:health-check` doesn't pick them up as trackers.

## Spotify: what the Personal tier allows

These limits were checked on 2026-12-12 against the Personal OpenAPI spec (https://developer.spotify.com/reference/web-api/open-api-schema-personal.yaml). Use only the endpoints in that spec.

- **App:** a Personal-tier app at https://developer.spotify.com/dashboard.
  - The owner needs Premium, or every request returns 403.
  - At most 5 other users.
  - The request quota is shared across the developer account and isn't published.
- **Auth:** PKCE, so only `SPOTIFY_CLIENT_ID` goes in the vault's `.env`. The redirect URI is `http://127.0.0.1:8766/callback`, added under Redirect URIs in the app's settings; never `localhost`. Tokens go in `~/.config/wgd/spotify.json` (mode 600) and are refreshed. When a refresh fails, the script asks you to run `--auth` again.
- **Scopes:** `user-read-recently-played playlist-modify-private` so far; `user-top-read` comes with `/wgd:music-explore`.
- **Endpoints used:**
  - `GET /me/player/recently-played`: at most 50 tracks, paged with `after` and `before`
  - `GET /me/top/{artists,tracks}`, over `short_term`, `medium_term` and `long_term`
  - `GET /search`: at most 10 results per page
  - `GET /tracks`
  - `POST /me/playlists`: always sends `public: false`, because the default is public
  - `POST /playlists/{id}/items`: at most 100 URIs per request
- **Not available:**
  - artist genres, popularity and followers
  - recommendations, audio features, related artists
  - podcast episodes in recently played
- **Errors:**
  - 429 with `reason: QUOTA_EXCEEDED`: stop calling that endpoint, say when it can be retried, and don't retry automatically
  - 429 without a reason: wait `Retry-After`, then retry at most 3 times
  - 403: likely causes, in order: the app owner isn't Premium, the user isn't in User Management, or a scope is missing
  - 401: refresh the token, then ask for `--auth`
- **Developer Terms:** they forbid persistent databases of Spotify Content and putting it into AI tools. You've read that and chosen to use your own data this way. To keep exposure small:
  - the export, which is your own GDPR data, is the main history source
  - the API cache keeps only the fields the notes need
  - API responses are reduced by the script before Claude sees them

## 0.3.0 listen and playlists

### `scripts/music.py`

```
music.py VAULT --auth                     sign in (PKCE)
music.py VAULT --collect                  fetch recently played into the cache only; no notes, no git
music.py VAULT --import DIR               read a Spotify data export (extended history or account data)
music.py VAULT --status                   what the cache holds, gaps, the collector's state
music.py VAULT --install-collector        run --collect hourly with launchd; --remove-collector undoes it
```

Notes are written by `listening.py`, below.

- **Cache:** `.wgd/cache/music/<source>/<yyyy-mm-dd>.jsonl`, one play per line, with `source` either `export` or `api`. Each play keeps `ts`, `ms_played` (if known), track, artist, album and track URI. The cache is gitignored.
- **Which source counts:** the export up to its last play, then API plays after that, even on the same day. API plays from before the export's last play are ignored.
- **Export:**
  - reads `Streaming_History_Audio_*.json` (extended history) or `StreamingHistory_music_*.json` (account data: the last year, no IDs, arrives in about 5 days); the extended history wins on days both cover
  - drops podcast episodes and audiobooks
  - drops plays made in a private session (`incognito_mode`), because you chose not to record them
  - counts plays under 30 s as skips
- **API plays** carry no `ms_played`. They count as the track's duration and the week is marked `estimated`.
- **Gaps:** recently played returns only the last 50 tracks, so `--collect` has to run every hour. `/wgd:music-sync` offers, only with consent, to install a launchd agent for that. The agent only appends to the cache and never writes notes or commits. It's removed again with `/wgd:music-sync stop`.
- The OAuth code in `oura.py` (reading `.env`, keeping `.env` gitignored, the loopback callback, refreshing tokens) moves into `scripts/oauth.py`, which adds PKCE. `oura.py` keeps its client secret.

### type `listening-week` and `scripts/listening.py`

`listening.py VAULT [--week W]` is read-only and prints JSON:

- minutes and plays, compared with the previous 4 weeks and with your baseline
- top artists, tracks and albums
- artists heard for the first time ever, and artists you returned to after 6 months or more
- listening by day and by hour
- skip rate (export weeks only)
- sources, and how complete the week is: days with plays, and hours the collector missed

`--write` creates `music/weeks/{yyyy}/<monday> Listening <week>.md`:

- **Frontmatter (flat):** `listen_min`, `plays`, `tracks`, `artists`, `new_artists`, `top_artist`, `top_album`, `sources`, `estimated`.
- **Generated block** between `<!-- wgd:music:start/end -->`: tables, mermaid `xychart-beta` charts, and the week's tracks with play counts in a collapsed callout. Anything outside the block is kept.

### skills

- **`/wgd:music-sync [import DIR | stop]`** covers:
  - credentials and `--auth`
  - `--collect`
  - importing the export
  - offering and removing the hourly collector
  - writing the notes for the weeks it changed
  - validating, and one commit per sync as `music: <first week>..<last week>`

  After an import it offers to backfill past weeks, asks for the range, and commits once per year.
- **`/wgd:music-week [week]`** runs `listening.py --write` and writes `## summary` above the block, in 3 to 6 bullets, using what else happened that week (`query.py --from --to`). It names gaps, and offers to sync first if the cache is stale.

### `/wgd:playlist <tracklist | file | url | description>`

- **Input:**
  - a pasted tracklist, or a file of tracks (e.g. in `inbox/`)
  - a URL whose page has a tracklist
  - a description, such as "40 minutes of quiet piano for working, mostly things I already like"
  - your own listening history, such as "my most played of November"
- **Resolve:** Claude turns the input into a JSON draft of `{artist, track, album}`. A description is turned into tracks from your listening history and web search. `playlist.py VAULT --resolve DRAFT` (built) searches each one and prints the match, a confidence, and what didn't match. Live versions, covers and remasters are flagged.
- **Confirm:** the skill shows that table, and nothing is created before you say yes.
- **Create:** `playlist.py VAULT --create DRAFT --name NAME` (built) creates a **private** playlist. It never changes or deletes existing playlists.
- **Record:** a `playlist` note in `music/playlists/`, with the playlist URL as `source_ref`, the prompt or source text, and the input lines. It's committed as `playlist: <name>`.

When capture gets text that asks for a playlist ("make a playlist from …"), it offers `/wgd:playlist` instead of writing a note.

### tests

The tests use fixtures, with no network:

- export files, including a podcast, an incognito play and a skip
- recently-played pages that overlap the export, testing which source counts
- the week figures, including first-ever artists and a partial week
- note output
- 429 and 403 handling, with a fake HTTP layer

## 0.4.0 discover

**The approach is not decided.** What follows is a first sketch, to be reviewed before anything is built.

> **Note (2026-12-25), not planned yet:** discovery should be a proper tool, not only based on plays. It would monitor some feeds, for example Stereogum and Pitchfork, and make a monthly or bi-weekly playlist of things and new releases to listen to. The point is to avoid the cold shower of Pitchfork's top albums at the end of the year, and barely knowing a handful of them.

### type `music-discovery`

This is one note per artist, album or track to explore. It's for a friend's tip, a support act at a gig, or a suggestion from `/wgd:music-explore`.

- **Fields:**
  - `start`: when you came across it
  - `artist`, `album`, `track`
  - `url`
  - `found_via`: one of `suggestion`, `friend`, `gig`, `radio`, `web`, `other`
  - `people`: who recommended it
  - `status`: one of `to-listen`, `listening`, `liked`, `not-for-me`
  - `first_played`
- **From capture:** `/wgd:capture` reads the schema, so "Marco said to listen to Floating Points" becomes one, with no capture changes.
- **Generated status:** `listening.py --write` matches discoveries against plays. The first play sets `first_played`, and `to-listen` becomes `listening`. `liked` and `not-for-me` are yours to set. Each week note lists the discoveries you played that week.

### `/wgd:music-explore [seed]`

1. **Taste profile:** top artists over the three ranges, recent week notes, and discoveries, both liked and `not-for-me`. A seed narrows it, for example "more like what I played in Lisbon".
2. **Candidates:** from web search (reviews, "if you like X", label rosters, year-end lists) and Claude's own knowledge. Each gets a one-line reason tied to something you play.
3. **Verify:** each candidate is resolved with `--resolve`. Anything that doesn't resolve is dropped, and so is anything already in your history or discoveries.
4. **Choose:** you keep some, and each becomes a `music-discovery` with `status: to-listen`. Rejected ones go to `.wgd/cache/music/suggested.json`, so they aren't suggested again.
5. Offer a playlist made from the ones you kept. `/wgd:playlist` also takes your `to-listen` discoveries as input.

## 0.5.0 ListenBrainz

- Connect Spotify in ListenBrainz's settings, so ListenBrainz records every listen. That replaces the hourly collector and closes the 50-track gap.
- Import the old Last.fm account through ListenBrainz's importer.
- `music.py --source listenbrainz` reads listens with a user token (`LISTENBRAINZ_TOKEN` in `.env`). Its days rank between the export and the Spotify API.
- `/wgd:music-explore` adds ListenBrainz similar artists and recommendations to its candidates.
- Check ListenBrainz's privacy settings first: listen histories are public by default.

## deferred

- Gigs and concerts as their own type, linking artists and people.
- A playlist from a week or a context ("the soundtrack of the Lisbon trip").
- Music in the visualisation plugin.
