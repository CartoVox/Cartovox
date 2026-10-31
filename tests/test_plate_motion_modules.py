"""The plate motion arrows' arithmetic, run under node: the editor's Plate
motion tool (web/sculpt-plate-motion.js) and Import's plate page
(web/import-plate-motions.js)."""

from functools import partial
from pathlib import Path

from node_helpers import run_commonjs

ROOT = Path(__file__).resolve().parents[1]
editor = partial(run_commonjs, (ROOT / "web" / "sculpt-plate-motion.js").as_posix())
importer = partial(run_commonjs, (ROOT / "web" / "import-plate-motions.js").as_posix())


def test_a_drag_reads_back_as_the_arrow_it_draws():
    bearing, speed, reversed_ = editor("""
      const seed = {lat: 20, lon: 40};
      const tip = api.arrowEnd(seed, 120, 7.5);
      const read = api.motionFromDrag(seed, tip);
      return [read.bearing_deg, read.speed_cm_yr, api.reversed({bearing_deg: 300, speed_cm_yr: 80})];""")
    assert abs(bearing - 120) < 0.2 and abs(speed - 7.5) < 0.11
    assert reversed_ == {"bearing_deg": 120, "speed_cm_yr": 60}


def test_the_last_staged_record_for_a_plate_is_its_motion():
    rows = editor("""
      const plates = [{id: 0, lat: 0, lon: 0, bearing_deg: 10, speed_cm_yr: 9},
                      {id: 1, lat: 5, lon: 5, bearing_deg: 20, speed_cm_yr: 3}];
      const applied = [{mode: 'plate_motion', plate: 0, bearing_deg: 90, speed_cm_yr: 4, enabled: true}];
      const pending = [api.record(plates[0], {bearing_deg: 270, speed_cm_yr: 5}),
                       {mode: 'plate_motion', plate: 1, bearing_deg: 1, speed_cm_yr: 1, enabled: false}];
      const motions = api.effectiveMotions(plates, pending, applied);
      return [motions.get(0), motions.get(1), pending[0]];""")
    assert rows[0] == {"bearing_deg": 270, "speed_cm_yr": 5, "source": "pending"}
    assert rows[1] == {"bearing_deg": 20, "speed_cm_yr": 3, "source": "built"}
    assert rows[2]["mode"] == "plate_motion" and rows[2]["plate"] == 0
    assert rows[2]["feature_action_label"] == "Plate 1 · 270° · 5 cm/yr"


def _world(mountain):
    # Two regions side by side, the edge between them running north-south
    # at longitude 0, the way across it from region 0 pointing east.
    return {"regions": [{"id": 0, "lat": 0, "lon": -30}, {"id": 1, "lat": 0, "lon": 30}],
            "edges": [{"between": [0, 1], "length_km": 2000,
                       "points": [[lat, 0, 90, mountain] for lat in (-10, -5, 0, 5, 10)]}]}


def test_arrows_that_part_plates_under_drawn_mountains_are_called_out():
    apart, together, simulated = importer(f"""
      const world = {_world(1)};
      const review = motions => api.review(world, new Map(motions));
      return [review([[0, {{bearing_deg: 270, speed_cm_yr: 5}}], [1, {{bearing_deg: 90, speed_cm_yr: 5}}]]),
              review([[0, {{bearing_deg: 90, speed_cm_yr: 5}}], [1, {{bearing_deg: 270, speed_cm_yr: 5}}]]),
              review([[0, {{bearing_deg: 90, speed_cm_yr: 5}}]])];""")
    assert apart["edges"][0]["main"] == "diverge" and len(apart["conflicts"]) == 1
    assert together["edges"][0]["main"] == "converge" and not together["conflicts"]
    assert simulated["edges"][0]["main"] is None and not simulated["conflicts"]


def test_parting_where_the_map_draws_no_mountains_is_no_conflict():
    review = importer(f"""
      return api.review({_world(0)}, new Map([[0, {{bearing_deg: 270, speed_cm_yr: 5}}],
                                               [1, {{bearing_deg: 90, speed_cm_yr: 5}}]]));""")
    assert review["edges"][0]["main"] == "diverge" and review["conflicts"] == []


def test_a_press_finds_the_region_by_its_dot_or_its_arrow_head():
    found = importer(f"""
      const world = {_world(0)};
      const motions = new Map([[1, {{bearing_deg: 0, speed_cm_yr: 10}}]]);
      const dot = api.project(world.regions[0]);
      const tip = api.project(api.arrowEnd(world.regions[1], 0, 10));
      return [api.regionAt(world, motions, dot.x + 3, dot.y), api.regionAt(world, motions, tip.x, tip.y - 2),
              api.regionAt(world, motions, 999, 499)];""")
    assert found == [0, 1, None]
