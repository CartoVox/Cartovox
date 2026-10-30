"""Region worlds (docs/region-worlds.md, R2): the window search picks a place
that matches the brief's latitude and coast, the plan is honest before a
world exists, and a built region opens as a map with tiles and readings."""

from __future__ import annotations

import hashlib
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
# A built region on a small saved world
# ---------------------------------------------------------------------------

@pytest.fixture
def small_world(tmp_path, monkeypatch):
    from tests.test_continent_generation import _saved_world
    from world import continent_tiles as ct
    from world import continents as cn
    monkeypatch.setattr(rm, "DETAIL_LEVELS", {"standard": 200, "high": 400, "ultra": 800})
    monkeypatch.setattr(cn, "TILE_CELLS", 48)
    monkeypatch.setattr(ct, "TILE_CELLS", 48)
    monkeypatch.setattr(rm, "PHYSICS_FLOOR_KM", 3.0)
    room = {"disk_free_bytes": 500 * 1024 ** 3, "disk_total_bytes": 1000 * 1024 ** 3,
            "memory_available_bytes": 32 * 1024 ** 3, "cpus": 4}
    monkeypatch.setattr(rm, "machine_room", lambda _world_dir=None: room)
    cn._ANALYSES.clear()
    world = _saved_world(tmp_path, "world_r2")
    yield tmp_path, world
    cn._ANALYSES.clear()


def _hashes(world):
    """Every file of the world but its manifest and its regions."""
    from world.manifest import manifest_path
    manifest = os.path.relpath(manifest_path(str(world)), world)
    out = {}
    for base, _dirs, files in os.walk(world):
        if os.path.relpath(base, world).split(os.sep)[0] == rm.CACHE_DIR:
            continue
        for name in files:
            path = os.path.join(base, name)
            relative = os.path.relpath(path, world)
            if relative == manifest:
                continue
            with open(path, "rb") as handle:
                out[relative] = hashlib.sha256(handle.read()).hexdigest()
    return out


def test_a_region_world_is_chosen_built_and_opened(small_world):
    import time
    from studio_routes.jobs import dispatch_job_route
    from studio_routes.world_actions import dispatch_world_action_route
    from studio_routes.world_read import dispatch_world_read_route
    from world.jobs import JobRegistry, MemoryGate
    from world.manifest import update_manifest
    root, world = small_world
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
    assert rows and rows[0]["preview"].startswith("data:image/png;base64,")
    assert get("/api/worlds/world_r2/region-world").status == 409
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
    # Only the manifest and regions/ changed.
    assert _hashes(world) == before
