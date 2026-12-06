# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""Import Oura ring data as one oura-day note per day. Safe to re-run.

    oura.py VAULT --auth                     sign in to Oura in the browser (once)
    oura.py VAULT [--from DAY] [--to DAY]    fetch, cache and write notes
    oura.py VAULT --from-cache               rewrite notes from the cache, no network

Credentials are OURA_CLIENT_ID and OURA_CLIENT_SECRET, from the environment or the vault's
.env (which is added to .gitignore). Tokens are kept in ~/.config/wgd/oura.json and raw API
records in .wgd/cache/oura/<day>.json. Without --from, fetching resumes three days before the
last cached day (Oura revises recent days), or starts from the day the ring was set up.
Adds the oura-day type to the vault's schema if it is missing. Owns the frontmatter fields of
that type and the block between <!-- wgd:oura:start/end --> in each note; everything else in a
note is kept. Prints a JSON summary; running git is left to the caller.
"""

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from render import add_type
from wgdlib import dump_frontmatter, expected_folder, fields_for, load_schema, split_frontmatter

TYPE = "oura-day"
AUTH_URL = "https://cloud.ouraring.com/oauth/authorize"
TOKEN_URL = "https://api.ouraring.com/oauth/token"
API = "https://api.ouraring.com/v2/usercollection"
REDIRECT = os.environ.get("OURA_REDIRECT_URI", "http://localhost:8765/callback")
SCOPES = "email personal daily heartrate tag workout session spo2 ring_configuration stress heart_health"
TOKEN_FILE = Path.home() / ".config/wgd/oura.json"
CACHE = ".wgd/cache/oura"
DAY_ENDPOINTS = [
    "daily_sleep", "sleep", "daily_readiness", "daily_activity", "daily_stress", "daily_resilience",
    "daily_spo2", "daily_cardiovascular_age", "vO2_max", "sleep_time", "workout", "session",
    "enhanced_tag", "rest_mode_period",   # the older `tag` endpoint repeats enhanced_tag
]
BLOCK_START, BLOCK_END = "<!-- wgd:oura:start -->", "<!-- wgd:oura:end -->"
AGGREGATE = {"walking", "houseWork"}   # auto-detected many times a day: one summary line each


# --- credentials and tokens ---

def credentials(vault):
    env = dict(os.environ)
    dotenv = Path(vault) / ".env"
    if dotenv.exists():
        for line in dotenv.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip().strip("'\""))
    if not env.get("OURA_CLIENT_ID") or not env.get("OURA_CLIENT_SECRET"):
        raise SystemExit("set OURA_CLIENT_ID and OURA_CLIENT_SECRET in the environment or the vault's .env")
    return env["OURA_CLIENT_ID"], env["OURA_CLIENT_SECRET"]


def ignore_dotenv(vault):
    vault = Path(vault)
    if not (vault / ".env").exists():
        return False
    gitignore = vault / ".gitignore"
    lines = gitignore.read_text().splitlines() if gitignore.exists() else []
    if ".env" in lines:
        return False
    gitignore.write_text("\n".join(lines + [".env"]) + "\n")
    return True


def save_token(data):
    req = urllib.request.Request(TOKEN_URL, data=urllib.parse.urlencode(data).encode(), method="POST")
    with urllib.request.urlopen(req) as r:
        tok = json.load(r)
    tok["obtained_at"] = int(time.time())
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(json.dumps(tok, indent=2))
    os.chmod(TOKEN_FILE, 0o600)
    return tok


def authorize(cid, secret):
    state, got = secrets.token_urlsafe(16), {}

    class Callback(BaseHTTPRequestHandler):
        def do_GET(self):
            got.update({k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).items()})
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"wgd: Oura is connected, you can close this tab.")

        def log_message(self, *args):
            pass

    url = AUTH_URL + "?" + urllib.parse.urlencode(
        {"response_type": "code", "client_id": cid, "redirect_uri": REDIRECT, "scope": SCOPES, "state": state})
    print(f"Approve wgd in the browser. If it did not open, visit:\n{url}", file=sys.stderr, flush=True)
    subprocess.run(["open", url], capture_output=True)
    port = urllib.parse.urlparse(REDIRECT).port or 80
    server = HTTPServer(("localhost", port), Callback)
    while "code" not in got and "error" not in got:
        server.handle_request()
    if got.get("state") != state or "code" not in got:
        raise SystemExit(f"Oura authorisation failed: {got.get('error', 'state mismatch')}")
    save_token({"grant_type": "authorization_code", "code": got["code"], "redirect_uri": REDIRECT,
                "client_id": cid, "client_secret": secret})


def access_token(cid, secret):
    if not TOKEN_FILE.exists():
        raise SystemExit("not connected to Oura: run with --auth first")
    tok = json.loads(TOKEN_FILE.read_text())
    if time.time() < tok["obtained_at"] + tok.get("expires_in", 0) - 60:
        return tok["access_token"]
    try:
        return save_token({"grant_type": "refresh_token", "refresh_token": tok.get("refresh_token", ""),
                           "client_id": cid, "client_secret": secret})["access_token"]
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Oura token refresh failed (HTTP {e.code}): run with --auth again")


# --- fetching and the cache ---

def get(access, endpoint, params=None):
    items, params = [], dict(params or {})
    while True:
        url = f"{API}/{endpoint}" + ("?" + urllib.parse.urlencode(params) if params else "")
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {access}"})
        try:
            with urllib.request.urlopen(req) as r:
                body = json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404):   # scope not granted, or the endpoint is not available for this ring
                print(f"skipped {endpoint}: HTTP {e.code}", file=sys.stderr)
                return []
            raise
        items += body.get("data", [])
        if not body.get("next_token"):
            return items
        params["next_token"] = body["next_token"]


def record_day(rec):
    return rec.get("day") or rec.get("start_day")


def fetch(access, start, end):
    """Every day-based record from start to end inclusive, as {day: {endpoint: [records]}}."""
    days = {}
    chunk = start
    while chunk <= end:
        chunk_end = min(chunk + timedelta(days=89), end)
        params = {"start_date": chunk.isoformat(), "end_date": (chunk_end + timedelta(days=1)).isoformat()}
        for endpoint in DAY_ENDPOINTS:
            for rec in get(access, endpoint, params):
                day = record_day(rec)
                if day and start.isoformat() <= day <= end.isoformat():
                    days.setdefault(day, {}).setdefault(endpoint, []).append(rec)
        chunk = chunk_end + timedelta(days=1)
    return days


def ring_setup_day(access):
    rings = get(access, "ring_configuration")
    setups = sorted(r["set_up_at"][:10] for r in rings if r.get("set_up_at"))
    return date.fromisoformat(setups[0]) if setups else date.today() - timedelta(days=365)


def cached_days(vault):
    return sorted(p.stem for p in (Path(vault) / CACHE).glob("*.json"))


# --- the note ---

def first(recs, endpoint):
    items = recs.get(endpoint) or []
    return items[0] if items else {}


def minutes(seconds):
    return None if seconds is None else round(seconds / 60)


def rounded(value, digits):
    return None if value is None else round(value, digits)


def local(ts):
    """Oura timestamps are local wall time with an offset; keep the wall time."""
    return ts[:16] if ts else None


def clock(ts):
    return ts[11:16]


def hm(mins):
    h, m = divmod(round(mins), 60)
    return f"{h}h {m}m" if h else f"{m}m"


def span_min(rec, start_key, end_key):
    return (datetime.fromisoformat(rec[end_key]) - datetime.fromisoformat(rec[start_key])).total_seconds() / 60


def human(code):
    return re.sub(r"(?<!^)(?=[A-Z])", " ", code).replace("_", " ").lower()


def tag_name(tag):
    code = (tag.get("tag_type_code") or "tag").removeprefix("tag_generic_").removeprefix("tag_")
    return tag.get("custom_name") or human(code)


def contributors(rec):
    return ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in (rec.get("contributors") or {}).items() if v is not None)


def build(recs):
    """Frontmatter fields and the generated body block for one day of records."""
    ds, dr, da = first(recs, "daily_sleep"), first(recs, "daily_readiness"), first(recs, "daily_activity")
    st, rs, sp = first(recs, "daily_stress"), first(recs, "daily_resilience"), first(recs, "daily_spo2")
    cv, vo, adv = first(recs, "daily_cardiovascular_age"), first(recs, "vO2_max"), first(recs, "sleep_time")
    sleeps = recs.get("sleep") or []
    longs = [s for s in sleeps if s.get("type") == "long_sleep"]
    main = max(longs, key=lambda s: s.get("total_sleep_duration") or 0) if longs else {}
    naps = []
    for s in sorted((s for s in sleeps if s is not main), key=lambda s: s["bedtime_start"]):
        if not naps or s["bedtime_start"] >= naps[-1]["bedtime_end"]:   # background analysis can nest rest periods
            naps.append(s)

    fields = {
        "sleep_score": ds.get("score"),
        "readiness_score": dr.get("score"),
        "activity_score": da.get("score"),
        "bedtime": local(main.get("bedtime_start")),
        "wake_time": local(main.get("bedtime_end")),
        "sleep_min": minutes(main.get("total_sleep_duration")),
        "deep_min": minutes(main.get("deep_sleep_duration")),
        "rem_min": minutes(main.get("rem_sleep_duration")),
        "light_min": minutes(main.get("light_sleep_duration")),
        "awake_min": minutes(main.get("awake_time")),
        "in_bed_min": minutes(main.get("time_in_bed")),
        "sleep_latency_min": minutes(main.get("latency")),
        "sleep_efficiency": main.get("efficiency"),
        "restless_periods": main.get("restless_periods"),
        "hr_lowest": main.get("lowest_heart_rate"),
        "hr_avg_sleep": rounded(main.get("average_heart_rate"), 1),
        "hrv_avg": main.get("average_hrv"),
        "breath_avg": rounded(main.get("average_breath"), 1),
        "nap_min": minutes(sum(n.get("total_sleep_duration") or 0 for n in naps)) if naps else None,
        "temp_deviation": dr.get("temperature_deviation"),
        "temp_trend_deviation": dr.get("temperature_trend_deviation"),
        "steps": da.get("steps"),
        "walking_m": da.get("equivalent_walking_distance"),
        "active_kcal": da.get("active_calories"),
        "total_kcal": da.get("total_calories"),
        "high_activity_min": minutes(da.get("high_activity_time")),
        "medium_activity_min": minutes(da.get("medium_activity_time")),
        "low_activity_min": minutes(da.get("low_activity_time")),
        "sedentary_min": minutes(da.get("sedentary_time")),
        "non_wear_min": minutes(da.get("non_wear_time")),
        "inactivity_alerts": da.get("inactivity_alerts"),
        "stress_high_min": minutes(st.get("stress_high")),
        "recovery_high_min": minutes(st.get("recovery_high")),
        "stress_summary": st.get("day_summary"),
        "resilience": rs.get("level"),
        "spo2_avg": rounded((sp.get("spo2_percentage") or {}).get("average"), 1),
        "breathing_disturbance_index": sp.get("breathing_disturbance_index"),
        "vascular_age": cv.get("vascular_age"),
        "pulse_wave_velocity": rounded(cv.get("pulse_wave_velocity"), 2),
        "vo2_max": vo.get("vo2_max"),
        "sleep_advice": adv.get("recommendation"),
        "oura_tags": sorted({tag_name(t) for t in recs.get("enhanced_tag") or []}) or None,
    }
    fields = {k: v for k, v in fields.items() if v is not None}

    lines = []
    if main:
        stages = ", ".join(f"{name} {hm(fields[key])}" for name, key in
                           [("deep", "deep_min"), ("REM", "rem_min"), ("light", "light_min"), ("awake", "awake_min")] if key in fields)
        line = f"- sleep: {clock(main['bedtime_start'])}–{clock(main['bedtime_end'])}, {hm(fields.get('sleep_min', 0))} asleep"
        line += f" ({stages})" if stages else ""
        line += f", efficiency {fields['sleep_efficiency']}%" if "sleep_efficiency" in fields else ""
        lines.append(line + (f", score {fields['sleep_score']}" if "sleep_score" in fields else ""))
    elif "sleep_score" in fields:
        lines.append(f"- sleep: score {fields['sleep_score']}")
    if naps:
        lines.append("- naps: " + "; ".join(
            f"{'rest' if n.get('type') == 'rest' else 'nap'} {clock(n['bedtime_start'])}–{clock(n['bedtime_end'])}"
            f" ({hm((n.get('total_sleep_duration') or 0) / 60)} asleep)" for n in naps))
    if dr:
        line = f"- readiness: {dr.get('score')}"
        lines.append(line + (f", temperature {dr['temperature_deviation']:+.2f} °C" if dr.get("temperature_deviation") is not None else ""))
    if da:
        lines.append(f"- activity: {da.get('steps', 0):,} steps, {da.get('active_calories', 0):,} active kcal"
                     f" of {da.get('total_calories', 0):,}, score {da.get('score')}")
    workouts = sorted(recs.get("workout") or [], key=lambda w: w["start_datetime"])
    if workouts:
        items, grouped = [], {}
        for w in workouts:
            if w.get("activity") in AGGREGATE and not w.get("label"):
                grouped.setdefault(w["activity"], []).append(w)
                continue
            extra = [hm(span_min(w, "start_datetime", "end_datetime"))]
            extra += [f"{round(w['calories'])} kcal"] if w.get("calories") else []
            extra += [f"{w['distance'] / 1000:.1f} km"] if w.get("distance") else []
            items.append(f"{w.get('label') or human(w['activity'])} {clock(w['start_datetime'])}–{clock(w['end_datetime'])} ({', '.join(extra)})")
        for activity, ws in grouped.items():
            total = sum(span_min(w, "start_datetime", "end_datetime") for w in ws)
            kcal = round(sum(w.get("calories") or 0 for w in ws))
            items.append(f"{human(activity)} {len(ws)}× ({hm(total)}, {kcal} kcal)")
        lines.append("- workouts: " + "; ".join(items))
    sessions = sorted(recs.get("session") or [], key=lambda s: s["start_datetime"])
    if sessions:
        lines.append("- sessions: " + "; ".join(
            f"{human(s.get('type', 'session'))} {clock(s['start_datetime'])} ({hm(span_min(s, 'start_datetime', 'end_datetime'))})"
            + (f", mood {s['mood']}" if s.get("mood") else "") for s in sessions))
    tags = []
    for t in sorted(recs.get("enhanced_tag") or [], key=lambda t: t.get("start_time") or ""):
        when = f" {clock(t['start_time'])}" if t.get("start_time") and len(t["start_time"]) > 10 else ""
        tags.append(tag_name(t) + when + (f" ({t['comment']})" if t.get("comment") else ""))
    if tags:
        lines.append("- tags: " + "; ".join(tags))
    if recs.get("rest_mode_period"):
        lines.append("- rest mode on")
    if st or rs:
        parts = [st["day_summary"]] if st.get("day_summary") else []
        if st:
            parts.append(f"{hm(fields.get('stress_high_min', 0))} high stress, {hm(fields.get('recovery_high_min', 0))} recovery")
        if rs.get("level"):
            parts.append(f"resilience {rs['level']}")
        lines.append("- stress: " + ", ".join(parts))
    body = [f"{label} {fields[key]}{unit}" for label, key, unit in [
        ("SpO2", "spo2_avg", "%"), ("breathing disturbance", "breathing_disturbance_index", ""),
        ("vascular age", "vascular_age", ""), ("VO2 max", "vo2_max", "")] if key in fields]
    if body:
        lines.append("- body: " + ", ".join(body))
    for label, rec in [("sleep", ds), ("readiness", dr), ("activity", da), ("resilience", rs)]:
        if contributors(rec):
            lines.append(f"- {label} contributors: {contributors(rec)}")
    return fields, BLOCK_START + "\n" + "\n".join(lines) + "\n" + BLOCK_END


def write_note(vault, schema, day, fields, block, now):
    """Create or update the day's note. Returns 'created', 'updated' or None when unchanged."""
    owned = set(fields_for(schema, TYPE)) - set(schema.get("common") or {})
    rel = f"{expected_folder(schema, {'type': TYPE, 'start': day})}/{day} Oura.md"
    path = Path(vault) / rel
    if path.exists():
        text = path.read_text()
        fm, body = split_frontmatter(text)
        fm = {k: v for k, v in (fm or {}).items() if k not in owned}
        pattern = re.escape(BLOCK_START) + r".*?" + re.escape(BLOCK_END)
        body = re.sub(pattern, lambda _: block, body, flags=re.S) if re.search(pattern, body, flags=re.S) \
            else body.rstrip() + "\n\n" + block + "\n"
    else:
        text = None
        fm = {"type": TYPE, "start": day, "layer": schema["types"][TYPE].get("default_layer", "health"),
              "visibility": "private", "source": "oura", "source_ref": f"oura:{day}", "created": now}
        body = f"\n# {day} Oura\n\n{block}\n"
    new = dump_frontmatter({**fm, **fields}, schema) + body
    if new == text:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new)
    return "updated" if text is not None else "created"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("vault")
    ap.add_argument("--auth", action="store_true")
    ap.add_argument("--from", dest="start", type=date.fromisoformat)
    ap.add_argument("--to", dest="end", type=date.fromisoformat)
    ap.add_argument("--from-cache", action="store_true")
    args = ap.parse_args()
    vault = Path(args.vault).resolve()
    summary = {"gitignore": ignore_dotenv(vault)}

    if args.auth:
        authorize(*credentials(vault))
        print(json.dumps({**summary, "connected": True}))
        return

    summary["schema"] = add_type(vault, TYPE)
    schema = load_schema(vault)
    cache = vault / CACHE
    if args.from_cache:
        days = [d for d in cached_days(vault)
                if (not args.start or d >= args.start.isoformat()) and (not args.end or d <= args.end.isoformat())]
    else:
        access = access_token(*credentials(vault))
        cached = cached_days(vault)
        start = args.start or (date.fromisoformat(cached[-1]) - timedelta(days=3) if cached else ring_setup_day(access))
        end = args.end or date.today()
        fetched = fetch(access, start, end)
        cache.mkdir(parents=True, exist_ok=True)
        for day, recs in fetched.items():
            (cache / f"{day}.json").write_text(json.dumps(recs, indent=1))
        days = sorted(fetched)
        summary["range"] = [start.isoformat(), end.isoformat()]

    now = datetime.now().strftime("%Y-%m-%dT%H:%M")
    counts = {"created": 0, "updated": 0, "unchanged": 0}
    for day in days:
        fields, block = build(json.loads((cache / f"{day}.json").read_text()))
        counts[write_note(vault, schema, day, fields, block, now) or "unchanged"] += 1
    summary.update(counts, days=[days[0], days[-1]] if days else [],
                   folder=schema["types"][TYPE]["folder"].split("{")[0].rstrip("/"))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
