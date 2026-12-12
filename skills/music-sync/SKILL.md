---
name: music-sync
description: Bring Spotify listening into the current wgd vault. Connects to Spotify, collects recently played tracks, imports the Spotify data export, offers an hourly background collector, and writes the weekly listening notes that changed. Safe to re-run.
argument-hint: "[import <folder> | status | stop]"
---

# wgd music-sync

The vault is the current directory and must have `.wgd/schema.yaml`. If it doesn't, stop and suggest `/wgd:init`. `WGD` is the plugin root, two directories above this skill's base directory. The scripts are `uv run "$WGD/scripts/music.py" . ...` and `uv run "$WGD/scripts/listening.py" . ...`; read their docstrings if you need the details.

Every music.py command prints JSON. If it fails with a message, pass the message on as it is: it already says what to do (sign in again, wait for the quota, check Premium or User Management).

## 1. Credentials and sign-in

The script needs `SPOTIFY_CLIENT_ID`, from the environment or the vault's `.env`. Check that it exists with `grep -c '^SPOTIFY_CLIENT_ID=' .env`. Never print, read out or commit its value or anything else in `.env`. No client secret is used, so it doesn't matter whether `.env` has one.

If it's missing, tell the user how to set it up:

1. Create an app at https://developer.spotify.com/dashboard. Its overview must show **Web API tier: Personal**, and the account that owns it needs Spotify Premium.
2. Under Redirect URIs in the app's settings, add exactly `http://127.0.0.1:8766/callback`.
3. Under User Management, add the Spotify account whose listening you want.
4. Put `SPOTIFY_CLIENT_ID=...` in `.env` in the vault. The script keeps `.env` out of git.

Run `music.py . --status`. If `connected` is false, or a command says to run `--auth`, run `music.py . --auth` with a 10-minute timeout. It opens the browser and waits until the user approves wgd on Spotify's page, so tell them to look for it. Spotify's sign-in lasts 180 days, then `--auth` is needed again.

## 2. Collect

- **No argument:** run `music.py . --collect`. It adds Spotify's last 50 played tracks to the cache. `new` counts the plays it added, and `weeks` lists the weeks they fall in.
- If the output has a `gap`, plays between `from` and `to` were missed, because Spotify keeps only the last 50. Say so in one line.
- If `--status` shows `collector: not installed`, offer the hourly collector, once and briefly. It's a launchd job on this Mac that runs `--collect` every hour, writes only to the gitignored cache, and never commits. Install it with `music.py . --install-collector` only if the user agrees. If it's already installed, run `--install-collector` again anyway: that refreshes the copy of the scripts it runs. If `last_collect` shows errors like "Operation not permitted", the vault is in a folder macOS protects (Documents, Desktop, iCloud). Explain that the job needs Full Disk Access for `uv`, or the vault needs to move.
- **`stop`:** run `music.py . --remove-collector` and report.
- **`status`:** report `--status` in a few lines and stop.

## 3. Import the data export (`import <folder>`)

If the user doesn't have the export yet, explain where to get it. At https://www.spotify.com/account/privacy/ they can request:

- **Extended streaming history:** every play since the account was opened. It arrives by email within about 30 days.
- **Account data:** the last year only, without album or track IDs. It arrives within about 5 days.

Either works, and the extended history replaces the account data for the days both cover. Podcasts and audiobooks are left out, and so are plays made in a private session.

Run `music.py . --import <folder>` on the unzipped folder. Report `plays`, `days` and `week_count`. Then run `listening.py . --weeks` to see plays per week, and ask which years to write notes for, with a count per year. The default is the last 12 weeks. Write them in step 4, one year per commit.

## 4. Write the weekly notes

For each range to write, run `listening.py . --write --week <first>..<last>`. After a collect, the range starts at the week of the newest existing note in `music/weeks/`, or two weeks back if there is none, and ends at the current week. The background collector may have added plays since the last sync, so the `weeks` that collect reported aren't enough. The output's `notes` lists each note as created, updated or unchanged, and `schema` lists the files changed when the `listening-week` type was added.

Leave the `## summary` sections empty here; `/wgd:music-week` writes them.

## 5. Validate and commit

Run `find music/weeks -name '*.md' -print0 | xargs -0 uv run "$WGD/scripts/validate.py" .` and fix anything it reports.

Commit once per sync, or once per year for a backfill, so each can be reverted on its own. Include the notes written, `.gitignore` if the summary's `gitignore` is true, and the files in `schema` if any. Never include `.env` or `.wgd/cache/`. Use the message `music: <first week>..<last week>`, adding `, add listening-week type` the first time. If nothing changed, don't commit.

## 6. Report

In two or three lines: the plays added, the weeks written, any gap, and the collector's state. Offer `/wgd:music-week` for the latest finished week. Don't analyse the listening here.
