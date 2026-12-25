# plan: health check

Built, released in 0.2.0. It's a report across every health tracker in the vault, not part of the Oura feed.

**`/wgd:health-check [week]`**: writes one `health-check` note per ISO week in `health/checks/{yyyy}/`.

- a tracker is any health-layer type with number fields, and its metrics are the numeric `columns`, so later feeds are picked up without changes
- reports each tracker's status (current or stale), and compares the week with the four weeks before and with the person's own baseline, flagging unusual weeks
- the generated block holds the tables and mermaid `xychart-beta` charts; Claude writes the summary above it from what else was going on that week (health notes, Oura tags, overlapping notes and contexts) and sets `status` (`good`, `steady`, `watch`, `no-data`)
- never diagnoses or gives medical advice

## deferred

- Other wearables, each as its own feed plugin.
