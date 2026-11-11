"""The Coast Lab: what the sea did to a world's coasts, and a try of other settings.

The properties this suite defends:

* "what happened" is exact: the coast before the sea shaped it is rebuilt
  from the saved changes cell for cell, and a world that saved no record of
  a step says so instead of guessing;
* a try re-runs the simulation's own wear, bounded, on that earlier ground;
* the cross-section crosses the shore nearest the point asked about;
* nothing the lab reads, draws or tries writes anything beside the world;
* applying a try is the Erosion Lab's accept, a whole rebuild.
"""

import hashlib
import json
import os
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from world.build_stamp import STAMP_FIELD, current_stamp

from world import coast_lab as cl
from world.coastal_erosion import erode
from world.sea_basins import land_mask
from world.sphere import Grid

COLUMNS, ROWS = 360, 180
RADIUS_KM = 6100.0
WORLD_ID = "coast_world"


def _ground():
    longitude = np.linspace(-np.pi, np.pi, COLUMNS, endpoint=False)
    latitude = np.linspace(np.pi / 2, -np.pi / 2, ROWS)
    lon2d, lat2d = np.meshgrid(longitude, latitude)
    # Low, ragged coasts the swell can cut, and one high range it cannot.
    return (900.0 * np.cos(lat2d * 1.7) * np.sin(lon2d * 2.3)
            + 380.0 * np.sin(lat2d * 5.0 + lon2d * 3.5)
            + 160.0 * np.cos(lon2d * 11.0) * np.cos(lat2d * 9.0)
            - 260.0)


def _write_world(directory: Path, *, wear_saved=True, setting=1.2, fjord=False):
    """A world whose wear is the simulation's own, saved as a build saves it."""
    from types import SimpleNamespace

    grid = Grid(COLUMNS, ROWS, RADIUS_KM)
    ground = _ground()
    cfg = SimpleNamespace(coastal_erosion=setting, seed=7)
    tec = SimpleNamespace(btype=np.zeros(ground.shape, dtype=np.int16))
    worn, report = erode(cfg, grid, ground, tec, None) if setting else (ground, {})
    worn = np.asarray(worn, dtype=np.float32)
    wear = (worn.astype(np.float64) - ground).astype(np.float32)
    land = land_mask(grid, worn)
    arrays = {"elevation": worn, "land": land,
              "fjord_density": np.zeros(ground.shape, dtype=np.float32),
              "glacial_erosion_m": np.zeros(ground.shape, dtype=np.float32)}
    if fjord:
        # One shore cell the ice cut 300 m below the sea.
        rows, cols = np.nonzero(land & (worn > 50.0) & (worn < 400.0)
                                & np.roll(~land, 1, axis=1))
        r, c = int(rows[len(rows) // 2]), int(cols[len(cols) // 2])
        arrays["glacial_erosion_m"][r, c] = float(worn[r, c]) + 300.0
        worn[r, c] = -300.0
        land[r, c] = False
        arrays["fjord_density"][r, c] = 1.0
        arrays["fjord_cell"] = np.array([r, c])
    if wear_saved and setting:
        arrays["coastal_wear_m"] = wear
    directory.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(str(directory / "world_data.npz"), **arrays)
    (directory / "world_config.json").write_text(json.dumps({
        "seed": 7, "width": COLUMNS, "height": ROWS, "radius_km": RADIUS_KM,
        "coastal_erosion": setting, "glacial_fjord_depth_m": 600.0,
        STAMP_FIELD: current_stamp()}), encoding="utf-8")
    return ground, land_mask(grid, ground), report


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    directory = tmp_path_factory.mktemp("coast") / WORLD_ID
    ground, land_before, report = _write_world(directory)
    assert report["cells_eroded"] > 20, "the fixture must have coasts the sea cut"
    return {"dir": str(directory), "ground": ground, "land_before": land_before}


def _folder_hashes(directory: str):
    hashes = {}
    for root, _dirs, files in os.walk(directory):
        for name in files:
            path = os.path.join(root, name)
            stat = os.stat(path)
            with open(path, "rb") as handle:
                hashes[os.path.relpath(path, directory)] = (
                    hashlib.sha256(handle.read()).hexdigest(), stat.st_mtime_ns)
    return hashes


# ---------------------------------------------------------------------------
# What happened: exact
# ---------------------------------------------------------------------------

def test_the_coast_before_the_sea_is_rebuilt_exactly_from_the_saved_wear(world):
    saved = cl.load(world["dir"])
    coast = saved.coast
    assert np.array_equal(coast.before_land, world["land_before"])
    # The ground itself, to the float32 the archive keeps.
    assert np.allclose(coast.before, world["ground"], atol=0.05)
    assert saved.exact and saved.sources[0] == {"id": "wear", "state": "saved"}
    summary = cl.summary(world["dir"])
    change = summary["counts"]["change"]
    assert change["cells_cut"] == int((coast.wear < 0).sum()) > 20
    assert summary["counts"]["before"]["land_share"] > summary["counts"]["after"]["land_share"]
    legend = {row["id"]: row["cells"] for row in summary["landforms"]}
    assert legend["platform"] > 0 and set(legend) == set(cl.LANDFORM_IDS)


def test_a_fjord_cut_is_land_again_before_the_ice(tmp_path):
    directory = tmp_path / WORLD_ID
    _write_world(directory, fjord=True)
    with np.load(directory / "world_data.npz") as data:
        r, c = (int(v) for v in data["fjord_cell"])
    coast = cl.load(str(directory)).coast
    assert coast.carved[r, c] and not coast.after_land[r, c]
    assert coast.before_land[r, c] and coast.before[r, c] > 0.0
    assert cl.summary(str(directory))["counts"]["after"]["fjord_cells"] == 1


def test_a_world_that_saved_no_wear_says_so(tmp_path):
    missing = tmp_path / "missing" / WORLD_ID
    _write_world(missing, wear_saved=False)
    sources = {row["id"]: row["state"] for row in cl.summary(str(missing))["sources"]}
    assert sources["wear"] == "missing" and not cl.summary(str(missing))["exact"]
    off = tmp_path / "off" / WORLD_ID
    _write_world(off, setting=0.0)
    summary = cl.summary(str(off))
    assert {row["id"]: row["state"] for row in summary["sources"]}["wear"] == "off"
    before, after = summary["counts"]["before"], summary["counts"]["after"]
    assert before["shoreline_km"] == after["shoreline_km"]


def test_drowned_valleys_are_missing_only_from_worlds_made_before_the_step(tmp_path):
    # The step saves its ground only when it drowned something: a world made
    # since has none to show, one made before cannot say.
    current = tmp_path / "current" / WORLD_ID
    _write_world(current)
    assert {row["id"]: row["state"] for row in cl.summary(str(current))["sources"]}["forms"] == "saved"
    older = tmp_path / "older" / WORLD_ID
    _write_world(older)
    path = older / "world_config.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    saved[STAMP_FIELD] = dict(saved[STAMP_FIELD], generator_epoch=cl.FORMS_EPOCH - 1)
    path.write_text(json.dumps(saved), encoding="utf-8")
    summary = cl.summary(str(older))
    assert {row["id"]: row["state"] for row in summary["sources"]}["forms"] == "missing"
    assert not summary["exact"]


def test_deposition_record_is_missing_only_before_its_step_unless_disabled(tmp_path):
    directory = tmp_path / WORLD_ID
    _write_world(directory)
    path = directory / 'world_config.json'
    cfg = json.loads(path.read_text())
    summary = cl.summary(str(directory))
    assert summary['sources'][-1] == {'id': 'deposits', 'state': 'saved'}
    cfg[STAMP_FIELD]['generator_epoch'] = cl.DEPOSITS_EPOCH - 1
    path.write_text(json.dumps(cfg))
    summary = cl.summary(str(directory))
    assert summary['sources'][-1] == {'id': 'deposits', 'state': 'missing'}
    assert not summary['exact']
    cfg['coastal_deposition'] = 0
    path.write_text(json.dumps(cfg))
    assert cl.summary(str(directory))['sources'][-1] == {'id': 'deposits', 'state': 'off'}


# ---------------------------------------------------------------------------
# Trying other settings: the simulation's own wear, bounded
# ---------------------------------------------------------------------------

def test_a_try_runs_the_simulations_wear_on_the_earlier_ground(world):
    """At the world's own setting on its own grid the try is the build's wear
    again: this fixture saved nothing after the wear, so it is exact."""
    coast = cl.try_coast(world["dir"], {}, 1)
    saved = cl.load(world["dir"]).coast
    assert np.array_equal(coast.after_land, saved.after_land)
    assert np.allclose(coast.after, saved.after, atol=0.05)
    none = cl.try_coast(world["dir"], {"wear": 0}, 1)
    assert np.array_equal(none.after_land, none.before_land)
    harder = cl.try_coast(world["dir"], {"wear": 2.0}, 1)
    assert (harder.wear < 0).sum() > (coast.wear < 0).sum()


def test_a_try_is_bounded(world):
    cleaned = cl.clean_settings({"wear": 9, "fjord_depth": -5, "other": 3},
                                {"wear": 0.6, "fjord_depth": 600.0})
    assert cleaned == {"wear": 2.0, "fjord_depth": 0.0}
    assert cl.clean_settings({"wear": "lots"}, {"wear": 0.6, "fjord_depth": 600.0})["wear"] == 0.6
    assert cl.clean_divisor(8, COLUMNS, ROWS) == cl.default_divisor(COLUMNS)
    assert cl.clean_sea_level(-500) == cl.SEA_LEVEL_MIN_M and cl.clean_sea_level("x") == 0.0
    tried = cl.try_summary(world["dir"], {"wear": 1.0}, 2)
    assert tried["approximate"] and tried["resolution"]["divisor"] == 2
    assert (tried["resolution"]["columns"], tried["resolution"]["rows"]) == (COLUMNS // 2, ROWS // 2)


# ---------------------------------------------------------------------------
# The depth view and the cross-section
# ---------------------------------------------------------------------------

def test_the_depth_view_draws_any_window_at_any_lowstand(world):
    image = cl.depth_image(world["dir"], overlay="change", width=400,
                           window={"west": 170, "south": -40, "span_lon": 60, "span_lat": 30})
    assert image.size == (400, 200) and image.mode == "RGB"
    low = cl.depth_image(world["dir"], overlay="landforms", sea_level=-120, width=200)
    assert low.size == (200, 100)
    with pytest.raises(ValueError):
        cl.depth_image(world["dir"], overlay="glitter")


def test_the_cross_section_crosses_the_shore_nearest_the_point(world):
    coast = cl.load(world["dir"]).coast
    rows, cols = np.nonzero(coast.wear < 0)
    r, c = int(rows[0]), int(cols[0])
    lat, lon = float(coast.grid.lat_deg[r]), float(coast.grid.lon_deg[c])
    section = cl.cross_section(world["dir"], lat, lon)
    assert len(section["distance_km"]) == len(section["before_m"]) == len(section["after_m"])
    assert section["distance_km"][0] == -section["distance_km"][-1]
    assert abs(section["shore"]["lat"] - lat) <= 2.0
    # Inland the ground is the same before and after; the sea took the shore.
    assert section["before_m"][0] == section["after_m"][0]
    assert any(mark["kind"] == "platform" for mark in section["marks"]) \
        or section["shore_moved_km"] > 0
    with pytest.raises(ValueError):
        cl.cross_section(world["dir"], "north", 0)


# ---------------------------------------------------------------------------
# Nothing is written
# ---------------------------------------------------------------------------

def test_reading_drawing_and_trying_write_nothing(tmp_path):
    from studio_routes.world_actions import post_coast_lab_try
    from urllib.parse import parse_qs

    from studio_routes.world_read import dispatch_world_read_route

    directory = tmp_path / WORLD_ID
    _write_world(directory, fjord=True)
    before = _folder_hashes(str(directory))
    coast = cl.summary(str(directory)) and cl.load(str(directory)).coast
    rows, cols = np.nonzero(coast.wear < 0)
    lat, lon = float(coast.grid.lat_deg[rows[0]]), float(coast.grid.lon_deg[cols[0]])
    cl.try_summary(str(directory), {"wear": 2.0, "fjord_depth": 1200}, 1)
    cl.depth_image(str(directory), mode="try", overlay="landforms", settings={"wear": 2.0})
    cl.cross_section(str(directory), lat, lon, mode="try", sea_level=-60)
    post_coast_lab_try(WORLD_ID, str(directory), {"settings": {"wear": 0.3}, "divisor": 2}, {})
    for path in ("coast-lab", "coast-lab/image?overlay=change&width=300",
                 f"coast-lab/section?lat={lat}&lon={lon}&mode=try&wear=1.5"):
        route, _sep, query = path.partition("?")
        response = dispatch_world_read_route(
            f"/api/worlds/{WORLD_ID}/{route}", query=parse_qs(query),
            worlds_root=str(tmp_path))
        assert response.status == 200, (path, getattr(response, "body", None))
    assert _folder_hashes(str(directory)) == before


# ---------------------------------------------------------------------------
# Applying a try
# ---------------------------------------------------------------------------

def test_a_try_is_applied_as_the_erosion_labs_whole_rebuild(tmp_path):
    from studio_routes.jobs import dispatch_job_route

    directory = tmp_path / WORLD_ID
    _write_world(directory, setting=0.6)
    launches = []

    def dispatch(body):
        return dispatch_job_route(
            f"/api/worlds/{WORLD_ID}/coast-lab/apply", body=body,
            worlds_root=str(tmp_path),
            context={"worlds_root": lambda: str(tmp_path),
                     "launch": lambda spec: launches.append(spec) or (
                         {"status": "started", **spec.started_response}, 200)})

    for body in ({"settings": "more"}, {"settings": {}}, {"settings": {"wear": 0.6}},
                 {"settings": {"tides": 2}}):
        assert dispatch(body).status == 400, body
    before = _folder_hashes(str(directory))
    preview = dispatch({"settings": {"wear": 1.0}, "preview": True})
    assert preview.status == 200 and not launches
    assert preview.body["label"] == "Coast: wave wear 0.6 → 1"
    assert "About" in preview.body["estimate"]["text"]
    assert _folder_hashes(str(directory)) == before
    started = dispatch({"settings": {"wear": 1.0, "fjord_depth": 800}})
    assert started.status == 200
    spec = launches[0]
    assert spec.kind == "coast" and spec.cancellable is False
    assert spec.first_step == "Coast: wave wear 0.6 → 1, fjord depth 600 m → 800 m"
    with patch("world.world_update_job_runners.run_erosion_accept") as run:
        spec.runner("handle")
    accepted = run.call_args.args[1]
    assert (accepted.revision_kind, accepted.subject) == ("coast", "coast")
    assert accepted.updated_config["coastal_erosion"] == 1.0
    assert accepted.updated_config["glacial_fjord_depth_m"] == 800.0
    # The recipe is untouched until the worker runs.
    saved = json.loads((directory / "world_config.json").read_text(encoding="utf-8"))
    assert saved["coastal_erosion"] == 0.6


def test_a_disc_worlds_try_runs_on_the_discs_own_map(tmp_path, monkeypatch):
    """On a disc world a try wears the coast of the disc's own map, on a
    globe grid as fine as that map (whole multiples of the world's), inside
    the rim: at the world's own settings it gives back about the map's own
    coast, and a stronger sea takes more of it. A globe has no such try."""
    import math
    from world import disc_worlds as dw
    from world.region_worlds import inverse_laea

    directory = tmp_path / WORLD_ID
    _write_world(directory, setting=0.6)
    with np.load(directory / "world_data.npz") as data:
        globe = np.asarray(data["elevation"], dtype=np.float64)
    assert cl.disc_try_counts(str(directory)) is None
    rim_deg = 40.0
    disc = {"rim_deg": rim_deg, "globe_radius_km": RADIUS_KM,
            "rim_km": 2.0 * RADIUS_KM * math.sin(math.radians(rim_deg) / 2.0)}
    cell_km = 20.0
    side = int(math.ceil(2.1 * disc["rim_km"] / cell_km))
    x = -side * cell_km / 2 + (np.arange(side) + 0.5) * cell_km
    y = side * cell_km / 2 - (np.arange(side) + 0.5) * cell_km
    gx, gy = np.meshgrid(x, y)
    lat, lon = inverse_laea(90.0, 0.0, gx, gy, RADIUS_KM)
    # The map's ground: its globe's, read between the globe's cells.
    import cv2
    rows = ((90.0 - lat) / 180.0 * ROWS - 0.5).astype(np.float32)
    cols = (((lon + 180.0) % 360.0) / 360.0 * COLUMNS - 0.5).astype(np.float32)
    ground = cv2.remap(globe.astype(np.float32), cols, rows, cv2.INTER_LINEAR,
                       borderMode=cv2.BORDER_WRAP).astype(np.float64)
    inside = np.hypot(gx, gy) <= disc["rim_km"]
    plane = {"fields": {"elevation": ground, "land": ground > 0.0}, "cell_km": cell_km,
             "x_km": x, "y_km": y, "inside": inside, "region": "r1", "level": "standard",
             "disc": disc}
    monkeypatch.setattr(dw, "disc_map", lambda world_dir, names: plane)
    monkeypatch.setattr(dw, "disc_of", lambda world_dir: disc)
    cl._CACHE.clear()
    cl._DISC_HELD.clear()
    tried = cl.disc_try_counts(str(directory))
    # 106 km globe cells, a 20 km map: four times finer, at most 1440 across.
    assert (tried["columns"], tried["rows"]) == (4 * COLUMNS, 4 * ROWS)
    assert tried["km_per_cell"] == pytest.approx(math.pi * RADIUS_KM / (4 * ROWS), abs=0.1)
    # Measured on the map's own cells, as the map as built is, so the two
    # columns read side by side.
    as_built = cl.disc_counts(str(directory))["counts"]
    assert tried["map_km_per_cell"] == cell_km
    assert tried["counts"]["land_share"] == pytest.approx(as_built["land_share"], abs=0.01)
    assert tried["before"]["land_share"] >= tried["counts"]["land_share"]
    harder = cl.disc_try_counts(str(directory), {"wear": 2.0})
    assert harder["counts"]["land_share"] < tried["counts"]["land_share"]
    assert harder["counts"]["shoreline_km"] != tried["counts"]["shoreline_km"]
    summary = cl.try_summary(str(directory), {"wear": 2.0})
    assert summary["disc_map"] == harder
    # The depth view of a try draws the disc's own ground.
    coast, _saved = cl.view_coast(str(directory), "try", {"wear": 2.0})
    assert coast.grid.w == 4 * COLUMNS
    cl._CACHE.clear()
    cl._DISC_HELD.clear()
