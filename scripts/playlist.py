# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""Spotify playlists from a list of tracks. Used by /wgd:playlist.

    playlist.py VAULT --resolve DRAFT
    playlist.py VAULT --create DRAFT --name NAME [--description TEXT] [--prompt-file FILE] [--made-from KIND]

DRAFT is a JSON list of the tracks wanted, in order: {"artist": ..., "track": ..., "album": ...},
album optional. --resolve searches Spotify for each one and writes the result back into DRAFT:
`match` (the best hit, or null), `confidence` (high, medium, low, none), `flags` (live, remix,
cover and other version words in the hit that the request didn't ask for) and up to three
`alternatives`. Before creating, an entry can get "pick": <index into alternatives> to use
another hit, or "skip": true to leave it out. Prints the resolved list.

--create makes a private playlist on the signed-in account with every matched entry, in order and
without duplicates, then writes a `playlist` note in the vault (adding the type on first use) with
the prompt and the tracklist. It never changes or deletes an existing playlist. Prints the
playlist's URL and the note's path; running git is left to the caller.
"""

import argparse
import json
import re
import time
import unicodedata
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

from music import Spotify

TYPE = "playlist"
BLOCK_START, BLOCK_END = "<!-- wgd:playlist:start -->", "<!-- wgd:playlist:end -->"
VERSION_WORDS = ["live", "remix", "mix", "edit", "acoustic", "demo", "instrumental", "karaoke", "cover", "tribute",
                 "version", "session", "unplugged", "orchestral", "re-recorded", "rerecorded", "sped up", "slowed",
                 "remaster", "remastered", "mono", "stereo"]
MINOR = {"remaster", "remastered", "mono", "stereo"}   # the same recording, reported but not held against the match
NAME_MAX, DESCRIPTION_MAX = 100, 300


# --- matching ---

def plain(text):
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", text.replace("&", " and "))).strip()


def base_title(title):
    """The title without bracketed or dashed extras: 'Song (Live at X) - 2011 Remaster' -> 'song'."""
    title = re.split(r"\s+-\s+", title or "")[0]
    title = re.sub(r"[\(\[].*?[\)\]]", " ", title)
    return plain(re.sub(r"\b(feat|ft|featuring)\b.*", " ", title, flags=re.I))


def version_flags(wanted, found):
    want, got = plain(wanted), plain(found)
    return [w for w in VERSION_WORDS if re.search(rf"\b{w}\b", got) and not re.search(rf"\b{w}\b", want)
            and not (w == "mix" and re.search(r"\bremix\b", got))]


def artist_match(wanted, artists):
    want = plain(wanted)
    names = [plain(a) for a in artists]
    return bool(want) and any(want == n or want in n or n in want for n in names if n)


def hit(t):
    album = t.get("album") or {}
    return {"track": t.get("name"), "artist": ", ".join(a.get("name", "") for a in t.get("artists") or []),
            "album": album.get("name"), "year": (album.get("release_date") or "")[:4] or None,
            "minutes": round((t.get("duration_ms") or 0) / 60000, 1), "uri": t.get("uri"),
            "url": (t.get("external_urls") or {}).get("spotify"),
            "artists": [a.get("name", "") for a in t.get("artists") or []]}


def score(want, h):
    title_want, title_got = base_title(want["track"]), base_title(h["track"])
    s = 2 if title_want == title_got else 1 if SequenceMatcher(None, title_want, title_got).ratio() >= 0.85 else 0
    s += 2 if artist_match(want.get("artist", ""), h["artists"]) else 0
    s += 0.5 if want.get("album") and base_title(want["album"]) == base_title(h["album"]) else 0
    flags = version_flags(want["track"], h["track"] + " " + (h["album"] or ""))
    return s - 0.75 * len([f for f in flags if f not in MINOR]), flags


def confidence(points, flags):
    major = [f for f in flags if f not in MINOR]
    if points >= 4 and not major:
        return "high"
    if points >= 3:
        return "medium"
    return "low" if points >= 1.5 else "none"


def query_text(text):
    return re.sub(r'[":]', " ", text or "").strip()


def resolve_one(spotify, want):
    """Search with field filters first, then free text. Returns the entry with match, confidence, flags, alternatives."""
    queries = [f"track:{query_text(want['track'])} artist:{query_text(want.get('artist'))}",
               f"{query_text(want['track'])} {query_text(want.get('artist'))}"]
    seen, ranked = set(), []
    for q in queries:
        items = ((spotify.get("/search", {"q": q, "type": "track", "limit": 10}).get("tracks") or {}).get("items")) or []
        for rank, t in enumerate(items):
            h = hit(t)
            if h["uri"] in seen or not h["uri"]:
                continue
            seen.add(h["uri"])
            points, flags = score(want, h)
            ranked.append((points, -rank, h, flags))
        if ranked and max(r[0] for r in ranked) >= 4:
            break
    ranked.sort(key=lambda r: (r[0], r[1]), reverse=True)
    out = {k: v for k, v in want.items() if k in ("artist", "track", "album", "skip")}
    if not ranked or confidence(ranked[0][0], ranked[0][3]) == "none":
        return {**out, "match": None, "confidence": "none", "flags": [],
                "alternatives": [clean(r[2]) for r in ranked[:3]]}
    best = ranked[0]
    return {**out, "match": clean(best[2]), "confidence": confidence(best[0], best[3]), "flags": best[3],
            "alternatives": [clean(r[2]) for r in ranked[1:4]]}


def clean(h):
    return {k: v for k, v in h.items() if k != "artists"}


def resolve(spotify, draft, pause=0.1):
    out = []
    for want in draft:
        if not want.get("track"):
            raise SystemExit(f"every entry needs a track: {want}")
        out.append(resolve_one(spotify, want))
        time.sleep(pause)   # spread the searches out; Personal apps share a quota
    return out


def chosen(entry):
    if entry.get("skip"):
        return None
    if entry.get("pick") is not None:
        alts = entry.get("alternatives") or []
        if not 0 <= int(entry["pick"]) < len(alts):
            raise SystemExit(f"pick {entry['pick']} is not an alternative of {entry['track']}")
        return alts[int(entry["pick"])]
    return entry.get("match")


# --- creating ---

def create(spotify, name, description, uris):
    body = {"name": name[:NAME_MAX], "public": False}
    if description:
        body["description"] = re.sub(r"\s+", " ", description).strip()[:DESCRIPTION_MAX]
    pl = spotify.request("POST", "/me/playlists", body=body)
    for i in range(0, len(uris), 100):
        spotify.request("POST", f"/playlists/{pl['id']}/items", body={"uris": uris[i:i + 100]})
    return {"id": pl["id"], "uri": pl.get("uri"), "url": (pl.get("external_urls") or {}).get("spotify")
            or f"https://open.spotify.com/playlist/{pl['id']}"}


def filename(name):
    return re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|#^\[\]]', " ", name)).strip()[:80] or "playlist"


def write_note(vault, name, created, picks, missing, prompt, made_from, now):
    from render import add_type
    from wgdlib import dump_frontmatter, expected_folder, load_schema

    schema_changes = add_type(vault, TYPE)
    schema = load_schema(vault)
    day = now[:10]
    folder = expected_folder(schema, {"type": TYPE, "start": day})
    rel = f"{folder}/{day} {filename(name)}.md"
    n = 2
    while (Path(vault) / rel).exists():
        rel = f"{folder}/{day} {filename(name)} {n}.md"
        n += 1
    fm = {"type": TYPE, "start": day, "layer": schema["types"][TYPE].get("default_layer", "life"),
          "visibility": "private", "source": "spotify", "source_ref": created["uri"] or created["url"], "created": now,
          "url": created["url"], "track_count": len(picks), "minutes": round(sum(p.get("minutes") or 0 for p in picks)),
          "made_from": made_from}
    lines = [f"{i}. {p['track']} — {p['artist']}" for i, p in enumerate(picks, 1)]
    if missing:
        lines += ["", "Not found on Spotify:", ""] + [f"- {m.get('track')} — {m.get('artist') or '?'}" for m in missing]
    body = f"\n# {name}\n\n## prompt\n\n{prompt.strip() or '–'}\n\n{BLOCK_START}\n## tracks\n\n" + "\n".join(lines) + f"\n{BLOCK_END}\n"
    path = Path(vault) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump_frontmatter(fm, schema) + body)
    return rel, schema_changes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("vault")
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--resolve", metavar="DRAFT")
    group.add_argument("--create", metavar="DRAFT")
    ap.add_argument("--name")
    ap.add_argument("--description", default="")
    ap.add_argument("--prompt-file")
    ap.add_argument("--made-from", default="description", choices=["tracklist", "url", "description", "listening", "other"])
    args = ap.parse_args()
    vault = Path(args.vault).resolve()
    draft_path = Path(args.resolve or args.create)
    draft = json.loads(draft_path.read_text())
    if not isinstance(draft, list):
        raise SystemExit("the draft must be a JSON list of {artist, track, album}")

    if args.resolve:
        resolved = resolve(Spotify(vault), draft)
        draft_path.write_text(json.dumps(resolved, indent=1, ensure_ascii=False))
        counts = {c: sum(1 for r in resolved if r["confidence"] == c) for c in ("high", "medium", "low", "none")}
        print(json.dumps({"counts": counts, "minutes": round(sum((r["match"] or {}).get("minutes") or 0 for r in resolved)),
                          "tracks": resolved}, indent=1, ensure_ascii=False))
        return

    if not args.name:
        raise SystemExit("--create needs --name")
    if any("match" not in e for e in draft):
        raise SystemExit("resolve the draft first (--resolve)")
    picks, missing, seen = [], [], set()
    for e in draft:
        c = chosen(e)
        if c is None:
            if not e.get("skip"):
                missing.append(e)
        elif c["uri"] not in seen:
            seen.add(c["uri"])
            picks.append(c)
    if not picks:
        raise SystemExit("nothing to add: no entry has a match")
    spotify = Spotify(vault, need=["playlist-modify-private"])
    created = create(spotify, args.name, args.description, [p["uri"] for p in picks])
    prompt = Path(args.prompt_file).read_text() if args.prompt_file else ""
    now = datetime.now().strftime("%Y-%m-%dT%H:%M")
    rel, schema_changes = write_note(vault, args.name, created, picks, missing, prompt, args.made_from, now)
    print(json.dumps({"url": created["url"], "tracks": len(picks), "missing": len(missing), "note": rel,
                      "schema": schema_changes}, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
