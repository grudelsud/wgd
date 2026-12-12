---
name: music-week
description: Weekly listening report for the current wgd vault. Writes a listening-week note from your Spotify plays - hours, top artists, tracks and albums, artists heard for the first time or back after months, listening by day and hour - compared with the weeks before, with a short summary set against what else was going on that week.
argument-hint: "[ISO week, e.g. 2026-W49; default: the latest finished week]"
---

# wgd music-week

The vault is the current directory and must have `.wgd/schema.yaml`. If it doesn't, stop and suggest `/wgd:init`. `WGD` is the plugin root, two directories above this skill's base directory.

## 1. Check the data is current

Run `uv run "$WGD/scripts/music.py" . --status`.

- If `api` and `export` are both empty, there's nothing to report. Suggest `/wgd:music-sync` and stop.
- If the last play is older than the end of the week asked for, or the collector isn't installed and the last collect was more than a few hours ago, offer to run `/wgd:music-sync` first. Spotify only keeps the last 50 plays, so collecting now saves what it still has.

## 2. Look before writing

Run `uv run "$WGD/scripts/listening.py" . [--week <week>]`. It's read-only without `--write`, and prints JSON for the week:

- `listen_min`, `plays`, `skips` (known only where the data export covers the week), `tracks`, `artists`
- `compare`: for minutes, plays and artists, the week's value, the mean of the four weeks before (`prev4`), the long-run `baseline`, and the `trend`
- `top_artists`, `top_tracks`, `top_albums`
- `new_artists`: heard for the first time ever. It's null when the history doesn't reach four weeks back, because then everything looks new.
- `returning_artists`: back after six months or more
- `by_day`, `by_hour`, `days_with_plays`
- `sources`, `estimated`: true when the hours come from recently played, which counts every track at full length
- `gaps`: spans the collector missed

## 3. Gather the context

What a week sounded like means more next to what happened in it. Run `uv run "$WGD/scripts/query.py" . --from <start> --to <end>` for that week's notes, contexts, trips and busy work weeks, and look at the week's `health-check` note if there is one. Never read the body of a note with `visibility: sealed`.

## 4. Write the note

Run `listening.py . [--week <week>] --write`. It adds the `listening-week` type to the schema on first use, then creates or refreshes `music/weeks/<yyyy>/<monday> Listening <week>.md`. The frontmatter figures and the block between `<!-- wgd:music:start -->` and `<!-- wgd:music:end -->` are regenerated on every run. Don't edit inside the block.

Then write the `## summary` section above the block, replacing any earlier summary, in 3 to 6 bullets:

- Start with the shape of the week: how much, and what dominated.
- Then what changed against the previous weeks and the baseline: new artists, returning ones, a different time of day.
- Then connect it to the context, with `[[links]]`, only where the link is plausible. For example: a trip and a change in listening hours, or a focus week and long ambient sessions.
- Name the gaps: days without plays, collector gaps, estimated hours, a history too short to call anything new.

Describe the listening; don't judge the taste.

## 5. Validate and commit

Run `uv run "$WGD/scripts/validate.py" . "<note>"` and fix anything it reports. Commit the note, plus the files in the output's `schema` list if there are any, with `music-week: <week>`.

Reply with two or three lines that matter most and the note's `[[link]]`.
