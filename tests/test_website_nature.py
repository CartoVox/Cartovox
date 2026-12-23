"""The world website's pages of rivers, seas and ranges (world/website_nature.py):
linked with the places they pass, and for a campaign's players nothing the
party has not found is named, on any page or in the search."""
import html
import json
import os
import re
from types import SimpleNamespace
from zipfile import ZipFile

import numpy as np
from PIL import Image
import pytest

from world import gazetteer, lore_map, offline_web_map, region_maps, website_nature, world_website
from world.sphere import Grid

H, W = 36, 72
RADIUS = 6371.0
#: Everything the world names. The party has seen the west alone.
WEST = {"River Alder", "Westmere", "Greywall", "Saltsea", "Alderport", "Holm Continent"}
EAST = {"River Birch", "Eastmere", "Redfang", "Birchport", "Far Continent", "Mirror Lake"}
LOCAL = {"Aldermark", "Birchmark", "Aldervale", "Birchvale"}


def _cell(row, col):
    return row * W + col


def _centre(row, col):
    return {"lat": 90 - (row + .5) * 5, "lon": -180 + (col + .5) * 5}


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Two continents, west (columns 6 to 22) and east (46 to 62); on each a
    range in the north and a river running south from it into the sea."""
    root = tmp_path / "world"
    root.mkdir()
    land = np.zeros((H, W), bool)
    land[10:24, 6:23] = land[10:24, 46:63] = True
    elevation = np.where(land, 200.0, -3000.0).astype(np.float32)
    elevation[11:14, 8:20] = elevation[11:14, 48:60] = 2600.0
    masses = np.zeros((H, W), np.int32)
    masses[10:24, 6:23], masses[10:24, 46:63] = 1, 2
    lakes = np.full((H, W), -1, np.int32)
    lakes[17, 52] = 3
    realm = np.full((H, W), -1, np.int32)
    realm[land] = 0
    realm[:, 40:][land[:, 40:]] = 1
    np.savez_compressed(root / "world_data.npz", land=land, elevation=elevation, landmass_id=masses, lake_id=lakes,
                        biome_id=np.zeros((H, W), np.int32), realm=realm, physiographic_region=realm)
    grid = Grid(W, H, RADIUS)
    monkeypatch.setattr(region_maps, "world_grid", lambda _dir: grid)
    from world.analysis import label_components
    ranges = label_components(grid, land & (elevation > 1800), min_area_km2=25000.0)[1]
    west_first = sorted(range(2), key=lambda index: ranges[index]["cells"][:, 1].min())
    (root / "world_config.json").write_text(json.dumps({"width": W, "height": H}))
    (root / "world.json").write_text(json.dumps({"id": "w", "name": "Solaria"}))
    (root / "physiography.json").write_text(json.dumps({"regions": [
        {"id": "phys_0000", "name": "Aldervale"}, {"id": "phys_0001", "name": "Birchvale"}]}))
    (root / "world_summary.json").write_text(json.dumps({
        "landmasses": [{"rank": 1, "label": 1}, {"rank": 2, "label": 2}],
        "mountain_ranges": [{"rank": 1 + at, "area_km2": ranges[index]["area_km2"]} for at, index in enumerate(west_first)],
        "names": {"continents": {"L1": "Holm Continent", "L2": "Far Continent"},
                  "ranges": {"M1": "Greywall", "M2": "Redfang"},
                  "rivers": {"R1": "River Alder", "R2": "River Birch"},
                  "feature_order": {"ranges": west_first},
                  "lake_sites": [{"row": 17, "col": 52, "name": "Mirror Lake"}],
                  "ocean_sites": [{"row": 18, "col": 1, "name": "Westmere"}, {"row": 18, "col": 40, "name": "Eastmere"}],
                  "water_sites": [{"row": 25, "col": 14, "name": "Saltsea"}],
                  "realms": {"C1": "Aldermark", "C2": "Birchmark"}}}))
    courses = {1: [_cell(row, 14) for row in range(12, 25)], 2: [_cell(row, 52) for row in range(12, 25)]}
    hydro = SimpleNamespace(land=land, rivers=[{"path": np.array(path), "mouth": path[-1]} for path in courses.values()],
                            river_courses=[{"members": [index], "path": np.array(path), "mouth": path[-1],
                                            "drainage_km2": 9e5 - index, "length_km": 6600.0, "through_lakes": []}
                                           for index, path in enumerate(courses.values())])
    from world import hydrology_export
    monkeypatch.setattr(hydrology_export, "saved_named_rivers", lambda _dir, _land=None: hydro)
    import worldbook
    gulf = np.array([(row, col) for row in range(24, 27) for col in range(12, 17)])
    monkeypatch.setattr(worldbook, "measure_water_bodies", lambda *_a, **_k: [{"row": 25, "col": 14, "cells": gulf}])

    def entry(kind, code, name, row, col):
        return {"id": f"{kind}:{code}", "kind": kind, "kind_label": gazetteer.KIND_LABELS[kind], "name": name,
                "subtitle": "6,600 km", "search": name.lower(), "page": None, **_centre(row, col)}
    index = [entry("rivers", "R1", "River Alder", 23, 14), entry("rivers", "R2", "River Birch", 23, 52),
             entry("ranges", "M1", "Greywall", 12, 14), entry("ranges", "M2", "Redfang", 12, 52),
             entry("continents", "L1", "Holm Continent", 17, 14), entry("continents", "L2", "Far Continent", 17, 52),
             entry("lakes", "K1", "Mirror Lake", 17, 52), entry("waters", "W1", "Saltsea", 25, 14),
             entry("oceans", "O1", "Westmere", 18, 1), entry("oceans", "O2", "Eastmere", 18, 40),
             entry("realms", "C1", "Aldermark", 17, 14), entry("realms", "C2", "Birchmark", 17, 52),
             entry("lands", "phys_0000", "Aldervale", 17, 14), entry("lands", "phys_0001", "Birchvale", 17, 52),
             entry("cities", "t1", "Alderport", 23, 14), entry("cities", "t2", "Birchport", 23, 52)]
    monkeypatch.setattr(gazetteer, "build_gazetteer_index", lambda *_a, **_k: {"entries": index})

    def dossier(_dir, key, **_kw):
        """Every fact the real ones give away with: names inside values."""
        name = next(row["name"] for row in index if row["id"] == key)
        fact = lambda label, value, **more: {"label": label, "value": value, **more}  # noqa: E731
        return {"name": name, "pronunciation": {"say": name.upper(), "gloss": "far from Birchport"}, "related": [],
                "caveats": ["Read beside Birchport."], "sections": [
                    {"id": "imported", "title": "Imported", "facts": [fact("Length", "GM IMPORTED NOTE")]},
                    {"id": "river", "title": "The river", "facts": [
                        fact("Length", "6,600 km"), fact("Runs through", "Mirror Lake"), fact("Origin", "with Redfang"),
                        fact("Passes", "yours to place", status="prompt")]},
                    {"id": "climate", "title": "Climate", "facts": [fact("Natural region", "Birchvale")]},
                    {"id": "story", "title": "Story", "facts": [fact("Hook", "GM HOOK")]}]}
    monkeypatch.setattr(gazetteer, "build_gazetteer_entry", dossier)
    overlay = {"features": [
        {"id": code, "name": name, "category": "settlements", **_centre(23, col)}
        for code, name, col in (("t1", "Alderport", 14), ("t2", "Birchport", 52))]}
    monkeypatch.setattr(lore_map, "build_lore_overlay", lambda *_a, **_k: overlay)
    tile = tmp_path / "tile.png"
    Image.new("RGB", (516, 516), (120, 160, 90)).save(tile)
    monkeypatch.setattr(offline_web_map.map_tiles, "capability", lambda *_a: {"revision": "r"})
    monkeypatch.setattr(offline_web_map.map_tiles, "render_place", lambda _w, layers, *_a, before=None: [tile for _l in layers])
    return root


def _campaign(monkeypatch, steps):
    campaign = {"id": "c", "player_title": "The west", "player_summary": "", "visible_map_views": ["relief"],
                "visible_lore_categories": ["settlements"], "revealed_feature_ids": [],
                "fog": {"enabled": steps is not None, "steps": steps or []}}
    monkeypatch.setattr(offline_web_map, "_campaign", lambda *_a: campaign)


def _site(root, **options):
    path = world_website.build(str(root), max_level=0, **options)
    try:
        with ZipFile(path) as archive:
            files = {name: html.unescape(archive.read(name).decode()) for name in archive.namelist()
                     if name.endswith((".html", ".js"))}
            raw = archive.read("site-data.js").decode()
    finally:
        os.unlink(path)
    data = json.loads(raw.removeprefix("globalThis.cartovoxSite = ").rstrip().removesuffix(";"))
    return files, {row["name"]: row for row in data["pages"]}, data


def _links(files, pages, name):
    body = files[f"wiki/{pages[name]['slug']}.html"]
    linked = re.search(r'<section class="linked-places">.*?</section>', body, re.S)
    return set(re.findall(r'<li><a href="[^"]+">([^<]+)</a>', linked[0])) if linked else set()


def test_the_authors_site_links_rivers_seas_and_ranges_with_what_they_pass(world):
    files, pages, data = _site(world)
    assert WEST | EAST | LOCAL <= set(pages)
    assert _links(files, pages, "River Alder") == {"Saltsea", "Greywall", "Holm Continent", "Aldermark", "Aldervale", "Alderport"}
    # The second river has no gulf at its mouth: it reaches the open ocean.
    assert _links(files, pages, "River Birch") == {"Mirror Lake", "Eastmere", "Redfang", "Far Continent", "Birchmark",
                                                   "Birchvale", "Birchport"}
    for place in ("Alderport", "Aldermark", "Aldervale", "Greywall", "Saltsea", "Holm Continent"):
        assert "River Alder" in _links(files, pages, place), place
    # Every link leads to a page of the site.
    for name, body in files.items():
        if name.startswith("wiki/"):
            for target in re.findall(r'href="([a-z0-9-]+\.html)"', body):
                assert f"wiki/{target}" in files
    river = files[f"wiki/{pages['River Alder']['slug']}.html"]
    assert "6,600 km" in river and "Along its course" in river and "Birchvale" in river  # its climate section
    for private in ("GM IMPORTED NOTE", "GM HOOK", "yours to place"):
        assert private not in "\n".join(files.values())
    # They are found by name and by kind, in the Compendium and on the map.
    assert pages["Saltsea"]["kind_label"] == "Sea or bay" and "saltsea" in pages["Saltsea"]["search"]
    assert {"River Alder", "Greywall", "Saltsea"} <= {row["name"] for row in data["map"]["places"]}


def test_players_read_of_what_they_have_seen_and_no_other_name(world, monkeypatch):
    # From the west coast to the middle of the continent, down to the gulf.
    _campaign(monkeypatch, [{"kind": "circle", "op": "reveal", "radius_km": 4200, "points": [[-107.5, 5]]}])
    files, pages, _data = _site(world, players=True)
    assert set(pages) == WEST
    said = "\n".join([*files.values(), *files])
    for name in EAST | LOCAL | {"GM IMPORTED NOTE", "GM HOOK", "yours to place", "Solaria"}:
        assert name not in said and name.lower().replace(" ", "-") not in said, name
    assert _links(files, pages, "River Alder") == {"Saltsea", "Greywall", "Holm Continent", "Alderport"}
    assert "River Alder" in _links(files, pages, "Alderport")
    # Wholly seen, its length may be told; an ocean reaching out of sight may not.
    assert "6,600 km" in files[f"wiki/{pages['River Alder']['slug']}.html"]
    ocean = files[f"wiki/{pages['Westmere']['slug']}.html"]
    assert "6,600 km" not in ocean and "Only part of it has been seen" in ocean


def test_a_river_seen_at_its_source_does_not_give_away_its_mouth(world, monkeypatch):
    _campaign(monkeypatch, [{"kind": "circle", "op": "reveal", "radius_km": 1200, "points": [[-107.5, 27.5]]}])
    files, pages, data = _site(world, players=True)
    assert set(pages) == {"River Alder", "Greywall", "Holm Continent"}
    said = "\n".join(files.values())
    assert "Saltsea" not in said and "Alderport" not in said and "6,600" not in said
    from world import campaign_fog
    fog = offline_web_map._campaign("", None)["fog"]
    for place in data["map"]["places"]:
        assert campaign_fog.visible(fog, place["lon"], place["lat"], RADIUS), place["name"]


def test_without_fog_the_worlds_nature_is_public_and_its_peoples_are_not(world, monkeypatch):
    _campaign(monkeypatch, None)
    files, pages, _data = _site(world, players=True)
    assert set(pages) == WEST | EAST
    said = "\n".join(files.values())
    assert not [name for name in LOCAL if name in said]


def test_a_world_with_nothing_measured_still_has_its_pages(world):
    os.unlink(world / "world_data.npz")
    files, pages, _data = _site(world)
    assert WEST | EAST <= set(pages) and not _links(files, pages, "River Alder")


def test_the_site_names_what_it_adds_in_every_language():
    from pathlib import Path
    texts = {text.key for text in [*website_nature.LINKED.values(), *website_nature.TITLES.values(), website_nature.TITLE]}
    texts |= {"Known", "Only part of it has been seen"}
    for language in ("de", "fr", "es", "pt", "pl"):
        path = Path(__file__).resolve().parents[1] / "web" / "locales" / f"{language}.json"
        assert not texts - set(json.loads(path.read_text(encoding="utf-8"))["messages"]), language
