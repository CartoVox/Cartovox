"""Doughnut planets built whole (world/flat_world.py on a ``TorusGrid``):
each workshop preset builds at Sketch with no NaN and its water runs
across both seams, and the readers a world opens with read the doughnut
(docs/design/torus-worlds.md)."""

import dataclasses
import json
import math
import os

import numpy as np
import pytest

from world import torus_world


SEED = 7


def _build(out, preset):
    from world import flat_world
    from world.composition import compose
    from world.generation_quality import enforce_studio_quality
    settings = torus_world.settings(torus_world.PRESETS[preset])
    cfg = compose(None, None, settings, preset="balanced")["config"]
    cfg, _ = enforce_studio_quality(dataclasses.replace(cfg, seed=SEED, out_dir=str(out)), tier="sketch")
    flat_world.build(cfg, log_callback=lambda *_: None)
    return str(out)


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    return {name: _build(tmp_path_factory.mktemp(name), name) for name in torus_world.PRESETS}


def _crossings(down, mask):
    """Flows from ``mask``'s cells that cross the east-west seam and the
    north-south seam (the inner equator)."""
    h, w = mask.shape
    rows, cols = np.nonzero(mask)
    to = down[rows, cols]
    keep = to >= 0
    to_rows, to_cols = np.divmod(to[keep], w)
    return (int((np.abs(to_cols - cols[keep]) > w // 2).sum()),
            int((np.abs(to_rows - rows[keep]) > h // 2).sum()))


@pytest.mark.parametrize("preset", list(torus_world.PRESETS))
def test_every_preset_builds_finite_with_water_across_the_seams(worlds, preset):
    world_dir = worlds[preset]
    with np.load(os.path.join(world_dir, "flat_world.npz"), allow_pickle=False) as data:
        fields = {name: data[name] for name in data.files}
    unfinite = [name for name, value in fields.items() if value.dtype.kind == "f" and not np.isfinite(value).all()]
    assert not unfinite
    land, river, down = fields["land"], fields["river"], fields["downstream"]
    assert river.any()
    rivers_u, _rivers_v = _crossings(down, river)
    flows_u, flows_v = _crossings(down, land)
    if land[:, [0, -1]].any(axis=0).all():
        # Land on both sides of the seam round the hole: water crosses it.
        assert rivers_u > 0 and flows_u > 0
    else:
        # This seed left the seam at sea (the inner sea's ring at seed 7).
        assert preset == "inner_sea"
    inner_land = float(land[[0, -1]].mean())
    if preset == "inner_sea":
        # Its sea runs right round the inner equator: nothing to cross it.
        assert inner_land < 0.1
    else:
        assert flows_v > 0
    if preset == "thin":
        # A thin ring's inner equator is as warm and wet as its outer one:
        # its rivers run across the inner equator too.
        assert _crossings(down, river)[1] > 0


def test_the_saved_world_reads_as_a_doughnut(worlds):
    from world import flat_almanac, flat_library
    from world.flythrough import flat_payload
    world_dir = worlds["thin"]
    facts = flat_library.summary(world_dir)["torus"]
    assert facts["aspect"] == pytest.approx(8.0)
    assert os.path.isfile(os.path.join(world_dir, "maps", "torus.png"))

    card = flat_library.record(world_dir)
    assert card["torus"]["spin_hours"] == pytest.approx(card["day_hours"])

    outer = flat_library.cell(world_dir, 0.5, 10.0)
    inner = flat_library.cell(world_dir, 89.5, 10.0)
    assert outer["torus"]["side"] == "outer" and inner["torus"]["side"] == "inner"
    assert inner["torus"]["cell_east_km"] < outer["torus"]["cell_east_km"]
    assert outer["surface"]["ring_gravity_ms2"] == outer["torus"]["gravity_ms2"]

    crs = flat_library.geojson(world_dir)["coordinate_system"]
    assert crs["edge"] == "torus" and None not in crs["wrap_period_km"]
    assert crs["torus"]["major_radius_km"] == pytest.approx(6366.0)
    # The tube's level section rides with the coordinates.
    section = crs["torus"]["tube_section"]
    assert not section["round"] and len(section["polar"]) > 1
    assert section["perimeter_km"] == pytest.approx(crs["torus"]["period_v_km"], rel=0.02)
    assert facts["tube"]["wide_by"] > 1.0 and facts["tube"]["sideways_ms2"] < 1e-3

    from studio_routes.flat_worlds import FLAT_ANSWERS, _svg
    assert FLAT_ANSWERS[("world_exports", "export/vector-map/svg")] is _svg
    sheet = flat_library.svg(world_dir)
    assert sheet.startswith("<svg") or sheet.startswith("<?xml")
    assert "Inner equator" in sheet and "North pole of the tube" in sheet

    year = flat_almanac.almanac(world_dir, 89.5, 10.0)
    assert year["torus"]["side"] == "inner"
    assert max(row.get("shadow_hours") or 0 for row in year["rows"]) > 0

    import struct
    body = flat_payload(world_dir, 257)
    length = struct.unpack("<I", body[4:8])[0]
    header = json.loads(body[8:8 + length].decode("utf-8"))
    assert header["scope"] == "torus" and header["torus"]["major_m"] == pytest.approx(6366e3)


def test_the_inspector_reads_the_row_gravity(worlds):
    from world.cell_inspector import _ring_gravity
    from world.config import load_saved_config
    world_dir = worlds["earthlike"]
    rows = 181
    outer = _ring_gravity(world_dir, 0.0, rows // 2, rows)
    config = json.load(open(os.path.join(world_dir, "world_config.json"), encoding="utf-8"))
    cfg, _ = load_saved_config(config)
    # The pole of an egg-shaped tube is where its ground faces the axis
    # (torus_shape.TubeShape.pole_v), not a quarter of the way round.
    pole_v = torus_world.tube_of(cfg).pole_v
    pole = _ring_gravity(world_dir, 0.0, round((0.5 - pole_v / (2.0 * math.pi)) * rows - 0.5), rows)
    facts = torus_world.properties(cfg)
    assert outer == pytest.approx(facts["gravity"]["outer"], rel=0.01)
    assert pole == pytest.approx(facts["gravity"]["poles"], rel=0.02)


@pytest.mark.parametrize("preset", list(torus_world.PRESETS))
def test_the_weather_year_counts_the_doughnuts_own_ground(worlds, preset):
    """A row of a doughnut is as wide as its ring there, not as a globe's
    latitude: read as latitudes its cells shrank to nothing where it spins
    hardest, and a year of weather there could not be drawn at all."""
    from world.weather_events import weather_events
    from world.weather_extremes import _cell_area
    from world.weather_year import load_year
    year = load_year(worlds[preset])
    major, minor = year.sheet.torus
    area = _cell_area(year)
    assert area.min() > 0.0
    assert area.sum() == pytest.approx(year.sheet.cell_km2(1, 1), rel=0.01)
    assert area[year.shape[0] // 2, 0] > area[0, 0]      # wider outside than round the hole
    events = weather_events(worlds[preset])
    # A doughnut has no pole for a winter vortex to stand over.
    assert not [row for row in events["extremes"]["events"] if row["kind"] == "vortex_weakening"]


def test_a_flat_worlds_own_page_states_only_what_it_has(worlds):
    """It read as a planet with its figures missing: "None — None",
    "— m/s²", "—° — mild seasons", and Earth's moon with its eclipses."""
    from world.gazetteer import build_gazetteer_entry
    page = build_gazetteer_entry(next(iter(worlds.values())), "world:world")
    facts = {row["label"]: str(row["value"]) for part in page["sections"][:2] for row in part["facts"]}
    assert facts["Kind of world"] == "Doughnut planet" and " × " in facts["Size"]
    assert not {"Gravity", "Tilt", "Ice", "The moon", "Eclipses", "Sun at noon"} & set(facts)
    assert not [value for value in facts.values() if "None" in value or value.startswith("—") or "— " in value]


def test_a_flat_worlds_weather_is_dated_from_its_suns_turn(worlds):
    """Its weather's midwinter was dated a globe's three quarters into the
    year, where its almanac and its calendar begin the year with it."""
    from world.weather_events import DayClock
    from world.weather_year import load_year, step_date
    year = load_year(next(iter(worlds.values())))
    assert year.calendar["marks"][0]["id"] == "north_midwinter"
    first = step_date(year, 0, 12)
    assert first["day_of_year"] == year.calendar["marks"][0]["day_of_year"] == 0.0
    assert first["solved_seasons"][0] == "midwinter"
    quarter = year.orbit["year_length_days"] / 4.0
    assert step_date(year, 3, 12)["day_of_year"] == pytest.approx(quarter, abs=0.01)
    assert DayClock(year).phase_for_day(quarter) == pytest.approx(0.25, abs=1e-3)


def test_a_flat_worlds_windward_slopes_are_read_on_its_own_cells():
    """The rows of a sheet do not narrow towards a pole."""
    from world.planar_grid import Sheet
    from world.year_diagnostics import gradient
    height = np.tile(np.arange(40.0) * 100.0, (20, 1))
    east, _north = gradient(height, 1000.0, Sheet(4000.0, 2000.0))
    assert np.allclose(east[:, 1:-1], east[10, 10])
    assert east[10, 10] == pytest.approx(100.0 / 100_000.0)
