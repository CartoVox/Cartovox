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


def test_every_zoom_keeps_the_names_apart_and_nothing_is_written(world):
    before = _hashes(world)
    shown = set()
    for zoom in range(0, 5):
        body = world_labels.labels_at(str(world), zoom)
        assert body["frame"] == {"width": 180, "height": 90}
        boxes = [label["box_px"] for label in body["labels"]]
        for i, a in enumerate(boxes):
            for b in boxes[i + 1:]:
                assert not continent_labels.boxes_overlap(a, b, pad=-1.0)
        shown |= {label["text"] for label in body["labels"]}
    assert {"THE LONG SEA", "WESTMARK", "SUNREACH", "GREYSPINE"} <= shown
    assert _hashes(world) == before


def test_a_name_once_shown_stays_shown_deeper_in(world):
    seen = {}
    for zoom in range(0, 5):
        for label in world_labels.labels_at(str(world), zoom)["labels"]:
            seen.setdefault(label["id"], []).append(zoom)
    for zooms in seen.values():
        assert zooms == list(range(zooms[0], zooms[0] + len(zooms)))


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
process.stdout.write(JSON.stringify({ zooms, whole: api.broken(whole), split: api.broken(split), line }));
"""
    result = subprocess.run(["node", "-e", script, str(ROOT / "web" / "map-names.js")],
                            check=True, capture_output=True, text=True)
    out = json.loads(result.stdout)
    assert out["zooms"] == [0, 0, 1, 1, 3, 6]
    assert out["whole"] is False and out["split"] is True
    # The line runs on past both letters, in the layer's units.
    assert out["line"].startswith("M -40.00 0.00") and out["line"].endswith("L 56.00 0.00")
