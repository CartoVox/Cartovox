"""The Empire Builder (web/empire-sim.*, studio_routes/empire_sim.py).

Its read routes crop the saved world for the simulator; saving a run writes
Compendium pages under codex/Empire Chronicles/, map pins in
world_hotspots.json and the run registry in empire_vaults.json.
"""

from __future__ import annotations

import csv
import json
import os
import re
from pathlib import Path

import numpy as np
import pytest

from studio_routes import empire_sim
from tests.node_helpers import run_node
from world import world_hotspots
from studio_routes.empire_sim import (
    REGISTRY_FILE, get_empire_lore, get_empire_overview, get_empire_region, post_empire_lore,
)

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "worlds" / "w"
    root.mkdir(parents=True)
    h, w = 90, 180
    y, x = np.mgrid[0:h, 0:w]
    elevation = (np.sin(x / 15) * 800 + np.cos(y / 9) * 600 - 100).astype(np.float32)
    np.savez_compressed(root / "world_data.npz", elevation=elevation,
                        farming_potential=np.clip(elevation / 1000, 0, 1).astype(np.float32),
                        precip_annual=np.full((h, w), 800, np.float32))
    empire_sim._WORLD_NPZ_CACHE.clear()
    return root


def _run(pins):
    return {
        "run_title": "Empires of the Vale", "region_label": "The Vale",
        "epoch": {"calendar_name": "Reckoning", "era_abbr": "AR", "year_zero_offset": 100, "sim_year": 40},
        "empires": [{"name": "Empire I", "pop": 5000, "towns": 3, "capital_name": "Ashford"}],
        "events": [{"sim_year": 12, "kind": "war", "title": "Empire I wars on its rivals near Ashford"}],
        "pins": pins,
    }


def _pin(index, name="Ashford"):
    return {"name": name, "kind": "capital", "lat": 10.0 + index * 0.01, "lon": 20.0,
            "empire_name": "Empire I", "pop": 4000, "founded_sim_year": 2}


def test_the_read_routes_crop_the_saved_world(world):
    overview = get_empire_overview("w", str(world), {}, {})
    assert overview.status == 200 and overview.body["source_shape"] == [90, 180]
    region = get_empire_region("w", str(world), {"lat": ["10"], "lon": ["20"], "span_km": ["800"],
                                                 "size": ["512"]}, {})
    assert region.status == 200
    body = region.body
    assert body["width"] == body["height"] == 512
    assert len(np.frombuffer(__import__("base64").b64decode(body["elevation_i16_b64"]), np.int16)) == 512 * 512


def test_the_field_cache_holds_one_world(world, tmp_path):
    crop = {"lat": ["0"], "lon": ["0"], "span_km": ["800"], "size": ["512"]}
    get_empire_region("w", str(world), crop, {})
    other = tmp_path / "worlds" / "v"
    other.mkdir()
    np.savez_compressed(other / "world_data.npz", elevation=np.zeros((20, 40), np.float32))
    get_empire_region("v", str(other), crop, {})
    assert list(empire_sim._WORLD_NPZ_CACHE) == [str(other / "world_data.npz")]


def test_saving_a_run_writes_pages_pins_and_the_registry(world):
    answer = post_empire_lore("w", str(world), _run([_pin(0)]), {})
    assert answer.status == 200, answer.body
    assert answer.body["empires_written"] == 1 and answer.body["pins_added"] == 1
    run = world / "codex" / "Empire Chronicles" / "empires-of-the-vale"
    assert (run / "Chronicle.md").is_file() and (run / "Empires" / "Empire I.md").is_file()
    assert (run / "Locations" / "Ashford.md").is_file()
    registry = json.loads((world / REGISTRY_FILE).read_text())
    assert registry["vaults"]["empires-of-the-vale"]["world_end"] == 140
    pins = json.loads((world / "world_hotspots.json").read_text())["pins"]
    assert [pin["target"]["path"] for pin in pins] == [
        "codex/Empire Chronicles/empires-of-the-vale/Locations/Ashford.md"]
    lore = get_empire_lore("w", str(world), {}, {}).body
    assert lore["existing_pins"] == 1 and lore["max_pins"] == world_hotspots.MAX_PINS
    assert not (world / "empire_vaults").exists()


def test_the_world_calendar_sets_one_offset_for_pages_pins_and_registry(world):
    from world import calendar_eras

    calendar_eras.save(str(world), {"eras": [
        {"name": "Third Age", "short": "TA", "start": 0, "first": 1204}]})
    answer = post_empire_lore("w", str(world), _run([_pin(0)]), {})
    assert answer.status == 200, answer.body
    vault = json.loads((world / REGISTRY_FILE).read_text())["vaults"]["empires-of-the-vale"]
    assert vault["calendar_name"] == "Third Age"
    assert vault["era_abbr"] == "TA"
    assert vault["epoch_offset"] == 1204
    assert (vault["world_start"], vault["world_end"]) == (1204, 1244)
    assert vault["landmarks"][0]["world_year_start"] == 1206
    assert vault["landmarks"][0]["world_year_end"] == 1244
    chronicle = (world / answer.body["chronicle_path"]).read_text()
    assert "1,204 TA" in chronicle and "1,216 TA" in chronicle and "1,244 TA" in chronicle
    location = (world / vault["landmarks"][0]["path"]).read_text()
    assert "founded_world_year: 1206" in location
    assert "1,206 TA" in location and "1,244 TA" in location
    pin = json.loads((world / "world_hotspots.json").read_text())["pins"][0]
    assert "[1,204 TA–1,244 TA]" in pin["note"]


def test_map_and_canvas_positions_share_one_conversion_rule():
    out = run_node(f"""
      import({json.dumps((WEB / 'empire-sim-engine.js').as_uri())}).then(api => {{
        const bounds = {{lat_n: 10, lat_s: -10, lon_w: 20, lon_e: 30}};
        const sim = {{W: 101, H: 51, bounds, projection: null, inSimBounds: () => true}};
        const frame = {{lat0: 0, lon0: 0, cell_km: 10, width: 100, height: 100,
          x_min_km: -500, y_max_km: 500, radius_km: 6371}};
        const framed = {{W: 101, H: 101, bounds, projection: {{mode: 'frame', frame, u0: 0, u1: 1, v0: 0, v1: 1}},
          inSimBounds: () => true}};
        const corners = [api.pixelToLatLon(sim, 0, 0), api.pixelToLatLon(sim, 100, 50)];
        const middle = api.pixelToLatLon(sim, 50, 25);
        const back = api.latLonToPixel(sim, middle.lat, middle.lon);
        const center = api.pixelToLatLon(framed, 50, 50);
        const frameBack = api.latLonToPixel(framed, center.lat, center.lon);
        process.stdout.write(JSON.stringify({{ corners, middle, back, center, frameBack }}));
      }}).catch(error => {{ console.error(error); process.exitCode = 1; }});
    """)
    assert out["corners"][0] == {"lat": 10, "lon": 20}
    assert out["corners"][1] == {"lat": -10, "lon": 30}
    assert out["middle"] == {"lat": 0, "lon": 25}
    assert out["back"]["x"] == pytest.approx(50, abs=1e-4)
    assert out["back"]["y"] == pytest.approx(25, abs=1e-4)
    assert out["center"]["lat"] == pytest.approx(0, abs=1e-4)
    assert out["center"]["lon"] == pytest.approx(0, abs=1e-4)
    assert out["frameBack"]["x"] == pytest.approx(50, abs=0.05)
    assert out["frameBack"]["y"] == pytest.approx(50, abs=0.05)
    page = (WEB / "empire-sim.js").read_text(encoding="utf-8")
    assert "function pxToLatLon" not in page and "_wrapLonDeg" not in page
    assert "sim.pixelToLatLon(" in page


def test_saving_again_keeps_the_page_it_replaces_inside_the_world(world):
    post_empire_lore("w", str(world), _run([_pin(0)]), {})
    page = world / "codex" / "Empire Chronicles" / "empires-of-the-vale" / "Locations" / "Ashford.md"
    page.write_text("The author's own notes.\n", encoding="utf-8")
    answer = post_empire_lore("w", str(world), _run([_pin(0)]), {})
    assert answer.status == 200
    kept = world / "revisions" / "empire-chronicles" / "codex" / "Empire Chronicles" / \
        "empires-of-the-vale" / "Locations" / "Ashford.md"
    assert kept.read_text(encoding="utf-8") == "The author's own notes.\n"
    assert not (world.parent / ".backups").exists()
    # The same run replaces its own pins rather than adding to them.
    assert len(json.loads((world / "world_hotspots.json").read_text())["pins"]) == 1


def _two_empires():
    body = _run([])
    body["empires"] = [
        {"name": "Empire I", "pop": 5000, "towns": 3, "capital_name": "Ashford"},
        {"name": "Empire II", "pop": 4000, "towns": 2, "capital_name": "Westford"},
    ]
    return body


def test_saving_again_with_fewer_empires_drops_untouched_pages_and_keeps_edited_ones(world):
    empires = world / "codex" / "Empire Chronicles" / "empires-of-the-vale" / "Empires"
    gone = "codex/Empire Chronicles/empires-of-the-vale/Empires/Empire II.md"
    two = _two_empires()
    one = {**two, "empires": [two["empires"][0]]}
    assert post_empire_lore("w", str(world), two, {}).status == 200
    assert (empires / "Empire II.md").is_file()
    answer = post_empire_lore("w", str(world), one, {})
    assert answer.status == 200, answer.body
    assert not (empires / "Empire II.md").exists()
    assert (empires / "Empire I.md").is_file()
    assert gone not in json.loads((world / REGISTRY_FILE).read_text())["pages"]
    assert answer.body.get("pages_left") == []

    assert post_empire_lore("w", str(world), two, {}).status == 200
    (empires / "Empire II.md").write_text("The author's own notes.\n", encoding="utf-8")
    answer = post_empire_lore("w", str(world), one, {})
    assert answer.status == 200, answer.body
    assert (empires / "Empire II.md").read_text(encoding="utf-8") == "The author's own notes.\n"
    assert answer.body["pages_left"] == [gone]
    assert "edited" in answer.body["note"]
    assert answer.body["i18n"]["note"]["key"].startswith("These empire pages were left")
    page = (WEB / "empire-sim.js").read_text(encoding="utf-8")
    assert "These empire pages were left because they were edited: {pages}." in page


def test_the_authors_notes_survive_every_later_save(world):
    page = world / "codex" / "Empire Chronicles" / "empires-of-the-vale" / "Locations" / "Ashford.md"
    kept = world / "revisions" / "empire-chronicles" / "codex" / "Empire Chronicles" / "empires-of-the-vale"
    post_empire_lore("w", str(world), _run([_pin(0)]), {})
    for notes in ("First notes.\n", "Second notes.\n"):
        page.write_text(notes, encoding="utf-8")
        for population in (6000, 7000, 8000):
            assert post_empire_lore("w", str(world), _run([{**_pin(0), "pop": population}]), {}).status == 200
    # Both of the author's versions, and none of the pages nobody had touched.
    assert sorted(path.read_text(encoding="utf-8") for path in kept.rglob("*.md")) == ["First notes.\n", "Second notes.\n"]


def test_an_unreadable_registry_is_set_aside_not_written_over(world):
    (world / REGISTRY_FILE).write_text('{"version": 1, "vaults": {"old-run": {"run_ti', encoding="utf-8")
    assert post_empire_lore("w", str(world), _run([_pin(0)]), {}).status == 200
    aside = list(world.glob(REGISTRY_FILE + ".unreadable-*"))
    assert len(aside) == 1 and "old-run" in aside[0].read_text(encoding="utf-8")
    assert list(get_empire_lore("w", str(world), {}, {}).body["vaults"])[0]["run_slug"] == "empires-of-the-vale"


def test_a_region_is_cut_at_the_worlds_own_radius_and_names_it(world):
    ask = {"lat": ["0"], "lon": ["0"], "span_km": ["1000"], "size": ["128"], "map_px": ["512"], "map_style": ["none"]}
    earth = get_empire_region("w", str(world), ask, {}).body["bounds"]
    (world / "world_config.json").write_text(json.dumps({"world_shape": "disc", "radius_km": 1274.2}))
    (world / "world.json").write_text(json.dumps({"id": "w", "name": "Leonida"}))
    small = get_empire_region("w", str(world), ask, {}).body
    # A planet a fifth of Earth's radius: a thousand km is five times the degrees.
    assert small["bounds"]["lat_n"] == pytest.approx(5 * earth["lat_n"], rel=0.01)
    assert small["world"]["name"] == "Leonida"
    # Nothing is wider than half way round.
    wide = get_empire_region("w", str(world), {**ask, "span_km": ["14000"]}, {}).body
    assert wide["span_km"] == pytest.approx(np.pi * 1274.2, abs=0.1)


def test_a_place_past_the_date_line_is_pinned_where_it_is(world):
    answer = post_empire_lore("w", str(world), _run([{**_pin(0), "lon": 183.5}, {**_pin(1, "Westford"), "lon": -181.0}]), {})
    assert answer.body["pins_added"] == 2
    assert [pin["lon"] for pin in json.loads((world / "world_hotspots.json").read_text())["pins"]] == [-176.5, 179.0]


def test_a_run_over_the_pin_cap_writes_nothing(world):
    from world import world_hotspots
    pins = [_pin(i, f"Town {i}") for i in range(world_hotspots.MAX_PINS + 1)]
    answer = post_empire_lore("w", str(world), _run(pins), {})
    assert answer.status == 400
    assert answer.body["i18n"]["error"]["key"].startswith("Too many map pins")
    assert not (world / "codex").exists() and not (world / REGISTRY_FILE).exists()


def test_the_registry_is_kept_like_other_author_files():
    from world.manifest import AUTHORITATIVE_FILES
    from world.precommit_hold import NOT_RESTORED
    from world.storage import AUTHORED_FILES
    assert REGISTRY_FILE in AUTHORITATIVE_FILES and REGISTRY_FILE in NOT_RESTORED and REGISTRY_FILE in AUTHORED_FILES


def test_the_events_journal_route_is_gone():
    from studio_routes.flat_worlds import PASS_THROUGH
    from studio_routes.world_actions import WORLD_ACTION_ROUTES
    assert not hasattr(empire_sim, "post_empire_journal")
    assert "empire-journal" not in PASS_THROUGH["world_actions"]
    assert not any("empire-journal" in str(route) for route in WORLD_ACTION_ROUTES)


def _catalog_keys():
    with open(ROOT / "tools" / "localisation" / "messages.tsv", newline="", encoding="utf-8") as handle:
        return {row[0] for row in csv.reader(handle, delimiter="\t")}


def test_every_label_in_the_engine_tables_has_a_message():
    # The tables are built before a catalog loads, so the page says their
    # labels with uiText(value): each needs a row of its own.
    source = (WEB / "empire-sim-engine.js").read_text(encoding="utf-8")
    tables = source[:source.index("export class EmpireSlimeSim")]
    labels = set(re.findall(r'\b(?:name|bodyName|rulerTitle|desc):\s*"([^"]+)"', tables))
    traits = re.search(r"RULER_TRAITS\s*=\s*\[([^\]]*)\]", tables)
    labels |= set(re.findall(r'"([^"]+)"', traits.group(1)))
    assert len(labels) > 30
    assert sorted(labels - _catalog_keys()) == []


def test_the_simulator_says_its_text_through_the_catalog():
    page = (WEB / "empire-sim.js").read_text(encoding="utf-8")
    worker = (WEB / "empire-sim-worker.js").read_text(encoding="utf-8")
    # `t` names a town all through these files; the translator is uiText.
    assert not re.search(r"(?<![\w$.])t\(\s*['\"]", page + worker)
    assert 'import "./interface-language.js";' in worker
    assert "language: interfaceLanguage()" in page
    html = (WEB / "empire-sim.html").read_text(encoding="utf-8")
    assert "data-atlas-theme-bootstrap" in html and 'href="empire-sim.css"' in html
    assert "fetch(" not in (WEB / "empire-sim-engine.js").read_text(encoding="utf-8")
    assert not re.search(r"https?://", page + worker + html.replace("http://www.w3.org", ""))


def test_the_worker_keeps_undo_within_a_memory_budget():
    worker = (WEB / "empire-sim-worker.js").read_text(encoding="utf-8")
    assert "UNDO_BYTES = 96 * 1024 * 1024" in worker
    assert "undoStack.length > 25" not in worker


def test_the_location_menu_opens_the_builder_on_the_continent_by_number():
    menu = (WEB / "map-location-menu.js").read_text(encoding="utf-8")
    assert "'Grow empires here'" in menu
    assert "Number.isInteger(current?.number) ? `&region=${current.number}`" in menu
    assert os.path.exists(WEB / "empire-sim.css")


@pytest.mark.parametrize("language, timeline, profile, local, war", [
    ("en", "Regional timelines", "Realm profile", "Local history", "War"),
    ("de", "Zeitleisten der Regionen", "Reichsprofil", "Ortsgeschichte", "Krieg"),
    ("fr", "Chronologies régionales", "Portrait du royaume", "Histoire locale", "Guerre"),
    ("es", "Cronologías regionales", "Perfil del reino", "Historia local", "Guerra"),
    ("pt", "Cronologias regionais", "Perfil do reino", "História local", "Guerra"),
    ("pl", "Osie czasu regionów", "Profil państwa", "Historia lokalna", "Wojna"),
])
def test_compendium_pages_use_the_readers_language(world, language, timeline, profile, local, war):
    pin = dict(_pin(0), archetype="market_hub", archetype_name="Market-Day Hub")
    body = dict(_run([pin]), language=language)
    body["empires"][0].update(governance_name="Chiefdom", tech_name="Pre-Industrial",
                              ruler={"title": "High Chief", "name": "The Vale", "dynasty": "War"})
    answer = post_empire_lore("w", str(world), body, {})
    assert answer.status == 200, answer.body
    chron = world / answer.body["chronicle_path"]
    assert f"# {timeline}" in (world / answer.body["timeline_path"]).read_text()
    assert f"|{timeline}]]" in chron.read_text() and f"*[{war}]*" in chron.read_text()
    dossier = (chron.parent / "Empires" / "Empire I.md").read_text()
    assert f"## {profile}" in dossier and "The Vale (War)" in dossier
    assert "Empire I wars on its rivals near Ashford" in dossier
    place = (chron.parent / "Locations" / "Ashford.md").read_text()
    assert f"## {local}" in place
    if language == "de":
        assert "Marktort" in place and "Oberhäuptling" in dossier and "Häuptlingstum" in dossier


def test_unicode_runs_keep_distinct_folders_and_replace_only_their_own_pins(world):
    for title, slug in [("北の王国", "北の王国"), ("Земля звёзд", "земля-звёзд"), ("北の王国", "北の王国")]:
        body = dict(_run([_pin(0, "東京")]), run_title=title)
        answer = post_empire_lore("w", str(world), body, {})
        assert answer.status == 200, answer.body
        assert answer.body["run_slug"] == slug
        assert (world / answer.body["chronicle_path"]).is_file()
    pins = json.loads((world / "world_hotspots.json").read_text())["pins"]
    assert len(pins) == 2 and len({p["id"] for p in pins}) == 2
    assert all(p["id"].isascii() and (world / p["target"]["path"]).name == "東京.md"
               and (world / p["target"]["path"]).is_file() for p in pins)
    assert empire_sim._safe_slug("../CON") == "con_"
    assert empire_sim._safe_slug("Łódź") == empire_sim._safe_slug("Ło\u0301dz\u0301")
