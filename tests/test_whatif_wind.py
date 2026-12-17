"""A what-if prevailing wind on a region world (world/whatif_wind.py, TP-7).

The author types a wind ("SE", "135") and a speed for a region world's
region; the climate lays it on the seasons' winds inside the region and a
ring round it, and nowhere else. The proof the board asks for: the rain
shadow flips across a ridge when the wind reverses. And neutrality: a world
that never sets one keeps its config, keys, names and climate exactly.
"""

from __future__ import annotations

import dataclasses
import json
import math
import shutil
import subprocess
import textwrap
from pathlib import Path

import numpy as np
import pytest

from world import whatif_wind as ww
from world.config import CONFIG, OPTIONAL_SAVED_DEFAULTS, load_saved_config, omit_unused_ring_choices
from world.sphere import Grid

REGION = {"centre": [35.0, 0.0], "size": {"width_km": 1500.0, "height_km": 1500.0}}
WEB = Path(__file__).resolve().parents[1] / "web"
NODE = shutil.which("node")


# ---------------------------------------------------------------------------
# What the author types
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("typed, degrees", [
    ("SE", 135.0), ("se", 135.0), ("south-east", 135.0), ("South East", 135.0),
    ("southeast", 135.0), ("from the west", 270.0), ("NNW", 337.5), ("135", 135.0),
    ("135°", 135.0), ("22.5 degrees", 22.5), (360, 0.0), ("westerlies", 270.0),
])
def test_a_direction_is_a_compass_point_words_or_a_bearing(typed, degrees):
    assert ww.parse_direction(typed) == pytest.approx(degrees)


@pytest.mark.parametrize("typed", ["", "up", "400", "-10", True, "SEE"])
def test_a_direction_that_is_none_of_them_is_refused(typed):
    with pytest.raises(ww.WhatIfWindError):
        ww.parse_direction(typed)


def test_speed_is_held_to_a_wind_that_can_blow_all_season():
    assert ww.clean_speed(None) == ww.DEFAULT_SPEED_MS
    assert ww.clean_speed("12.5") == 12.5
    for bad in ("0.5", "25", "fast", "nan"):
        with pytest.raises(ww.WhatIfWindError):
            ww.clean_speed(bad)


def test_a_wind_blows_away_from_where_it_comes_from():
    u, v = ww.vector(270.0, 10.0)  # a westerly blows east
    assert u == pytest.approx(10.0) and v == pytest.approx(0.0, abs=1e-9)
    u, v = ww.vector(180.0, 5.0)   # a southerly blows north
    assert v == pytest.approx(5.0) and u == pytest.approx(0.0, abs=1e-9)
    assert ww.compass(135.0) == "SE" and ww.compass(350.0) == "N"


# ---------------------------------------------------------------------------
# Unset, it is nowhere
# ---------------------------------------------------------------------------

def test_an_unset_wind_is_left_out_of_every_saved_config():
    assert OPTIONAL_SAVED_DEFAULTS["region_wind"] == ()
    record = omit_unused_ring_choices(dataclasses.asdict(CONFIG))
    assert "region_wind" not in record
    loaded, _report = load_saved_config(record)
    assert loaded.region_wind == ()


def test_a_set_wind_survives_its_config_file():
    value = ww.setting(135.0, 9.0, REGION)
    record = json.loads(json.dumps(omit_unused_ring_choices(
        dataclasses.asdict(dataclasses.replace(CONFIG, region_wind=value)))))
    loaded, _report = load_saved_config(record)
    assert loaded.region_wind == value
    with pytest.raises(ValueError):
        ww.normalise([1, 2, 3])
    with pytest.raises(ValueError):
        ww.normalise([135.0, 99.0, 35.0, 0.0, 10.0, 10.0])


def test_the_wind_is_keyed_with_the_climate_and_only_when_set(tmp_path):
    from world import stage_checkpoint as checkpoint
    from tests.test_stage_checkpoint_terrain import _ctx
    base = checkpoint.terrain_inputs(_ctx(tmp_path))
    assert "region_wind" not in checkpoint._climate_config(CONFIG)
    windy = dataclasses.replace(CONFIG, region_wind=ww.setting(135.0, 9.0, REGION))
    moved = checkpoint.terrain_inputs(_ctx(tmp_path, windy))
    assert moved["config"] == base["config"]
    assert moved["climate"] != base["climate"]
    assert checkpoint.would_resume_climate.__doc__  # the climate-only rebuild path answers it


def test_a_world_without_one_keeps_its_name():
    from world.creation_names import recipe_key
    assert recipe_key(CONFIG) == recipe_key(dataclasses.replace(CONFIG, region_wind=()))


# ---------------------------------------------------------------------------
# On the planet's grid
# ---------------------------------------------------------------------------

def _grid(h=96):
    return Grid(2 * h, h, CONFIG.radius_km)


def test_the_wind_holds_inside_the_region_and_fades_across_its_ring():
    g = _grid()
    w = ww.weight(g, ww.setting(270.0, 10.0, REGION))
    lat, lon = g.lat2d_deg, g.lon2d_deg
    centre = np.unravel_index(np.argmin((lat - 35) ** 2 + lon ** 2), w.shape)
    assert w[centre] == pytest.approx(1.0)
    assert w.max() <= 1.0 and w.min() >= 0.0
    # Nothing past the ring, and nothing on the far side of the planet.
    far = np.abs(((lon + 180) % 360) - 180) > 40
    assert not w[far].any()
    assert not w[lat < -20].any()
    # The fade runs outward without steps back.
    row = w[centre[0]]
    east = row[centre[1]:centre[1] + 20]
    assert np.all(np.diff(east) <= 1e-12)


def test_a_region_smaller_than_a_cell_is_still_held():
    g = _grid(48)  # 417 km cells
    small = {"centre": [35.0, 0.0], "size": {"width_km": 80.0, "height_km": 80.0}}
    w = ww.weight(g, ww.setting(90.0, 7.0, small))
    assert w.max() > 0.5
    cell_km = math.pi * g.radius_km / g.h
    assert (w > 0).sum() >= 4 and cell_km * ww.TAPER_MIN_CELLS > ww.TAPER_KM


def test_laying_the_wind_touches_only_the_ring():
    g = _grid(48)
    held = ww.climate_wind(g, dataclasses.replace(CONFIG, region_wind=ww.setting(90.0, 8.0, REGION)))
    rng = np.random.default_rng(3)
    su, sv = rng.normal(size=(2,) + g.lat2d_deg.shape)
    ratio = np.full(su.shape, 0.7)
    lu, lv, cu, cv = ww.lay(su, sv, su / ratio, sv / ratio, held, ratio)
    outside = held[0] == 0
    assert np.array_equal(lu[outside], su[outside]) and np.array_equal(lv[outside], sv[outside])
    inside = held[0] == 1
    assert np.allclose(lu[inside], -8.0) and np.allclose(lv[inside], 0.0, atol=1e-9)
    assert np.allclose(cu[inside], -8.0 / 0.7)
    assert ww.climate_wind(g, CONFIG) is None


# ---------------------------------------------------------------------------
# The proof: a ridge's rain shadow flips with the wind
# ---------------------------------------------------------------------------

def _ridge_world(h=96):
    g = _grid(h)
    lat, lon = g.lat2d_deg, g.lon2d_deg
    land = (np.abs(lat - 35) < 25) & (np.abs(lon) < 60)
    ridge = 3000.0 * np.exp(-(lon / 3.0) ** 2) * (np.abs(lat - 35) < 15)
    elevation = np.where(land, 200.0 + ridge, -3000.0)
    west = land & (lon > -9) & (lon < -2) & (np.abs(lat - 35) < 8)
    east = land & (lon > 2) & (lon < 9) & (np.abs(lat - 35) < 8)
    cfg = dataclasses.replace(CONFIG, width=2 * h, height=h, moisture_iterations=120,
                              current_iterations=150)
    return g, cfg, elevation, land, west, east


def test_the_rain_shadow_flips_across_a_ridge_when_the_wind_reverses():
    from world.climate import Climate
    g, cfg, elevation, land, west, east = _ridge_world()
    rain, winds = {}, {}
    for name, value in (("own", ()), ("westerly", (270.0, 10.0, 35.0, 0.0, 1500.0, 1500.0)),
                        ("easterly", (90.0, 10.0, 35.0, 0.0, 1500.0, 1500.0))):
        solved = Climate(g, dataclasses.replace(cfg, region_wind=value), elevation, land).run()
        rain[name] = np.asarray(solved.precip_annual, dtype=float)
        winds[name] = np.asarray(solved.seasons["midsummer"]["wind_u"], dtype=float)
    shadow = {name: rain[name][west].mean() / rain[name][east].mean() for name in rain}
    # Windward wetter than lee, each way, and well past what the planet's
    # own winds make of the ridge.
    assert shadow["westerly"] > 2.0 * shadow["own"]
    assert shadow["easterly"] < 0.5
    assert shadow["westerly"] > 1.0 / shadow["easterly"] / 2.0
    # The typed wind blows there; the planet's own blows past the ring.
    w = ww.weight(g, (270.0, 10.0, 35.0, 0.0, 1500.0, 1500.0))
    assert winds["westerly"][w == 1].mean() == pytest.approx(10.0)
    assert np.array_equal(winds["westerly"][w == 0], winds["own"][w == 0])


def test_an_unset_wind_solves_the_climate_it_always_did():
    from world.climate import Climate
    g, cfg, elevation, land, _w, _e = _ridge_world(48)
    a = Climate(g, cfg, elevation, land).run()
    b = Climate(g, dataclasses.replace(cfg, region_wind=()), elevation, land).run()
    assert np.array_equal(a.precip_annual, b.precip_annual)
    assert np.array_equal(a.seasons["spring"]["wind_v"], b.seasons["spring"]["wind_v"])


# ---------------------------------------------------------------------------
# Only on a region world
# ---------------------------------------------------------------------------

def _world(tmp_path, record=None, shape="globe"):
    from world.manifest import atomic_write_json, manifest_path
    atomic_write_json(manifest_path(str(tmp_path)),
                      {"id": "w", **({"region_world": record} if record else {})})
    atomic_write_json(str(tmp_path / "world_config.json"), {"world_shape": shape})
    return str(tmp_path)


def test_a_world_that_is_not_a_region_world_has_no_what_if_wind(tmp_path):
    with pytest.raises(ww.WhatIfWindError):
        ww.region_record(_world(tmp_path))
    unchosen = {"stage": "candidates"}
    with pytest.raises(ww.WhatIfWindError):
        ww.region_record(_world(tmp_path, unchosen))


def test_a_region_of_a_disc_or_a_flat_world_has_none_either(tmp_path):
    record = {"stage": "region", "region": "r1", "level": "standard", "centre": [10.0, 20.0],
              "size": {"width_km": 100.0, "height_km": 100.0}}
    assert ww.region_record(_world(tmp_path, record))["region"] == "r1"
    with pytest.raises(ww.WhatIfWindError):
        ww.region_record(_world(tmp_path, {**record, "disc": {"rim_km": 900}}))
    with pytest.raises(ww.WhatIfWindError):
        ww.region_record(_world(tmp_path, record, shape="flat"))


def test_the_route_refuses_an_unknown_action_and_a_plain_world(tmp_path):
    from studio_routes.jobs import post_region_wind
    response = post_region_wind("w", _world(tmp_path), {"action": "erase"}, None)
    assert response.status == 400
    response = post_region_wind("w", _world(tmp_path), {"action": "preview", "direction": "SE"}, None)
    assert response.status == 400
    body = json.loads(response.body) if isinstance(response.body, (bytes, str)) else response.body
    assert "region" in str(body.get("error", "")).lower()


def test_undo_with_nothing_to_undo_is_refused(tmp_path):
    from studio_routes.jobs import post_region_wind
    record = {"stage": "region", "region": "r1", "level": "standard", "centre": [10.0, 20.0],
              "size": {"width_km": 100.0, "height_km": 100.0}}
    response = post_region_wind("w", _world(tmp_path, record), {"action": "undo"}, None)
    assert response.status == 400


# ---------------------------------------------------------------------------
# The panel's words
# ---------------------------------------------------------------------------

@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_panel_says_the_preview_as_rows_and_the_wind_in_words():
    module = (WEB / "region-wind.js").as_posix()
    source = textwrap.dedent(f"""
        const wind = require({json.dumps(module)});
        const rows = wind.facts({{ rain_mm: {{ saved: 1328, what_if: 504.5, saved_windward: 1334.8,
          saved_lee: 1327.4, what_if_windward: 610.5, what_if_lee: 448.1 }},
          land_share_wetter: 0.07, land_share_drier: 0.908 }});
        process.stdout.write(JSON.stringify({{ rows,
          own: wind.windText(null), typed: wind.windText({{ compass: 'WNW', speed_ms: 10 }}) }}));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    said = json.loads(result.stdout)
    labels = [row[0] for row in said["rows"]]
    assert labels == ["Rain over the land now", "Under the what-if wind", "Slopes facing the wind",
                      "Slopes in its lee", "Land wetter · drier"]
    assert said["rows"][2][1] == "1335 mm → 611 mm"
    assert said["rows"][4][1] == "7% · 91%"
    assert said["own"] == "The planet’s own winds"
    assert said["typed"] == "From WNW at 10 m/s"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_panel_previews_the_open_world_and_shows_the_answer():
    """The map's reading has no world id and is a fresh object on every call:
    the panel posts to the app's open world and still shows the answer."""
    module = (WEB / "region-wind.js").as_posix()
    source = textwrap.dedent(f"""
        const nodes = {{}};
        const node = id => nodes[id] || (nodes[id] = {{ id, hidden: false, disabled: false, open: true,
          value: id === 'region-wind-direction' ? 'SE' : (id === 'region-wind-speed' ? '9' : ''),
          textContent: '', src: '', addEventListener() {{}}, appendChild() {{}}, append() {{}} }});
        const doc = {{ getElementById: node, createElement: () => node('x' + Math.random()),
          addEventListener() {{}} }};
        const posted = [];
        const win = {{
          AtlasContinentMaps: {{ instance: {{ current: () => ({{ region: 'r1', level: 'standard', home: true }}) }} }},
          state: {{ activeWorldId: 'w1' }}, addEventListener() {{}},
          fetch: async (url, options) => {{
            posted.push(url);
            return {{ ok: true, json: async () => ({{ wind: {{ compass: 'SE', speed_ms: 9, from_deg: 135 }},
              present_wind: null, rain_mm: {{ saved: 1, what_if: 2 }}, pictures: {{ saved: 'data:a' }} }}) }};
          }},
        }};
        const panel = require({json.dumps(module)}).create({{ doc, win }});
        panel.wire();
        panel.preview().then(() => process.stdout.write(JSON.stringify({{ posted,
          result_hidden: nodes['region-wind-result'].hidden, saved: nodes['region-wind-saved'].src,
          apply_disabled: nodes['btn-region-wind-apply'].disabled }})));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    said = json.loads(result.stdout)
    assert said["posted"] == ["/api/worlds/w1/region-world/wind"]
    assert said["result_hidden"] is False
    assert said["saved"] == "data:a"
    assert said["apply_disabled"] is False
