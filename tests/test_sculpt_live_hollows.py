"""The live Sculpt map decides the sea the way the rebuild will: a hollow dug
where the ocean does not reach is land in its band, a cut the ocean reaches
is sea (world/sea_basins.land_mask, web/sculpt-live.js seaWater)."""
import base64

import numpy as np
import pytest

from tests.test_sculpt_sea_level import _browser
from world.manifest import ensure_manifest
from world.sea_basins import land_mask
from world.sculpt_preview import field_payload
from world.sphere import Grid


def _field(width, height, seed):
    """Smooth random relief about the datum, with water touching both poles."""
    rng = np.random.default_rng(seed)
    noise = rng.normal(size=(height // 4 + 2, width // 4 + 2))
    rows = np.linspace(0, noise.shape[0] - 1.001, height)
    cols = np.linspace(0, noise.shape[1] - 1.001, width)
    r0, c0 = rows.astype(int), cols.astype(int)
    fr, fc = (rows - r0)[:, None], (cols - c0)[None, :]
    field = (noise[r0][:, c0] * (1 - fr) * (1 - fc) + noise[r0 + 1][:, c0] * fr * (1 - fc)
             + noise[r0][:, c0 + 1] * (1 - fr) * fc + noise[r0 + 1][:, c0 + 1] * fr * fc)
    field = field * 800.0 + 150.0
    field[0, : width // 3] = -40.0
    field[-1, width // 2:] = -40.0
    return field.astype(np.float64)


@pytest.mark.parametrize("width,height,radius,seed", [
    (96, 48, 6100.0, 1), (61, 30, 1500.0, 2), (180, 90, 3000.0, 3), (240, 120, 6371.0, 4),
])
def test_the_live_flood_is_the_rebuilds_land_mask(width, height, radius, seed):
    field = _field(width, height, seed)
    expected = land_mask(Grid(width, height, radius), field)
    out = _browser({"field": field.ravel().tolist(), "w": width, "h": height, "r": radius}, """
      const {seaWater} = require('./web/sculpt-live.js');
      const grid = engine.createGrid(data.w, data.h, data.r);
      console.log(JSON.stringify(Array.from(seaWater(grid, Float64Array.from(data.field)))));
    """)
    codes = np.asarray(out).reshape(height, width)
    assert ((codes != 1) == expected).all()
    assert ((codes == 0) == (field > 0)).all()
    # The case worth a test: enclosed water that the rebuild calls land.
    assert (codes == 2).any() and (codes == 1).any()


def _continent(tmp_path):
    world = tmp_path / "world_continent"
    world.mkdir()
    elevation = np.full((180, 360), -3000.0, dtype=np.float32)
    elevation[40:140, 100:260] = 300.0
    np.savez_compressed(world / "world_data.npz", elevation=elevation, land=elevation > 0)
    (world / "world_config.json").write_text('{"radius_km":6371}')
    ensure_manifest(str(world), world_id=world.name)
    return world


DIG = """
  const bytes = Buffer.from(data.field, 'base64');
  const decoded = decodeField(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength));
  const live = new LiveSculpt({engine});
  live.adopt(decoded.header, decoded.elevation);
  live.cancelWater();
  live.setOperations(data.operations);
  const before = live.water;
  live.settleWater();
  live.colourRows(0, live.grid.h - 1);
  const at = (r, c) => Array.from(live.colour.slice((r * 360 + c) * 4, (r * 360 + c) * 4 + 3));
  const field = live.current();
  console.log(JSON.stringify({before: before === null, hollow: at(90, 180), cut: at(90, 103),
                              depth: [field[90 * 360 + 180], field[90 * 360 + 103]],
                              codes: [live.water[90 * 360 + 180], live.water[90 * 360 + 103]],
                              open: at(2, 2), band: BELOW_SEA_LAND}));
  clearTimeout(live.waterTimer);
"""


def test_a_hollow_dug_inland_draws_as_land_and_a_cut_from_the_sea_as_sea(tmp_path):
    flatten = {"mode": "stroke", "tool": "flatten", "hardness": 1, "strength": 1, "target_m": -150}
    operations = [
        {**flatten, "path": [{"lat": 0, "lon": 0}], "radius_km": 150},
        {**flatten, "path": [{"lat": 0, "lon": -84}, {"lat": 0, "lon": -74}], "radius_km": 120},
    ]
    field = base64.b64encode(field_payload(str(_continent(tmp_path)))).decode()
    out = _browser({"field": field, "operations": operations},
                   "const {BELOW_SEA_LAND} = require('./web/sculpt-live.js');" + DIG)
    assert out["before"]
    assert max(out["depth"]) < 0
    assert out["codes"] == [2, 1]
    hollow, cut, band = (np.asarray(out[key], dtype=float) for key in ("hollow", "cut", "band"))
    # The enclosed hollow is the below-sea-level land band, shaded; the cut is sea blue.
    assert np.allclose(hollow / hollow.sum(), band / band.sum(), atol=0.02)
    assert cut[2] > cut[0] and cut[2] > cut[1]


def test_the_flood_waits_for_the_field_to_rest(tmp_path):
    field = base64.b64encode(field_payload(str(_continent(tmp_path)))).decode()
    operation = {"mode": "stroke", "tool": "flatten", "hardness": 1, "strength": 1,
                 "target_m": -150, "path": [{"lat": 0, "lon": 0}], "radius_km": 150}
    out = _browser({"field": field, "operation": operation}, """
      const bytes = Buffer.from(data.field, 'base64');
      const decoded = decodeField(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength));
      const live = new LiveSculpt({engine, waterDelay: 20});
      live.adopt(decoded.header, decoded.elevation);
      live.setOperations([data.operation]);
      const waiting = live.water === null && Boolean(live.waterTimer);
      setTimeout(() => console.log(JSON.stringify({waiting, code: live.water?.[90 * 360 + 180] ?? null})), 80);
    """)
    assert out == {"waiting": True, "code": 2}


def test_the_change_view_can_shade_one_edit_before_against_after(tmp_path):
    """With an edit selected, the Change view shades that edit's own change
    (the field after it less the field before it), not every edit against
    the saved ground; an undone edit drops the comparison."""
    field = base64.b64encode(field_payload(str(_continent(tmp_path)))).decode()
    raise_ = {"mode": "stroke", "tool": "raise", "id": "edit_a", "hardness": 1, "strength": 1,
              "delta_m": 600, "path": [{"lat": 0, "lon": 0}], "radius_km": 300}
    lower = {**raise_, "id": "edit_b", "tool": "lower", "delta_m": 400,
             "path": [{"lat": 0, "lon": 20}]}
    out = _browser({"field": field, "operations": [raise_, lower]}, """
      const bytes = Buffer.from(data.field, 'base64');
      const decoded = decodeField(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength));
      const live = new LiveSculpt({engine});
      live.adopt(decoded.header, decoded.elevation);
      live.cancelWater();
      live.setView('change');
      live.setOperations(data.operations);
      const alpha = (r, c) => live.colour[(r * 360 + c) * 4 + 3];
      live.colourRows(0, live.grid.h - 1);
      const every = [alpha(90, 180), alpha(90, 200)];
      live.compareEdit(1);
      live.colourRows(0, live.grid.h - 1);
      const one = [alpha(90, 180), alpha(90, 200)];
      live.setOperations([data.operations[0]]);
      live.compareEdit(1);
      console.log(JSON.stringify({every, one, dropped: live.compare === null}));
      clearTimeout(live.waterTimer);
    """)
    assert out["every"][0] > 0 and out["every"][1] > 0
    assert out["one"][0] == 0 and out["one"][1] > 0
    assert out["dropped"]
