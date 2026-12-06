# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""Weekly health figures from the vault's trackers. Read-only unless --write. Used by /wgd:health-check.

    health.py VAULT [--week 2026-W46] [--weeks 8] [--write]

A tracker is any type whose default layer is health and that has number fields (oura-day,
and any later feed). Its metrics are the number fields in the type's `columns`, or all of
them when it has none. For the report week (default: the latest week with tracker data) it
computes each metric's daily values and weekly mean, the mean of the four weeks before, and
a baseline from every week with at least three days of data (the default week is the latest
such week, and a week with fewer days is never called unusual), and lists the other health
notes overlapping the week (manual logs and the like). Prints JSON.

With --write it adds the health-check type to the schema if missing, then creates or
refreshes the week's note: the block between <!-- wgd:health:start/end --> is regenerated
with tables and mermaid charts, and everything else in the note is kept. Running git is
left to the caller.
"""

import argparse
import json
import math
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import mean, pstdev

from query import span
from render import add_type
from wgdlib import as_str, dump_frontmatter, expected_folder, fields_for, iter_notes, load_schema, split_frontmatter

TYPE = "health-check"
BLOCK_START, BLOCK_END = "<!-- wgd:health:start -->", "<!-- wgd:health:end -->"
STALE_DAYS = 3        # a tracker with no data for longer than this is stale
TREND = 0.05          # a change of more than 5% against the previous four weeks is a trend
UNUSUAL = 1.5         # spreads from the baseline that make a week unusual
BASELINE_MIN_DAYS = 3


def week_of(day):
    y, w, _ = date.fromisoformat(day[:10]).isocalendar()
    return f"{y}-W{w:02d}"


def monday(week):
    return date.fromisocalendar(int(week[:4]), int(week[6:]), 1)


def tracker_types(schema):
    """{type: (number metrics, text metrics, list fields)} for every health type with number fields."""
    common = set(schema.get("common") or {})
    out = {}
    for name, tspec in schema["types"].items():
        tspec = tspec or {}
        if tspec.get("default_layer") != "health":
            continue
        fields = fields_for(schema, name)
        own = [f for f in (tspec.get("fields") or {}) if f not in common]
        numbers = [f for f in own if fields[f].get("kind") == "number"]
        if not numbers:
            continue
        cols = tspec.get("columns") or own
        out[name] = ([c for c in cols if fields[c].get("kind") == "number"],
                     [c for c in cols if fields[c].get("kind") in ("text", "enum")],
                     [f for f in own if fields[f].get("kind") == "list"])
    return out


def collect(vault, schema, trackers):
    """Tracker frontmatter by type and day, and every other health note with its span."""
    days, others = defaultdict(dict), []
    for rel in iter_notes(vault, schema):
        fm, _ = split_frontmatter((Path(vault) / rel).read_text(errors="replace"))
        if not fm:
            continue
        start = as_str(fm.get("start")) or ""
        if fm.get("type") in trackers and len(start) >= 10:
            days[fm["type"]][start[:10]] = fm
        elif fm.get("layer") == "health" and fm.get("type") != TYPE and span(fm):
            others.append((rel, fm.get("type"), span(fm)))
    return days, others


def metric_stats(by_day, metric, week, window):
    values = defaultdict(list)
    for day, fm in by_day.items():
        v = fm.get(metric)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            values[week_of(day)].append(v)
    weekly = {w: mean(vs) for w, vs in values.items()}
    base = [mean(vs) for vs in values.values() if len(vs) >= BASELINE_MIN_DAYS]
    this = weekly.get(week)
    before = [weekly[w] for w in window[-5:-1] if w in weekly]
    prev = mean(before) if before else None
    base_mean = mean(base) if base else None
    sd = pstdev(base) if len(base) > 1 else None
    z = None
    if this is not None and base_mean is not None and sd and len(values[week]) >= BASELINE_MIN_DAYS:
        z = (this - base_mean) / sd
    trend = None
    if this is not None and prev:
        change = (this - prev) / abs(prev)
        trend = "up" if change > TREND else "down" if change < -TREND else "flat"
    daily = {d: fm.get(metric) for d, fm in sorted(by_day.items()) if week_of(d) == week and fm.get(metric) is not None}
    return {"week": this, "prev4": prev, "baseline": base_mean, "spread": sd, "z": z, "trend": trend,
            "change": (this - prev) / abs(prev) if this is not None and prev else None,
            "daily": daily, "weekly": {w: weekly[w] for w in window if w in weekly}}


def report(vault, schema, week=None, weeks=8, today=None):
    today = today or date.today()
    trackers = tracker_types(schema)
    days, others = collect(vault, schema, trackers)
    per_week = Counter(week_of(d) for by_day in days.values() for d in by_day)
    full = sorted(w for w, n in per_week.items() if n >= BASELINE_MIN_DAYS)
    week = week or (full[-1] if full else max(per_week) if per_week else week_of(today.isoformat()))
    mon = monday(week)
    sun = mon + timedelta(days=6)
    window = [week_of((mon - timedelta(weeks=i)).isoformat()) for i in reversed(range(weeks))]
    out = {"week": week, "start": mon.isoformat(), "end": sun.isoformat(), "today": today.isoformat(),
           "window": window, "trackers": {}, "health_notes": []}
    for name, (numbers, texts, lists) in trackers.items():
        by_day = days.get(name, {})
        last = max(by_day) if by_day else None
        in_week = {d: fm for d, fm in by_day.items() if week_of(d) == week}
        age = (today - date.fromisoformat(last)).days if last else None
        out["trackers"][name] = {
            "last_day": last,
            "days_in_week": len(in_week),
            "status": "no data" if not last else "current" if age <= STALE_DAYS else f"stale, no data for {age} days",
            "metrics": {m: metric_stats(by_day, m, week, window) for m in numbers},
            "texts": {t: dict(Counter(as_str(fm[t]) for fm in in_week.values() if fm.get(t) is not None)) for t in texts},
            "lists": {f: {d: fm[f] for d, fm in sorted(in_week.items()) if fm.get(f)} for f in lists},
        }
    lo, hi = f"{mon.isoformat()}T00:00", f"{sun.isoformat()}T23:59"
    out["health_notes"] = [{"path": rel, "type": t} for rel, t, (s, e) in others if s <= hi and e >= lo]
    return out


# --- the note ---

def label(field):
    return field.removesuffix("_min").replace("_", " ") + (" (h)" if field.endswith("_min") else "")


def show(field, v):
    if v is None:
        return "–"
    if field.endswith("_min"):
        return f"{v / 60:.1f}"
    if abs(v) >= 1000:
        return f"{v:,.0f}"
    return f"{v:.0f}" if float(v).is_integer() or abs(v) >= 100 else f"{v:.1f}"


def chart_value(field, v):
    return round(v / 60, 2) if field.endswith("_min") else round(v, 1)


def trend_text(s):
    if s["trend"] is None:
        return "–"
    arrow = {"up": "↑", "down": "↓", "flat": "→"}[s["trend"]]
    text = f"{arrow} {s['change']:+.0%}"
    if s["z"] is not None and abs(s["z"]) >= UNUSUAL:
        text += ", unusually " + ("high" if s["z"] > 0 else "low")
    return text


def chart(field, weekly):
    names = [w[5:] for w in weekly]
    values = [chart_value(field, v) for v in weekly.values()]
    lo, hi = min(values), max(values)
    pad = (hi - lo) * 0.1 or abs(hi) * 0.05 or 1
    return "\n".join([
        "```mermaid",
        "xychart-beta",
        f'    title "{label(field)}, weekly mean"',
        "    x-axis [" + ", ".join(f'"{n}"' for n in names) + "]",
        f"    y-axis {math.floor(lo - pad)} --> {math.ceil(hi + pad)}",
        "    line [" + ", ".join(str(v) for v in values) + "]",
        "```",
    ])


def render_block(data):
    out = [BLOCK_START, "## trackers", "", "| tracker | last day | days this week | status |", "|---|---|---|---|"]
    for name, t in data["trackers"].items():
        out.append(f"| {name} | {t['last_day'] or '–'} | {t['days_in_week']} | {t['status']} |")
    for name, t in data["trackers"].items():
        metrics = t["metrics"]
        if not t["last_day"]:
            continue
        out += ["", f"## {name}", ""]
        if t["days_in_week"]:
            out += [f"| metric | this week | previous 4 weeks | baseline | trend |", "|---|---|---|---|---|"]
            out += [f"| {label(m)} | {show(m, s['week'])} | {show(m, s['prev4'])} | {show(m, s['baseline'])} | {trend_text(s)} |"
                    for m, s in metrics.items()]
            days = sorted({d for s in metrics.values() for d in s["daily"]})
            out += ["", "| day | " + " | ".join(label(m) for m in metrics) + " |", "|---" * (len(metrics) + 1) + "|"]
            for d in days:
                weekday = date.fromisoformat(d).strftime("%a")
                out.append(f"| {weekday} {d[5:]} | " + " | ".join(show(m, s["daily"].get(d)) for m, s in metrics.items()) + " |")
            for field, counts in t["texts"].items():
                if counts:
                    out.append(f"\n{label(field)}: " + ", ".join(f"{v} {n}" for v, n in sorted(counts.items(), key=lambda x: -x[1])))
            for field, by_day in t["lists"].items():
                if by_day:
                    seen = defaultdict(list)
                    for d, values in by_day.items():
                        for v in values:
                            seen[v].append(date.fromisoformat(d).strftime("%a"))
                    out.append(f"\n{label(field)}: " + ", ".join(f"{v} ({', '.join(ds)})" for v, ds in seen.items()))
        else:
            out.append(f"No {name} data this week.")
        charts = [chart(m, s["weekly"]) for m, s in metrics.items() if s["weekly"]]
        if charts:
            out += ["", f"### last {len(data['window'])} weeks", ""] + [c + "\n" for c in charts]
    if data["health_notes"]:
        out += ["", "## other health notes this week", ""]
        out += [f"- [[{Path(n['path']).stem}]] ({n['type']})" for n in data["health_notes"]]
    return "\n".join(out).rstrip() + "\n" + BLOCK_END


def write_note(vault, schema, data, now):
    """Create or refresh the week's note. Returns (path, 'created' | 'updated' | None)."""
    rel = f"{expected_folder(schema, {'type': TYPE, 'start': data['start']})}/{data['start']} Health check {data['week']}.md"
    path = Path(vault) / rel
    block = render_block(data)
    trackers = [n for n, t in data["trackers"].items() if t["days_in_week"]]
    if path.exists():
        text = path.read_text()
        fm, body = split_frontmatter(text)
        fm = {**(fm or {}), "trackers": trackers}
        pattern = re.escape(BLOCK_START) + r".*?" + re.escape(BLOCK_END)
        body = re.sub(pattern, lambda _: block, body, flags=re.S) if re.search(pattern, body, flags=re.S) \
            else body.rstrip() + "\n\n" + block + "\n"
    else:
        text = None
        fm = {"type": TYPE, "start": data["start"], "end": data["end"],
              "layer": schema["types"][TYPE].get("default_layer", "health"), "visibility": "private",
              "source": "health-check", "created": now, "trackers": trackers}
        body = f"\n# Health check {data['week']}\n\n## summary\n\n{block}\n"
    new = dump_frontmatter(fm, schema) + body
    if new == text:
        return rel, None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new)
    return rel, "updated" if text is not None else "created"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("vault")
    ap.add_argument("--week", help="ISO week, e.g. 2026-W46")
    ap.add_argument("--weeks", type=int, default=8)
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    if args.week and not re.fullmatch(r"\d{4}-W\d{2}", args.week):
        raise SystemExit("--week must look like 2026-W46")
    vault = Path(args.vault).resolve()
    schema_changes = add_type(vault, TYPE) if args.write else []
    schema = load_schema(vault)
    data = report(vault, schema, args.week, args.weeks)
    if args.write:
        rel, status = write_note(vault, schema, data, datetime.now().strftime("%Y-%m-%dT%H:%M"))
        data.update(note=rel, written=status, schema=schema_changes)
    print(json.dumps(data, indent=1))


if __name__ == "__main__":
    main()
