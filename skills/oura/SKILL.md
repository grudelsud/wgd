---
name: oura
description: Import Oura ring data into the current wgd vault as one oura-day note per day (sleep, readiness, activity, stress, resilience, SpO2, cardiovascular age, workouts, naps, tags). First run connects to Oura and imports everything since the ring was set up; later runs pick up where the last one stopped. Safe to re-run.
argument-hint: "[from day] [to day]  |  rebuild"
---

# wgd oura

The vault is the current directory and must have `.wgd/schema.yaml`. If it doesn't, stop and suggest `/wgd:init`. `WGD` is the plugin root, two directories above this skill's base directory. The script is `uv run "$WGD/scripts/oura.py" . ...`; read its docstring if you need the details.

## 1. Credentials

The script needs `OURA_CLIENT_ID` and `OURA_CLIENT_SECRET`, from the environment or the vault's `.env`. Check that they exist with `grep -c '^OURA_CLIENT_' .env` (or `env | grep -c '^OURA_CLIENT_'`). Never print, read out or commit their values.

If they're missing, tell the user how to get them:

1. Create an application at https://developer.ouraring.com/applications. Any URL they own works for website, privacy policy and terms of service.
2. Redirect URI: `http://localhost:8765/callback`. Tick every scope; leave "Required" unticked.
3. Put the client ID and secret in `.env` in the vault as `OURA_CLIENT_ID=...` and `OURA_CLIENT_SECRET=...`. The script keeps `.env` out of git.

## 2. Connect (first time, or when the script says to run with --auth)

Tokens live in `~/.config/wgd/oura.json`, outside the vault. If that file doesn't exist, run `oura.py . --auth` with a 10-minute timeout. It opens the browser and waits until the user approves wgd on Oura's page, so tell them to look for it.

## 3. Sync

- No argument: `oura.py .`. The first run imports every day since the ring was set up, which can be a year or more and take a minute. Later runs start three days before the last day imported, because Oura revises recent days.
- A day or two days: `oura.py . --from <day> [--to <day>]`, for re-fetching a range.
- `rebuild`: `oura.py . --from-cache` rewrites every note from the cached API data without fetching. Use it after a wgd update changes how notes are written.

Use a 10-minute timeout. The script prints a JSON summary: `schema` lists the files it changed when it added the `oura-day` type, `created`, `updated` and `unchanged` count notes, and `folder` is where they are.

The notes are generated. A sync overwrites the type's own fields and the block between `<!-- wgd:oura:start -->` and `<!-- wgd:oura:end -->`. Anything else the user adds to a note, like contexts, people, tags or text below the block, is kept.

## 4. Validate and commit

Run `find "<folder>" -name '*.md' -print0 | xargs -0 uv run "$WGD/scripts/validate.py" .` and fix anything it reports.

Commit in one go, so the sync can be reverted as a batch. Include the notes folder, `.gitignore` if the summary's `gitignore` is true, and the files in `schema` if any. Never include `.env` or `.wgd/cache/`. Use the message `oura: <first day>..<last day>`, adding `, add oura-day type` on the first run. If nothing changed, don't commit.

## 5. Report

In two or three lines: the days covered, how many notes were created and updated, and that the "Oura day" view in `views/Everything.base` shows them. Mention any endpoint the script reported as skipped. Don't analyse the health data here; that's a separate question for the user to ask.
