"""Run with: uv run --with pytest --with pyyaml pytest tests/"""

import io
import json
import os
from datetime import date, timedelta
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

from render import render  # noqa: E402
from wgdlib import load_schema, load_yaml, split_frontmatter, validate_note  # noqa: E402


def run(script, *args, cwd=None, env=None):
    return subprocess.run([sys.executable, str(SCRIPTS / script), *map(str, args)],
                          capture_output=True, text=True, cwd=cwd, env={**os.environ, **(env or {})})


def note(vault, rel, fm, body="body\n"):
    path = vault / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = "\n".join(f"{k}: {v}" for k, v in fm.items())
    path.write_text(f"---\n{lines}\n---\n{body}")
    return rel


BASE = {"layer": "life", "visibility": "private", "source": "manual", "created": "2026-10-31T10:00"}


@pytest.fixture
def vault(tmp_path):
    assert run("init.py", tmp_path).returncode == 0
    return tmp_path


def test_init_creates_structure_and_is_idempotent(vault):
    for p in [".wgd/schema.yaml", "templates/note.md", "CONTRIBUTING.md", "CLAUDE.md", "notes", "people", "inbox"]:
        assert (vault / p).exists(), p
    before = {p: p.read_text() for p in vault.rglob("*.md")}
    assert render(vault) == []
    assert {p: p.read_text() for p in vault.rglob("*.md")} == before


def test_init_keeps_existing_claude_md_and_obsidian_settings(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("# My vault\n\nmy rules\n")
    (tmp_path / ".obsidian").mkdir()
    (tmp_path / ".obsidian/app.json").write_text('{"vimMode": true}')
    (tmp_path / ".obsidian/core-plugins.json").write_text('["file-explorer"]')
    assert run("init.py", tmp_path, "--obsidian").returncode == 0
    claude = (tmp_path / "CLAUDE.md").read_text()
    assert claude.startswith("# My vault\n\nmy rules\n") and "<!-- wgd:start schema=1 -->" in claude
    app = json.loads((tmp_path / ".obsidian/app.json").read_text())
    assert app["vimMode"] is True and app["attachmentFolderPath"] == "attachments"
    assert json.loads((tmp_path / ".obsidian/core-plugins.json").read_text())[:2] == ["file-explorer", "templates"]


def test_validate_accepts_the_about_examples(vault):
    note(vault, "contexts/Ukraine war.md", {"type": "context", "start": "2022-02", "end": "ongoing", **BASE, "layer": "world"})
    note(vault, "notes/2022/2022-02-24 Ukraine war starts.md",
         {"type": "note", "start": "2022-02-24", **BASE, "layer": "world", "contexts": '["[[Ukraine war]]"]'})
    note(vault, "people/Valentina.md", {"type": "person", **BASE})
    note(vault, "notes/2019/Grandma in hospital.md",
         {"type": "note", "start": "2019-03", "end": "2019-06", "approx": "true", **BASE,
          "visibility": "shared", "shared_with": '["[[Valentina]]"]'})
    result = run("validate.py", vault)
    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize("fm, expected", [
    ({"type": "recipe"}, "is not in the schema"),
    ({"type": "note", "start": "March 2020"}, "not a partial ISO date"),
    ({"type": "note", "start": "2020-03", "end": "2019"}, "end: before start"),
    ({"type": "note", "start": "2020", "visibility": "sealed"}, "not supported yet"),
    ({"type": "note", "start": "2020", "visibility": "shared"}, "shared_with: required"),
    ({"type": "note", "start": "2020", "people": '["[[Nobody]]"]'}, "does not resolve"),
    ({"type": "note", "start": "2021"}, "location: expected in notes/2021/"),
])
def test_validate_rejects(vault, fm, expected):
    rel = note(vault, "notes/2020/x.md", {**BASE, **fm})
    errors = validate_note(vault, load_schema(vault), rel)
    assert any(expected in e for e in errors), errors


def test_link_target_must_have_the_right_type(vault):
    note(vault, "contexts/Lisbon.md", {"type": "context", "start": "2023", **BASE})
    rel = note(vault, "notes/2023/x.md", {"type": "note", "start": "2023", **BASE, "people": '["[[Lisbon]]"]'})
    assert any("expected a person" in e for e in validate_note(vault, load_schema(vault), rel))


def test_added_type_renders_and_validates(vault):
    schema_path = vault / ".wgd/schema.yaml"
    schema_path.write_text(schema_path.read_text() + """  recipe:
    description: something cooked
    folder: recipes
    default_layer: life
    fields:
      servings:
        kind: text
        required: true
""")
    assert run("validate.py", vault, "--schema").returncode == 0
    render(vault)
    assert "servings:" in (vault / "templates/recipe.md").read_text()
    assert "`recipe`" in (vault / "CONTRIBUTING.md").read_text()
    assert (vault / "recipes").is_dir()
    base = load_yaml((vault / "views/Everything.base").read_text())
    recipe = next(v for v in base["views"] if v["name"] == "Recipe")
    assert recipe["filters"] == {"and": ['type == "recipe"']} and "servings" in recipe["order"]
    assert recipe["groupBy"]["property"] == "layer" and "tags" in recipe["order"]
    assert 'file.inFolder("templates")' in base["filters"]["and"][2]["not"]
    assert render(vault) == []
    obsidian_rewrite = (vault / "views/Everything.base").read_text().replace("'", "").split("\n", 2)[2]
    (vault / "views/Everything.base").write_text(obsidian_rewrite)
    assert render(vault) == []
    note(vault, "recipes/Ragu.md", {"type": "recipe", "start": "2024", **BASE, "servings": 4})
    assert run("validate.py", vault).returncode == 0


def test_inventory_reports_dates_and_keeps_birthtimes(vault):
    (vault / "old").mkdir()
    (vault / "old/2023-05-02 trip.md").write_text("see [[old/Marco]]\n")
    assert run("inventory.py", vault).returncode == 0
    inv_path = vault / ".wgd/cache/inventory.json"
    inv = json.loads(inv_path.read_text())
    assert inv["notes"][0]["filename_date"] == "2023-05-02"
    assert inv["path_links"] == {"old/2023-05-02 trip.md": ["old/Marco"]}
    inv["notes"][0]["birthtime"] = "2001-01-01T00:00"
    inv_path.write_text(json.dumps(inv))
    run("inventory.py", vault)
    assert json.loads(inv_path.read_text())["notes"][0]["birthtime"] == "2001-01-01T00:00"


def test_apply_moves_with_git_rewrites_path_links_and_keeps_body(vault):
    subprocess.run(["git", "init", "-q"], cwd=vault, check=True)
    (vault / "old").mkdir()
    (vault / "old/Marco.md").write_text("Marco from work\n")
    body = "# Offsite\nmet [[Marco]], see [[old/Marco|him]] and [[old/Marco.md]]\n"
    (vault / "old/trip.md").write_text(body)
    subprocess.run(["git", "add", "-A"], cwd=vault, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"], cwd=vault, check=True)
    plan = [
        {"path": "old/Marco.md", "frontmatter": {"type": "person", **BASE}},
        {"path": "old/trip.md", "frontmatter": {"type": "note", "start": "2023-05-02", **BASE, "people": ["[[Marco]]"]}},
    ]
    (vault / "plan.json").write_text(json.dumps(plan))
    result = run("apply.py", vault, vault / "plan.json")
    assert result.returncode == 0, result.stdout
    fm, new_body = split_frontmatter((vault / "notes/2023/trip.md").read_text())
    assert fm["start"] == "2023-05-02" and fm["people"] == ["[[Marco]]"]
    assert new_body == "# Offsite\nmet [[Marco]], see [[people/Marco|him]] and [[people/Marco]]\n"
    status = subprocess.run(["git", "status", "--short"], cwd=vault, capture_output=True, text=True).stdout
    assert "RM old/Marco.md -> people/Marco.md" in status


def test_apply_refuses_to_overwrite(vault):
    note(vault, "people/Marco.md", {"type": "person", **BASE})
    (vault / "old").mkdir()
    (vault / "old/Marco.md").write_text("other Marco\n")
    (vault / "plan.json").write_text(json.dumps([{"path": "old/Marco.md", "frontmatter": {"type": "person", **BASE}}]))
    result = run("apply.py", vault, vault / "plan.json")
    assert result.returncode == 1 and "already exists" in result.stdout
    assert (vault / "old/Marco.md").read_text() == "other Marco\n"


def test_query_time_overlap_and_links(vault):
    note(vault, "people/Valentina.md", {"type": "person", **BASE})
    note(vault, "notes/2021/2021-09 Valentina new job.md",
         {"type": "note", "start": "2021-09", **BASE, "layer": "work", "people": '["[[Valentina]]"]'})
    note(vault, "notes/2021/2021-09-20 Maldives.md", {"type": "note", "start": "2021-09-14", "end": "2021-09-24", **BASE})
    note(vault, "notes/2020/2020 Lisbon.md", {"type": "note", "start": "2020", **BASE})
    note(vault, "contexts/Ukraine war.md", {"type": "context", "start": "2022-02", "end": "ongoing", **BASE})
    out = run("query.py", vault, "--overlaps", "notes/2021/2021-09-20 Maldives.md").stdout
    assert "Valentina new job" in out and "Lisbon" not in out and "Ukraine" not in out
    assert "Ukraine war" in run("query.py", vault, "--from", "2025").stdout
    out = run("query.py", vault, "--link", "Valentina").stdout
    assert out.strip().endswith("notes/2021/2021-09 Valentina new job.md") and out.count("\n") == 1


def test_survey_reports_type_signals(vault):
    for i in range(3):
        note(vault, f"Cooking/Dish {i}.md", {"category": "recipe", "tags": "[food]"},
             f"## Ingredients\n- x\n## Method\nwith [[Valentina]] #dinner\n")
    (vault / "Journal").mkdir()
    (vault / "Journal/2021-09-14.md").write_text("Flew to the Maldives with [[Valentina]]\n")
    (vault / "attachments/scan.pdf").write_bytes(b"%PDF")
    out = run("survey.py", vault).stdout
    assert "- Cooking/ — 3" in out and "- Journal/ — 1" in out
    assert "- category — 3: recipe (3)" in out
    assert "- food — 3" in out and "- dinner — 3" in out
    assert "- ingredients — 3" in out and "- method — 3" in out
    assert "- Valentina * — 4" in out
    assert "1 with a date in the filename" in out
    assert "- .pdf — 1" in out


def test_tidy_files_attachments_by_note_and_rewrites_links(vault):
    subprocess.run(["git", "init", "-q"], cwd=vault, check=True)
    (vault / "Clippings/assets").mkdir(parents=True)
    for name in ["photo.png", "chart.png", "logo.svg", "orphan.jpg"]:
        (vault / "Clippings/assets" / name).write_bytes(b"x")
    (vault / "attachments/image.png").write_bytes(b"a")
    (vault / "attachments/_unlinked").mkdir()
    (vault / "attachments/_unlinked/old.jpg").write_bytes(b"o")
    (vault / "Old/empty/deeper").mkdir(parents=True)
    (vault / "Old/empty/.DS_Store").write_bytes(b"")
    (vault / "Clippings/Article A.md").write_text(
        "![](assets/photo.png)\n![[chart.png|300]]\n![[logo.svg]]\n![[image.png]]\n![](gone/chart.png)\n")
    (vault / "Clippings/Article B.md").write_text("![Logo](<assets/logo.svg>)\n[[missing.pdf]]\n[[spatial.energy]]\n[[Dr. Smith]] [[v1.2 release|v1.2]]\n")
    (vault / "contexts/spatial.energy.md").write_text("a note whose name has a dot\n")
    assert run("tidy.py", vault).returncode == 0
    plan = json.loads((vault / ".wgd/cache/tidy.json").read_text())
    moves = {m["from"]: m["to"] for m in plan["moves"]}
    assert moves == {
        "Clippings/assets/photo.png": "attachments/Article A/photo.png",
        "Clippings/assets/chart.png": "attachments/Article A/chart.png",
        "Clippings/assets/logo.svg": "attachments/_shared/logo.svg",
        "attachments/image.png": "attachments/Article A/image.png",
    }
    assert plan["unlinked"] == ["Clippings/assets/orphan.jpg"]
    assert plan["empty_dirs"] == ["Old"]
    assert plan["repairs"] == 1 and plan["broken"] == [{"note": "Clippings/Article B.md", "link": "missing.pdf"}]

    assert run("tidy.py", vault, "--apply", vault / ".wgd/cache/tidy.json").returncode == 0
    assert (vault / "Clippings/Article A.md").read_text() == (
        "![](../attachments/Article%20A/photo.png)\n![[chart.png|300]]\n![[logo.svg]]\n![[image.png]]\n"
        "![](attachments/Article%20A/chart.png)\n")
    assert (vault / "Clippings/Article B.md").read_text() == "![Logo](<../attachments/_shared/logo.svg>)\n[[missing.pdf]]\n[[spatial.energy]]\n[[Dr. Smith]] [[v1.2 release|v1.2]]\n"
    assert not (vault / "Old").exists() and (vault / "Clippings/assets/orphan.jpg").exists()
    again = json.loads((run("tidy.py", vault), (vault / ".wgd/cache/tidy.json").read_text())[1])
    assert again["moves"] == [] and again["repairs"] == 0


def test_tidy_due_counts_captures_since_last_tidy(vault):
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(["git", "init", "-q"], cwd=vault, check=True)
    for msg in ["capture: a", "wgd: tidy", "capture: b", "capture: c"]:
        subprocess.run(git + ["commit", "-q", "--allow-empty", "-m", msg], cwd=vault, check=True)
    assert run("tidy.py", vault, "--due", "--every", "2").stdout.startswith("due (2 captures")
    assert run("tidy.py", vault, "--due").stdout.startswith("not due (2 captures")


def test_number_kind_and_view_columns(vault):
    schema_path = vault / ".wgd/schema.yaml"
    schema_path.write_text(schema_path.read_text() + """  run:
    description: a run
    folder: runs
    default_layer: health
    columns: [km]
    fields:
      km:
        kind: number
      shoes:
        kind: text
""")
    render(vault)
    run_view = next(v for v in load_yaml((vault / "views/Everything.base").read_text())["views"] if v["name"] == "Run")
    assert "km" in run_view["order"] and "shoes" not in run_view["order"]
    schema = load_schema(vault)
    for km, ok in [(5, True), (5.5, True), ('"5"', False), ("true", False)]:
        rel = note(vault, "runs/r.md", {"type": "run", "start": "2026", **BASE, "layer": "health", "km": km})
        assert (validate_note(vault, schema, rel) == []) is ok, km


OURA_DAY = {
    "daily_sleep": [{"day": "2026-11-16", "score": 67, "contributors": {"deep_sleep": 55, "efficiency": None}}],
    "daily_activity": [{"day": "2026-11-16", "score": 65, "steps": 3393, "active_calories": 441, "total_calories": 2202}],
    "daily_stress": [{"day": "2026-11-16", "day_summary": "normal", "stress_high": 1800, "recovery_high": 0}],
    "sleep": [
        {"day": "2026-11-16", "type": "long_sleep", "bedtime_start": "2026-11-15T23:09:00.000+00:00",
         "bedtime_end": "2026-11-16T06:20:26.000+00:00", "total_sleep_duration": 20670, "deep_sleep_duration": 2250,
         "average_hrv": 22, "lowest_heart_rate": 62},
        {"day": "2026-11-16", "type": "rest", "bedtime_start": "2026-11-16T18:01:00.000+00:00",
         "bedtime_end": "2026-11-16T19:54:00.000+00:00", "total_sleep_duration": 2160},
        {"day": "2026-11-16", "type": "rest", "bedtime_start": "2026-11-16T18:45:00.000+00:00",
         "bedtime_end": "2026-11-16T19:11:00.000+00:00", "total_sleep_duration": 1080},
    ],
    "workout": [
        {"day": "2026-11-16", "activity": "strengthTraining", "calories": 407.6, "start_datetime": "2026-11-16T06:49:00.000+00:00", "end_datetime": "2026-11-16T08:04:00.000+00:00"},
        {"day": "2026-11-16", "activity": "walking", "calories": 30, "start_datetime": "2026-11-16T12:00:00.000+00:00", "end_datetime": "2026-11-16T12:10:00.000+00:00"},
        {"day": "2026-11-16", "activity": "walking", "calories": 50, "start_datetime": "2026-11-16T17:00:00.000+00:00", "end_datetime": "2026-11-16T17:20:00.000+00:00"},
    ],
    "enhanced_tag": [{"start_day": "2026-11-16", "tag_type_code": "tag_generic_coffee", "start_time": "2026-11-16T15:00:00+00:00", "comment": "double"}],
}


def test_oura_writes_day_notes_and_keeps_user_edits(vault):
    (vault / ".wgd/cache/oura").mkdir(parents=True)
    (vault / ".wgd/cache/oura/2026-11-16.json").write_text(json.dumps(OURA_DAY))
    (vault / ".env").write_text("OURA_CLIENT_ID=x\n")
    (vault / ".gitignore").write_text(".trash/\n")   # a vault initialised before init ignored .env
    result = run("oura.py", vault, "--from-cache")
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["created"] == 1 and ".wgd/schema.yaml" in summary["schema"] and summary["gitignore"] is True
    assert ".env" in (vault / ".gitignore").read_text().splitlines()
    rel = "health/oura/2026/2026-11-16 Oura.md"
    assert run("validate.py", vault, rel, cwd=vault).returncode == 0
    fm, body = split_frontmatter((vault / rel).read_text())
    assert fm["source"] == "oura" and fm["sleep_min"] == 344 and fm["bedtime"] == "2026-11-15T23:09"
    assert fm["nap_min"] == 36 and fm["stress_high_min"] == 30 and fm["stress_summary"] == "normal"
    assert "- workouts: strength training 06:49–08:04 (1h 15m, 408 kcal); walking 2× (30m, 80 kcal)" in body
    assert "- naps: rest 18:01–19:54 (36m asleep)\n" in body and "- tags: coffee 15:00 (double)" in body
    assert "- sleep contributors: deep sleep 55\n" in body and fm["oura_tags"] == ["coffee"]

    text = (vault / rel).read_text().replace("tags: []\n", "").replace("<!-- wgd:oura:end -->", "<!-- wgd:oura:end -->\n\nfelt rough")
    (vault / rel).write_text(text.replace("---\n\n#", "people: []\ntags:\n- travel\n---\n\n#", 1))
    run("oura.py", vault, "--from-cache")   # puts hand-added fields back in schema order
    assert json.loads(run("oura.py", vault, "--from-cache").stdout)["unchanged"] == 1
    OURA_DAY["daily_sleep"][0]["score"] = 70
    (vault / ".wgd/cache/oura/2026-11-16.json").write_text(json.dumps(OURA_DAY))
    summary = json.loads(run("oura.py", vault, "--from-cache").stdout)
    assert summary["updated"] == 1 and summary["schema"] == []
    fm, body = split_frontmatter((vault / rel).read_text())
    assert fm["sleep_score"] == 70 and fm["tags"] == ["travel"] and body.endswith("felt rough\n") and "score 70" in body


def test_health_check_reports_weekly_trends_and_keeps_the_summary(vault):
    from render import add_type
    add_type(vault, "oura-day")
    for i in range(35):   # five full weeks from Monday 2026-10-05; the last week sleeps much less
        day = (date(2026, 10, 5) + timedelta(days=i)).isoformat()
        sleep = 300 if i >= 28 else 420 + (i % 3) * 10
        note(vault, f"health/oura/2026/{day} Oura.md", {"type": "oura-day", "start": day, **BASE, "layer": "health",
             "source": "oura", "sleep_min": sleep, "sleep_score": 80, "stress_summary": "normal"})
    note(vault, "notes/2026/2026-11-03 flu.md", {"type": "note", "start": "2026-11-03", **BASE, "layer": "health"})
    note(vault, "health/oura/2026/2026-11-09 Oura.md", {"type": "oura-day", "start": "2026-11-09", **BASE,
         "layer": "health", "source": "oura", "sleep_min": 100})   # a partial week is not the default
    result = run("health.py", vault, "--write", cwd=vault)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["week"] == "2026-W45" and data["written"] == "created"
    sleep = data["trackers"]["oura-day"]["metrics"]["sleep_min"]
    assert sleep["week"] == 300 and sleep["trend"] == "down" and sleep["z"] < -1.5
    assert data["health_notes"] == [{"path": "notes/2026/2026-11-03 flu.md", "type": "note"}]
    rel = data["note"]
    assert rel == "health/checks/2026/2026-11-02 Health check 2026-W45.md"
    assert run("validate.py", vault, rel, cwd=vault).returncode == 0
    text = (vault / rel).read_text()
    assert "| sleep (h) | 5.0 | 7.2 |" in text and "unusually low" in text and "xychart-beta" in text
    assert "stress summary: normal 7" in text and "[[2026-11-03 flu]]" in text
    (vault / rel).write_text(text.replace("## summary\n", "## summary\n\nshort nights all week\n").replace(", unusually low", ""))
    data = json.loads(run("health.py", vault, "--write", "--week", "2026-W45", cwd=vault).stdout)
    text = (vault / rel).read_text()
    assert data["written"] == "updated" and "short nights all week" in text and "unusually low" in text


# --- music ---

def extended(ts, track, artist, ms=200_000, **extra):
    return {"ts": ts, "ms_played": ms, "master_metadata_track_name": track, "master_metadata_album_artist_name": artist,
            "master_metadata_album_album_name": f"{artist} album", "spotify_track_uri": f"spotify:track:{track}",
            "incognito_mode": False, "skipped": None, **extra}


def test_music_import_keeps_music_only_and_marks_skips(vault, tmp_path):
    export = tmp_path / "export/Spotify Extended Streaming History"
    export.mkdir(parents=True)
    (export / "Streaming_History_Audio_2025.json").write_text(json.dumps([
        extended("2025-03-03T08:00:00Z", "Dawn", "Nils Frahm"),
        extended("2025-03-03T08:04:00Z", "Says", "Nils Frahm", ms=12_000),            # a skip
        extended("2025-03-03T09:00:00Z", "Ep 1", None, episode_name="Ep 1"),           # a podcast
        extended("2025-03-03T10:00:00Z", "Secret", "Someone", incognito_mode=True),    # a private session
    ]))
    (export / "StreamingHistory_music_0.json").write_text(json.dumps([
        {"endTime": "2025-03-03 11:00", "artistName": "Nils Frahm", "trackName": "Dawn", "msPlayed": 200000},  # day covered above
        {"endTime": "2025-03-04 11:00", "artistName": "Bonobo", "trackName": "Kerala", "msPlayed": 240000},
    ]))
    result = run("music.py", vault, "--import", tmp_path / "export")
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["plays"] == 3 and summary["dropped"] == 2 and summary["days"] == ["2025-03-03", "2025-03-04"]
    day = [json.loads(line) for line in (vault / ".wgd/cache/music/export/2025-03-03.jsonl").read_text().splitlines()]
    assert [(p["track"], p["skipped"]) for p in day] == [("Dawn", False), ("Says", True)]
    assert json.loads((vault / ".wgd/cache/music/export/2025-03-04.jsonl").read_text())["ts"] == "2025-03-04T11:00:00Z"


def recent(ts, track, artist="Bonobo"):
    return {"played_at": ts, "track": {"type": "track", "name": track, "uri": f"spotify:track:{track}", "duration_ms": 180_000,
                                       "artists": [{"name": artist}], "album": {"name": "Migration"}}}


def test_music_collect_dedupes_and_records_gaps(vault):
    import music
    page = [recent("2026-12-07T10:00:00.120Z", "Kerala"), recent("2026-12-07T09:50:00Z", "Bambro Koyo Ganda")]
    assert music.ingest_recent(vault, page)["new"] == 2
    assert music.ingest_recent(vault, page) == {"new": 0, "gap": None, "weeks": []}
    later = [recent(f"2026-12-08T{10 + i // 60:02d}:{i % 60:02d}:00Z", f"t{i}") for i in range(50)]
    result = music.ingest_recent(vault, later)
    assert result["new"] == 50 and result["gap"] == {"from": "2026-12-07T10:00:00Z", "to": "2026-12-08T10:00:00Z"}
    assert music.status(vault)["gap_count"] == 1


def http_error(code, body=None, retry_after=None):
    import urllib.error
    headers = {"Retry-After": str(retry_after)} if retry_after else {}
    return urllib.error.HTTPError("https://api.spotify.com", code, "error", headers, io.BytesIO(json.dumps(body or {}).encode()))


def test_spotify_errors_retry_rate_limits_and_stop_on_quota(monkeypatch):
    import music
    calls, waits = [], []

    def respond(*responses):
        def urlopen(req, timeout=None):
            calls.append(req.full_url)
            r = responses[len(calls) - 1]
            if isinstance(r, Exception):
                raise r
            return io.BytesIO(json.dumps(r).encode())
        monkeypatch.setattr(music.urllib.request, "urlopen", urlopen)

    api = music.Spotify(token="t", sleep=waits.append)
    respond(http_error(429, {"error": {"status": 429}}, retry_after=2), {"items": []})
    assert api.get("/me/player/recently-played") == {"items": []} and waits == [2]
    calls.clear()
    respond(http_error(429, {"error": {"status": 429, "reason": "QUOTA_EXCEEDED"}}, retry_after=7200))
    with pytest.raises(SystemExit, match="quota exceeded.*2h 0m"):
        api.get("/me/player/recently-played")
    assert len(calls) == 1
    calls.clear()
    respond(http_error(403, {"error": {"status": 403, "message": "Forbidden"}}))
    with pytest.raises(SystemExit, match="Premium"):
        api.get("/me/player/recently-played")


def test_listening_week_note_reports_against_history_and_keeps_the_summary(vault):
    cache = vault / ".wgd/cache/music"
    (cache / "export").mkdir(parents=True)
    for i in range(35):   # five weeks from Monday 2026-10-26, an hour of Nils Frahm a day
        day = date(2026, 10, 26) + timedelta(days=i)
        plays = [{"ts": f"{day}T20:{m:02d}:00Z", "track": f"Track {m}", "artist": "Nils Frahm", "album": "Spaces",
                  "uri": f"spotify:track:{m}", "ms": 600_000, "dur": None, "skipped": False} for m in range(0, 60, 10)]
        (cache / f"export/{day}.jsonl").write_text("".join(json.dumps(p) + "\n" for p in plays))
    # the export stops on Sunday 2026-11-29; the week after comes from recently played, with a new artist
    (cache / "api").mkdir()
    api = [{"ts": f"2026-12-0{d}T08:{m:02d}:00Z", "track": "Kerala | live", "artist": "Bonobo", "album": "Migration",
            "uri": "spotify:track:k", "ms": None, "dur": 240_000} for d in range(1, 4) for m in range(0, 50, 5)]
    api.append({"ts": "2026-11-29T10:00:00Z", "track": "old", "artist": "Old", "album": None, "uri": "x", "ms": None, "dur": 1})
    (cache / "api/2026-12-01.jsonl").write_text("".join(json.dumps(p) + "\n" for p in api))
    (cache / "gaps.jsonl").write_text(json.dumps({"from": "2026-12-02T12:00:00Z", "to": "2026-12-02T18:00:00Z"}) + "\n")

    utc = {"TZ": "UTC"}
    weeks = json.loads(run("listening.py", vault, "--weeks", env=utc).stdout)
    assert list(weeks) == ["2026-W44", "2026-W45", "2026-W46", "2026-W47", "2026-W48", "2026-W49"]
    result = run("listening.py", vault, "--write", env=utc)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["week"] == "2026-W49" and data["written"] == "created" and data["new_artists"] == ["Bonobo"]
    assert data["plays"] == 30 and data["listen_min"] == 120 and data["estimated"] and data["sources"] == ["spotify-api"]
    assert data["compare"]["listen_min"]["prev4"] == 420 and data["compare"]["listen_min"]["trend"] == "down"
    rel = "music/weeks/2026/2026-11-30 Listening 2026-W49.md"
    assert data["note"] == rel
    assert run("validate.py", vault, rel, cwd=vault).returncode == 0
    fm, body = split_frontmatter((vault / rel).read_text())
    assert fm["top_artist"] == "Bonobo" and fm["new_artists"] == 1 and fm["top_album"] == "Migration — Bonobo" and "skips" not in fm
    assert "| 1 | Bonobo | 30 | 2.0 | new |" in body and "Kerala \\| live" in body and "> - 30× Kerala \\| live — Bonobo" in body
    assert "No plays were collected from 2026-12-02 12:00 to 2026-12-02 18:00" in body and "xychart-beta" in body

    text = (vault / rel).read_text().replace("## summary\n", "## summary\n\nBonobo all week\n").replace("---\n\n#", "tags:\n- travel\n---\n\n#", 1)
    (vault / rel).write_text(text)
    data = json.loads(run("listening.py", vault, "--write", "--week", "2026-W49", env=utc).stdout)
    fm, body = split_frontmatter((vault / rel).read_text())
    assert data["written"] in ("updated", None) and "Bonobo all week" in body and fm["tags"] == ["travel"]
    assert json.loads(run("listening.py", vault, "--write", "--week", "2026-W49", env=utc).stdout)["written"] == "unchanged"

    data = json.loads(run("listening.py", vault, "--write", "--week", "2026-W44..2026-W48", env=utc).stdout)
    assert data["counts"] == {"created": 5}
    fm, _ = split_frontmatter((vault / "music/weeks/2026/2026-10-26 Listening 2026-W44.md").read_text())
    assert fm["listen_min"] == 420 and fm["skips"] == 0 and "new_artists" not in fm   # history too short to call anything new


def track(name, artist, album="LP", uri=None, ms=200_000):
    return {"name": name, "artists": [{"name": artist}], "album": {"name": album, "release_date": "2011-05-01"},
            "uri": uri or f"spotify:track:{plain_id(name + artist)}", "duration_ms": ms,
            "external_urls": {"spotify": "https://open.spotify.com/track/x"}}


def plain_id(text):
    return "".join(c for c in text.lower() if c.isalnum())


class FakeSpotify:
    def __init__(self, results):
        self.results, self.calls = results, []

    def get(self, path, params=None):
        self.calls.append(("GET", path, params))
        for key, items in self.results.items():
            if key in params["q"]:
                return {"tracks": {"items": items}}
        return {"tracks": {"items": []}}

    def request(self, method, path, params=None, body=None):
        self.calls.append((method, path, body))
        return {"id": "pl1", "uri": "spotify:playlist:pl1", "external_urls": {"spotify": "https://open.spotify.com/playlist/pl1"}} \
            if path == "/me/playlists" else {"snapshot_id": "s"}


def test_playlist_resolve_prefers_the_studio_version_and_flags_doubts():
    import playlist
    spotify = FakeSpotify({
        "track:Teardrop": [track("Teardrop - Live", "Massive Attack"), track("Teardrop", "Massive Attack", "Mezzanine"),
                           track("Teardrop", "Newton Faulkner")],
        "track:Hallelujah": [track("Hallelujah", "Jeff Buckley", "Grace - 2011 Remaster")],
        "track:Unknown": [],
        "Unknown": [track("Something else", "Nobody")],
    })
    out = playlist.resolve(spotify, [{"artist": "Massive Attack", "track": "Teardrop"},
                                     {"artist": "Jeff Buckley", "track": "Hallelujah"},
                                     {"artist": "Ghost", "track": "Unknown"}], pause=0)
    assert out[0]["match"]["album"] == "Mezzanine" and out[0]["confidence"] == "high"
    assert out[0]["alternatives"][0]["track"] == "Teardrop - Live"
    assert out[1]["confidence"] == "high" and out[1]["flags"] == ["remaster"]
    assert out[2]["match"] is None and out[2]["confidence"] == "none"
    assert spotify.calls[0][2] == {"q": "track:Teardrop artist:Massive Attack", "type": "track", "limit": 10}


def test_playlist_create_is_private_batched_and_writes_a_note(vault):
    import playlist
    picks = [{"track": f"T{i}", "artist": "A", "uri": f"spotify:track:{i}", "minutes": 3.0} for i in range(120)]
    spotify = FakeSpotify({})
    created = playlist.create(spotify, "Quiet piano", "for\nworking", [p["uri"] for p in picks])
    method, path, body = spotify.calls[0]
    assert (method, path, body) == ("POST", "/me/playlists", {"name": "Quiet piano", "public": False, "description": "for working"})
    assert [len(c[2]["uris"]) for c in spotify.calls[1:]] == [100, 20] and created["url"].endswith("/pl1")
    rel, schema = playlist.write_note(vault, "Quiet: piano?", created, picks[:2], [{"track": "Gone", "artist": "B"}],
                                      "40 minutes of quiet piano", "description", "2026-12-12T10:00")
    assert rel == "music/playlists/2026-12-12 Quiet piano.md" and ".wgd/schema.yaml" in schema
    assert run("validate.py", vault, rel, cwd=vault).returncode == 0
    fm, body = split_frontmatter((vault / rel).read_text())
    assert fm["url"] == "https://open.spotify.com/playlist/pl1" and fm["track_count"] == 2 and fm["minutes"] == 6
    assert "1. T0 — A\n2. T1 — A" in body and "- Gone — B" in body and "40 minutes of quiet piano" in body


def test_playlist_picks_and_skips():
    import playlist
    draft = [{"track": "a", "match": {"uri": "u1", "track": "a", "artist": "x"}, "alternatives": [{"uri": "u2", "track": "a live", "artist": "x"}], "pick": 0},
             {"track": "b", "match": {"uri": "u3", "track": "b", "artist": "x"}, "skip": True},
             {"track": "c", "match": None, "alternatives": []},
             {"track": "d", "match": {"uri": "u2", "track": "a live", "artist": "x"}}]   # a duplicate
    assert [playlist.chosen(e) and playlist.chosen(e)["uri"] for e in draft] == ["u2", None, None, "u2"]
