# plan: oura

Built, released in 0.2.0.

**`/wgd:oura`**: imports Oura ring data as one `oura-day` note per day in `health/oura/{yyyy}/`.

- signs in with OAuth; the client id and secret come from the vault's `.env`, and the tokens are kept in `~/.config/wgd/oura.json`, outside the vault
- caches raw API records per day in `.wgd/cache/oura/`, so notes can be rewritten without fetching (`rebuild`)
- the first run imports everything since the ring was set up; later runs start three days before the last day imported, because Oura revises recent days
- the frontmatter holds flat number fields (scores, sleep durations and stages, heart rate, HRV, temperature, steps, calories, stress, SpO2, cardiovascular age) and `oura_tags`; the body has naps, workouts (walking and housework folded into one line each), tags and the contributors behind each score
- commits once per sync

## deferred

- Oura's heart-rate samples, which the feed doesn't fetch yet.
