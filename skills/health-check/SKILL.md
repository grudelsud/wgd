---
name: health-check
description: Weekly health check for the current wgd vault. Finds the trackers in the vault (Oura today, other feeds later), reports their status, compares the week with the weeks before and with your own baseline, and writes a health-check note with tables, mermaid charts and a short summary in the context of what else was going on that week.
argument-hint: "[ISO week, e.g. 2026-W46; default: the latest week with data]"
---

# wgd health-check

The vault is the current directory and must have `.wgd/schema.yaml`. If it doesn't, stop and suggest `/wgd:init`. `WGD` is the plugin root, two directories above this skill's base directory.

## 1. Look before writing

Run `uv run "$WGD/scripts/health.py" . [--week <week>]`. It's read-only without `--write` and prints JSON:

- `trackers`: every health type with number fields. For each: `last_day`, `days_in_week`, a `status` (`current`, `stale, no data for N days` or `no data`), and per metric the week's mean, the mean of the four weeks before (`prev4`), the long-run `baseline`, `trend` and `z` (how far from the baseline; at least 1.5 either way is unusual). It also has `texts` (counts of values like stress_summary) and `lists` (tags by day).
- `health_notes`: other health-layer notes overlapping the week, such as manual health logs.

If `trackers` is empty, there's nothing to report. Say so, suggest `/wgd:oura` if the user has an Oura ring, and stop.

If a tracker is stale and the user asked for the latest week, say when its data stops. For `oura-day`, offer to run `/wgd:oura` first and re-run this step if they agree.

## 2. Gather the context

Numbers alone don't say much. Find out what the week was like:

- read the `health_notes` (manual logs, notes about illness, physio and the like)
- look at the tags in `lists`, e.g. `oura_tags` like flu, airplane, wine
- `uv run "$WGD/scripts/query.py" . --from <start> --to <end>` for everything else that week: contexts, trips, events, busy work weeks

Never read the body of a note with `visibility: sealed`.

## 3. Write the note

Run `health.py . [--week <week>] --write`. It adds the `health-check` type to the schema on first use, then creates or refreshes `health/checks/<yyyy>/<monday> Health check <week>.md`. The block between `<!-- wgd:health:start -->` and `<!-- wgd:health:end -->` holds the tables and charts and is regenerated on every run. Don't edit inside it.

Then write the `## summary` section above the block, replacing any earlier summary:

- 3 to 6 bullets. Start with the overall picture, then what changed against the previous weeks and the baseline, then the likely reasons from the context, with `[[links]]`.
- Name the gaps: days without data, a stale tracker, a partial week.
- Compare only with the user's own history. Don't diagnose and don't give medical advice. If something has been unusual for several weeks in a row, say so plainly and suggest it might be worth mentioning to a doctor.

Set the frontmatter `status`:
- `good`: the week was better than the baseline
- `steady`: nothing unusual
- `watch`: something was unusually low or high, or getting worse
- `no-data`: there wasn't enough data

## 4. Validate and commit

Run `uv run "$WGD/scripts/validate.py" . "<note>"` and fix anything it reports. Commit the note, plus the files in the output's `schema` list if there are any, with `health-check: <week>`.

Reply with the status, the two or three bullets that matter most, and the note's `[[link]]`.
