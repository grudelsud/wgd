# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""Weekly listening figures from the music cache. Read-only unless --write. Used by /wgd:music-week.

    listening.py VAULT [--week 2026-W49] [--write]     one week (default: the latest with plays)
    listening.py VAULT --week 2025-W01..2025-W52 [--write]   every week with plays in the range
    listening.py VAULT --weeks                          plays per week, for planning a backfill

Plays come from .wgd/cache/music (see music.py): the data export, then recently-played plays
after the export's last play. Times are in the machine's time zone. For a week it reports
minutes, plays, skips, tracks and artists against the four weeks before and the baseline
(every week with plays on at least three days), the top artists, tracks and albums, artists
heard for the first time and those back after six months, listening by day and hour, and
gaps the collector logged. Prints JSON.

With --write it adds the listening-week type to the schema if missing, then creates or
refreshes the week's note: the type's fields and the block between <!-- wgd:music:start/end -->
are regenerated, and everything else in the note is kept. Running git is left to the caller.
"""

import argparse
import json
import math
import re
from bisect import bisect_left
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import mean

from music import CACHE, cached, local, read_day
from render import add_type
from wgdlib import dump_frontmatter, expected_folder, fields_for, load_schema, split_frontmatter

TYPE = "listening-week"
BLOCK_START, BLOCK_END = "<!-- wgd:music:start -->", "<!-- wgd:music:end -->"
TREND = 0.05
BASELINE_MIN_DAYS = 3
NEW_AFTER_WEEKS = 4       # "first heard" means something once the history reaches this far back
RETURN_DAYS = 182
TOP = 10


def week_of(d):
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def monday(week):
    return date.fromisocalendar(int(week[:4]), int(week[6:]), 1)


def load_plays(vault):
    """Every play, oldest first: the export, then API plays after the export's last play."""
    plays = []
    for path in cached(vault, "export"):
        plays += [{**p, "source": "spotify-export"} for p in read_day(path)]
    cutoff = max((p["ts"] for p in plays), default="")
    for path in cached(vault, "api"):
        plays += [{**p, "source": "spotify-api"} for p in read_day(path) if p["ts"] > cutoff]
    for p in plays:
        p["at"] = local(p["ts"])
        p["week"] = week_of(p["at"])
        p["min"] = (p["ms"] if p.get("ms") is not None else p.get("dur") or 0) / 60000
        p["counted"] = not p.get("skipped")
    return sorted(plays, key=lambda p: p["ts"])


def gaps(vault):
    return [{"from": local(g["from"]), "to": local(g["to"])} for g in read_day(Path(vault) / CACHE / "gaps.jsonl")]


def weekly_series(plays):
    """Per week: minutes, plays, artists and days with plays."""
    out = defaultdict(lambda: {"listen_min": 0.0, "plays": 0, "artists": set(), "days": set()})
    for p in plays:
        w = out[p["week"]]
        w["listen_min"] += p["min"]
        w["days"].add(p["at"].date())
        if p["counted"]:
            w["plays"] += 1
            w["artists"].add(p["artist"])
    return {k: {"listen_min": v["listen_min"], "plays": v["plays"], "artists": len(v["artists"]), "days": len(v["days"])}
            for k, v in out.items()}


def compare(series, metric, week, window):
    weeks = {w: s[metric] for w, s in series.items()}
    this = weeks.get(week)
    before = [weeks[w] for w in window[-5:-1] if w in weeks]
    base = [s[metric] for w, s in series.items() if s["days"] >= BASELINE_MIN_DAYS]
    prev = mean(before) if before else None
    change = (this - prev) / abs(prev) if this is not None and prev else None
    trend = None if change is None else "up" if change > TREND else "down" if change < -TREND else "flat"
    return {"week": this, "prev4": prev, "baseline": mean(base) if base else None, "change": change, "trend": trend,
            "weekly": {w: weeks[w] for w in window if w in weeks}}


def prepare(plays, gap_list=()):
    """Indexes built once, so a backfill of many weeks stays fast."""
    by_week, dates = defaultdict(list), defaultdict(list)
    for p in plays:
        by_week[p["week"]].append(p)
        if p["counted"]:
            dates[p["artist"]].append(p["at"].date())
    return {"by_week": by_week, "dates": dates, "series": weekly_series(plays), "gaps": list(gap_list),
            "first": plays[0]["at"].date() if plays else None}


def report(ctx, week, weeks=8):
    mon = monday(week)
    sun = mon + timedelta(days=6)
    window = [week_of(mon - timedelta(weeks=i)) for i in reversed(range(weeks))]
    this = ctx["by_week"].get(week, [])
    counted = [p for p in this if p["counted"]]
    artists_now = {p["artist"] for p in counted}
    last_seen = {}
    for a in artists_now:
        earlier = ctx["dates"][a][:bisect_left(ctx["dates"][a], mon)]
        if earlier:
            last_seen[a] = earlier[-1]
    long_enough = ctx["first"] is not None and ctx["first"] <= mon - timedelta(weeks=NEW_AFTER_WEEKS)
    new = sorted(a for a in artists_now if a not in last_seen)
    returning = sorted(a for a in artists_now if a in last_seen and (mon - last_seen[a]).days >= RETURN_DAYS)

    by_artist, artist_min = Counter(p["artist"] for p in counted), Counter()
    for p in this:
        artist_min[p["artist"]] += p["min"]
    tracks = Counter((p["track"], p["artist"]) for p in counted)
    albums = Counter((p["album"], p["artist"]) for p in counted if p.get("album"))
    by_day = {}
    for i in range(7):
        d = mon + timedelta(days=i)
        ps = [p for p in this if p["at"].date() == d]
        by_day[d.isoformat()] = {"min": round(sum(p["min"] for p in ps)), "plays": sum(p["counted"] for p in ps)}
    by_hour = [sum(1 for p in counted if p["at"].hour == h) for h in range(24)]
    exported = any(p["source"] == "spotify-export" for p in this)
    series = ctx["series"]
    lo, hi = datetime.combine(mon, datetime.min.time()).astimezone(), datetime.combine(sun + timedelta(days=1), datetime.min.time()).astimezone()
    return {
        "week": week, "start": mon.isoformat(), "end": sun.isoformat(),
        "history_since": ctx["first"].isoformat() if ctx["first"] else None,
        "listen_min": round(sum(p["min"] for p in this)),
        "plays": len(counted),
        "skips": sum(1 for p in this if not p["counted"]) if exported else None,
        "tracks": len(tracks), "artists": len(artists_now),
        "new_artists": new if long_enough else None,
        "returning_artists": returning,
        "top_artists": [{"artist": a, "plays": n, "min": round(artist_min[a]), "new": long_enough and a in new,
                         "returning": a in returning} for a, n in by_artist.most_common(TOP)],
        "top_tracks": [{"track": t, "artist": a, "plays": n} for (t, a), n in tracks.most_common(TOP)],
        "top_albums": [{"album": al, "artist": a, "plays": n} for (al, a), n in albums.most_common(5)],
        "all_tracks": [{"track": t, "artist": a, "plays": n} for (t, a), n in sorted(tracks.items(), key=lambda x: (-x[1], x[0]))],
        "by_day": by_day, "by_hour": by_hour,
        "days_with_plays": sum(1 for d in by_day.values() if d["min"]),
        "sources": sorted({p["source"] for p in this}),
        "estimated": any(p["source"] == "spotify-api" for p in this),
        "gaps": [{"from": g["from"].strftime("%Y-%m-%dT%H:%M"), "to": g["to"].strftime("%Y-%m-%dT%H:%M")}
                 for g in ctx["gaps"] if g["from"] < hi and g["to"] > lo],
        "compare": {m: compare(series, m, week, window) for m in ("listen_min", "plays", "artists")},
        "window": window,
    }


# --- the note ---

def esc(text):
    return str(text or "–").replace("|", "\\|").replace("\n", " ")


def hours(mins):
    return "–" if mins is None else f"{mins / 60:.1f}"


def num(v, metric):
    if v is None:
        return "–"
    return hours(v) if metric == "listen_min" else f"{v:.0f}"


def trend_text(c):
    if c["trend"] is None:
        return "–"
    return {"up": "↑", "down": "↓", "flat": "→"}[c["trend"]] + f" {c['change']:+.0%}"


def chart(title, names, values, kind="line"):
    top = max(values) if values else 1
    return "\n".join([
        "```mermaid", "xychart-beta", f'    title "{title}"',
        "    x-axis [" + ", ".join(f'"{n}"' for n in names) + "]",
        f"    y-axis 0 --> {math.ceil(top * 1.1) or 1}",
        f"    {kind} [" + ", ".join(str(v) for v in values) + "]", "```"])


SOURCE_NAMES = {"spotify-export": "the data export", "spotify-api": "recently played"}
LABELS = {"listen_min": "hours listened", "plays": "plays", "artists": "artists"}


def render_block(data):
    out = [BLOCK_START, "## this week", "", "| | this week | previous 4 weeks | baseline | trend |", "|---|---|---|---|---|"]
    for m, c in data["compare"].items():
        out.append(f"| {LABELS[m]} | {num(c['week'], m)} | {num(c['prev4'], m)} | {num(c['baseline'], m)} | {trend_text(c)} |")
    facts = [f"{data['days_with_plays']} of 7 days with plays", f"{data['tracks']} tracks"]
    if data["skips"] is not None:
        facts.append(f"{data['skips']} skips")
    facts.append("from " + " and ".join(SOURCE_NAMES[s] for s in data["sources"]))
    if data["estimated"]:
        facts.append("hours estimated from track lengths")
    out += ["", "; ".join(facts) + "."]
    for g in data["gaps"]:
        out.append(f"\nNo plays were collected from {g['from'].replace('T', ' ')} to {g['to'].replace('T', ' ')}; some are missing.")

    out += ["", "## top artists", "", "| # | artist | plays | hours | |", "|---|---|---|---|---|"]
    for i, a in enumerate(data["top_artists"], 1):
        mark = "new" if a["new"] else "back" if a["returning"] else ""
        out.append(f"| {i} | {esc(a['artist'])} | {a['plays']} | {hours(a['min'])} | {mark} |")
    out += ["", "## top tracks", "", "| # | track | artist | plays |", "|---|---|---|---|"]
    out += [f"| {i} | {esc(t['track'])} | {esc(t['artist'])} | {t['plays']} |" for i, t in enumerate(data["top_tracks"], 1)]
    if data["top_albums"]:
        out += ["", "## top albums", "", "| # | album | artist | plays |", "|---|---|---|---|"]
        out += [f"| {i} | {esc(a['album'])} | {esc(a['artist'])} | {a['plays']} |" for i, a in enumerate(data["top_albums"], 1)]
    if data["new_artists"]:
        out += ["", f"## first heard ({len(data['new_artists'])})", "", ", ".join(data["new_artists"])]
    if data["returning_artists"]:
        out += ["", "## back after six months or more", "", ", ".join(data["returning_artists"])]

    out += ["", "## by day", "", "| day | hours | plays |", "|---|---|---|"]
    for d, v in data["by_day"].items():
        out.append(f"| {date.fromisoformat(d).strftime('%a')} {d[5:]} | {hours(v['min']) if v['min'] else '–'} | {v['plays'] or '–'} |")
    out += ["", chart("plays by hour of day", [f"{h:02d}" for h in range(24)], data["by_hour"], "bar")]
    weekly = data["compare"]["listen_min"]["weekly"]
    if len(weekly) > 1:
        out += ["", chart("hours listened, weekly", [w[5:] for w in weekly], [round(v / 60, 1) for v in weekly.values()])]
    out += ["", f"> [!note]- all {len(data['all_tracks'])} tracks"]
    out += [f"> - {t['plays']}× {esc(t['track'])} — {esc(t['artist'])}" for t in data["all_tracks"]]
    return "\n".join(out).rstrip() + "\n" + BLOCK_END


def fields(data):
    top_album = data["top_albums"][0] if data["top_albums"] else None
    out = {"listen_min": data["listen_min"], "plays": data["plays"], "skips": data["skips"], "tracks": data["tracks"],
           "artists": data["artists"],
           "new_artists": len(data["new_artists"]) if data["new_artists"] is not None else None,
           "top_artist": data["top_artists"][0]["artist"] if data["top_artists"] else None,
           "top_album": f"{top_album['album']} — {top_album['artist']}" if top_album else None,
           "sources": data["sources"], "estimated": data["estimated"]}
    return {k: v for k, v in out.items() if v is not None}


def write_note(vault, schema, data, now):
    """Create or refresh the week's note. Returns (path, 'created' | 'updated' | None)."""
    rel = f"{expected_folder(schema, {'type': TYPE, 'start': data['start']})}/{data['start']} Listening {data['week']}.md"
    path = Path(vault) / rel
    block = render_block(data)
    owned = set(fields_for(schema, TYPE)) - set(schema.get("common") or {}) - {"end"}
    if path.exists():
        text = path.read_text()
        fm, body = split_frontmatter(text)
        fm = {k: v for k, v in (fm or {}).items() if k not in owned}
        pattern = re.escape(BLOCK_START) + r".*?" + re.escape(BLOCK_END)
        body = re.sub(pattern, lambda _: block, body, flags=re.S) if re.search(pattern, body, flags=re.S) \
            else body.rstrip() + "\n\n" + block + "\n"
    else:
        text = None
        fm = {"type": TYPE, "start": data["start"], "end": data["end"],
              "layer": schema["types"][TYPE].get("default_layer", "life"), "visibility": "private",
              "source": "spotify", "created": now}
        body = f"\n# Listening {data['week']}\n\n## summary\n\n{block}\n"
    new = dump_frontmatter({**fm, **fields(data)}, schema) + body
    if new == text:
        return rel, None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new)
    return rel, "updated" if text is not None else "created"


def week_range(arg, plays):
    with_plays = sorted({p["week"] for p in plays})
    if not arg:   # the latest week that has ended, so it compares fairly with the weeks before
        ended = [w for w in with_plays if monday(w) + timedelta(days=6) < date.today()]
        return (ended or with_plays)[-1:]
    if ".." in arg:
        lo, hi = arg.split("..")
        return [w for w in with_plays if lo <= w <= hi]
    return [arg]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("vault")
    ap.add_argument("--week", help="ISO week (2026-W49) or a range (2025-W01..2025-W52)")
    ap.add_argument("--weeks", action="store_true", help="list plays per week")
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    if args.week and not re.fullmatch(r"\d{4}-W\d{2}(\.\.\d{4}-W\d{2})?", args.week):
        raise SystemExit("--week must look like 2026-W49 or 2025-W01..2025-W52")
    vault = Path(args.vault).resolve()
    plays = load_plays(vault)
    if args.weeks:
        print(json.dumps(dict(sorted(Counter(p["week"] for p in plays if p["counted"]).items())), indent=1))
        return
    weeks = week_range(args.week, plays)
    if not weeks:
        print(json.dumps({"weeks": [], "plays": len(plays)}))
        return
    ctx = prepare(plays, gaps(vault))
    if not args.write:
        if len(weeks) > 1:
            raise SystemExit("a range needs --write; use --weeks to list them")
        data = report(ctx, weeks[0])
        data.pop("all_tracks")
        print(json.dumps(data, indent=1, ensure_ascii=False))
        return
    schema_changes = add_type(vault, TYPE)
    schema = load_schema(vault)
    now = datetime.now().strftime("%Y-%m-%dT%H:%M")
    written = {}
    for week in weeks:
        data = report(ctx, week)
        rel, status = write_note(vault, schema, data, now)
        written[rel] = status or "unchanged"
    if len(weeks) == 1:
        data.pop("all_tracks")
        print(json.dumps({**data, "note": rel, "written": written[rel], "schema": schema_changes}, indent=1, ensure_ascii=False))
    else:
        print(json.dumps({"schema": schema_changes, "notes": written,
                          "counts": dict(Counter(written.values()))}, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
