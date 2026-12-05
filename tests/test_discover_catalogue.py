"""Discover's bundled catalogue, and the build it starts from a recipe."""
import json
import re
from pathlib import Path
import shutil
import subprocess

import pytest

from world import discover_catalogue as discover
from world.build_stamp import GENERATOR_EPOCH

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "web" / discover.CATALOGUE_PATH
CATALOGUE = json.loads(FOLDER.read_text(encoding="utf-8"))
NODE = shutil.which("node")


def test_the_catalogue_was_made_with_this_generator():
    assert CATALOGUE["generator_epoch"] == GENERATOR_EPOCH, (
        f"web/{discover.CATALOGUE_PATH} was built with generator epoch "
        f"{CATALOGUE['generator_epoch']}, but this build is epoch {GENERATOR_EPOCH}. Its "
        "pictures may no longer match what the recipes build: run "
        "`python tools/build_discover_catalogue.py` (about 20 minutes) and commit the result.")


def test_the_catalogue_is_sound_and_every_picture_is_there():
    assert discover.validate(CATALOGUE) == []
    assert len(CATALOGUE["worlds"]) >= 47
    folder = FOLDER.parent
    for row in CATALOGUE["worlds"]:
        for kind in discover.PREVIEW_KINDS:
            assert (folder / row["previews"][kind]).is_file(), (row["id"], kind)
        # Every rarity is shown at least once on a shelf this size.
    assert {row["rarity"] for row in CATALOGUE["worlds"]} == set(discover.RARITIES)


def test_the_whole_catalogue_stays_within_its_budget():
    size = sum(path.stat().st_size for path in FOLDER.parent.rglob("*") if path.is_file())
    assert size <= discover.MAX_CATALOGUE_BYTES, f"web/assets/discover holds {size} bytes"
    names = {path.relative_to(FOLDER.parent).as_posix() for path in FOLDER.parent.rglob("*")
             if path.is_file()}
    expected = {"catalogue.json"} | {row["previews"][kind] for row in CATALOGUE["worlds"]
                                     for kind in discover.PREVIEW_KINDS}
    for entry in CATALOGUE.get("entries", []):
        referenced = {entry["picture"], entry["recipe"].get("scene", ""), entry["recipe"].get("city", ""),
                      entry.get("style_file", "")}
        expected.update(path.removeprefix("assets/discover/") for path in referenced if path.startswith("assets/discover/"))
        expected.update(entry.get("previews", {}).values())
    assert names == expected, "a picture no entry uses, or one an entry names that is missing"


def test_original_style_downloads_match_the_recipe_available_in_discover(tmp_path):
    import base64
    from world import style_packs
    from PIL import Image
    from world.furniture_designs import load as load_designs

    previews = set()
    for row in CATALOGUE["entries"]:
        if not row.get("style_file"):
            continue
        pack = (ROOT / "web" / row["style_file"]).read_bytes()
        manifest, _, _ = style_packs.read_pack(pack)
        assert manifest == style_packs.source({"discover_entry": row["id"]})[0]
        world = tmp_path / row["id"]
        world.mkdir()
        body = {"file": base64.b64encode(pack).decode("ascii")}
        style_packs.apply(str(world), body, base=str(tmp_path))
        assert {d["kind"] for d in load_designs(str(world))} == {"compass", "border", "cartouche"}
        assert style_packs.read(str(world))["style"]["studio"]["cartouche"] == manifest["studio"]["cartouche"]
        image = ROOT / "web" / row["picture"]
        with Image.open(image) as preview:
            assert preview.width >= 600 and preview.height >= 300
        previews.add(image.read_bytes())
    assert len(previews) >= 10


def test_every_tag_has_a_label_on_the_page():
    # A tag without one would show its raw id, in English, on every shelf.
    source = (ROOT / "web/discover.js").read_text(encoding="utf-8")
    labels = source.split("function tagLabel", 1)[1].split("}[tag]", 1)[0]
    assert set(re.findall(r"(\w+): t\('", labels)) == set(discover.TAGS)
    assert {tag for row in CATALOGUE["worlds"] for tag in row["tags"]} <= set(discover.TAGS)


def test_climate_tags_say_which_climate():
    # "Climate" told a reader nothing; a world's tags name the climate it has.
    tags = {row["id"]: set(row["tags"]) for row in CATALOGUE["worlds"]}
    assert not any("climate" in row for row in tags.values())
    assert {"ice", "cold"} <= tags["ice-age"] and {"ice", "cold"} <= tags["snowball"]
    assert {"sky", "daynight"} <= tags["tidally-locked"] and "daynight" in tags["long-day"]
    assert {"forests", "hot"} <= tags["hothouse"] and {"dry", "cold"} <= tags["cold-steppe"]
    for tag in ("hot", "cold", "dry", "wet", "daynight"):
        assert sum(tag in row for row in tags.values()) >= 4, tag
    broken = json.loads(json.dumps(CATALOGUE))
    broken["worlds"][0]["tags"] = ["ice", "climate"]
    assert any("unknown tag" in line for line in discover.validate(broken))


def test_every_world_text_reads_in_every_interface_language():
    # The page looks each text up by its English (web/discover.js t()), so a
    # new or reworded pitch needs its rows in tools/localisation/messages.tsv.
    source = (ROOT / "web/discover.js").read_text(encoding="utf-8")
    assert "t(world.pitch)" in source and "t(world.special)" in source
    assert "t(row.label)" in source
    texts = {row[field] for row in CATALOGUE["worlds"] for field in ("pitch", "special")}
    labels = {trait["label"] for row in CATALOGUE["worlds"] for trait in row.get("traits") or []}
    for language in ("de", "fr", "es", "pt", "pl"):
        messages = json.loads((ROOT / "web/locales" / f"{language}.json").read_text(encoding="utf-8"))["messages"]
        missing = sorted(text for text in texts | labels if text not in messages)
        assert not missing, f"{language} has no translation of {missing[:3]}"
        # A curator's sentence copied across untranslated reads as English.
        untranslated = sorted(text for text in texts if messages[text] == text)
        assert not untranslated, f"{language} repeats the English of {untranslated[:3]}"


def test_a_ringed_world_shows_its_rings_on_its_globe():
    import importlib.util
    from PIL import Image
    spec = importlib.util.spec_from_file_location(
        "build_discover_catalogue", ROOT / "tools/build_discover_catalogue.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    rings = {row["id"]: tool.ring_spec(row) for row in CATALOGUE["worlds"]}
    assert rings["ringed-world"] and not rings["supercontinent"]
    globe = Image.open(FOLDER.parent / "ice-age" / "globe.webp")
    ringed = tool.ringed_globe(globe, rings["ringed-world"])
    assert ringed.size == globe.size
    # The rings reach out past the planet on either side.
    sky = ringed.getpixel((2, 2))
    assert ringed.getpixel((globe.width // 2 - round(0.44 * globe.width), globe.width // 2)) != sky


def test_every_recipe_reads_as_a_build_request():
    for row in CATALOGUE["worlds"]:
        body = discover.generation_body(row)
        assert body["seed"] == row["recipe"]["seed"]
        assert body["tier"] in ("sketch", "quick", "full")
        assert "name" not in body
        assert body["brief"]["topology"]["archetype"]
    assert discover.generation_body(CATALOGUE["worlds"][0], name="Elsewhere II")["name"] == "Elsewhere II"


def test_validate_names_what_is_wrong():
    assert discover.validate([]) == ["The Discover catalogue must be a JSON object"]
    broken = json.loads(json.dumps(CATALOGUE))
    broken["worlds"][0]["rarity"] = "shiny"
    broken["worlds"][1]["id"] = broken["worlds"][2]["id"]
    broken["worlds"][3]["previews"]["map"] = "../escape.png"
    problems = discover.validate(broken)
    assert any("has no rarity" in line for line in problems)
    assert any("is listed twice" in line for line in problems)
    assert any("lacks its pictures" in line for line in problems)


def test_a_name_already_in_the_library_takes_a_numeral():
    assert discover.unique_name("Motuira", set()) == "Motuira"
    assert discover.unique_name("Motuira", {"Motuira"}) == "Motuira II"
    assert discover.unique_name("Motuira", {"Motuira", "Motuira II"}) == "Motuira III"
    taken = {"Motuira"} | {f"Motuira {numeral}" for numeral in discover.ROMAN}
    assert discover.unique_name("Motuira", taken) == "Motuira 11"


def test_the_public_listing_leaves_the_recipes_on_the_server():
    listing = discover.public(CATALOGUE, current_epoch=CATALOGUE["generator_epoch"])
    assert listing["current"] is True
    assert discover.public(CATALOGUE, current_epoch=-1)["current"] is False
    first = listing["worlds"][0]
    assert "recipe" not in first and first["seed"] == CATALOGUE["worlds"][0]["recipe"]["seed"]


def test_build_route_starts_an_ordinary_generation_from_the_recipe(tmp_path, monkeypatch):
    from studio_routes import discover as route, jobs
    from studio_routes.parsers import JsonResponse
    row = CATALOGUE["worlds"][0]
    (tmp_path / "taken").mkdir()
    (tmp_path / "taken" / "world.json").write_text(json.dumps({"name": row["name"]}))
    calls = []

    def fake_generate(body, context, manifest_extras=None):
        calls.append((body, manifest_extras))
        return JsonResponse({"status": "started", "world_id": "world-1", "seed": body["seed"]})

    monkeypatch.setattr(jobs, "post_generate", fake_generate)
    monkeypatch.setattr(discover, "load", lambda assets=None: CATALOGUE)
    context = {"worlds_root": lambda: str(tmp_path)}
    response = route.post_discover_build({"id": row["id"]}, context)
    assert response.status == 200 and response.body["name"] == f"{row['name']} II"
    body, extras = calls[0]
    assert body["seed"] == row["recipe"]["seed"] and body["name"] == f"{row['name']} II"
    assert extras == {discover.MANIFEST_KEY: row["id"]}
    # With no clash the simulation names the world, as it named the catalogue's.
    (tmp_path / "taken" / "world.json").write_text(json.dumps({"name": "Someone else"}))
    route.post_discover_build({"id": row["id"]}, context)
    assert "name" not in calls[1][0]
    assert route.post_discover_build({"id": "no-such-world"}, context).status == 404


def test_routes_are_registered():
    from studio_routes import jobs
    from studio_routes.registry import EXACT_ROUTES, FAMILIES
    assert any(r.method == "GET" and r.path == "/api/discover" for r in EXACT_ROUTES)
    assert any(r.pattern == "/api/discover/build" for r in jobs.GLOBAL_JOB_ROUTES)
    assert "/api/discover/build" in FAMILIES["jobs"].prefixes


@pytest.mark.skipif(not NODE, reason="Node is required")
def test_the_page_filters_by_every_chosen_tag_and_rarity():
    script = f"""
    const assert = require('node:assert/strict');
    const discover = require({json.dumps(str(ROOT / 'web/discover.js'))});
    const worlds = [{{id:'a', tags:['ice','sky'], rarity:'rare'}}, {{id:'b', tags:['ice'], rarity:'common'}},
                    {{id:'c', tags:['desert'], rarity:'rare'}}];
    const ids = filters => discover.filtered(worlds, filters).map(row => row.id).join();
    assert.equal(ids({{tags:new Set(), rarity:''}}), 'a,b,c');
    assert.equal(ids({{tags:new Set(['ice']), rarity:''}}), 'a,b');
    assert.equal(ids({{tags:new Set(['ice','sky']), rarity:''}}), 'a');
    assert.equal(ids({{tags:new Set(), rarity:'rare'}}), 'a,c');
    const catalogue = require({str(FOLDER)!r});
    const rows = [...catalogue.worlds, ...catalogue.entries];
    const idsByDay = (date, values) => discover.dailyPicks(values, new Date(date)).map(row => row.id);
    const day = '2026-11-27T00:01:00Z';
    assert.deepEqual(idsByDay(day, rows), idsByDay('2026-11-27T23:59:00Z', [...rows].reverse()));
    assert.notDeepEqual(idsByDay(day, rows), idsByDay('2026-11-28T00:01:00Z', rows));
    assert.equal(new Set(discover.dailyPicks(rows).map(row => row.kind || 'world')).size, 3);
    for (const group of discover.COLLECTIONS) {{
      const kinds = group.members.map(id => rows.find(row => row.id === id).kind || 'world');
      assert.ok(new Set(kinds).size >= 4);
      assert.ok(group.members.includes(group.cover), group.id);
    }}
    // No two collections share a picture.
    const covers = discover.COLLECTIONS.map(group => rows.find(row => row.id === group.cover))
      .map(row => row.picture || row.previews.map);
    assert.equal(new Set(covers).size, discover.COLLECTIONS.length);
    // A shelf's badge counts what the catalogue holds, never a fixed number.
    const counts = discover.shelfCounts(catalogue);
    assert.equal(counts.world, catalogue.worlds.length);
    assert.equal(counts.style, catalogue.entries.filter(row => row.kind === 'style').length);
    assert.deepEqual(discover.shelfCounts({{worlds: [{{}}], entries: [{{kind: 'ship'}}, {{kind: 'ship'}}]}}), {{world: 1, ship: 2}});
    assert.equal(discover.kindLabel(undefined), 'World');
    assert.equal(discover.kindLabel('style'), 'Style pack');
    assert.deepEqual(discover.searchRows(rows, 'BRASS  dOwRy').map(row => row.id), ['the-brass-dowry']);
    assert.ok(discover.searchRows(rows, 'ocean volcanic').some(row => row.id === 'boiling-necklace'));
    assert.equal(discover.timeText({{seconds:[15, 60]}}), 'About 1 min');
    assert.equal(discover.timeText({{seconds:[60, 240]}}), 'About 1 min to 4 min');
    """
    result = subprocess.run([NODE, "-e", script], text=True, capture_output=True, timeout=20)
    assert result.returncode == 0, result.stderr


def test_whats_new_counts_the_worlds_discover_holds():
    """The What's new tour named 23 worlds while Discover held 37: its
    number is hand-written prose, so it is checked against the catalogue."""
    tour = (ROOT / "web" / "whats-new.js").read_text(encoding="utf-8")
    said = re.findall(r"shows (\d+) hand-picked worlds", tour)
    assert said == [str(len(CATALOGUE["worlds"]))]


def test_every_shelf_supplies_real_pictures_and_valid_editor_recipes():
    from world.discover_shelves import KINDS, check_recipe
    from world.style_packs import PRESETS
    assert {entry["kind"] for entry in CATALOGUE["entries"]} == KINDS
    for kind in KINDS:
        rows = [entry for entry in CATALOGUE["entries"] if entry["kind"] == kind]
        if kind == "style":
            assert {r["recipe"]["preset"] for r in rows if "preset" in r["recipe"]} == set(PRESETS)
            assert sum("style_file" in r for r in rows) >= 10
        else:
            # Flat worlds hold a thirteenth: the doughnut planet beside the rings.
            assert 10 <= len(rows) <= 13, (kind, len(rows))
        assert len({json.dumps(entry["recipe"], sort_keys=True) for entry in rows}) == len(rows), kind
    public = discover.public(CATALOGUE)
    for entry in public["entries"]:
        assert (ROOT / "web" / entry["picture"]).is_file()
        check_recipe(entry["kind"], entry["recipe"])
        with pytest.raises((ValueError, KeyError)):
            check_recipe(entry["kind"], {})
        assert discover.entry(CATALOGUE, entry["id"])["name"] == entry["name"]


def test_scene_and_tabletop_import_their_saved_objects_into_the_open_world(tmp_path, monkeypatch):
    from world import campaign, discover_shelves, map_documents, scene_projects
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path))
    world = tmp_path / "worlds" / "test-world"
    world.mkdir(parents=True)
    (world / "world_summary.json").write_text(json.dumps({"planet": {"name": "Test"}}))
    (world / "world.json").write_text(json.dumps({"id": world.name, "name": "Test", "created_at": 1700000000, "active_revision": "r0001"}))
    for row in CATALOGUE["entries"]:
        if row["kind"] not in {"scene", "tabletop"}:
            continue
        result = discover_shelves.use_scene(row, world.name, str(world))
        folder = scene_projects.resolve(result["scene"]["id"])
        assert scene_projects.metadata(folder)["link"]["world_id"] == world.name
        assert map_documents.read_document(folder, "composition")["settings"]["appearance"]["objects"]
        if row["kind"] == "tabletop":
            assert campaign.load_campaigns(str(world))["campaigns"][-1]["name"] == row["name"]


@pytest.mark.parametrize("kind", ["flat", "region", "disc"])
def test_shaped_discover_world_uses_the_create_route(kind, tmp_path, monkeypatch):
    from studio_routes import discover as route, flat_worlds, jobs
    from studio_routes.parsers import JsonResponse
    calls = []

    def start(request, context):
        calls.append(request)
        return JsonResponse({"world_id": "sample"})

    owner, method = ((flat_worlds, "post_flat_world_build") if kind == "flat"
                     else (jobs, "post_region_world_host"))
    monkeypatch.setattr(owner, method, start)
    row = next(r for r in CATALOGUE["entries"] if r["kind"] == kind)
    reply = route.post_discover_build({"id": row["id"]}, {"worlds_root": lambda: tmp_path})
    assert reply.body["world_id"] == "sample"
    assert calls == [{**row["recipe"], "name": row["name"]}]


def test_every_shelf_text_reads_in_every_interface_language():
    # Shelf cards look their pitch and special up by their English
    # (web/discover.js shelfCard), as the worlds' pages do.
    source = (ROOT / "web/discover.js").read_text(encoding="utf-8")
    assert "t(row.pitch)" in source and "t(row.special)" in source
    texts = {entry[field] for entry in CATALOGUE["entries"] for field in ("pitch", "special") if field in entry}
    for language in ("de", "fr", "es", "pt", "pl"):
        messages = json.loads((ROOT / "web/locales" / f"{language}.json").read_text(encoding="utf-8"))["messages"]
        missing = sorted(text for text in texts if text not in messages)
        assert not missing, f"{language} has no translation of {missing[:3]}"
        untranslated = sorted(text for text in texts if messages[text] == text)
        assert not untranslated, f"{language} repeats the English of {untranslated[:3]}"


def test_validate_checks_each_shelf_entry_by_its_kind():
    broken = json.loads(json.dumps(CATALOGUE))
    rows = {row["kind"]: row for row in broken["entries"]}
    rows["city"]["special"] = " "
    rows["region"]["previews"].pop("globe")
    rows["dungeon"]["picture"] = "assets/map-looks/woodcut.webp"
    rows["ship"]["recipe"]["kind"] = "tower"
    problems = discover.validate(broken)
    assert any(rows["city"]["id"] in line and "special" in line for line in problems)
    assert any(rows["region"]["id"] in line and "globe" in line for line in problems)
    assert any(rows["dungeon"]["id"] in line and "picture" in line for line in problems)
    assert any("Invalid ship recipe" in line for line in problems)
    for kind in ("theme", "look"):
        stale = json.loads(json.dumps(CATALOGUE))
        stale["entries"][0]["kind"] = kind
        assert any("Unknown Discover shelf" in line for line in discover.validate(stale)), kind
