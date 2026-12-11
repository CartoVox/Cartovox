"""The World map's geographic names (world/world_labels.py,
web/map-names.js): the features a saved world names, placed apart at every
label zoom, the author's renames shown, and nothing of the world written."""
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from world import continent_labels, world_labels

ROOT = Path(__file__).resolve().parents[1]


def _save_world(root: Path) -> Path:
    """Two continents across an ocean, a high range on the larger one."""
    root.mkdir()
    h, w = 90, 180
    yy, xx = np.mgrid[:h, :w]
    elevation = np.full((h, w), -3500.0, np.float32)
    west = ((xx - 50) / 34.0) ** 2 + ((yy - 45) / 26.0) ** 2 < 1.0
    east = ((xx - 130) / 22.0) ** 2 + ((yy - 40) / 18.0) ** 2 < 1.0
    elevation[west | east] = 300.0
    ridge = west & (np.abs(xx - 50 - (yy - 45) * 0.4) < 3) & (np.abs(yy - 45) < 20)
    elevation[ridge] = 2900.0
    np.savez_compressed(root / "world_data.npz", elevation=elevation, land=elevation > 0,
                        is_river=np.zeros((h, w), bool), lake=np.zeros((h, w), bool))
    (root / "world_config.json").write_text(json.dumps({"width": w, "height": h, "radius_km": 6371.0}))
    names = {"continents": {"L1": "Westmark", "L2": "Eastholm"}, "ranges": {"M1": "Greyspine"},
             "oceans": {"O1": "The Long Sea"},
             "ocean_sites": [{"row": 50, "col": 92, "name": "The Long Sea", "shore_distance_km": 2400.0}],
             "rivers": {}, "lakes": {}, "deserts": {}}
    (root / "world_summary.json").write_text(json.dumps({"names": names}))
    (root / "name_registry.json").write_text(json.dumps({"records": [
        {"id": "x", "type": "continents", "feature_id": "L2", "canonical": "Sunreach"}]}))
    return root


def _hashes(root: Path):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture()
def world(tmp_path):
    return _save_world(tmp_path / "world")


def test_fit_moves_a_long_continent_name_from_a_narrow_lobe_to_its_own_land(tmp_path):
    world = tmp_path / "fit-world"
    world.mkdir()
    h, w = 180, 360
    yy, xx = np.mgrid[:h, :w]
    lobe = ((xx - 90) / 32) ** 2 + ((yy - 108) / 28) ** 2 < 1
    belt = (xx >= 20) & (xx <= 153) & (yy >= 43) & (yy < 69)
    neck = (xx >= 83) & (xx <= 96) & (yy >= 65) & (yy <= 84)
    west = lobe | belt | neck
    east = ((xx - 265) / 58) ** 2 + ((yy - 90) / 44) ** 2 < 1
    land = west | east
    water = np.zeros_like(land)
    np.savez_compressed(world / "world_data.npz", elevation=np.where(land, 300, -3500),
                        land=land, is_river=water, lake=water)
    (world / "world_config.json").write_text(json.dumps({"width": w, "height": h, "radius_km": 6371}))
    names = {"continents": {"L1": "Eastmark", "L2": "Vaurskarn'Bar"}}
    (world / "world_summary.json").write_text(json.dumps({"names": names}))

    features, _ = world_labels.world_features(str(world))
    candidates = continent_labels.candidates(features, [], land.shape)
    world_labels._rank_sizes(candidates)
    old = continent_labels.place(candidates, land.shape, land, wrap=True)
    old_labels = {row["id"]: row for row in old["labels"]}
    assert old_labels["L2"]["min_zoom"] > 1

    after = world_labels.placed_names(str(world))
    labels = {row["id"]: row for row in after["labels"]}
    assert labels["L1"] == old_labels["L1"]
    fit = world_labels.labels_at(str(world), 1)["labels"]
    assert {label["id"] for label in fit if label["kind"] == "continent"} == {"L1", "L2"}
    assert labels["L2"]["anchor"] != old_labels["L2"]["anchor"]
    for zoom in range(1, min(labels["L1"]["max_zoom"], labels["L2"]["max_zoom"]) + 1):
        boxes = []
        for key, component in (("L1", east), ("L2", west)):
            label = labels[key]
            geometry = continent_labels.layout(label, label["variant"], zoom, land.shape)
            assert continent_labels._fits_ground(label, geometry, zoom, land.shape, component, wrap=True)
            boxes.extend(geometry["boxes"])
        assert not continent_labels.boxes_overlap(*boxes, pad=continent_labels.PAD_PX)


def test_fit_names_follow_diagonal_land_and_do_not_cross_an_island_bar():
    height, width = 180, 360
    yy, xx = np.mgrid[:height, :width]
    x = (np.abs(xx - 104) < 45) & ((np.abs(yy - 90 - (xx - 104)) < 8)
                                    | (np.abs(yy - 90 + (xx - 104)) < 8))
    bar = (np.abs(xx - 245) < 45) & (np.abs(yy - 95 - (xx - 245)) < 10)
    land = x | bar
    features = [
        world_labels._feature("L1", "continent", "Caeladolen", (90, 104), rank=1,
                              cells=np.flatnonzero(x)),
        world_labels._feature("L2", "continent", "Bustangund'Rond", (95, 245), rank=2,
                              cells=np.flatnonzero(bar)),
        world_labels._feature("O1", "ocean", "The Gulf of el-Khemuseshen", (61, 343), rank=1,
                              extent=137.0),
    ]
    candidates = continent_labels.candidates(features, [], land.shape)
    world_labels._rank_sizes(candidates)
    ordinary = continent_labels.place(candidates, land.shape, land, wrap=True, fit_continents=True)
    fit = {label["id"]: label for label in continent_labels.fit_world_names(ordinary, candidates, land)[1]}
    assert set(fit) == {"L1", "L2", "O1"}
    assert all(fit[key]["placement"] == "line" for key in ("L1", "L2"))
    assert {label["id"] for label in continent_labels.tile_labels(ordinary, land.shape, 1)} != set(fit)
    scale = continent_labels.cell_px(*land.shape, 1)
    kept = continent_labels._Index(width * scale)
    for key, mask in (("L1", x), ("L2", bar), ("O1", ~land)):
        label = fit[key]
        geometry = continent_labels.layout(label, label["variant"], 1, land.shape)
        assert continent_labels._boxes_on_mask(geometry["boxes"], scale, mask)
        assert kept.clear(geometry["boxes"])
        kept.add(geometry["boxes"])


def test_a_world_names_its_ocean_continents_and_range_along_its_crest(world):
    features, land = world_labels.world_features(str(world))
    by_kind = {}
    for feature in features:
        by_kind.setdefault(feature["kind"], []).append(feature)
    assert [f["name"]["name"] for f in by_kind["ocean"]] == ["The Long Sea"]
    assert sorted(f["name"]["name"] for f in by_kind["continent"]) == ["Sunreach", "Westmark"]
    (crest,) = by_kind["range"]
    assert crest["name"]["name"] == "Greyspine"
    # The name follows the range: a line down its length, on the range.
    path = np.asarray(crest["path"])
    assert len(path) >= 3
    assert np.ptp(path[:, 0]) > 15
    assert land.shape == (90, 180)


def test_saved_range_rename_survives_a_generated_registry_label(world):
    summary_path = world / "world_summary.json"
    summary = json.loads(summary_path.read_text())
    summary["names"]["ranges"]["M1"] = "Apside Mountain Range"
    summary_path.write_text(json.dumps(summary))
    (world / "name_registry.json").write_text(json.dumps({"records": [{
        "type": "ranges", "feature_id": "M1",
        "canonical": "The Cloudwall of Ishoka", "generated": "The Cloudwall of Ishoka",
    }]}))
    features, _ = world_labels.world_features(str(world))
    crest = next(feature for feature in features if feature["id"] == "M1")
    assert crest["name"]["name"] == "Apside Mountain Range"


def test_map_names_a_continent_with_a_kept_number_above_eight(world):
    summary_path = world / "world_summary.json"
    summary = json.loads(summary_path.read_text())
    summary["names"]["continents"] = {"L1": "Westmark", "L9": "Eastholm"}
    summary["names"]["feature_order"] = {"continents": [0, 2, 3, 4, 5, 6, 7, 8, 1]}
    summary_path.write_text(json.dumps(summary))

    features, _ = world_labels.world_features(str(world))
    assert {feature["id"] for feature in features if feature["kind"] == "continent"} == {"L1", "L9"}
    shown = {label["id"] for zoom in range(5)
             for label in world_labels.labels_at(str(world), zoom)["labels"]
             if label["kind"] == "continent"}
    assert shown == {"L1", "L9"}


def test_every_zoom_keeps_the_names_apart_and_nothing_is_written(world):
    before = _hashes(world)
    shown = set()
    seen = {}
    for zoom in range(0, 5):
        body = world_labels.labels_at(str(world), zoom)
        assert body["frame"] == {"width": 180, "height": 90}
        boxes = [label["box_px"] for label in body["labels"]]
        for i, a in enumerate(boxes):
            for b in boxes[i + 1:]:
                assert not continent_labels.boxes_overlap(a, b, pad=-1.0)
        for label in body["labels"]:
            shown.add(label["text"])
            seen.setdefault(label["id"], []).append(zoom)
    assert {"THE LONG SEA", "WESTMARK", "SUNREACH", "GREYSPINE"} <= shown
    for label_id, zooms in seen.items():
        assert zooms == list(range(zooms[0], zooms[0] + len(zooms))), label_id
    assert _hashes(world) == before


def test_the_route_answers_one_zoom_and_refuses_a_bad_one(world):
    from studio_routes.map_symbols import get_map_names
    good = get_map_names("w", str(world), {"z": ["2"]}, {})
    assert good.status == 200 and good.body["zoom"] == 2
    assert get_map_names("w", str(world), {"z": ["99"]}, {}).status == 400
    assert get_map_names("w", str(world), {"z": ["near"]}, {}).status == 400


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node to run the browser module")
def test_the_browser_picks_the_label_zoom_and_drops_names_split_by_a_cut():
    script = """
const api = require(process.argv[1]);
const frame = { width: 720, height: 360 };
const zooms = [512, 1023, 1024, 1400, 5400, 90000].map(w => api.labelZoom(w, frame, [0, 6]));
const whole = { size: 10, glyphs: [{ ch: 'A', x: 0, y: 0, advance: 7 }, { ch: 'B', x: 8, y: 0, advance: 7 }] };
const split = { size: 10, glyphs: [{ ch: 'A', x: 0, y: 0, advance: 7 }, { ch: 'B', x: 400, y: 0, advance: 7 }] };
const line = api.namePath(whole, 2);
const street = api.namePath(whole, 1 / 14301);
process.stdout.write(JSON.stringify({ zooms, whole: api.broken(whole), split: api.broken(split), line, street }));
"""
    result = subprocess.run(["node", "-e", script, str(ROOT / "web" / "map-names.js")],
                            check=True, capture_output=True, text=True)
    out = json.loads(result.stdout)
    assert out["zooms"] == [0, 0, 1, 1, 3, 6]
    assert out["whole"] is False and out["split"] is True
    # The line runs on past both letters, in the layer's units.
    assert out["line"].startswith("M -40.00 0.00") and out["line"].endswith("L 56.00 0.00")
    # The deep camera must still have the same 48 screen pixels of path.
    coords = out["street"].split()
    assert (float(coords[-2]) - float(coords[1])) * 14301 == pytest.approx(48, abs=0.02)


def test_an_ocean_on_the_date_line_is_named_clear_of_the_seam(tmp_path):
    """An ocean whose middle lies on the 180th meridian used to be set over
    the map's seam, where the World map cannot draw a name whole, and so was
    lost; it is slid along its row until clear, and two names either side of
    the line are kept apart as neighbours."""
    root = _save_world(tmp_path / "seam")
    summary = json.loads((root / "world_summary.json").read_text())
    summary["names"]["ocean_sites"] = [
        {"row": 70, "col": 1, "name": "The Sea of the Turning Line", "shore_distance_km": 3000.0},
        {"row": 70, "col": 178, "name": "The Far Water", "shore_distance_km": 3000.0}]
    summary["names"]["oceans"] = {"O1": "The Sea of the Turning Line", "O2": "The Far Water"}
    (root / "world_summary.json").write_text(json.dumps(summary))
    placed = world_labels.placed_names(str(root))
    shape = tuple(placed["shape"])
    by_id = {label["id"]: label for label in placed["labels"]}
    assert "O1" in by_id
    first, last = placed["zooms"]
    for zoom in range(first, last + 1):
        shown = [label for label in placed["labels"]
                 if label["min_zoom"] <= zoom <= label["max_zoom"]]
        across = shape[1] * continent_labels.cell_px(shape[0], shape[1], zoom)
        boxes = []
        for label in shown:
            geometry = continent_labels.layout(label, label["variant"], zoom, shape)
            for box in geometry["boxes"]:
                assert 0 <= box[0] and box[2] <= across
                boxes.append((label["id"], box))
        # Clear of each other across the line as well as within the map.
        for i, (one, a) in enumerate(boxes):
            for other, b in boxes[i + 1:]:
                if one == other:
                    continue
                for turn in (-across, 0.0, across):
                    moved = (b[0] + turn, b[1], b[2] + turn, b[3])
                    assert not continent_labels.boxes_overlap(a, moved)


def test_the_largest_lowland_regions_are_named_in_spaced_capitals(world):
    """A natural region large enough is lettered over its ground in spaced
    capitals, after the World map's other names; a mountain or desert
    region is left to its range's or desert's name; a rename shows."""
    (world / "physiography.json").write_text(json.dumps({"regions": [
        {"id": "phys_0001", "name": "Tallow Downs", "naming_kind": "continent",
         "area_km2": 900000.0, "centroid": {"latitude_deg": 0.0, "longitude_deg": -80.0}},
        {"id": "phys_0002", "name": "Grey Teeth", "naming_kind": "range",
         "area_km2": 900000.0, "centroid": {"latitude_deg": 0.0, "longitude_deg": -80.0}},
        {"id": "phys_0003", "name": "Small Fen", "naming_kind": "bog",
         "area_km2": 1000.0, "centroid": {"latitude_deg": 0.0, "longitude_deg": -80.0}}]}))
    features, _land = world_labels.world_features(str(world))
    regions = [f for f in features if f["kind"] == "region"]
    assert [f["name"]["name"] for f in regions] == ["Tallow Downs"]
    placed = world_labels.placed_names(str(world))
    (label,) = [row for row in placed["labels"] if row["id"] == "phys_0001"]
    assert label["text"] == "TALLOW DOWNS" and label["upper"] and label["tracking"] > 0.2
    assert label["priority"] < continent_labels.STYLES["desert"][6]
    (world / "name_registry.json").write_text(json.dumps({"records": [
        {"id": "r", "type": "regions", "feature_id": "phys_0001", "canonical": "The Tallows"}]}))
    features, _land = world_labels.world_features(str(world))
    assert [f["name"]["name"] for f in features if f["kind"] == "region"] == ["The Tallows"]


def test_a_water_written_with_only_its_latitude_and_longitude_is_still_named(world):
    # An import's or an author's water may carry lat/lon and no saved cell;
    # the whole map's names answered 400 ("'row'") for one such site.
    summary = json.loads((world / "world_summary.json").read_text())
    summary["names"]["water_sites"] = [{"name": "Public sea", "lat": 0, "lon": -179,
                                        "kind": "sea", "area_km2": 1000}]
    summary["names"]["peak_sites"] = [{"id": "p1", "name": "Nowhere Peak", "height_m": 900}]
    (world / "world_summary.json").write_text(json.dumps(summary))
    features, _land = world_labels.world_features(str(world))
    names = {feature["name"]["name"] for feature in features}
    assert "Public sea" in names and "Nowhere Peak" not in names


def _settle(root: Path) -> None:
    """Hearths, a regional centre and towns on Westmark; one hearth is a
    realm's capital by the lore."""
    summary = json.loads((root / "world_summary.json").read_text())

    def at(row, col):
        return {"row": row, "col": col, "lat": 90.0 - (row + 0.5) * 2.0,
                "lon": (col + 0.5) * 2.0 - 180.0}
    summary["cradles"] = [{**at(40, 40), "suitability": 0.9}, {**at(52, 58), "suitability": 0.8}]
    summary["secondary_centres"] = [{**at(30, 45), "suitability": 0.7}]
    summary["towns"] = [{**at(35 + i, 30 + 3 * i), "suitability": 0.5 - i * 0.01} for i in range(8)]
    summary["names"]["cities"] = {"C1": "Highseat", "C2": "Lowford", "s1": "Midmarch",
                                  **{f"t{i + 1}": f"Town {i + 1}" for i in range(8)}}
    (root / "world_summary.json").write_text(json.dumps(summary))
    (root / "world_lore.json").write_text(json.dumps({
        "realms": [{"id": "r1", "name": "Westrealm", "capital": "Highseat"}],
        "realm_settlements": {"r1": ["C1", "C2", "s1"]}}))


def test_settlements_are_named_from_a_closer_look_capitals_first(world):
    """Board item 56: at 4.8x the World map named two peaks and a sea. The
    settlements are named now, each class from a deeper zoom than the
    last, beside a mark, kept clear of the other names."""
    _settle(world)
    places = {row["id"]: row for row in world_labels.world_places(str(world), (90, 180))}
    assert places["place:C1"]["class"] == "capital"
    assert places["place:C2"]["class"] == "city" and places["place:s1"]["class"] == "city"
    assert places["place:t1"]["class"] == "town" and places["place:t1"]["rank"] == 1
    placed = world_labels.placed_names(str(world))
    by_id = {label["id"]: label for label in placed["labels"]}
    assert by_id["place:C1"]["text"] == "Highseat" and by_id["place:C1"]["mark"]
    assert by_id["place:C1"]["min_zoom"] >= world_labels.PLACE_ZOOM["capital"]
    towns = [label for label in placed["labels"] if label.get("class") == "town"]
    assert towns and min(label["min_zoom"] for label in towns) >= world_labels.PLACE_ZOOM["town"]
    # More names deeper in, and still apart at every zoom.
    shape = tuple(placed["shape"])
    counts = []
    for zoom in range(placed["zooms"][0], placed["zooms"][1] + 1):
        shown = [label for label in placed["labels"] if label["min_zoom"] <= zoom <= label["max_zoom"]]
        counts.append(len(shown))
        boxes = [(label["id"], box) for label in shown
                 for box in continent_labels.layout(label, label["variant"], zoom, shape)["boxes"]]
        for i, (one, a) in enumerate(boxes):
            for other, b in boxes[i + 1:]:
                assert one == other or not continent_labels.boxes_overlap(a, b, pad=-1.0)
    assert counts[-1] > counts[1]


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node to run the browser module")
def test_names_that_meet_on_screen_or_leave_the_map_give_way_greatest_first():
    """Board item 56: "Ithiwen Spir" sat on "SELION" at the top of Equal
    Earth, placed apart on the grid but drawn together. On screen the
    greater name keeps its place, the lesser gives way, a name over the
    map's edge or under a panel is left out, and the nearer label zoom's
    names are asked for."""
    script = """
const api = require(process.argv[1]);
const entry = (id, priority, box) => ({ label: { id, priority }, boxes: [box] });
const selion = entry('L1', 100, [100, 10, 180, 30]);
const spire = entry('M4', 80, [120, 2, 200, 14]);
const edge = entry('O1', 98, [-10, 200, 60, 220]);
const panelled = entry('R1', 72, [300, 300, 340, 312]);
const clear = entry('P1', 48, [400, 100, 460, 112]);
const onMap = (x, y) => x >= 0 && y >= 0 && x <= 1000 && y <= 500;
const kept = api.declutter([spire, selion, edge, panelled, clear], onMap, [[290, 290, 360, 330]])
  .map(e => e.label.id);
const frame = { width: 720, height: 360 };
const zooms = [1000, 1500, 3000, 6400].map(w => api.nameZoom(w, frame, [0, 6]));
process.stdout.write(JSON.stringify({ kept, zooms }));
"""
    result = subprocess.run(["node", "-e", script, str(ROOT / "web" / "map-names.js")],
                            check=True, capture_output=True, text=True)
    out = json.loads(result.stdout)
    assert out["kept"] == ["L1", "P1"]
    assert out["zooms"] == [1, 2, 3, 4]


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node to run the browser module")
def test_close_panning_clips_whole_names_with_halo_and_curve_clearance():
    script = """
const {insideCloseView} = require(process.argv[1]);
const screen = {left:-580, top:-160};
const viewport = {left:72, top:48, right:1440, bottom:900};
function fits(box, bow=0) {
  return insideCloseView({boxes:[box]}, screen, viewport, 2, bow);
}
console.log(JSON.stringify([
  fits([661,250,717,268]),
  fits([646,250,717,268]),
  fits([653,250,707,268]),
  fits([661,211,717,228], 4),
  fits([661,217,717,234], 4),
]));
"""
    result = subprocess.run(["node", "-e", script, str(ROOT / "web" / "map-names.js")],
                            capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == [True, False, False, False, True]


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node to run the browser module")
def test_a_name_keeps_clear_of_the_maps_edge_not_just_inside_it():
    """"Aearond Horn" sat on Equal Earth's top edge: its box's corners were
    just on the map, so its halo was cut by the outline (QA116S turn 2)."""
    script = """
const api = require(process.argv[1]);
const entry = (id, box) => ({ label: { id, priority: 50 }, boxes: [box] });
const onMap = (x, y) => x >= 0 && y >= 0 && x <= 1000 && y <= 500;
const kept = api.declutter([
  entry('top', [100, 1, 180, 13]), entry('left', [2, 200, 80, 212]),
  entry('bottom', [300, 488, 380, 499]), entry('clear', [400, 8, 460, 20]),
], onMap).map(e => e.label.id);
process.stdout.write(JSON.stringify({ kept, edge: api.EDGE_PX }));
"""
    result = subprocess.run(["node", "-e", script, str(ROOT / "web" / "map-names.js")],
                            check=True, capture_output=True, text=True)
    out = json.loads(result.stdout)
    assert out["kept"] == ["clear"]
    assert out["edge"] >= 4


def test_the_largest_ocean_is_not_named_a_zoom_later_for_its_larger_type():
    """World sweep 2026-12-11 (Hajamagus): the inland sea the world was
    made for, the largest ocean, had its name set a fifth larger for its
    rank, which alone held it back to zoom 2; the least ocean was named at
    fit. The rank's enlargement gives way before the zoom does."""
    from world import continent_labels, world_labels
    shape = (360, 720)
    land = np.zeros(shape, dtype=bool)
    features = [world_labels._feature("O1", "ocean", "Burnethurs Sea", (265, 152), rank=1, extent=127.3),
                world_labels._feature("O2", "ocean", "Ankh-Ahr", (150, 570), rank=2, extent=108.7)]
    candidates = continent_labels.candidates(features, [], shape)
    world_labels._rank_sizes(candidates)
    largest = next(c for c in candidates if c["id"] == "O1")
    assert largest["size"] > largest["plain_size"]
    # The enlarged name alone would not fit its water until zoom 2.
    assert continent_labels._size_zoom(largest, shape, continent_labels.zoom_range(*shape)) == 2
    placed = {label["id"]: label for label in continent_labels.place(candidates, shape, land, wrap=True)["labels"]}
    assert placed["O1"]["min_zoom"] <= placed["O2"]["min_zoom"] == 1
    assert placed["O1"]["size"] == largest["plain_size"]


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node to run the browser module")
def test_a_continents_name_steps_off_the_towns_it_would_cross():
    """World sweep 2026-12-11 (Ulnoth): "WHENUARANGI" drawn across
    "Irakrond" and "Waruta" on the settlement layer. Towns' names and marks
    are obstacles; a continent's name steps a line or part of its width
    aside to clear them, and gives way only where no step is clear. A town
    stays put: it has a mark to stand by."""
    script = """
const api = require(process.argv[1]);
const glyphs = Array.from('WHENUARANGI', (ch, i) => ({ ch, x: 300 + i * 20, y: 200, advance: 20 }));
const shape = { size: 20, glyphs, boxes: [[290, 188, 510, 212]] };
const continent = { label: { id: 'L1', priority: 100, kind: 'continent' }, boxes: shape.boxes,
  moves: api.steps(shape).map(moved => ({ shape: moved, boxes: moved.boxes })) };
const town = [[380, 190, 440, 210]];
const onMap = (x, y) => x >= 0 && y >= 0 && x <= 1000 && y <= 500;
const stepped = api.declutter([continent], onMap, town);
const moved = stepped[0]?.moved?.boxes[0] || null;
// Hemmed in on every side, it gives way.
const walls = [[0, 0, 1000, 500]];
const hemmed = api.declutter([{ ...continent }], onMap, walls).length;
process.stdout.write(JSON.stringify({ kept: stepped.length, moved, hemmed,
  movable: ['continent', 'realm', 'ocean', 'sea'].every(k => api.MOVABLE.has(k)) && !api.MOVABLE.has('place') }));
"""
    result = subprocess.run(["node", "-e", script, str(ROOT / "web" / "map-names.js")],
                            check=True, capture_output=True, text=True)
    out = json.loads(result.stdout)
    assert out["kept"] == 1 and out["moved"] is not None
    x0, y0, x1, y1 = out["moved"]
    assert not (x0 < 440 + 2 and x1 > 380 - 2 and y0 < 210 + 2 and y1 > 190 - 2), out["moved"]
    assert out["hemmed"] == 0 and out["movable"]
