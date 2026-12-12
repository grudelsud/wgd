# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Spotify plays for the vault's music notes: sign-in, collecting, importing the data export.

    music.py VAULT --auth                  sign in to Spotify in the browser (PKCE, once)
    music.py VAULT --collect               add recently played tracks to the cache
    music.py VAULT --import DIR            read a Spotify data export (extended or account data)
    music.py VAULT --status                what the cache holds, and whether the collector runs
    music.py VAULT --install-collector     run --collect every hour with launchd (macOS)
    music.py VAULT --remove-collector

The client id is SPOTIFY_CLIENT_ID, from the environment or the vault's .env (added to
.gitignore); no client secret is used. Tokens are kept in ~/.config/wgd/spotify.json.

Plays are cached in .wgd/cache/music/<source>/<UTC day>.jsonl, one play per line, with the
source `export` or `api`. The export is the history of record: API plays count only after
the export's last play. Podcasts, audiobooks and private-session plays are dropped. Spotify's
recently played returns only the last 50 tracks, so --collect has to run often; when a
collect finds no overlap with the cache, the missing span is logged in gaps.jsonl.

Notes are written by listening.py, playlists by playlist.py. Prints a JSON summary; running git is left to the caller.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import oauth
from oauth import browser_code, fresh, ignore_dotenv, load_token, pkce_pair, read_env, save_token

AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"
REDIRECT = os.environ.get("SPOTIFY_REDIRECT_URI", "http://127.0.0.1:8766/callback")
SCOPES = "user-read-recently-played playlist-modify-private"   # what --auth asks for; each call checks its own
TOKEN_FILE = oauth.CONFIG / "spotify.json"
CACHE = ".wgd/cache/music"
SOURCES = ("export", "api")
SKIP_MS = 30_000          # Spotify counts a stream from 30 seconds
LABEL = "dev.wgd.music-collect"
FORBIDDEN = ("Spotify refused the request (HTTP 403). Likely causes: the app owner has no Premium, "
             "your account isn't listed under User Management in the app's dashboard, or the sign-in "
             "lacks a scope (run with --auth again).")


class SpotifyError(SystemExit):
    pass


# --- the API ---

def client_id(vault):
    (cid,) = read_env(vault, "SPOTIFY_CLIENT_ID")
    if not cid:
        raise SystemExit("set SPOTIFY_CLIENT_ID in the environment or the vault's .env")
    return cid


def authorize(vault):
    cid = client_id(vault)
    verifier, challenge = pkce_pair()
    code = browser_code(AUTH_URL, {"response_type": "code", "client_id": cid, "scope": SCOPES,
                                   "code_challenge_method": "S256", "code_challenge": challenge}, REDIRECT, "Spotify")
    save_token(TOKEN_URL, {"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT,
                           "client_id": cid, "code_verifier": verifier}, TOKEN_FILE)


def error_info(e):
    try:
        body = json.loads(e.read() or b"{}")
    except (ValueError, OSError):
        return {}
    err = body.get("error")
    info = err if isinstance(err, dict) else {"message": body.get("error_description") or err}
    return {**info, "reason": info.get("reason") or body.get("reason")}


def wait_text(seconds):
    return f"{seconds // 3600}h {seconds % 3600 // 60}m" if seconds >= 3600 else f"{max(1, seconds // 60)}m"


class Spotify:
    """Web API calls with token refresh and the Personal tier's error handling."""

    def __init__(self, vault=None, token=None, sleep=time.sleep, need=()):
        self.sleep = sleep
        if token:
            self.token, self.cid = token, None
            return
        self.cid = client_id(vault)
        tok = load_token(TOKEN_FILE, "Spotify")
        missing = set(need) - set((tok.get("scope") or "").split())
        if missing:
            raise SpotifyError(f"the Spotify sign-in lacks {', '.join(sorted(missing))}: run with --auth again")
        self.token = tok["access_token"] if fresh(tok) else self.refresh()

    def refresh(self):
        if not self.cid:
            raise SpotifyError("Spotify token expired: run with --auth again")
        return oauth.refresh(TOKEN_URL, TOKEN_FILE, "Spotify", client_id=self.cid)

    def request(self, method, path, params=None, body=None, retries=3):
        url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
        refreshed, attempt = False, 0
        while True:
            req = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode(),
                                         headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    raw = r.read()
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as e:
                info = error_info(e)
                if e.code == 401 and not refreshed:
                    self.token, refreshed = self.refresh(), True
                    continue
                if e.code == 429:
                    wait = int(e.headers.get("Retry-After") or 5)
                    if info.get("reason") == "QUOTA_EXCEEDED":
                        raise SpotifyError(f"Spotify quota exceeded for {path}; wgd won't retry it. "
                                           f"It can be tried again in about {wait_text(wait)}.")
                    if attempt < retries and wait <= 120:
                        attempt += 1
                        self.sleep(wait)
                        continue
                    raise SpotifyError(f"Spotify is rate limiting {path}; try again in about {wait_text(wait)}.")
                if e.code == 403:
                    raise SpotifyError(FORBIDDEN)
                if e.code == 401:
                    raise SpotifyError("Spotify rejected the sign-in (HTTP 401): run with --auth again")
                if e.code >= 500 and attempt < retries:
                    attempt += 1
                    self.sleep(2 ** attempt)
                    continue
                raise SpotifyError(f"Spotify {method} {path} failed: HTTP {e.code} {info.get('message') or ''}".rstrip())
            except urllib.error.URLError as e:
                raise SpotifyError(f"can't reach Spotify: {e.reason}")

    def get(self, path, params=None):
        return self.request("GET", path, params)


# --- the cache ---

def utc(ts):
    """Any Spotify timestamp as YYYY-MM-DDTHH:MM:SSZ. Timestamps without a zone are UTC, as in the export."""
    d = datetime.fromisoformat(ts.strip().replace(" ", "T").replace("Z", "+00:00"))
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def local(ts):
    """A cached UTC timestamp in the machine's time zone."""
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone()


def read_day(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


def write_days(root, plays, replace=False):
    """Write plays into per-UTC-day files, deduplicated on (ts, uri or name). Returns the days touched."""
    by_day = defaultdict(list)
    for p in plays:
        by_day[p["ts"][:10]].append(p)
    root.mkdir(parents=True, exist_ok=True)
    for day, new in by_day.items():
        path = root / f"{day}.jsonl"
        merged = {}
        for p in ([] if replace else read_day(path)) + new:
            merged[(p["ts"], p.get("uri") or f"{p['artist']}\t{p['track']}")] = p
        path.write_text("".join(json.dumps(p, ensure_ascii=False) + "\n" for p in sorted(merged.values(), key=lambda p: p["ts"])))
    return sorted(by_day)


def cached(vault, source):
    return sorted((Path(vault) / CACHE / source).glob("*.jsonl"))


def edge(vault, source, last=True):
    days = cached(vault, source)
    if not days:
        return None
    plays = read_day(days[-1] if last else days[0])
    return plays[-1 if last else 0]["ts"] if plays else None


def iso_week(ts):
    y, w, _ = local(ts).isocalendar()
    return f"{y}-W{w:02d}"


def weeks_of(plays):
    return sorted({iso_week(p["ts"]) for p in plays})


# --- recently played ---

def from_api(item):
    t = item.get("track") or {}
    if t.get("type", "track") != "track" or not t.get("name"):
        return None
    return {"ts": utc(item["played_at"]), "track": t["name"],
            "artist": ", ".join(a["name"] for a in t.get("artists") or [] if a.get("name")),
            "album": (t.get("album") or {}).get("name"), "uri": t.get("uri"), "ms": None, "dur": t.get("duration_ms")}


def ingest_recent(vault, items, limit=50):
    """Add one recently-played page to the cache. Records a gap when the page doesn't reach back to the cache."""
    plays = [p for p in map(from_api, items) if p]
    newest = edge(vault, "api")
    fresh_plays = [p for p in plays if not newest or p["ts"] > newest]
    gap = None
    if newest and len(items) >= limit and plays and min(p["ts"] for p in plays) > newest:
        gap = {"from": newest, "to": min(p["ts"] for p in plays)}
        with open(Path(vault) / CACHE / "gaps.jsonl", "a") as f:
            f.write(json.dumps(gap) + "\n")
    write_days(Path(vault) / CACHE / "api", plays)
    return {"new": len(fresh_plays), "gap": gap, "weeks": weeks_of(fresh_plays)}


def collect(vault, spotify=None):
    spotify = spotify or Spotify(vault, need=["user-read-recently-played"])
    page = spotify.get("/me/player/recently-played", {"limit": 50})
    return ingest_recent(vault, page.get("items") or [])


def log(vault, text):
    path = Path(vault) / CACHE / "collect.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as f:
        f.write(f"{datetime.now().strftime('%Y-%m-%dT%H:%M')} {text}\n")


# --- the data export ---

def from_extended(r):
    if r.get("episode_name") or r.get("audiobook_title") or r.get("spotify_episode_uri") \
            or not r.get("master_metadata_track_name") or r.get("incognito_mode"):
        return None
    ms = r.get("ms_played") or 0
    return {"ts": utc(r["ts"]), "track": r["master_metadata_track_name"],
            "artist": r.get("master_metadata_album_artist_name") or "", "album": r.get("master_metadata_album_album_name"),
            "uri": r.get("spotify_track_uri"), "ms": ms, "dur": None, "skipped": bool(r.get("skipped")) or ms < SKIP_MS}


def from_account(r):
    if not r.get("trackName") or not r.get("endTime"):
        return None
    ms = r.get("msPlayed") or 0
    return {"ts": utc(r["endTime"]), "track": r["trackName"], "artist": r.get("artistName") or "",
            "album": None, "uri": None, "ms": ms, "dur": None, "skipped": ms < SKIP_MS}


def import_export(vault, folder):
    """Read every Spotify export file under folder into the export cache. Extended history wins over account data."""
    folder = Path(folder).expanduser()
    extended = sorted(folder.rglob("Streaming_History_Audio_*.json"))
    account = sorted(folder.rglob("StreamingHistory_music_*.json")) or sorted(folder.rglob("StreamingHistory[0-9]*.json"))
    if not extended and not account:
        raise SystemExit(f"no Spotify streaming history in {folder}: expected Streaming_History_Audio_*.json "
                         "(extended) or StreamingHistory_music_*.json (account data)")
    seen = dropped = 0
    plays = []
    for files, convert in [(extended, from_extended), (account, from_account)]:
        days = {p["ts"][:10] for p in plays}
        for f in files:
            for r in json.loads(f.read_text()):
                seen += 1
                p = convert(r)
                if p and p["ts"][:10] not in days:
                    plays.append(p)
                elif not p:
                    dropped += 1
    root = Path(vault) / CACHE / "export"
    days = write_days(root, plays, replace=True)
    weeks = weeks_of(plays)
    return {"files": len(extended) + len(account), "kind": "extended" if extended else "account data",
            "plays": len(plays), "dropped": dropped, "records": seen, "days": [days[0], days[-1]] if days else [],
            "weeks": [weeks[0], weeks[-1]] if weeks else [], "week_count": len(weeks)}


# --- status and the collector ---

def plist_path():
    return Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"


def collector_dir():
    return oauth.CONFIG / "collector"


def status(vault):
    out = {}
    for source in SOURCES:
        days = cached(vault, source)
        out[source] = {"days": len(days), "first": edge(vault, source, last=False), "last": edge(vault, source)} if days else None
    cache = Path(vault) / CACHE
    gaps = read_day(cache / "gaps.jsonl")
    lines = (cache / "collect.log").read_text().splitlines() if (cache / "collect.log").exists() else []
    plist = plist_path()
    installed = plist.exists() and str(Path(vault).resolve()) in plist.read_text()
    out.update(gaps=gaps[-10:], gap_count=len(gaps), last_collect=lines[-1] if lines else None,
               collector="installed" if installed else "other vault" if plist.exists() else "not installed",
               connected=TOKEN_FILE.exists())
    return out


def install_collector(vault):
    if sys.platform != "darwin":
        raise SystemExit("the collector uses launchd, which is macOS only; add this to cron instead:\n"
                         f"0 * * * * uv run {Path(__file__).resolve()} {Path(vault).resolve()} --collect")
    uv = shutil.which("uv")
    if not uv:
        raise SystemExit("uv is not on PATH")
    target = collector_dir()
    target.mkdir(parents=True, exist_ok=True)
    for name in ("music.py", "oauth.py"):   # a copy, so plugin updates don't pull it from under launchd
        shutil.copy2(Path(__file__).with_name(name), target / name)
    vault = Path(vault).resolve()
    log_file = vault / CACHE / "launchd.log"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    args = "".join(f"<string>{a}</string>" for a in [uv, "run", "--quiet", str(target / "music.py"), str(vault), "--collect"])
    plist_path().parent.mkdir(parents=True, exist_ok=True)
    plist_path().write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>{LABEL}</string>
<key>ProgramArguments</key><array>{args}</array>
<key>StartInterval</key><integer>3600</integer>
<key>RunAtLoad</key><true/>
<key>StandardOutPath</key><string>{log_file}</string>
<key>StandardErrorPath</key><string>{log_file}</string>
</dict></plist>
""")
    domain = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"], capture_output=True)
    r = subprocess.run(["launchctl", "bootstrap", domain, str(plist_path())], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"launchctl bootstrap failed: {r.stderr.strip()}")
    return {"collector": "installed", "plist": str(plist_path()), "log": str(log_file)}


def remove_collector():
    if plist_path().exists():
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"], capture_output=True)
        plist_path().unlink()
    shutil.rmtree(collector_dir(), ignore_errors=True)
    return {"collector": "removed"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("vault")
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--auth", action="store_true")
    group.add_argument("--collect", action="store_true")
    group.add_argument("--import", dest="import_dir")
    group.add_argument("--status", action="store_true")
    group.add_argument("--install-collector", action="store_true")
    group.add_argument("--remove-collector", action="store_true")
    args = ap.parse_args()
    vault = Path(args.vault).resolve()
    summary = {"gitignore": ignore_dotenv(vault)}

    if args.auth:
        authorize(vault)
        Spotify(vault, need=SCOPES.split()).get("/me/player/recently-played", {"limit": 1})   # surfaces a 403 (Premium, allowlist) now
        summary["connected"] = True
    elif args.collect:
        try:
            result = collect(vault)
        except SystemExit as e:
            log(vault, f"error: {e}")
            raise
        log(vault, f"ok {result['new']} new" + (f", gap since {result['gap']['from']}" if result["gap"] else ""))
        summary.update(result)
    elif args.import_dir:
        summary.update(import_export(vault, args.import_dir))
    elif args.status:
        summary.update(status(vault))
    elif args.install_collector:
        summary.update(install_collector(vault))
    else:
        summary.update(remove_collector())
    print(json.dumps(summary, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
