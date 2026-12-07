"""The gaps the regions of your own left on the closer maps
(world/own_region_maps.py, web/regions-panel.js, web/continent-maps.js):

* a region map (and so a disc) names the world's natural regions as the
  author edited them, in its names, Find places and cards;
* a region world's World map reads the author's regions on its home map:
  its names, its search rows and its cell readings;
* a projection sheet carries points to and from the globe as the server's
  own projection does, so the Regions panel can draw on it;
* the Regions panel draws with the keyboard.
"""

from __future__ import annotations

import json
import math
import shutil
import subprocess
import textwrap
from pathlib import Path

import numpy as np
import pytest

from tests.test_own_regions import world  # noqa: F401 -- the fixture
from world import own_region_maps as orm
from world import own_regions as own
from world.frames import LAEAFrame

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _frame(lat0=10.0, lon0=-60.0, cell_km=20.0, width=120, height=80):
    return LAEAFrame(lat0, lon0, cell_km, width, height, 6371.0)


@pytest.fixture
def region_map(world, monkeypatch):  # noqa: F811
    """A region map over the world's land: the natural regions phys_0000
    (west) and phys_0001 (east), read as world/own_region_maps.read_map
    reads a built region's cells."""
    frame = _frame()
    land = np.ones((frame.h, frame.w), dtype=bool)
    land[:, :6] = False
    natural = np.where(land, 0, -1).astype(np.int32)
    natural[:, 70:] = 1

    def read_map(world_dir, value):
        held = own.state(world_dir)
        read = own.read_on(own.FrameGround(frame, land, natural), held["document"], held["known"])
        read["ref"] = "region:fen:standard"
        return read

    monkeypatch.setattr(orm, "read_map", read_map)
    monkeypatch.setattr(orm, "region_frames", lambda *_args: (None, frame, None))
    return frame


def _record(frame):
    lat, lon = frame.inverse_km(frame.x_min_km + 30 * frame.cell_km, frame.y_max_km - 40 * frame.cell_km)
    return {"region": "fen", "level": "standard", "name": "Fen", "ruler": None,
            "frame": {"height": frame.h, "width": frame.w, "cell_km": frame.cell_km},
            "work": {"cell_km": frame.cell_km}, "divisions": [],
            "places": [{"id": "p1", "name": "Marrow", "class": "town", "rank": 1,
                        "at": [30.5 / frame.w, 40.5 / frame.h], "lat": float(lat), "lon": float(lon),
                        "cell": [40, 30]}]}


# ---------------------------------------------------------------------------
# Natural regions on a region map
# ---------------------------------------------------------------------------

def test_a_region_map_names_its_natural_regions(world, region_map):  # noqa: F811
    rows = orm.natural_rows(str(world), "fen", "standard")
    assert [row["id"] for row in rows] == ["phys_0000", "phys_0001"]
    assert rows[0]["name"] == "The Green Vale" and rows[0]["kind"] == "region"
    assert rows[0]["area_km2"] > rows[1]["area_km2"] > 0
    placed = orm.label_candidates(rows, (region_map.h, region_map.w), kind="region")
    assert [row["feature"] for row in placed] == ["phys_0000", "phys_0001"]
    assert placed[0]["kind"] == "region" and placed[0]["placement"] == "area"
    assert placed[0]["priority"] < orm.REGION_MAP_PRIORITY


def test_natural_regions_follow_the_authors_edits(world, region_map):  # noqa: F811
    path = str(world)
    own.change(path, {"action": "hide", "revision": 0, "id": "phys_0001"})
    assert [row["id"] for row in orm.natural_rows(path, "fen", "standard")] == ["phys_0000"]
    own.change(path, {"action": "show", "revision": 1, "id": "phys_0001"})
    whole = sum(row["area_km2"] for row in orm.natural_rows(path, "fen", "standard"))
    own.change(path, {"action": "merge", "revision": 2, "id": "phys_0001", "into": "phys_0000"})
    merged = orm.natural_rows(path, "fen", "standard")
    assert [row["id"] for row in merged] == ["phys_0000"]
    assert merged[0]["area_km2"] == pytest.approx(whole)
    # A rename in the name registry is the name the map gives it.
    (world / "name_registry.json").write_text(json.dumps({"records": [
        {"type": "regions", "feature_id": "phys_0000", "canonical": "The Long Meadow"}]}))
    assert orm.natural_rows(path, "fen", "standard")[0]["name"] == "The Long Meadow"


def test_a_sliver_at_the_maps_edge_is_not_named(world, region_map, monkeypatch):  # noqa: F811
    frame = region_map
    land = np.ones((frame.h, frame.w), dtype=bool)
    natural = np.zeros((frame.h, frame.w), dtype=np.int32)
    natural[:2, :3] = 1

    def read_map(world_dir, value):
        held = own.state(world_dir)
        return own.read_on(own.FrameGround(frame, land, natural), held["document"], held["known"])

    monkeypatch.setattr(orm, "read_map", read_map)
    assert [row["id"] for row in orm.natural_rows(str(world), "fen", "standard")] == ["phys_0000"]


def test_the_region_maps_names_find_places_and_cards_carry_them(world, region_map, monkeypatch):  # noqa: F811
    from world import region_gazetteer as rg
    from world import region_peoples as rp
    record = _record(region_map)
    view = orm.region_view(str(world), record)
    assert [row["id"] for row in view["natural_regions"]] == ["phys_0000", "phys_0001"]
    assert "natural_regions" not in record
    named = {label.get("feature") for label in view["labels"]["labels"]}
    assert {"phys_0000", "phys_0001"} <= named
    monkeypatch.setattr(rp, "read", lambda world_dir, rid, level, **_: orm.region_view(world_dir, record))
    found = rg.feature_list(str(world), "fen", kind="region")
    assert [row["id"] for row in found["features"]] == ["phys_0000", "phys_0001"]
    assert found["found"]["region"] == 2 and found["features"][0]["kind"] == "region"
    assert rg.feature_list(str(world), "fen", query="green vale")["features"][0]["id"] == "phys_0000"
    card = rg.dossier(str(world), "fen", "phys_0000")
    assert card["kind"] == "region" and card["name"] == "The Green Vale"
    assert card["naming"]["named_by"] == "world" and card["landform"] == "hills"
    assert [place["id"] for place in card["holds"]] == ["p1"]
    assert rg.dossier(str(world), "fen", "phys_0001")["holds"] == []


# ---------------------------------------------------------------------------
# A region world's World map, on its home map
# ---------------------------------------------------------------------------

@pytest.fixture
def region_world(world, monkeypatch):  # noqa: F811
    """A region world: its home map a small fine frame inside one or two
    of its host planet's 5-degree cells."""
    frame = _frame(lat0=12.4, lon0=-57.6, cell_km=1.0, width=200, height=160)
    land = np.ones((frame.h, frame.w), dtype=bool)
    natural = np.zeros((frame.h, frame.w), dtype=np.int32)
    natural[:, 120:] = 1

    def read_map(world_dir, value):
        held = own.state(world_dir)
        read = own.read_on(own.FrameGround(frame, land, natural), held["document"], held["known"])
        read["ref"] = "region:home:standard"
        return read

    monkeypatch.setattr(orm, "read_map", read_map)
    monkeypatch.setattr(orm, "home_ref", lambda _world_dir: {"kind": "region", "region": "home",
                                                             "level": "standard"})
    return frame


def _plane_ring(frame, corners_km):
    xs, ys = np.asarray(corners_km, dtype=float).T
    lat, lon = frame.inverse_km(xs, ys)
    return [[round(float(b), 6), round(float(a), 6)] for a, b in zip(lat, lon)]


def test_a_region_world_measures_its_regions_on_its_home_map(world, region_world):  # noqa: F811
    path = str(world)
    ring = _plane_ring(region_world, [(-60, 40), (60, 40), (60, -40), (-60, -40)])
    own.change(path, {"action": "create", "revision": 0, "name": "The Wick", "map": "region:home:standard",
                      "shape": {"ring": ring}})
    # On the planet's 5-degree cells it would be a whole cell or none.
    rows = own.own_regions(path)
    assert rows[0]["area_km2"] == pytest.approx(120 * 80, rel=0.05)
    lat, lon = region_world.inverse_km(0.0, 0.0)
    assert rows[0]["anchor"]["latitude_deg"] == pytest.approx(float(lat), abs=0.5)
    assert (rows[0]["anchor"]["row"], rows[0]["anchor"]["col"]) == (
        int((90.0 - float(lat)) / 5.0), int((float(lon) + 180.0) / 5.0))
    # Its World map names it over its ground.
    from world.world_labels import _author_region_features
    features = _author_region_features(path, (36, 72))
    assert features[0]["id"] == "own_0001" and features[0]["name"]["name"] == "The Wick"
    assert abs(features[0]["anchor"][0] - ((90.0 - float(lat)) / 5.0 - 0.5)) < 0.1
    assert features[0]["extent_cells"] >= 1.0


def test_a_region_worlds_cell_reading_and_search_see_its_home_map(world, region_world):  # noqa: F811
    path = str(world)
    ring = _plane_ring(region_world, [(-60, 40), (60, 40), (60, -40), (-60, -40)])
    own.change(path, {"action": "create", "revision": 0, "name": "The Wick", "map": "region:home:standard",
                      "shape": {"ring": ring}})
    lat, lon = region_world.inverse_km(0.0, 0.0)
    row, col = int((90.0 - float(lat)) / 5.0), int((float(lon) + 180.0) / 5.0)
    here = orm.home_here(path, (36, 72), row, col)
    assert [region["name"] for region in here["own_regions"]] == ["The Wick"]
    assert here["natural"] in (0, 1)
    assert orm.home_here(path, (36, 72), 0, 0) is None
    from world.search_index import build_world_records
    records = build_world_records(path, "world_gazetteer", "Testland")
    wick = next(r for r in records if r["title"] == "The Wick")
    assert wick["latitude_deg"] == pytest.approx(float(lat), abs=0.5)


def test_another_world_reads_its_own_world_map(world):  # noqa: F811
    assert orm.home_ref(str(world)) is None
    assert orm.home_measured(str(world), (36, 72)) == {}
    assert orm.home_here(str(world), (36, 72), 10, 10) is None


# ---------------------------------------------------------------------------
# Drawing on a projection sheet
# ---------------------------------------------------------------------------

class _Subject:
    def __init__(self, frame):
        self.frame = frame


def _node(script: str) -> dict:
    result = subprocess.run([NODE, "-e", textwrap.dedent(script)], cwd=ROOT, capture_output=True,
                            text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(NODE is None, reason="node is required for the viewer")
@pytest.mark.parametrize("kind", ["albers", "equirectangular", "orthographic"])
def test_a_sheet_carries_points_as_the_servers_projection_does(kind):
    from world.continent_projections import Projection, sheet_geometry, sheet_point
    frame = LAEAFrame(48.0, 20.0, 15.0, 200, 140, 6371.0)
    subject = _Subject(frame)
    subject.labels = lambda: {
        "shape": [frame.h, frame.w],
        "placed": {"zooms": [0], "labels": [
            {"zoom": 0, "place": "town-1", "class": "town", "text": "Mill End",
             "mark": True, "anchor": [100, 70], "size": 12},
        ]},
    }
    spec = sheet_geometry(subject, kind, include_places=True)
    assert spec["projection"] == kind and len(spec["box"]) == 4
    mark, = spec["places"]
    assert (mark["id"], mark["name"], mark["kind"]) == ("town-1", "Mill End", "town")
    assert sheet_point(subject, kind, mark["x"], mark["y"]) == pytest.approx(
        (100.5 / frame.w, 70.5 / frame.h), abs=1e-5)
    lat_all = np.asarray(frame.lat_deg)
    proj = Projection(kind, frame.lat0, frame.lon0, (float(lat_all.min()), float(lat_all.max())))
    points = [[40.0, 10.0], [55.0, 31.0], [48.0, 20.0], [44.5, 26.0]]
    out = _node(f"""
        const maps = require('./web/continent-maps.js');
        const sheet = maps.sheetProjection({json.dumps(spec)});
        const points = {json.dumps(points)};
        const forward = points.map(([lat, lon]) => sheet.forward(lat, lon));
        const back = forward.map(([x, y]) => sheet.inverse(x, y));
        console.log(JSON.stringify({{ forward, back }}));
    """)
    for (lat, lon), (x, y), back in zip(points, out["forward"], out["back"]):
        px, py = proj.forward(lat, lon)
        assert x == pytest.approx(float(px), abs=1e-9) and y == pytest.approx(float(py), abs=1e-9)
        assert back["lat"] == pytest.approx(lat, abs=1e-7) and back["lon"] == pytest.approx(lon, abs=1e-7)


@pytest.mark.skipif(NODE is None, reason="node is required for the viewer")
def test_a_globes_far_side_is_off_the_sheet():
    from world.continent_projections import sheet_geometry
    spec = sheet_geometry(_Subject(LAEAFrame(48.0, 20.0, 15.0, 200, 140, 6371.0)), "orthographic")
    out = _node(f"""
        const sheet = require('./web/continent-maps.js').sheetProjection({json.dumps(spec)});
        console.log(JSON.stringify({{ far: sheet.forward(-48, -160), past: sheet.inverse(1.2, 0) }}));
    """)
    assert out == {"far": None, "past": None}


# ---------------------------------------------------------------------------
# Drawing with the keyboard
# ---------------------------------------------------------------------------

_PANEL_HARNESS = """
const panelModule = require('./web/regions-panel.js');
const handlers = {};
const nodes = {};
const element = (id, extra = {}) => (nodes[id] = Object.assign({
  id, innerHTML: '', textContent: '', dataset: {}, style: {},
  classList: { _: new Set(), add(n) { this._.add(n); }, remove(n) { this._.delete(n); }, contains(n) { return this._.has(n); } },
  setAttribute() {}, addEventListener(type, fn) { (handlers[id + ':' + type] ||= []).push(fn); },
  removeEventListener() {}, contains: () => true, closest: () => null, querySelector: () => null,
  getBoundingClientRect: () => ({ left: 0, top: 0, width: 200, height: 100, right: 200, bottom: 100 }),
}, extra));
['regions-panel', 'regions-body', 'regions-status', 'map-container', 'btn-regions', 'btn-close-regions'].forEach(id => element(id));
const doc = { getElementById: id => nodes[id] || null,
  addEventListener(type, fn) { (handlers['doc:' + type] ||= []).push(fn); }, removeEventListener() {} };
const layers = [];
const canvas = { getBoundingClientRect: () => ({ left: 0, top: 0, width: 200, height: 100, right: 200, bottom: 100 }) };
// A finer map 200 x 100 pixels: a degree of longitude every 10 px, of
// latitude every 10 px, north at the top.
const maps = {
  isOpen: () => true, current: () => ({ projection: 'albers' }), subjectKey: () => 'continent:1',
  canvas: () => canvas, frame: () => ({ width: 100, height: 50, cell_km: 10 }), kmPerPixel: () => 1,
  placeAt: (x, y) => (x >= 0 && x <= 200 && y >= 0 && y <= 100 ? { lat: 45 - y / 10, lon: x / 10 } : null),
  screenAt: (lat, lon) => ({ x: lon * 10, y: (45 - lat) * 10 }),
  setToolLayer: (id, spec) => layers.push(spec), refreshNames() {},
};
const field = (() => {
  const header = new TextEncoder().encode(JSON.stringify({ width: 2, height: 1, regions: [], map: 'continent:1',
    frame: { x_min_km: 0, y_max_km: 500, width: 2, height: 1, cell_km: 500 } }));
  const bytes = new Uint8Array(8 + header.length + 6);
  bytes.set([67, 86, 82, 70]);
  new DataView(bytes.buffer).setUint32(4, header.length, true);
  bytes.set(header, 8);
  return bytes.buffer;
})();
const win = {
  AtlasContinentMaps: { instance: maps }, requestAnimationFrame: fn => { fn(); return 0; },
  setTimeout: () => 0, setInterval: () => 1, clearInterval() {},
  addEventListener() {}, removeEventListener() {},
};
const fetch = async url => (url.includes('/field')
  ? { ok: true, arrayBuffer: async () => field }
  : { ok: true, json: async () => ({ revision: 0, regions: [], natural: [] }) });
const panel = panelModule.create({ document: doc, window: win, fetch, state: { activeWorldId: 'w1' } });
panel.init();
const fire = (key, type, event) => (handlers[key + ':' + type] || []).forEach(fn => fn(event));
const pad = { id: 'regions-keypad', closest: () => null };
const press = (key, extra = {}) => fire('doc', 'keydown', { key, target: pad, preventDefault() {}, stopPropagation() {}, ...extra });
const act = (action, data = {}) => {
  const control = { dataset: { regionsAction: action, ...data }, disabled: false };
  fire('regions-panel', 'click', { target: { closest: () => control } });
};
const status = () => nodes['regions-status'].textContent;
"""


@pytest.mark.skipif(NODE is None, reason="node is required for the panel")
def test_the_keyboard_draws_a_lasso_and_a_polygon():
    out = _node(_PANEL_HARNESS + """
    (async () => {
      panel.open();
      await new Promise(resolve => setImmediate(resolve));
      act('draw');
      press('ArrowRight');
      const first = status();
      const cursor = { ...panel.state().keys };
      press(' ');
      const down = status();
      press('ArrowRight'); press('ArrowDown', { shiftKey: true }); press('ArrowLeft');
      press('Enter');
      const lasso = panel.state().pending;
      act('redraw');
      act('tool', { tool: 'polygon' });
      press('ArrowUp'); press(' ');
      press('ArrowRight', { shiftKey: true }); press(' ');
      press('ArrowDown', { shiftKey: true }); press(' ');
      const corners = panel.state().stroke.points.length;
      const cornerStatus = status();
      press('Enter');
      const polygon = panel.state().pending;
      act('cancel');
      act('draw');
      press('ArrowLeft'); press('Escape');
      console.log(JSON.stringify({ first, cursor, down, lasso: lasso && lasso.points.length,
        lassoShape: lasso && Boolean(lasso.shape.ring), corners, cornerStatus,
        polygon: polygon && polygon.points.length, keysAfterEscape: panel.state().keys,
        modeAfterEscape: panel.state().mode, crossDrawn: layers.some(l => (l?.points || []).some(p => p.id === 'regions-keys')) }));
    })().catch(error => { console.error(error); process.exit(1); });
    """)
    assert out["first"] == "Cursor at 40.00°N, 10.00°E."
    assert out["cursor"]["x"] == 100 and out["cursor"]["y"] == 50 and out["cursor"]["down"] is False
    assert out["down"].startswith("Pen down")
    assert out["lasso"] == 4 and out["lassoShape"]
    assert out["corners"] == 3 and out["cornerStatus"].startswith("3 corners")
    # The polygon's edges are followed point by point on the map.
    assert out["polygon"] > 3
    assert out["keysAfterEscape"] is None and out["modeAfterEscape"] is None
    assert out["crossDrawn"]


@pytest.mark.skipif(NODE is None, reason="node is required for the panel")
def test_the_keyboard_brush_paints_a_stroke_then_asks_its_name():
    out = _node(_PANEL_HARNESS + """
    (async () => {
      const sent = [];
      panel.open();
      await new Promise(resolve => setImmediate(resolve));
      act('draw');
      act('tool', { tool: 'brush' });
      press('ArrowRight'); press(' ');
      press('ArrowRight'); press('ArrowRight');
      press(' ');
      const pending = panel.state().pending;
      // Waiting for its name, the map no longer takes the keys.
      press('ArrowUp', { shiftKey: true });
      console.log(JSON.stringify({ brush: pending && pending.shape.path.length, radius: pending && pending.shape.radius_km,
        keysWhilePending: status() }));
    })().catch(error => { console.error(error); process.exit(1); });
    """)
    assert out["brush"] == 3 and out["radius"] > 0
    assert out["keysWhilePending"] == "Name the region, then save it."
