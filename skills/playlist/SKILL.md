---
name: playlist
description: Create a private Spotify playlist from a pasted tracklist, a file of tracks (e.g. in inbox/), a web page with a tracklist, a description of a mood or occasion, or your own listening history. Shows every match for approval before creating anything, then records the playlist in the vault.
argument-hint: "<tracklist | file | url | description>"
---

# wgd playlist

The vault is the current directory and must have `.wgd/schema.yaml`. If it doesn't, stop and suggest `/wgd:init`. `WGD` is the plugin root, two directories above this skill's base directory. The script is `uv run "$WGD/scripts/playlist.py" . ...`; read its docstring if you need the details.

If a command fails with a message, pass it on as it is. If the message says the sign-in lacks `playlist-modify-private`, or says to run `--auth`, run `uv run "$WGD/scripts/music.py" . --auth` with a 10-minute timeout, tell the user to approve in the browser, then retry. Signing in once adds playlist access for good.

## 1. Work out what's wanted

From the argument, or by asking if there is none:

- **A pasted tracklist** (`made_from: tracklist`): take the tracks as given, in order. Use the album too when the list names one.
- **A file** (`made_from: tracklist`), usually in `inbox/`: a tracklist in any loose format. One track per line works best, as `Artist - Title`, `Title by Artist`, a numbered list or a table. A line with only an artist means a few of that artist's best-known tracks, so ask how many if it isn't clear. Lines that aren't tracks may set the name, description or length; read them as instructions. "Playlist" with no argument means the files in `inbox/` that look like tracklists; if there are several, ask which one.
- **A URL** (`made_from: url`): fetch the page and pull the tracklist out of it, for example a radio show, a DJ set, a "best of" article or a friend's list. If the page has no tracklist, say so and stop.
- **A description** (`made_from: description`): a mood, an occasion or a length, such as "40 minutes of quiet piano for working, mostly things I already like". Pick the tracks yourself.
  - If it asks for things you already like, run `uv run "$WGD/scripts/listening.py" . --weeks` and read a few recent `music/weeks/` notes to see what you play. Use web search for anything newer or more specific than you know.
  - Aim for the length asked for, at about 4 minutes a track until the matches give real lengths. Without a length, aim for 15 to 25 tracks.
  - Don't make up tracks: only name ones you're confident exist.
- **Listening** (`made_from: listening`): built from the user's own history, for example "my most played of November" or "what I listened to in Lisbon". Use `listening.py` and the week notes, and `query.py` for the dates of a context.

Agree on a name, and a one-line description if the user wants one. Propose them if the user doesn't say.

## 2. Draft and resolve

Write the tracks as a JSON list to `.wgd/cache/music/playlists/<name>.json`, in the order they should play: `[{"artist": "...", "track": "...", "album": "..."}]`, with album optional. The cache isn't in git.

Run `playlist.py . --resolve <draft>`. It searches Spotify for each track and writes the result back into the draft: `match`, `confidence` (high, medium, low, none), `flags` (live, remix, cover and other versions that weren't asked for) and up to three `alternatives`.

## 3. Confirm

Show one table: #, requested, matched (track — artist, album, year), and a note for anything not high. Flags with medium confidence, low confidence and no match all count. Below it, give the total minutes and how many tracks weren't found.

- For a doubtful match, look at its `alternatives`. If one is clearly right, propose it.
- Apply the user's changes in the draft file:
  - `"pick": <index>` uses an alternative
  - `"skip": true` drops a track
  - a new or corrected entry means resolving again

Don't create anything until the user agrees to the list.

## 4. Create

Write the request in the user's own words to `.wgd/cache/music/playlists/<name>.prompt.md`. For a pasted list, use the list. For a file, use its contents. For a URL, use the URL and the page title.

Then run:

```
playlist.py . --create <draft> --name "<name>" [--description "<line>"] --prompt-file <prompt> --made-from <kind>
```

It creates a **private** playlist, adds the tracks in order without duplicates, and writes a `playlist` note in `music/playlists/`. On first use it adds the type to the schema. It never changes or deletes an existing playlist.

## 5. Validate and commit

Run `uv run "$WGD/scripts/validate.py" . "<note>"` and fix anything it reports.

If the tracks came from a file in `inbox/`, the note's prompt section now holds its contents, so remove the file: `git rm` if it's tracked, `rm` otherwise. Leave a file anywhere else where it is.

Commit the note, the removed inbox file, and the files in the output's `schema` list if there are any, with `playlist: <name>`. Never commit `.wgd/cache/`.

Reply with the playlist's URL, the track count and minutes, anything that wasn't found, and the note's `[[link]]`.
