"""Region worlds (docs/region-worlds.md, R2): the window search picks a place
that matches the brief's latitude and coast, the plan is honest before a
world exists, and a built region opens as a map with tiles and readings."""

from __future__ import annotations

import hashlib
import json
import math
import os

import numpy as np
import pytest

from world import region_maps as rm
from world import region_peoples as rp
from world import region_worlds as rw


def _planet():
    """A 180 x 360 planet: a northern continent whose west coast runs down
    longitude -20 from 25 to 72 degrees north, a mountain range inland on it,
    and a dry southern continent between 15 and 45 degrees south."""
    rows, cols = 180, 360
    lat = 90.0 - (np.arange(rows) + 0.5) * 180.0 / rows
    lon = -180.0 + (np.arange(cols) + 0.5) * 360.0 / cols
    la, lo = np.meshgrid(lat, lon, indexing="ij")
    north = (la > 25) & (la < 72) & (lo > -20) & (lo < 60)
    south = (la < -15) & (la > -45) & (lo > 100) & (lo < 150)
    land = north | south
    elevation = np.where(land, 250.0, -3000.0)
    range_ = north & (lo > 25) & (lo < 35) & (la > 40) & (la < 55)
    elevation = np.where(range_, 2800.0, elevation)
    temp = 28.0 - 0.55 * np.abs(la) - 0.0065 * np.maximum(elevation, 0.0)
    rain = np.where(south, 220.0, 900.0 - 4.0 * np.abs(la - 45.0))
    return {"elevation": elevation.astype(np.float32), "land": land.astype(np.float32),
            "temp_annual": temp.astype(np.float32), "precip_annual": rain.astype(np.float32)}


SIZE_100 = rw.clean_size({"size": "100mi"})


def test_a_cold_coastal_brief_finds_a_cold_coast():
    reading = rw.read_aim("a cold coastal kingdom of fjords and pine forest")
    assert reading["aim"]["temperature"] == "cold" and reading["aim"]["coast"] == "coast"
    # Fjords are drowned glacial valleys: the coast asked for is mountainous.
    assert reading["aim"]["relief"] == "rugged" and "mountains" in reading["says"]
    found = rw.search_fields(_planet(), SIZE_100, reading, count=6)
    assert len(found) == 6
    best = found[0]
    # Cold: far north on the northern continent, where its west coast is.
    assert best["lat"] > 50 and best["temperature_c"] < 3.0
    assert 0.4 <= best["land_share"] <= 0.8 and best["coast"]
    # On the northern continent's west or east coast.
    assert min(abs(best["lon"] + 20.0), abs(best["lon"] - 60.0)) < 3.0
    assert best["meets"]["coast"] and best["meets"]["temperature"]
    # The candidates are different places, not one place six times.
    for a in found:
        for b in found:
            if a is not b:
                assert _km(a, b) >= 1.5 * SIZE_100["width_km"] - 1.0


def test_a_brief_left_at_any_offers_land_people_can_live_on():
    """Every all-land window tied at 100 and the scan starts at the south
    pole, so Any offered nine places on the polar ice."""
    rows, cols = 180, 360
    lat = 90.0 - (np.arange(rows) + 0.5) * 180.0 / rows
    la = np.repeat(lat[:, None], cols, axis=1)
    land = (np.abs(la) > 60) | ((np.abs(la) > 20) & (np.abs(la) < 50))
    planet = {"elevation": np.where(land, 300.0, -3000.0).astype(np.float32),
              "land": land.astype(np.float32),
              "temp_annual": (28.0 - 0.55 * np.abs(la)).astype(np.float32),
              "precip_annual": np.full((rows, cols), 800.0, np.float32)}
    found = rw.search_fields(planet, SIZE_100, rw.read_aim("", None, {}), count=6)
    assert found and all(20 < abs(row["lat"]) < 50 for row in found), \
        [row["lat"] for row in found]
    # A latitude asked for still wins over the preference.
    polar = rw.search_fields(planet, SIZE_100, rw.read_aim("", "polar"), count=3)
    assert all(abs(row["lat"]) > 60 for row in polar)


def test_a_chosen_latitude_band_and_an_interior_brief_are_kept():
    reading = rw.read_aim("a dry land far from the sea", "subtropical")
    assert reading["aim"]["coast"] == "interior" and reading["latitude_chosen"]
    found = rw.search_fields(_planet(), SIZE_100, reading, count=6)
    best = found[0]
    assert 23.5 <= abs(best["lat"]) <= 35.0
    # Inland on the dry southern continent: all land, the sea not near.
    assert best["lat"] < 0 and 100 < best["lon"] < 150
    assert best["land_share"] > 0.99 and best["precipitation_mm"] < 400
    assert best["meets"]["latitude"] and best["meets"]["coast"]


def test_a_mountain_brief_finds_the_range():
    reading = rw.read_aim("high mountains and alpine valleys")
    assert reading["aim"]["relief"] == "rugged"
    best = rw.search_fields(_planet(), SIZE_100, reading, count=6)[0]
    # On the range or at its foot, within a window of it.
    assert 23 < best["lon"] < 37 and 38 < best["lat"] < 57
    assert best["highest_m"] > 2000


def _km(a, b):
    p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
    d = math.radians(b["lon"] - a["lon"])
    cos = math.sin(p1) * math.sin(p2) + math.cos(p1) * math.cos(p2) * math.cos(d)
    return rw.EARTH_RADIUS_KM * math.acos(max(-1.0, min(1.0, cos)))


def test_the_window_plane_is_the_region_maps_plane():
    from world.frames import LAEAFrame
    frame = LAEAFrame(61.0, -20.0, 1.0, 1, 1, rw.EARTH_RADIUS_KM)
    x = np.array([-80.0, 0.0, 40.0, 600.0])
    y = np.array([80.0, 0.0, -25.0, -900.0])
    lat, lon = rw.inverse_laea(61.0, -20.0, x, y)
    want_lat, want_lon = frame.inverse_km(x, y)
    assert np.allclose(lat, want_lat, atol=1e-6) and np.allclose(lon, want_lon, atol=1e-6)


def test_sizes_presets_and_the_plan_before_a_world_exists():
    assert rw.size_label(rw.clean_size({"size": "50mi"})) == "50 × 50 mi"
    assert rw.clean_size({"size": "continent"})["width_km"] == 3000.0
    custom = rw.clean_size({"width": 120, "height": 80, "unit": "km"})
    assert rw.size_label(custom) == "120 × 80 km"
    with pytest.raises(rw.RegionWorldError):
        rw.clean_size({"width": 2, "height": 2, "unit": "km"})
    with pytest.raises(rw.RegionWorldError):
        rw.clean_size({"width": 9000, "height": 100, "unit": "km"})
    assert rw.host_tier(rw.clean_size({"size": "50mi"})) == "sketch"
    assert rw.host_tier(rw.clean_size({"size": "continent"})) == "quick"
    room = {"disk_free_bytes": 500 * 1024 ** 3, "disk_total_bytes": 1000 * 1024 ** 3,
            "memory_available_bytes": 32 * 1024 ** 3, "cpus": 18}
    planned = rw.plan(rw.clean_size({"size": "50mi"}), room)
    # The plan's table: 50 miles at 40, 20 and 5 m.
    assert [round(planned["levels"][k]["cell_m"]) for k in rm.LEVEL_ORDER] == [40, 20, 5]
    ultra = planned["levels"]["ultra"]
    assert ultra["estimate"]["fits"] and ultra["total_seconds"] > ultra["estimate"]["seconds"]
    tiny = dict(room, disk_free_bytes=1 * 1024 ** 3)
    refused = rw.plan(rw.clean_size({"size": "50mi"}), tiny)["levels"]["ultra"]["estimate"]
    assert not refused["fits"] and refused["refusal"]["reason"] == "disk"


def test_the_host_brief_carries_the_brief_cues():
    brief = rw.host_brief("a cold coastal kingdom of fjords and pine forest")
    assert brief["thesis"].startswith("a cold coastal")
    assert brief["climate"]["temperature"] == "cold"
    assert brief["geology"]["coasts"] == "fjorded"


# ---------------------------------------------------------------------------
# Create's choices: a region with no words
# ---------------------------------------------------------------------------

WINDOW_CHOICES = ("climate", "wetness", "terrain", "coast", "water")


def _choice_planet():
    """:func:`_planet` with a small island at 10° N, 160° W, rivers along
    the northern continent's 50th parallel and a lake at 62° N, 10° E."""
    fields = _planet()
    rows, cols = fields["land"].shape
    lat = 90.0 - (np.arange(rows) + 0.5) * 180.0 / rows
    lon = -180.0 + (np.arange(cols) + 0.5) * 360.0 / cols
    la, lo = np.meshgrid(lat, lon, indexing="ij")
    island = (np.abs(la - 10.0) < 1.0) & (np.abs(lo + 160.0) < 1.0)
    fields["land"] = np.maximum(fields["land"], island.astype(np.float32))
    fields["elevation"] = np.where(island, 300.0, fields["elevation"]).astype(np.float32)
    # The island is in the rains.
    rainy = np.abs(la - 10.0) < 5.0
    fields["precip_annual"] = np.where(rainy, 1800.0, fields["precip_annual"]).astype(np.float32)
    north = fields["land"] > 0.5
    fields["is_river"] = (north & (np.abs(la - 50.0) < 0.6)).astype(np.float32)
    fields["lake"] = (north & (np.abs(la - 62.0) < 0.6) & (np.abs(lo - 10.0) < 0.6)).astype(np.float32)
    return fields


def test_every_choice_reaches_the_ranking():
    """Each option is weighed by the window search: its asks are among the
    search's penalties and tells the planet's windows apart, and a card
    says whether it meets the chosen option."""
    fields = _choice_planet()
    lat, lon = rw._centres(SIZE_100["width_km"])
    stats = rw.window_stats(fields, lat, lon, SIZE_100["width_km"], SIZE_100["height_km"],
                            rw.window_samples(fields, SIZE_100))
    land = stats["land_share"] >= 0.08
    for key in WINDOW_CHOICES:
        for option in rw.REGION_CHOICES[key]:
            reading = rw.read_aim("", None, {key: option})
            ask = next(a for a in reading["asks"] if a["kind"] == f"choice.{key}")
            weighed = rw.penalties(stats, lat, reading["aim"], reading["latitude_chosen"])
            for kind in ask["kinds"]:
                miss = weighed[kind][1][land]
                assert miss.min() < 0.25 < miss.max(), (key, option, kind)
            rows = rw.search_fields(fields, SIZE_100, reading, count=6)
            assert rows and all(ask["kind"] in row["meets"] for row in rows), (key, option)
            assert rows[0]["score"] > 50, (key, option)


def test_choices_find_the_ground_they_name():
    fields = _choice_planet()

    def best(**choices):
        return rw.search_fields(fields, SIZE_100, rw.read_aim("", None, choices), count=6)[0]

    assert best(climate="cold")["temperature_c"] < 3.0
    assert best(climate="tropical")["lat"] < 23.5
    assert best(climate="arid")["precipitation_mm"] < 400
    assert best(terrain="mountains")["highest_m"] > 2000
    assert best(coast="inland")["land_share"] > 0.99
    island = best(coast="island")
    assert abs(island["lat"] - 10.0) < 3 and abs(island["lon"] + 160.0) < 3, island
    assert best(water="lakes")["meets"]["choice.water"]
    assert best(water="rivers")["river"]
    both = best(climate="cold", coast="coastal")
    assert both["meets"]["choice.climate"] and both["meets"]["choice.coast"] and both["coast"]


def test_a_choice_wins_over_the_words_and_steers_the_host_planet():
    reading = rw.read_aim("a warm land far from the sea", None,
                          {"climate": "cold", "coast": "coastal"})
    assert reading["aim"]["temperature"] == "cold" and reading["aim"]["coast"] == "coast"
    # Words the choices left alone still count, and are listed as read.
    reading = rw.read_aim("high mountains", None, {"climate": "cold"})
    assert reading["aim"]["relief"] == "rugged"
    assert [a["kind"] for a in reading["asks"]] == ["choice.climate", "relief", "land"]
    # Fjords are a coast: Inland gives way to them, and their mountains stay.
    reading = rw.read_aim("", None, {"water": "fjords", "coast": "inland"})
    assert reading["aim"]["coast"] == "coast" and reading["aim"]["relief"] == "rugged"
    # A chosen island is a coast of its own fjords.
    assert rw.read_aim("", None, {"water": "fjords", "coast": "island"})["aim"]["coast"] == "island"
    brief = rw.host_brief("a warm land", {"climate": "cold", "terrain": "mountains",
                                          "coast": "archipelago", "wetness": "dry"})
    assert brief["thesis"] == "a warm land"
    assert brief["climate"]["temperature"] == "cold"
    assert brief["climate"]["wetness"] == "arid"
    assert brief["geology"]["mountains"] == "towering"
    assert brief["topology"]["archetype"] == "archipelago"
    assert rw.host_brief("", {"water": "fjords"})["geology"]["coasts"] == "fjorded"
    # Nothing chosen and nothing written is a plain search for good land.
    empty = rw.read_aim("", None, {key: "any" for key in rw.REGION_CHOICES})
    assert empty["aim"] == {} and [a["kind"] for a in empty["asks"]] == ["land"]
    assert empty["words"] == ""


def _asked(key, option):
    return rw._read_words(rw.REGION_CHOICES[key][option][1])[0]


def test_every_contradicting_pair_of_choices_is_noted_with_its_winner():
    """Arid with Wet, Fjords with Inland, a Polar climate in a Tropical band:
    the more specific menu won quietly. Every pair of options that asks one
    kind for things that cannot both be met, found from the cue tables
    themselves, now has a note saying which wins and why; a pair that
    agrees has none, and the note's winner is what the search uses."""
    from itertools import combinations
    options = [(key, option) for key in rw.CHOICE_ORDER for option in rw.REGION_CHOICES[key]]
    noted = 0
    for (k1, o1), (k2, o2) in combinations(options, 2):
        if k1 == k2:
            continue
        a, b = _asked(k1, o1), _asked(k2, o2)
        clash = [kind for kind in a.keys() & b.keys() if not rw.agree(kind, a[kind], b[kind])]
        reading = rw.read_aim("", None, {k1: o1, k2: o2})
        assert sorted(c["kind"] for c in reading["conflicts"]) == sorted(clash), (o1, o2)
        for conflict in reading["conflicts"]:
            noted += 1
            winner = next(key for key in (k1, k2)
                          if rw.CHOICE_GROUPS[key] == conflict["winner"]["group"])
            option = o1 if winner == k1 else o2
            assert reading["aim"][conflict["kind"]] == _asked(winner, option)[conflict["kind"]]
            assert conflict["winner"]["group"] in conflict["text"]
            assert conflict["loser"]["says"] in conflict["text"]
    for band in rw.LATITUDE_BANDS:
        for option in rw.REGION_CHOICES["climate"]:
            asked = _asked("climate", option).get("latitude")
            reading = rw.read_aim("", band, {"climate": option})
            assert bool(reading["conflicts"]) == (asked not in (None, band)), (band, option)
            assert reading["aim"].get("latitude") == band
            noted += len(reading["conflicts"])
    assert noted >= 20
    note = lambda reading: [c["text"] for c in reading["conflicts"]]  # noqa: E731
    assert note(rw.read_aim("", None, {"water": "fjords", "coast": "inland"})) == \
        ["Water: Fjords needs a coast, so Coast: Inland is read as Coastal."]
    assert note(rw.read_aim("", None, {"climate": "arid", "wetness": "wet"})) == \
        ["Wetness: Wet sets the rain, so Climate: Arid does not."]
    assert note(rw.read_aim("", "tropical", {"climate": "polar"})) == \
        ["Latitude band: Tropical (0–23°) sets where the region lies, so Climate: Polar does not."]
    # A choice against the author's own words: Island(s) written, Inland chosen.
    assert note(rw.read_aim("an island kingdom", None, {"coast": "inland"})) == \
        ["Coast: Inland wins over your own words, which ask for an island."]
    # Agreeing asks, and nothing chosen, say nothing.
    assert note(rw.read_aim("", None, {"water": "fjords", "coast": "archipelago"})) == []
    assert note(rw.read_aim("", None, {})) == []
    # Inland, set aside for Fjords, does not reach the host planet either.
    reading = rw.read_aim("", None, {"water": "fjords", "coast": "inland"})
    assert reading["set_aside"] == ["coast"]
    brief = rw.host_brief("", {"water": "fjords", "coast": "inland"})
    assert brief["geology"]["coasts"] == "fjorded"
    assert brief == rw.host_brief("", {"water": "fjords"})


def test_choices_are_checked_kept_and_the_planet_chosen():
    with pytest.raises(rw.RegionWorldError):
        rw.clean_choices({"climate": "boiling"})
    with pytest.raises(rw.RegionWorldError):
        rw.clean_planet({"planet": "gas_giant"})
    assert rw.clean_planet({"planet": "earthlike"}) is None
    assert rw.clean_planet({"planet": "glaciated"}) == "glaciated"
    record = rw.host_record(SIZE_100, "standard", "", "auto",
                            {"climate": "cold", "polity": "republic", "planet": "glaciated",
                             "coast": "any"})
    assert record["choices"] == {"climate": "cold", "polity": "republic", "planet": "glaciated"}
    assert rw.choice_words({"polity": "kingdom", "coast": "coastal", "water": "fjords"}) \
        == "fjords, coastal, kingdom"


# ---------------------------------------------------------------------------
# A built region on a small saved world
# ---------------------------------------------------------------------------

_SMALL_ROOM = {"disk_free_bytes": 500 * 1024 ** 3, "disk_total_bytes": 1000 * 1024 ** 3,
               "memory_available_bytes": 32 * 1024 ** 3, "cpus": 4}


def _small_sizes(setattr):
    """The small world's detail levels, tiles and room, set with ``setattr``."""
    from world import continent_tiles as ct
    from world import continents as cn
    setattr(rm, "DETAIL_LEVELS", {"standard": 200, "high": 400, "ultra": 800})
    setattr(cn, "TILE_CELLS", 48)
    setattr(ct, "TILE_CELLS", 48)
    setattr(rm, "PHYSICS_FLOOR_KM", 3.0)
    setattr(rm, "machine_room", lambda _world_dir=None: _SMALL_ROOM)


def _small_in_child(handle, *args, _inner, **kwargs):
    """Run in the spawned build child (8b114d9c4) with the same small sizes,
    which a patch in the test's own process never reaches."""
    _small_sizes(setattr)
    return _inner(handle, *args, **kwargs)


@pytest.fixture
def small_world(tmp_path, monkeypatch):
    from tests.test_continent_generation import _saved_world
    from world import build_process
    from world import continents as cn
    _small_sizes(monkeypatch.setattr)
    build_init = build_process.BuildTask.__init__

    def small_task(task, function, *args, **kwargs):
        build_init(task, _small_in_child, *args, _inner=function, **kwargs)

    monkeypatch.setattr(build_process.BuildTask, "__init__", small_task)
    cn._ANALYSES.clear()
    world = _saved_world(tmp_path, "world_r2")
    yield tmp_path, world
    cn._ANALYSES.clear()


def _hashes(world):
    """Every file of the world but its manifest, its regions and the pictures
    and courses it keeps drawn (world/render_cache.py: a cache, not the
    world; a region's build keeps the world's river courses there), and the
    geosites cache a region's landform relief reads (world/geosite_specs.py)."""
    from world import render_cache
    from world.geosite_specs import CACHE_DIR as GEOSITE_CACHE
    from world.manifest import manifest_path
    manifest = os.path.relpath(manifest_path(str(world)), world)
    out = {}
    for base, _dirs, files in os.walk(world):
        if os.path.relpath(base, world).split(os.sep)[0] in (rm.CACHE_DIR, render_cache.DIRNAME, GEOSITE_CACHE):
            continue
        for name in files:
            path = os.path.join(base, name)
            relative = os.path.relpath(path, world)
            if relative == manifest:
                continue
            with open(path, "rb") as handle:
                out[relative] = hashlib.sha256(handle.read()).hexdigest()
    return out


def test_a_region_world_is_chosen_built_and_opened(small_world, monkeypatch):
    import time
    from studio_routes.jobs import dispatch_job_route
    from studio_routes.world_actions import dispatch_world_action_route
    from studio_routes.world_read import dispatch_world_read_route
    from world.jobs import JobRegistry, MemoryGate
    from world.manifest import update_manifest
    root, world = small_world
    # Built, it gets its collection card: in this test's own data folder.
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(root.parent))
    update_manifest(str(world), {rw.MANIFEST_KEY: rw.host_record(
        rw.clean_size({"width": 140, "height": 120, "unit": "km"}), "standard",
        "a hilly coast", "auto")})
    before = _hashes(world)

    def act(path, body):
        return dispatch_world_action_route(path, body=body, worlds_root=str(root))

    def get(path, **query):
        return dispatch_world_read_route(path, query={k: [str(v)] for k, v in query.items()},
                                         worlds_root=str(root))

    found = act("/api/worlds/world_r2/region-world/candidates", {"count": 6})
    assert found.status == 200, found.body
    rows = found.body["candidates"]
    # Drawn at the card's pixels from the ground refined in the window.
    assert rows and all(row["preview"].startswith("data:image/jpeg;base64,") for row in rows)
    assert get("/api/worlds/world_r2/region-world").status == 409
    # Until a region is chosen the planet is no world of its own: not in
    # the Library, its search or the storage panel.
    from world import manager
    from world.search_index import build_index
    from world.storage import _library_worlds
    monkeypatch.setattr(manager, "worlds_dir", lambda: str(root))
    assert "world_r2" not in {w["id"] for w in manager.list_worlds()}
    assert "world_r2" not in build_index(str(root))["worlds"]
    assert "world_r2" not in dict(_library_worlds(str(root)))
    chosen = next(row for row in rows if row["land_share"] > 0.2)

    registry = JobRegistry("region-world-test", gate=MemoryGate())
    started = dispatch_job_route("/api/worlds/world_r2/region-world", worlds_root=str(root),
                                 body={"lat": chosen["lat"], "lon": chosen["lon"],
                                       "name": "Kerrow"},
                                 context={"launch": registry.launch})
    assert started.status == 200, started.body
    deadline = time.time() + 300
    while registry.jobs["world_r2"]["status"] in ("running", "queued"):
        assert time.time() < deadline
        time.sleep(0.2)
    assert registry.jobs["world_r2"]["status"] == "completed", registry.jobs["world_r2"]
    home = get("/api/worlds/world_r2/region-world")
    assert home.status == 200 and home.body["label"] == "140 × 120 km"
    rid, level = home.body["region"], home.body["level"]
    summary = rw.library_summary("world_r2", str(world), {rw.MANIFEST_KEY: home.body})
    assert summary["built"] and summary["size"] == "140 × 120 km"
    # The card and the overview describe the region, not the planet: its
    # area, detail, places, realm and divisions, waters and year.
    facts = summary["facts"]
    settled = rp.read(str(world), rid, level)
    assert facts["region"] == rid and facts["level"] == level == "standard"
    assert facts["area_km2"] == pytest.approx(140 * 120)
    assert facts["area_mi2"] == pytest.approx(140 * 120 / 1.609344 ** 2, rel=1e-3)
    assert facts["cell_m"] == pytest.approx(settled["frame"]["cell_km"] * 1000, abs=0.1)
    assert facts["places"] == settled["measured"]["places_by_class"]
    assert facts["places"].get("town") and facts["places"].get("village")
    assert facts["divisions"] == {"count": len(settled["divisions"]), "term": settled["term"]}
    assert isinstance(facts["rivers"], int) and isinstance(facts["lakes"], int)
    assert facts["climate"]["temperature_word"] in {w for _b, w in rw.TEMPERATURE_WORDS}
    assert facts["climate"]["rain_word"] in {w for _b, w in rw.RAIN_WORDS}
    assert math.isfinite(facts["climate"]["temp_c"]) and facts["climate"]["rain_mm"] >= 0
    # Kept beside the region's extent, where a backup carries it.
    picture_path, facts_path = rw.card_paths(str(world), rid)
    assert os.path.isfile(picture_path) and os.path.isfile(facts_path)
    # Drawn at the card's size for a device pixel ratio of 2, not a map tile.
    from PIL import Image
    with Image.open(picture_path) as card:
        assert min(card.size) == rw.CARD_SHORT_PX or max(card.size) == rw.CARD_LONG_PX
        assert card.mode == "RGB"
        # In natural colour, as the build window's last picture showed it.
        from world.region_views import render_picture
        assert rw.CARD_VIEW == "natural_colour"
        with open(picture_path, "rb") as handle:
            assert handle.read() == render_picture(str(world), rid, level, *card.size,
                                                   view="natural_colour")
    from world.storage import classify_path
    assert classify_path(os.path.relpath(picture_path, world)) == "canonical"

    view = get("/api/worlds/world_r2/region-view", region=rid, level=level)
    assert view.status == 200, view.body
    info = view.body
    assert info["frame"]["width"] >= 200 and info["max_level"] >= 1
    assert {row["id"] for row in info["views"]} >= {"relief", "koppen", "bedrock", "temperature"}
    for z in (0, info["max_level"]):
        for name in ("relief", "koppen", "temperature", "bedrock"):
            tile = get("/api/worlds/world_r2/region-tile", region=rid, level=level, view=name,
                       z=z, x=0, y=0)
            assert tile.status == 200 and tile.body[:8] == b"\x89PNG\r\n\x1a\n", (name, z)
    coast = get("/api/worlds/world_r2/region-tile", region=rid, level=level, kind="geography",
                z=0, x=0, y=0)
    assert coast.status == 200
    cell = get("/api/worlds/world_r2/region-cell", region=rid, level=level, fx=0.5, fy=0.5)
    assert cell.status == 200 and cell.body["detail"] in ("simulated", "procedural")
    assert "world_cell" in cell.body and math.isfinite(cell.body["temperature_c"])
    lines = get("/api/worlds/world_r2/region-overlays", region=rid, level=level)
    assert lines.status == 200 and "rivers" in lines.body
    picture = get("/api/worlds/world_r2/region-world/picture")
    assert picture.status == 200 and picture.body[:4] == b"\x89PNG"
    assert get("/api/worlds/world_r2/region-view", region=rid, level="ultra").status == 409
    # What it hands to players is that region, its towns and its map.
    from world import offline_web_map, region_share
    sheet = region_share.home_map(str(world))
    assert sheet.rid == rid and 140 <= sheet.width_km < 200
    towns = rw.home_towns(str(world))
    assert towns and all(sheet.holds(row["lon"], row["lat"]) for row in towns)
    assert {f"regionplaces:{row['id']}" for row in region_share.own_places(str(world))} >= {
        row["link_id"] for row in towns if row["tier"] != "village"}
    # The Climate panel reads the region, on its own map.
    from world import climate_lab, home_climate
    own = home_climate.window(str(world)).built(["precip_annual"])
    measures = climate_lab.climate_measures(str(world))
    assert measures["on_map"] and measures["planet_rain_mm"] == pytest.approx(
        own["precip_annual"].astype(float).mean(), abs=.06)
    assert measures["window"]["planet_rain_mm"] == pytest.approx(measures["planet_rain_mm"], rel=.35)
    # A campaign on the frontier starts off the sheet's edge where it can.
    from world.campaign_starters import REGION_EDGE, _World
    inside = rw.window_test(str(world), margin=REGION_EDGE)
    start = _World(str(world)).frontier()
    assert start["id"] in {row["id"] for row in towns}
    assert inside(start["lat"], start["lon"]) or not any(inside(row["lat"], row["lon"]) for row in towns)
    drawn = sheet.picture("relief", 512, sheet.marks())
    assert drawn.size == sheet.size(512)
    size = offline_web_map.estimate(str(world))
    assert size["max_level"] == region_share.MAX_LEVEL and size["layers"] == len(offline_web_map.LAYERS)
    # The World Bible binds the region's picture and the region's places.
    from world import world_bible
    pictures = list(world_bible._atlas(str(world), None, 6371.0))
    assert len(pictures) == 1 and pictures[0][1][:3] == b"\xff\xd8\xff"
    # Only the manifest, its card's marker and regions/ changed.
    marker = json.loads((world / "collection-card.json").read_text(encoding="utf-8"))
    assert (root.parent / "world-collection" / marker["id"] / "card.json").is_file()
    assert {k: v for k, v in _hashes(world).items() if k != "collection-card.json"} == before
    # Chosen, it is the region world, and listed as one.
    assert "world_r2" in {w["id"] for w in manager.list_worlds()}


def test_left_and_replaced_host_planets_are_cleared_away(tmp_path):
    """A host planet no region was chosen on goes when Create replaces it or
    when it was left for hours; a chosen region world never does."""
    from world.manifest import atomic_write_json, manifest_path
    now = 1_800_000_000
    size = rw.clean_size({"size": "50mi"})

    def world(name, record, age):
        folder = tmp_path / name
        folder.mkdir()
        atomic_write_json(manifest_path(str(folder)), {
            "id": name, "updated_at": now - age, rw.MANIFEST_KEY: record})

    host = rw.host_record(size, "standard", "a coast", "auto")
    chosen = {**host, "stage": "region", "region": "r1"}
    world("fresh", host, 60)
    world("replaced", host, 60)
    world("left", host, rw.ABANDONED_HOST_SECONDS + 60)
    world("region", chosen, rw.ABANDONED_HOST_SECONDS + 60)
    world("planet", None, rw.ABANDONED_HOST_SECONDS + 60)
    removed = rw.discard_hosts(str(tmp_path), replaces="replaced", now=now)
    assert sorted(removed) == ["left", "replaced"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["fresh", "planet", "region"]
    assert rw.unchosen_host({rw.MANIFEST_KEY: host})
    assert not rw.unchosen_host({rw.MANIFEST_KEY: chosen}) and not rw.unchosen_host({})


def _host_world(root, name, *, status="completed", stamp=None):
    """A host planet folder with no region chosen yet."""
    from world.manifest import atomic_write_json, manifest_path
    folder = root / name
    folder.mkdir(parents=True)
    record = rw.host_record(rw.clean_size({"size": "50mi"}), "standard", "a coast", "auto")
    manifest = {"schema_version": 1, "id": name, "seed": 3, "preset": "balanced",
                "project_status": status, rw.MANIFEST_KEY: record}
    if stamp is not None:
        manifest["updated_at"] = stamp
    atomic_write_json(manifest_path(str(folder)), manifest)
    (folder / "payload.bin").write_bytes(b"x" * 1000)
    return folder


def test_the_sweep_ages_unstamped_hosts_keeps_live_ones_and_empties_the_trash(tmp_path):
    """A build cut short before its manifest was stamped ages by its folder;
    a host a job is building now is left alone; a host that reached the Trash
    is deleted from it."""
    now = 1_800_000_000
    old = now - rw.ABANDONED_HOST_SECONDS - 60
    unstamped = _host_world(tmp_path, "unstamped", status="interrupted")
    os.utime(unstamped, (old, old))
    _host_world(tmp_path, "building", status="generating", stamp=old)
    trash = tmp_path / ".trash"
    _host_world(trash, "trashed-1700000000")
    kept = trash / "planet-1700000000"
    kept.mkdir()
    removed = rw.discard_hosts(str(tmp_path), now=now, keep=["building"])
    assert sorted(removed) == ["trashed-1700000000", "unstamped"]
    assert sorted(p.name for p in tmp_path.iterdir()) == [".trash", "building"]
    assert [p.name for p in trash.iterdir()] == ["planet-1700000000"]


def test_a_deleted_or_cancelled_host_planet_never_reaches_the_trash(tmp_path, monkeypatch):
    """Deleting an unchosen host planet removes it outright; any that got to
    the Trash are not listed there."""
    from world import manager, trash
    worlds = tmp_path / "worlds"
    monkeypatch.setattr("world.paths.worlds_root", lambda: worlds)
    _host_world(worlds, "host")
    assert manager.delete_world("host")
    assert not (worlds / "host").exists()
    assert trash.list_trash() == []
    _host_world(worlds / trash.TRASH_DIRNAME, "host-1700000000")
    assert trash.trash_state()["entries"] == []


def test_cancelling_a_host_planet_build_deletes_its_folder(tmp_path, monkeypatch):
    """The cancel the sheet sends (the build dock's own) stops the planet and
    deletes its half-built folder, not moving it to the Trash."""
    from types import SimpleNamespace
    import generate
    from studio_routes.jobs import _atlas_options
    from world import manager
    from world.jobs import GenerationCancelled
    from world.job_runners import GenerationSpec, run_generation
    from world.manifest import load_manifest
    worlds = tmp_path / "worlds"
    worlds.mkdir()
    monkeypatch.setattr("world.paths.worlds_root", lambda: worlds)
    seen = {}

    def build(_cfg, **_kwargs):
        seen["host"] = rw.unchosen_host(load_manifest(str(worlds / "w")))
        raise GenerationCancelled("Stopped")

    monkeypatch.setattr(generate, "build_world", build)
    monkeypatch.setattr(manager, "rebuild_index", lambda: None)
    options, _error = _atlas_options({})
    record = rw.host_record(rw.clean_size({"size": "50mi"}), "standard", "a coast", "auto")
    spec = GenerationSpec(
        world_id="w", out_dir=str(worlds / "w"), seed=5, preset="balanced", atlas=False,
        atlas_options=options, tier="sketch", world_name="", user_overrides={},
        world_brief=None, foundation_history_id="", foundation_path="",
        terrain_bytes=None, terrain_filename="", terrain_source_bytes=None,
        terrain_source_filename="", terrain_preparation=None, nation_brief=None,
        tectonic_intent=None, manifest_extras={rw.MANIFEST_KEY: record})
    ended = {}
    handle = SimpleNamespace(log=lambda *a: None, checkpoint=SimpleNamespace(),
                             update=lambda **_k: None, progress=lambda *a: None,
                             cancel=lambda: None, skip_atlas_requested=lambda: False,
                             cancelled=lambda _e, step, _line: ended.setdefault("step", step))
    run_generation(handle, spec)
    assert seen["host"] is True
    assert not (worlds / "w").exists()
    assert not (worlds / ".trash").exists()
    assert ended["step"] == "Cancelled safely; the unfinished planet was deleted"


def test_a_host_planet_a_crash_cut_short_is_deleted_on_the_next_start(tmp_path):
    """A host planet still saying "generating" with no job building it (a
    quit, a crash, a restart) is deleted, not kept as an interrupted world."""
    import studio
    from unittest.mock import patch
    worlds = tmp_path / "worlds"
    _host_world(worlds, "cut", status="generating", stamp=1_800_000_000)
    with patch("world.paths.worlds_root", lambda: worlds):
        changed = studio._reconcile_interrupted_generations()
    assert changed == [{"world_id": "cut", "status": "deleted"}]
    assert not (worlds / "cut").exists()


def test_owner_region_brief_suggests_matching_options_and_discloses_unread_words():
    brief = "A cold coastal kingdom of fjords and pine forest, with one big river delta in the south"
    reading = rw.read_aim(brief)
    assert reading["suggested_choices"] == {
        "climate": "cold", "terrain": "mountains", "coast": "coastal",
        "water": "fjords", "polity": "kingdom",
    }
    assert reading["aim"]["river"] == "river"
    unread = " ".join(reading["unread_words"])
    assert all(word in unread for word in ("pine forest", "river delta", "south"))
    assert "fjords" not in unread
    selected = rw.read_aim(brief, choices={"water": "delta", "polity": "republic"})
    assert "water" not in selected["suggested_choices"]
    assert "polity" not in selected["suggested_choices"]
    assert "fjords" in selected["unread_words"]
    assert "river delta" not in " ".join(selected["unread_words"])
    assert rw.read_aim("A river delta")["suggested_choices"]["water"] == "delta"
    assert not rw.read_aim("A river delta")["unread_words"]


def test_a_region_worlds_compendium_names_none_of_the_host_realms_outside_it(tmp_path):
    """A region world built from a host with realms outside it lists none of
    them: the overview asked about the water round a far capital and the
    border of two realms neither of which reached the region (QA116S turn 3)."""
    import json as _json
    import os as _os
    from world import region_peoples as rp
    from world import region_worlds as rw
    from world.manifest import ensure_manifest, update_manifest
    world = tmp_path / "w"
    world.mkdir()
    ensure_manifest(str(world), world_id="w", seed=1, name="Host")
    update_manifest(str(world), {rw.MANIFEST_KEY: {
        "stage": "region", "region": "r559eb2f084", "level": "standard", "centre": [10.0, 20.0],
        "size": {"width": 50, "height": 50, "unit": "mi", "width_km": 80.0, "height_km": 80.0}}})
    path = rp.peoples_path(str(world), "r559eb2f084", "standard")
    _os.makedirs(_os.path.dirname(path), exist_ok=True)
    places = [{"id": "rt1", "name": "Khazdum", "class": "capital", "realm": {"id": "crown"},
               "lore": "Khazdum is a town of about 900 people."},
              {"id": "rv2", "name": "Oakmere", "class": "village", "realm": {"id": "C1", "index": 0},
               "lore": "Oakmere is a village. It trades salt with Farport."}]
    with open(path, "w", encoding="utf-8") as handle:
        _json.dump({"name": "Skarnoth", "places": places,
                    "realms": [{"id": "crown", "name": "Kingdom of Karakzad"}],
                    "divisions": [{"name": "Barony of Khazdum", "seat_name": "Khazdum",
                                   "realm": {"id": "C1", "index": 0}}]}, handle)

    def realm(n, name, capital, culture):
        return {"id": f"realm_{n}", "name": name, "capital": capital,
                "culture_id": f"culture_{n}", "culture_name": culture}

    def question(n, realm_name, *related):
        return {"id": f"q{n}", "realm_id": f"realm_{n}", "realm_name": realm_name,
                "question": "?", "related_entities": [f"realm_{n}", *related],
                "canon_status": "author_question"}

    lore = {
        "realms": [realm(1, "Nearholt", "Farport", "Holtfolk"),
                   realm(2, "Meniyah", "Nkai'Brokk", "Meni"),
                   realm(3, "Felakumaat", "Sundar", "Felak")],
        "cultures": [{"id": "culture_1", "name": "Holtfolk", "primary_hearth": "Elsewhere"},
                     {"id": "culture_2", "name": "Meni", "primary_hearth": "Nkai'Brokk"}],
        "author_questions": [
            question(1, "Nearholt", "Farport"),
            question(2, "Meniyah", "Nkai'Brokk"),
            question(3, "Felakumaat", "Sundar", "Meniyah")],
        "story_hooks": [
            {"title": "The claim", "key_location": "Nkai'Brokk", "factions_involved": None,
             "causal_chain": [{"label": "Meniyah"}], "canon_status": "generated_suggestion"},
            {"title": "Salt", "key_location": "Oakmere", "factions_involved": "Nearholt",
             "causal_chain": [{"label": "Oakmere"}], "canon_status": "generated_suggestion"},
            {"title": "Mine", "key_location": "Sundar", "canon_status": "author_canon"}],
        "places_of_power": [{"name": "The Inner Well", "lat": 10.1, "lon": 20.1},
                            {"name": "The Far Spire", "lat": -40.0, "lon": 100.0}],
        "interpretation_alternatives": [{"subject": "Meniyah"}, {"subject": "Nearholt"}],
        "religions": [{"name": "untouched"}],
    }
    # The Compendium's front page picks its realms from the same set.
    assert rw.present_host_realms(str(world)) == {"C1"}
    shown = rw.scoped_lore(str(world), lore)
    outside = ("Meniyah", "Felakumaat", "Nkai'Brokk", "Sundar", "Meni", "The Far Spire")
    for key in rw.SCOPED_LORE_LISTS:
        said = _json.dumps([row for row in shown[key] if row.get("canon_status") != "author_canon"])
        assert not any(name in said for name in outside), (key, said)
    assert [r["name"] for r in shown["realms"]] == ["Nearholt"]
    assert [c["name"] for c in shown["cultures"]] == ["Holtfolk"]
    # Farport is outside, but the region's own lore names it: kept.
    assert [q["id"] for q in shown["author_questions"]] == ["q1"]
    assert [h["title"] for h in shown["story_hooks"]] == ["Salt", "Mine"]
    assert [p["name"] for p in shown["places_of_power"]] == ["The Inner Well"]
    assert [i["subject"] for i in shown["interpretation_alternatives"]] == ["Nearholt"]
    assert shown["religions"] == lore["religions"]
    # A world that is not a region world is shown as it is.
    other = tmp_path / "plain"
    other.mkdir()
    ensure_manifest(str(other), world_id="plain", seed=1, name="Plain")
    assert rw.scoped_lore(str(other), lore) == lore
    assert rw.present_host_realms(str(other)) is None


def test_a_region_worlds_build_time_counts_its_region_not_only_its_planet(tmp_path):
    """The Library said "Built in 48s" of a region world: only the hidden
    planet's build was recorded (QA116S turn 4). The home region's first
    build joins it; a later one is a rebuild; another region is not counted."""
    from world import region_worlds as rw
    from world.build_history import world_builds
    from world.manifest import ensure_manifest, load_manifest, update_manifest
    world = tmp_path / "w"
    world.mkdir()
    ensure_manifest(str(world), world_id="w", seed=1, name="Host")
    update_manifest(str(world), {"builds": [{"seconds": 47.9, "kind": "new", "tier": "sketch",
                                             "finished_at": 1}],
                                 rw.MANIFEST_KEY: {"stage": "region", "region": "r559eb2f084",
                                                   "level": "standard"}})
    assert not rw.record_home_build(str(world), "r000000000a", "standard", 300.0)
    assert rw.record_home_build(str(world), "r559eb2f084", "standard", 212.1)
    rows = world_builds(load_manifest(str(world)))
    assert [(r["kind"], r["tier"], r["seconds"]) for r in rows] == [("new", "standard", 260.0)]
    assert rw.record_home_build(str(world), "r559eb2f084", "high", 90.0)
    rows = world_builds(load_manifest(str(world)))
    assert [(r["kind"], r["seconds"]) for r in rows] == [("whole_rebuild", 90.0), ("new", 260.0)]


def test_a_crowned_region_asks_its_own_questions_and_offers_its_own_hooks(tmp_path):
    """A crowned region is a realm the host never knew, so scoping left its
    overview with no questions and no story hooks (QA116S turn 5). It asks
    its own, from its crown, its lords and its places, as the planet's are
    asked: measured evidence, the answer left to the author."""
    import json as _json
    import os as _os
    from world import region_peoples as rp
    from world import region_worlds as rw
    from world.manifest import ensure_manifest, update_manifest
    world = tmp_path / "w"
    world.mkdir()
    ensure_manifest(str(world), world_id="w", seed=1, name="Host")
    update_manifest(str(world), {rw.MANIFEST_KEY: {
        "stage": "region", "region": "r559eb2f084", "level": "standard", "centre": [10.0, 20.0],
        "size": {"width_km": 80.0, "height_km": 80.0}}})
    path = rp.peoples_path(str(world), "r559eb2f084", "standard")
    _os.makedirs(_os.path.dirname(path), exist_ok=True)
    crown = {"id": "crown", "name": "Kingdom of Karakzad", "crowned": True, "capital": "rt1",
             "ruler": {"name": "Ulda", "title": "Queen"}}
    places = [{"id": "rt1", "name": "Khazdum", "class": "capital", "realm": {"id": "crown"}, "population": 4200,
               "precip_mm": 640, "lat": 10.0, "lon": 20.0, "port": False},
              {"id": "rt2", "name": "Saltreach", "class": "town", "realm": {"id": "crown"}, "population": 1800,
               "port": True, "lat": 10.1, "lon": 20.2},
              {"id": "rc3", "name": "Greywatch", "class": "castle", "realm": {"id": "crown"}, "castellan": "Brann",
               "lat": 9.9, "lon": 19.9}]
    divisions = [{"name": "Barony of Saltreach", "seat": "rt2", "seat_name": "Saltreach", "area_km2": 900.0,
                  "lord": {"name": "Odo", "title": "Baron"}, "realm": {"id": "crown"}}]
    with open(path, "w", encoding="utf-8") as handle:
        _json.dump({"name": "Skarnoth", "places": places, "realms": [crown], "divisions": divisions,
                    "measured": {"harbours": 1, "crossings": {"bridge": 3, "ford": 2, "ferry": 0}}}, handle)
    lore = {"realms": [{"id": "realm_2", "name": "Meniyah", "capital": "Nkai'Brokk"}],
            "author_questions": [{"id": "q2", "realm_id": "realm_2", "realm_name": "Meniyah", "question": "?",
                                  "related_entities": ["realm_2"], "canon_status": "author_question"}],
            "story_hooks": [{"title": "The claim", "key_location": "Nkai'Brokk",
                             "causal_chain": [{"label": "Meniyah"}], "canon_status": "generated_suggestion"}]}
    shown = rw.scoped_lore(str(world), lore)
    questions = shown["author_questions"]
    assert [q["id"].rsplit("_", 1)[1] for q in questions] == ["water", "obligation", "harbour", "crossings", "castle"]
    assert all(q["realm_name"] == "Kingdom of Karakzad" and q["canon_status"] == "author_question"
               and q["measured_evidence"] and q["map_focus"]["name"] for q in questions)
    assert "Baron Odo of Barony of Saltreach" in questions[1]["question"]
    hooks = shown["story_hooks"]
    assert [h["title"] for h in hooks] == ["The claim on Khazdum", "The lord of Saltreach", "Ships at Saltreach"]
    assert all(h["canon_status"] == "generated_suggestion" and h["causal_chain"] for h in hooks)
    text = _json.dumps(shown)
    assert "Meniyah" not in text and "Nkai'Brokk" not in text
    # A question the author wrote stays, ahead of the region's own.
    lore["author_questions"].append({"id": "mine", "question": "Mine?", "canon_status": "author_canon"})
    assert [q["id"] for q in rw.scoped_lore(str(world), lore)["author_questions"]][:1] == ["mine"]


def test_a_places_picture_beside_a_pole_shows_the_planets_own_ground():
    """The refinement holds 90 degrees of longitude; a picture beside a pole
    runs round more. The rest was the window's edge cells drawn on: rings
    and a hard seam where the planet has other ground."""
    import io
    from PIL import Image
    from world.config import PlanetConfig
    fields = _planet()
    rows, cols = fields["land"].shape
    lat = 90.0 - (np.arange(rows) + 0.5) * 180.0 / rows
    lon = -180.0 + (np.arange(cols) + 0.5) * 360.0 / cols
    la, lo = np.meshgrid(lat, lon, indexing="ij")
    land = (la > 62) & (np.abs(lo) > 100)      # only on the pole's far side
    fields.update(land=land.astype(np.float32),
                  elevation=np.where(land, 400.0, -3000.0).astype(np.float32))
    pixels = 160
    picture = Image.open(io.BytesIO(rw.refined_preview(
        (fields, PlanetConfig()), 72.0, 0.0, 3000.0, 3000.0, pixels=pixels))).convert("RGB")
    rgb = np.asarray(picture, dtype=int)
    t = ((np.arange(pixels) + 0.5) / pixels - 0.5) * rw.preview_context_km(3000.0, 3000.0, 111.0)
    pl, po = rw.inverse_laea(72.0, 0.0, *np.meshgrid(t, -t))
    expected = rw.sample_global(np.where(land, 1.0, -1.0), pl, po) > 0
    assert expected.mean() > 0.05
    shown = rgb[..., 0] > rgb[..., 2]          # greens and browns against the sea's blue
    assert (shown == expected).mean() > 0.96
