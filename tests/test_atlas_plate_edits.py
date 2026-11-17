"""The author's edits to the atlas plates themselves -- stamps, frames,
layers, titles and the plates list -- are kept, applied on every redraw and
carried through a rebuild (world/atlas_plate_edits.py)."""

import dataclasses
import json
import shutil
import subprocess
import textwrap
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from world import atlas, atlas_plate_edits as edits
from world.config import CONFIG
from world.sphere import Grid


# --------------------------------------------------------------------------
# The saved document
# --------------------------------------------------------------------------

def test_normalise_keeps_only_well_formed_edits():
    doc = edits.normalise({"plates": {
        "12-north": {"stamps": {"mountain@10.000,20.000": {"hidden": True, "size": 2},
                                "cities:C1": {"size": 1.5, "kind": "fort"},
                                "nonsense": {"hidden": True},
                                "cities:Q1": {"hidden": True}},
                     "layers": {"roads": False, "rivers": True, "weather": False},
                     "title": "  The   North ", "frame": {"centre": [10, 20]}},
        "../escape": {"title": "x"}},
        "removed": ["03-a", 7, "03-a"], "order": ["00-world.webp", "00-world"]})
    row = doc["plates"]["12-north"]
    assert row["stamps"] == {"cities:C1": {"size": 1.5, "kind": "fort"},
                             "mountain@10.000,20.000": {"hidden": True}}
    assert row["layers"] == {"roads": False}
    assert row["title"] == "The North" and "frame" not in row
    assert list(doc["plates"]) == ["12-north"]
    assert doc["removed"] == ["03-a"] and doc["order"] == ["00-world"]


def test_save_removes_the_file_when_nothing_is_left(tmp_path):
    edits.save(str(tmp_path), {"plates": {"03-a": {"title": "A"}}})
    assert (tmp_path / edits.FILENAME).is_file()
    edits.save(str(tmp_path), {})
    assert not (tmp_path / edits.FILENAME).exists()
    assert edits.load(str(tmp_path)) == edits.empty()


def test_changes_apply_and_reset_per_edit_and_per_plate():
    doc, _ = edits.apply_change({}, {"plate": "12-n", "stamp": "cities:C1", "edit": {"hidden": True}})
    doc, made = edits.apply_change(doc, {"plate": "12-n", "add_stamp": {
        "kind": "ruin", "at": [1.5, 2.5], "ref": "cities:s2", "ref_at": [1.0, 2.0]}})
    ident = made["id"]
    doc, _ = edits.apply_change(doc, {"plate": "12-n", "frame": {
        "centre": [10, 20], "extent": [8, 12], "rotation": 15}})
    doc, _ = edits.apply_change(doc, {"plate": "12-n", "title": "North", "subtitle": "a march"})
    doc, _ = edits.apply_change(doc, {"plate": "12-n", "layers": {"grid": False, "magic": False}})
    row = doc["plates"]["12-n"]
    assert row["stamps"] == {"cities:C1": {"hidden": True}}
    assert row["added"] == [{"id": ident, "kind": "ruin", "at": [1.5, 2.5],
                             "ref": "cities:s2", "ref_at": [1.0, 2.0]}]
    assert row["frame"] == {"centre": [10.0, 20.0], "extent": [8.0, 12.0], "rotation": 15.0}
    assert (row["title"], row["subtitle"]) == ("North", "a march")
    assert row["layers"] == {"grid": False, "magic": False}

    doc, _ = edits.apply_change(doc, {"plate": "12-n", "added_stamp": ident, "edit": {"size": 2}})
    assert doc["plates"]["12-n"]["added"][0]["size"] == 2.0
    doc, _ = edits.apply_change(doc, {"plate": "12-n", "layers": {"grid": True}})
    assert doc["plates"]["12-n"]["layers"] == {"magic": False}
    doc, _ = edits.apply_change(doc, {"plate": "12-n", "stamp": "cities:C1", "edit": {}})
    doc, _ = edits.apply_change(doc, {"plate": "12-n", "added_stamp": ident, "edit": None})
    assert "stamps" not in doc["plates"]["12-n"] and "added" not in doc["plates"]["12-n"]
    doc, _ = edits.apply_change(doc, {"plate": "12-n", "reset": "frame"})
    assert "frame" not in doc["plates"]["12-n"]
    doc, _ = edits.apply_change(doc, {"plate": "12-n", "reset": True})
    assert doc["plates"] == {}
    with pytest.raises(ValueError):
        edits.apply_change(doc, {"plate": "12-n", "layers": {"clouds": False}})
    with pytest.raises(ValueError):
        edits.apply_change(doc, {"plate": "12-n", "add_stamp": {"kind": "dragon", "at": [0, 0]}})


def test_the_plates_list_adds_duplicates_deletes_restores_and_orders():
    doc, made = edits.apply_change({}, {"add_plate": {
        "title": "The Shard Coast", "region": [-10, 10, 30, 60], "source": {"kind": "rectangle"}}})
    added = made["file"]
    assert edits.is_added(added) and added.startswith("50-the-shard-coast-")
    doc, _ = edits.apply_change(doc, {"plate": "12-n", "title": "North"})
    doc, _ = edits.apply_change(doc, {"plate": "12-n", "layers": {"roads": False}})
    doc, _ = edits.apply_change(doc, {"order": ["12-n", added, "00-world"]})
    doc, made = edits.apply_change(doc, {"duplicate": "12-n", "from": {
        "title": "North", "region": [0, 20, 0, 30], "kind": "region"}})
    copy = made["file"]
    assert doc["plates"][copy] == {"layers": {"roads": False}}
    assert doc["order"] == ["12-n", copy, added, "00-world"]
    assert edits.title_for(doc, copy) == "North (copy)"

    doc, _ = edits.apply_change(doc, {"remove": "12-n"})
    assert doc["removed"] == ["12-n"] and "12-n" not in doc["plates"]
    doc, _ = edits.apply_change(doc, {"remove": added})
    assert [row["file"] for row in doc["added_plates"]] == [copy]
    doc, _ = edits.apply_change(doc, {"restore": "12-n"})
    assert doc["removed"] == []
    with pytest.raises(ValueError):
        edits.apply_change(doc, {"add_plate": {"title": "x", "region": [0, 0, 0, 0],
                                               "source": {"kind": "rectangle"}}})


def test_plate_digest_is_none_for_a_plate_never_edited():
    doc, _ = edits.apply_change({}, {"plate": "12-n", "title": "North"})
    assert edits.plate_digest(doc, "03-other") is None
    first = edits.plate_digest(doc, "12-n.webp")
    assert first and first == edits.plate_digest(doc, "12-n-unlabelled")
    doc, _ = edits.apply_change(doc, {"plate": "12-n", "title": "Norther"})
    assert edits.plate_digest(doc, "12-n") != first


# --------------------------------------------------------------------------
# Rebuilds
# --------------------------------------------------------------------------

def test_edits_follow_their_place_and_are_let_go_with_it():
    doc = {"plates": {"12-n": {
        "stamps": {"cities:t4": {"hidden": True}, "cities:C2": {"size": 2},
                   "mountain@1.000,2.000": {"hidden": True}},
        "added": [{"id": "abcdef", "kind": "fort", "at": [1, 2], "ref": "cities:s9", "ref_at": [1, 2]}]}},
        "added_plates": [
            {"file": "50-a-111111", "title": "A", "region": [0, 10, 0, 10],
             "source": {"kind": "realm", "ref": "realms:C2"}},
            {"file": "50-b-222222", "title": "B", "region": [0, 10, 0, 10],
             "source": {"kind": "city", "ref": "cities:t4"}}]}
    fates = {("cities", "t4"): ("move", "t7"), ("cities", "C2"): ("keep", "C2"),
             ("cities", "s9"): ("release", None), ("realms", "C2"): ("release", None)}
    carried, changes = edits.carry(doc, lambda bucket, ident: fates.get((bucket, ident), ("keep", ident)))
    row = carried["plates"]["12-n"]
    assert set(row["stamps"]) == {"cities:t7", "cities:C2", "mountain@1.000,2.000"}
    assert "ref" not in row["added"][0]
    sources = {plate["file"]: plate["source"] for plate in carried["added_plates"]}
    assert sources["50-a-111111"] == {"kind": "rectangle"}
    assert sources["50-b-222222"] == {"kind": "city", "ref": "cities:t7"}
    assert ("move", "cities:t4", "cities:t7") in changes and ("release", "cities:s9", None) in changes


def test_rebuild_carry_rekeys_the_saved_file(tmp_path):
    from world.name_continuity import carry_author_data
    edits.save(str(tmp_path), {"plates": {"12-n": {"stamps": {
        "cities:t4": {"hidden": True}, "cities:t5": {"size": 2}}}}})
    before = {"sites": {"cities": {"t4": [1.0, 2.0], "t5": [3.0, 4.0]}}, "names": {}}
    report = carry_author_data(str(tmp_path), {"cities": {"t9": "t4"}}, before)
    assert edits.load(str(tmp_path))["plates"]["12-n"]["stamps"] == {"cities:t9": {"hidden": True}}
    assert any(row["section"] == "atlas_plates" and row["feature_id"] == "t5"
               for row in report["released_entries"])


# --------------------------------------------------------------------------
# Stamps
# --------------------------------------------------------------------------

def _ground():
    """A 10 px-per-degree plate of latitude -y/10, longitude x/10."""
    def to_ground(y, x):
        return -y / 10.0, x / 10.0

    def to_px(lat, lon):
        y, x = -lat * 10.0, lon * 10.0
        return (y, x) if 0 <= x < 400 and 0 <= y < 400 else None
    return to_ground, to_px


def _stamps():
    return [(100, 100, "mountain", (0.0, False), 20.0, 3, False, None, "natural"),
            (120, 140, "conifer", ((84, 114, 96),), 12.0, 4, True, None, "natural"),
            (200, 200, "city", (3,), 30.0, 5, False, "cities:C1", "settlement"),
            (300, 300, "mushroom", ((196, 104, 188),), 12.0, 6, False, None, "magic")]


def test_stamps_are_hidden_moved_resized_and_swapped_by_their_key():
    to_ground, to_px = _ground()
    look = edits.PlateLook({"plates": {"12-n": {"stamps": {
        edits.stamp_key("mountain", -10.0, 10.0): {"hidden": True},
        edits.stamp_key("conifer", -12.0, 14.0): {"at": [-5.0, 5.0], "size": 2},
        "cities:C1": {"kind": "fort"}}}}}, "12-n")
    drawn, missing = edits.apply_stamps(_stamps(), look, to_ground=to_ground, to_px=to_px, unit=20.0)
    rows = {row[7]: row for row in drawn}
    assert missing == []
    assert edits.stamp_key("mountain", -10.0, 10.0) not in rows
    tree = rows[edits.stamp_key("conifer", -12.0, 14.0)]
    assert tree[:2] == (50, 50) and tree[4] == 24.0 and tree[8] == "e"
    fort = rows["cities:C1"]
    assert fort[2] == "fort" and fort[3] == ()
    assert rows[edits.stamp_key("mushroom", -30.0, 30.0)][8] == ""


def test_an_edit_finds_the_nearest_stamp_of_its_kind_after_a_rebuild_or_is_reported():
    to_ground, to_px = _ground()
    near = edits.stamp_key("mountain", -10.5, 10.5)     # 5 px off the new stamp
    far = edits.stamp_key("mountain", -30.0, 5.0)       # nothing within reach
    wrong_kind = edits.stamp_key("hill", -10.0, 10.0)
    look = edits.PlateLook({"plates": {"p": {"stamps": {
        near: {"size": 2}, far: {"hidden": True}, wrong_kind: {"hidden": True}}}}}, "p")
    drawn, missing = edits.apply_stamps(_stamps(), look, to_ground=to_ground, to_px=to_px, unit=20.0)
    mountain = next(row for row in drawn if row[2] == "mountain")
    assert mountain[4] == 40.0 and mountain[8] == "e"
    assert sorted(missing) == sorted([far, wrong_kind])


def test_magic_areas_off_drops_their_stamps_and_added_stamps_follow_their_place():
    to_ground, to_px = _ground()
    look = edits.PlateLook({"plates": {"p": {
        "layers": {"magic": False},
        "added": [{"id": "a1b2c3", "kind": "ruin", "at": [-20.0, 21.0],
                   "ref": "cities:C1", "ref_at": [-20.0, 20.0]},
                  {"id": "d4e5f6", "kind": "capital", "at": [-1.0, 1.0], "size": 0.5}]}}}, "p")
    drawn, _ = edits.apply_stamps(_stamps(), look, to_ground=to_ground, to_px=to_px, unit=10.0,
                                  places={"cities:C1": (-22.0, 20.0)})
    kinds = [row[2] for row in drawn]
    assert "mushroom" not in kinds
    ruin = next(row for row in drawn if row[7] == "added:a1b2c3")
    # The city moved two degrees south; its ruin with it.
    assert ruin[:2] == (220, 210) and ruin[8] == "a"
    capital = next(row for row in drawn if row[7] == "added:d4e5f6")
    assert capital[2:4] == ("city", (3,)) and capital[4] == pytest.approx(10.0 * 3.4 * 0.5)


# --------------------------------------------------------------------------
# Frames and plans
# --------------------------------------------------------------------------

def test_a_turned_sheet_maps_points_both_ways():
    sheet = edits.TurnedSheet((500, 400), (300, 200), 30.0)
    x, y = sheet.to_sheet(np.array([120.0, 250.0]), np.array([80.0, 200.0]))
    bx, by = sheet.to_drawn(x, y)
    assert np.allclose(bx, [120.0, 250.0]) and np.allclose(by, [80.0, 200.0])
    # The middle stays the middle.
    cx, cy = sheet.to_sheet(250.0, 200.0)
    assert abs(cx - 150.0) <= 1 and abs(cy - 100.0) <= 1
    height, width = edits.TurnedSheet.drawn_extent(10.0, 20.0, 90.0)
    assert (round(height, 6), round(width, 6)) == (20.0, 10.0)


def test_frames_and_titles_dress_a_plate_and_a_reset_restores_its_plan():
    doc, _ = edits.apply_change({}, {"plate": "12-n", "frame": {
        "centre": [10, 170], "extent": [10, 30], "rotation": 20}})
    doc, _ = edits.apply_change(doc, {"plate": "12-n", "title": "North"})
    plate = {"kind": "region", "file": "12-n", "title": "Old", "region": [0, 20, 0, 30]}
    dressed = edits.dress(plate, doc)
    assert dressed["region"] == (5.0, 15.0, 155.0, 185.0)
    assert dressed["planned_region"] == [0, 20, 0, 30] and dressed["rotation"] == 20.0
    assert dressed["title"] == "North" and dressed["plate_edits"]
    again = edits.dress(dressed, {})
    assert again["region"] == [0, 20, 0, 30]
    assert "rotation" not in again and "planned_region" not in again and "plate_edits" not in again
    world = edits.dress({"kind": "world", "file": "12-n", "region": [-90, 90, -180, 180]}, doc)
    assert world["region"] == [-90, 90, -180, 180] and "rotation" not in world


def test_plan_drops_deleted_plates_adds_the_authors_and_orders_them():
    doc, made = edits.apply_change({}, {"add_plate": {
        "title": "Coast", "region": [0, 10, 0, 10], "source": {"kind": "rectangle"}}})
    doc, _ = edits.apply_change(doc, {"remove": "11-gone"})
    doc, _ = edits.apply_change(doc, {"order": [made["file"], "00-world"]})
    plates = [{"kind": "world", "file": "00-world"}, {"kind": "continent", "file": "01-land"},
              {"kind": "region", "file": "11-gone"}]
    cfg = SimpleNamespace(plate_width_region=1800, plate_width_continent=2400)
    planned = edits.plan(plates, doc, cfg)
    assert [plate["file"] for plate in planned] == ["00-world", "01-land", made["file"]]
    assert planned[-1]["added_plate"] and planned[-1]["width_px"] == 1800
    assert [p["file"] for p in edits.ordered(planned, doc, lambda p: p["file"])] == [
        made["file"], "00-world", "01-land"]


def test_an_added_plate_is_framed_again_on_its_realm():
    grid = Grid(72, 36, 6371.0)
    land = np.zeros((36, 72), dtype=bool)
    land[10:20, 30:50] = True
    realm = np.full((36, 72), -1)
    realm[10:20, 40:50] = 1
    doc, _ = edits.apply_change({}, {"add_plate": {
        "title": "Realm", "region": [-80, -70, 0, 10], "source": {"kind": "realm", "ref": "realms:C2"}}})
    cfg = dataclasses.replace(CONFIG)
    ctx = dict(grid=grid, cfg=cfg, land=land, settle=SimpleNamespace(realm=realm), civ=None,
               names={}, world_dir="")
    planned = edits.plan([], doc, cfg, ctx)
    south, north, west, east = planned[0]["region"]
    assert south < 0 < north and west < 30 < east


# --------------------------------------------------------------------------
# On a drawn plate
# --------------------------------------------------------------------------

def _render(tmp_path, look, rotation=0.0, name="12-testland.png"):
    height, width = 24, 48
    grid = Grid(width, height, 6371.0)
    land = np.zeros((height, width), dtype=bool)
    land[5:19, 8:38] = True
    elevation = np.where(land, 450.0, -2200.0)
    realm = np.full((height, width), -1, dtype=np.int16)
    realm[land] = 0
    hydrology = SimpleNamespace(
        is_river=np.zeros_like(land), drainage_km2=np.zeros_like(elevation),
        lake=np.zeros_like(land), salt_pan=np.zeros_like(land),
        rivers=[], river_reaches=[], deltas=[])
    civilization = SimpleNamespace(cradles=[{"row": 10, "col": 18}],
                                   secondary=[{"row": 12, "col": 25}], towns=[])
    settlement = SimpleNamespace(realm=realm, roads=[], road_class=[], sea_lanes=[],
                                 sea_lane_ends=[], forts=[])
    names = {"world": "Audit World", "continents": {"L1": "Testland"},
             "realms": {"C1": "The Test Realm"}, "cities": {"C1": "Anchorhold", "s1": "Dunmore"},
             "ocean_sites": [], "water_sites": [], "lake_sites": [],
             "ranges": {}, "rivers": {}, "powers": {}}
    cfg = dataclasses.replace(CONFIG, atlas_supersample=1, atlas_memory_guard=False,
                              atlas_margin=False)
    output = Path(tmp_path) / name
    region = (-60.0, 60.0, -120.0, 120.0)
    atlas.render_atlas(grid, cfg, elevation, land, hydrology, np.zeros_like(realm),
                       np.zeros_like(elevation), str(output), civ=civilization,
                       settle=settlement, names=names, width_px=800, title="Testland",
                       mode="region", seed=7, region=region, rotation=rotation, plate_edits=look)
    return atlas.PLATE_AUDITS[str(output)], output


def test_a_plate_draws_the_authors_stamps_and_lists_them(tmp_path):
    doc, made = edits.apply_change({}, {"plate": "12-testland", "stamp": "cities:s1",
                                        "edit": {"hidden": True}})
    doc, made = edits.apply_change(doc, {"plate": "12-testland", "add_stamp": {
        "kind": "volcano", "at": [0.0, 0.0]}})
    doc, _ = edits.apply_change(doc, {"plate": "12-testland", "subtitle": "a test march"})
    audit, _ = _render(tmp_path, edits.PlateLook(doc, "12-testland"))
    rows = {row[0]: row for row in audit["stamps"]["rows"]}
    assert "cities:C1" in rows and "cities:s1" not in rows
    volcano = rows["added:" + made["id"]]
    assert volcano[1] == "volcano" and volcano[7] == "a"
    # Latitude 0, longitude 0 is the middle of this plate.
    assert abs(volcano[3] - audit["frame"]["width"] / 2) < 3
    assert abs(volcano[4] - audit["frame"]["height"] / 2) < 3
    json.dumps(audit)

    # The stamps go beside the sheet, not into its record.
    from world.plates import plate_variant_records
    records = plate_variant_records({"kind": "region", "file": "12-testland"}, str(tmp_path),
                                    str(tmp_path / "12-testland.png"), atlas.PLATE_AUDITS)
    assert "stamps" not in records[0]["label_audit"]
    sidecar = json.loads((tmp_path / ("12-testland" + edits.STAMPS_SUFFIX)).read_text())
    assert sidecar["plate"] == "12-testland" and len(sidecar["rows"]) == len(rows)


def test_a_turned_plate_keeps_its_frames_size_and_says_how_it_turned(tmp_path):
    flat, _ = _render(tmp_path, edits.PlateLook(), name="12-flat.png")
    turned, path = _render(tmp_path, edits.PlateLook(), rotation=25.0, name="12-turned.png")
    from PIL import Image
    with Image.open(path) as image:
        size = image.size
    frame = turned["frame"]
    assert frame["projection"] == "turned" and frame["rotation"] == 25.0
    assert abs(size[0] - flat["frame"]["width"]) <= 2 and abs(size[1] - flat["frame"]["height"]) <= 2
    assert frame["drawn_width"] > size[0]
    for row in turned["stamps"]["rows"]:
        assert 0 <= row[3] < size[0] and 0 <= row[4] < size[1]


def test_routes_read_and_write_the_plate_edits(tmp_path):
    from studio_routes.world_map_reads import get_atlas_plate_edits
    from studio_routes.world_mutations import patch_atlas_plate_edits
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "names": {"realms": {"C1": "Ys"}, "cities": {"C1": "Anchorhold"}},
        "atlas_plates": [{"file": "12-n", "kind": "region", "title": "North",
                          "region": [0, 10, 0, 10], "label_audit": {"frame": {"width": 9}}}]}))
    answer = patch_atlas_plate_edits("w", str(tmp_path), {"plate": "12-n", "layers": {"roads": False}}, {})
    assert answer.status == 200
    copied = patch_atlas_plate_edits("w", str(tmp_path), {"duplicate": "12-n"}, {})
    assert copied.status == 200 and edits.is_added(copied.body["file"])
    read = get_atlas_plate_edits("w", str(tmp_path), {"plate": ["12-n-unlabelled"]}, {})
    body = read.body
    assert body["plate"] == "12-n" and body["frame"] == {"width": 9}
    assert body["edits"]["plates"]["12-n"]["layers"] == {"roads": False}
    assert {row["ref"] for row in body["places"]} == {"realms:C1", "cities:C1"}
    assert [row["file"] for row in body["plates"]][0] == "12-n"
    assert any(row["file"] == copied.body["file"] and row.get("not_drawn") for row in body["plates"])
    refused = patch_atlas_plate_edits("w", str(tmp_path), {"plate": "12-n", "frame": {"centre": [0, 0]}}, {})
    assert refused.status == 400


# --------------------------------------------------------------------------
# The Atlas screen turns a point of a turned plate back as the server does
# --------------------------------------------------------------------------

NODE = shutil.which("node")
ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(NODE is None, reason="node is required for the editor's arithmetic")
def test_the_editor_maps_a_turned_plate_as_the_renderer_does():
    sheet = edits.TurnedSheet((640, 500), (400, 300), -35.0)
    frame = {"projection": "turned", "rotation": -35.0, "drawn_width": 640, "drawn_height": 500,
             "crop_left": sheet.left, "crop_top": sheet.top, "width": 400, "height": 300,
             "north": 40.0, "south": -10.0, "west": 100.0, "east": 164.0}
    points = [[10.0, 20.0], [200.0, 150.0], [399.0, 299.0]]
    module = (ROOT / "web" / "atlas-plate-editor.js").as_posix()
    source = textwrap.dedent(f"""
        const editor = require({json.dumps(module)});
        const frame = {json.dumps(frame)};
        process.stdout.write(JSON.stringify({json.dumps(points)}.map(([x, y]) => {{
          const ground = editor.groundAt(frame, x, y);
          return [editor.turnedToDrawn(frame, x, y), ground, editor.pixelAt(frame, ground[0], ground[1])];
        }})));
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    for (x, y), (drawn, ground, back) in zip(points, json.loads(result.stdout)):
        bx, by = sheet.to_drawn(x, y)
        assert drawn == pytest.approx([float(bx), float(by)], abs=1e-6)
        assert ground[0] == pytest.approx(40.0 - by / 500 * 50.0, abs=1e-3)
        assert ground[1] == pytest.approx(100.0 + bx / 640 * 64.0, abs=1e-3)
        assert back == pytest.approx([x, y], abs=0.05)
