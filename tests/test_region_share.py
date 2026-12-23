"""What a region world hands to its players is drawn on its region's own map
(world/region_share.py), never on the planet it lies on."""

import json
import re
import shutil
import subprocess

import numpy as np
import pytest
from PIL import Image

from world import region_share

FRAME = {"lat0": 56.6, "lon0": 11.2, "radius_km": 6371.0, "cell_km": 0.41, "width": 2016, "height": 1952,
         "x_min_km": -413.28, "y_max_km": 400.16}
TOWNS = [("Copenhagen", 55.68, 12.57), ("Oslo", 59.91, 10.75), ("Hamburg", 53.55, 9.99)]


@pytest.fixture
def sheet():
    return region_share.HomeMap("nowhere", "r1", "standard", FRAME)


def test_places_stand_on_the_regions_plane(sheet):
    assert sheet.at(11.2, 56.6) == pytest.approx((0.5, 0.5), abs=1e-4)
    east, south = sheet.at(12.57, 55.68)
    assert east > 0.5 and south > 0.5 and sheet.holds(12.57, 55.68)
    assert not sheet.holds(-9.5, 30.5) and not sheet.holds(None, 55)
    lon, lat = sheet.ground(np.array([east]), np.array([south]))
    assert (lon[0, 0], lat[0, 0]) == pytest.approx((12.57, 55.68), abs=1e-6)


@pytest.mark.skipif(not shutil.which("node"), reason="node")
def test_the_pages_script_places_a_town_where_python_does_and_reads_a_tap_back(sheet):
    script = region_share.FRAME_JS + f"""
const f = {json.dumps(sheet.record())};
console.log(JSON.stringify({json.dumps(TOWNS)}.map(([, lat, lon]) => {{
  const at = cvxAt(lon, lat, f), whole = cvxAt(lon, lat, null);
  return [at, cvxFrom(at[0], at[1], f), cvxFrom(whole[0], whole[1], null)];
}})));"""
    rows = json.loads(subprocess.run(["node", "-e", script], check=True, capture_output=True, text=True).stdout)
    for (name, lat, lon), (at, back, whole) in zip(TOWNS, rows):
        assert at == pytest.approx(sheet.at(lon, lat), abs=1e-9), name
        assert back == pytest.approx([lon, lat], abs=1e-6) and whole == pytest.approx([lon, lat], abs=1e-9)


def test_the_fog_blacks_out_all_the_party_has_not_seen(sheet):
    fog = {"enabled": True, "steps": [{"op": "reveal", "kind": "circle", "points": [[12.57, 55.68]],
                                       "radius_km": 60.0}]}
    white = Image.new("RGB", sheet.size(200), (255, 255, 255))
    seen = np.asarray(sheet.concealed(white, fog, 6371.0))[..., 0] == 255
    # A circle on the ground is a circle on an equal-area plane this small.
    share = np.pi * 60 ** 2 / (sheet.width_km * sheet.height_km)
    assert seen.mean() == pytest.approx(share, rel=0.05)
    u, v = sheet.at(12.57, 55.68)
    assert seen[int(v * seen.shape[0]), int(u * seen.shape[1])]
    # The players' page opens on that circle, not on the whole dark sheet.
    left, top, right, bottom = sheet.seen_box(sheet.concealed(white, fog, 6371.0))
    held = seen[top:bottom, left:right]
    assert held.sum() == seen.sum() and held.mean() > 0.4
    assert sheet.seen_box(white) is None


def test_players_see_the_towns_shown_to_them_and_none_of_the_planets(sheet, monkeypatch):
    from world import region_peoples
    towns = [{"id": "rt1", "name": "Seat", "class": "capital", "category": "capitals", "lat": 55.7, "lon": 12.5},
             {"id": "rt2", "name": "Port", "class": "town", "category": "ports", "lat": 56.2, "lon": 10.2}]
    monkeypatch.setattr(region_share, "own_places", lambda _dir: towns)
    monkeypatch.setattr(region_peoples, "read", lambda *_a: {
        "places": [*towns, {"id": "rt3", "name": "Croft", "class": "hamlet", "lat": 56.0, "lon": 9.0}],
        "roads": [{"rank": "road", "path": []}], "divisions": [{}], "crossings": [{}],
        "underworld_features": [{"name": "The Under-door"}]})
    overlay = {"features": [{"id": "C1", "category": "capitals", "lat": 55.0, "lon": 11.0},
                            {"id": "pin", "category": "story_pins", "lat": 56.0, "lon": 11.0},
                            {"id": "far", "category": "story_pins", "lat": 30.5, "lon": -9.5}]}
    assert [row["id"] for row in region_share.features("nowhere", overlay, sheet)] == ["rt1", "rt2", "pin"]
    campaign = {"visible_lore_categories": ["capitals"], "fog": {"enabled": False, "steps": []}}
    marks = sheet.marks(campaign)
    assert [row["id"] for row in marks["places"]] == ["rt1"]
    assert not marks["roads"] and not marks["divisions"] and "underworld_features" not in marks
    campaign["visible_lore_categories"] += ["settlements", "ports", "roads"]
    assert [row["id"] for row in sheet.marks(campaign)["places"]] == ["rt1", "rt2", "rt3"]
    assert sheet.marks(campaign)["roads"]


def test_the_web_maps_levels_cover_the_sheet(sheet):
    levels = sheet.levels(9)
    assert len(levels) == region_share.MAX_LEVEL + 1 and max(levels[-1]["width"], levels[-1]["height"]) == 4096
    for row in levels:
        assert (row["columns"] - 1) * region_share.TILE < row["width"] <= row["columns"] * region_share.TILE


@pytest.mark.skipif(not shutil.which("node"), reason="node")
def test_every_script_a_shared_page_carries_parses(tmp_path):
    """The website's map script once opened with a stray backslash, and every
    exported map was blank."""
    from world import campaign_invite, interactive_map, world_website
    scripts = []
    for start in ({}, {"start": [1, 1, 3, 2]}):
        page = interactive_map.render_page("A world", Image.new("RGB", (8, 4)), {
            "places": [], "groups": [], "width": 8, "height": 4, "frame": None, **start})
        assert ("function start()" in page) == bool(start)
        page = campaign_invite._with_point_script(page)
        scripts += [text for kind, text in re.findall(r"<script([^>]*)>(.*?)</script>", page, re.S)
                    if "json" not in kind]
    assert len(scripts) == 4 and "{{" not in "".join(scripts)
    for number, text in enumerate([*scripts, world_website._MAP_VIEWER_JS, world_website._SITE_JS]):
        path = tmp_path / f"{number}.js"
        path.write_text(text, encoding="utf-8")
        subprocess.run(["node", "--check", str(path)], check=True, capture_output=True)
