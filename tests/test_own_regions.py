"""The author's own regions and their edits to the natural ones
(world/own_regions.py): how they are kept, rasterised again, changed, and
read by the gazetteer, the map names and the exports."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from tests.test_gazetteer import H, W, _lat, _lon, build_world
from world import own_regions as own


def _box(row0: int, row1: int, col0: int, col1: int) -> list:
    """A ring round cells rows row0..row1-1, columns col0..col1-1."""
    west, east = -180.0 + col0 * 360.0 / W, -180.0 + col1 * 360.0 / W
    north, south = 90.0 - row0 * 180.0 / H, 90.0 - row1 * 180.0 / H
    return [[west, north], [east, north], [east, south], [west, south]]


@pytest.fixture
def world(tmp_path: Path) -> Path:
    path = build_world(tmp_path)
    # Two natural regions side by side, so they can be painted and merged.
    data = dict(np.load(path / "world_data.npz"))
    natural = np.where(data["land"], 0, -1).astype(np.int32)
    natural[6:30, 35:60] = 1
    data["physiographic_region"] = natural
    np.savez_compressed(path / "world_data.npz", **data)
    return path


def _create(world: Path, name: str, ring: list, **extra) -> dict:
    revision = own.load(str(world))["revision"]
    return own.change(str(world), {"action": "create", "revision": revision, "name": name,
                                   "shape": {"ring": ring}, **extra})


# ---------------------------------------------------------------------------
# Rings and cells
# ---------------------------------------------------------------------------

def test_traced_cells_come_back_exactly_at_the_same_size():
    rng = np.random.default_rng(7)
    for _ in range(12):
        mask = rng.random((H, W)) < 0.3
        mask[:, 0] |= rng.random(H) < 0.5
        mask[:, -1] |= rng.random(H) < 0.5
        assert (own.rings_mask(own.trace(mask), W, H) == mask).all()


def test_a_region_across_the_date_line_and_a_hole_survive_the_trace():
    mask = np.zeros((H, W), dtype=bool)
    mask[5:20, :6] = True
    mask[5:20, -6:] = True
    mask[10:14, 1:3] = False
    rings = own.trace(mask)
    assert (own.rings_mask(rings, W, H) == mask).all()
    # As GeoJSON: polygons each with their holes, outer rings anticlockwise.
    shapes = own.polygons(rings)
    assert sum(len(polygon) - 1 for polygon in shapes) == 1


def test_shapes_are_rasterised_again_at_another_resolution():
    mask = np.zeros((H, W), dtype=bool)
    mask[8:16, 20:30] = True
    rings = own.trace(mask)
    finer = own.rings_mask(rings, W * 2, H * 2)
    assert finer.sum() == mask.sum() * 4
    assert (finer[::2, ::2] == mask).all()


def test_a_lasso_drawn_across_the_date_line_wraps():
    ring = [[170.0, 10.0], [-170.0, 10.0], [-170.0, -10.0], [170.0, -10.0]]
    mask = own.rings_mask([ring], W, H)
    columns = np.flatnonzero(mask.any(axis=0))
    assert mask.any() and columns.min() == 0 and columns.max() == W - 1
    assert not mask[:, W // 2].any()


def test_a_brush_covers_the_cells_near_its_path():
    mask = own.brush_mask([[0.0, 0.0], [30.0, 0.0]], 600.0, W, H, 6371.0)
    row = H // 2
    assert mask[row, int((15.0 + 180.0) / 360.0 * W)]
    assert not mask[row, int((90.0 + 180.0) / 360.0 * W)]


def test_one_bad_record_never_takes_the_others_with_it():
    document = own.clean({"revision": 3, "regions": [
        {"id": "own_0001", "name": "West Coast", "kind": "cultural", "parts": [{"rings": [_box(6, 12, 10, 14)]}]},
        {"id": "own_0002", "name": "", "kind": "cultural", "parts": [{"rings": [_box(6, 12, 10, 14)]}]},
        {"id": "bad", "name": "Nope", "parts": [{"rings": [_box(6, 12, 10, 14)]}]},
        {"id": "own_0003", "name": "No shape", "parts": [{"rings": [[[0, 0]]]}]},
    ], "natural": [{"op": "hide", "region": "phys_0001"}, {"op": "merge", "region": "phys_0001"}]})
    assert [row["id"] for row in document["regions"]] == ["own_0001"]
    assert document["natural"] == [{"op": "hide", "region": "phys_0001"}]
    assert document["next"] == 2 and document["revision"] == 3


# ---------------------------------------------------------------------------
# Changing them
# ---------------------------------------------------------------------------

def test_a_region_is_drawn_named_and_kept_beside_the_world(world: Path):
    listing = _create(world, "West Coast", _box(6, 30, 10, 14), kind="cultural", colour="#5F8FCF")
    row = listing["regions"][0]
    assert row["id"] == "own_0001" and row["name"] == "West Coast" and row["colour"] == "#5f8fcf"
    assert row["area_km2"] > 0 and row["land_share"] == pytest.approx(1.0)
    saved = json.loads((world / own.FILE).read_text())
    assert saved["revision"] == 1 and saved["regions"][0]["parts"][0]["rings"]


def test_it_may_take_in_the_sea(world: Path):
    listing = _create(world, "The Narrows", _box(2, 10, 5, 15))
    assert 0.0 < listing["regions"][0]["land_share"] < 1.0


def test_a_stale_revision_is_refused(world: Path):
    _create(world, "West Coast", _box(6, 30, 10, 14))
    with pytest.raises(own.RegionConflict):
        own.change(str(world), {"action": "update", "revision": 0, "id": "own_0001", "name": "X"})


def test_painting_adds_and_takes_ground(world: Path):
    _create(world, "West Coast", _box(6, 30, 10, 14))
    before = own.own_masks(str(world))["own_0001"].sum()
    revision = own.load(str(world))["revision"]
    own.change(str(world), {"action": "paint", "revision": revision, "id": "own_0001", "mode": "add",
                            "shape": {"ring": _box(6, 30, 14, 18)}})
    assert own.own_masks(str(world))["own_0001"].sum() == before * 2
    revision = own.load(str(world))["revision"]
    own.change(str(world), {"action": "paint", "revision": revision, "id": "own_0001", "mode": "remove",
                            "shape": {"ring": _box(6, 30, 10, 14)}})
    mask = own.own_masks(str(world))["own_0001"]
    assert mask.sum() == before and mask[10, 15] and not mask[10, 11]


def test_two_regions_merge_and_one_splits(world: Path):
    _create(world, "North", _box(6, 12, 10, 20))
    _create(world, "South", _box(12, 18, 10, 20))
    revision = own.load(str(world))["revision"]
    listing = own.change(str(world), {"action": "merge", "revision": revision, "id": "own_0001", "into": "own_0002"})
    assert [row["id"] for row in listing["regions"]] == ["own_0002"]
    assert own.own_masks(str(world))["own_0002"].sum() == 12 * 10
    revision = own.load(str(world))["revision"]
    listing = own.change(str(world), {"action": "split", "revision": revision, "id": "own_0002",
                                      "name": "East End", "shape": {"ring": _box(4, 20, 15, 22)}})
    masks = own.own_masks(str(world))
    assert listing["selected"] == "own_0003"
    assert masks["own_0002"].sum() == 12 * 5 and masks["own_0003"].sum() == 12 * 5
    assert not (masks["own_0002"] & masks["own_0003"]).any()


def test_natural_regions_are_painted_merged_hidden_and_put_back(world: Path):
    path = str(world)
    revision = own.load(path)["revision"]
    own.change(path, {"action": "paint", "revision": revision, "id": "phys_0000", "mode": "add",
                      "shape": {"ring": _box(6, 30, 35, 40)}})
    natural = own.natural_map(path)
    assert (natural[6:30, 35:40] == 0).all() and (natural[6:30, 40:60] == 1).all()
    # Painted ground is land only: the sea beside it stays out.
    assert (natural[:6] == -1).all()
    revision = own.load(path)["revision"]
    own.change(path, {"action": "merge", "revision": revision, "id": "phys_0001", "into": "phys_0000"})
    assert not (own.natural_map(path) == 1).any()
    assert [row["id"] for row in own.effective_natural_regions(path)] == ["phys_0000"]
    revision = own.load(path)["revision"]
    own.change(path, {"action": "reset", "revision": revision, "id": "phys_0001"})
    revision = own.load(path)["revision"]
    listing = own.change(path, {"action": "hide", "revision": revision, "id": "phys_0001"})
    assert not (own.natural_map(path) == 1).any()
    assert next(row for row in listing["natural"] if row["id"] == "phys_0001")["hidden"]
    revision = own.load(path)["revision"]
    own.change(path, {"action": "show", "revision": revision, "id": "phys_0001"})
    assert (own.natural_map(path)[6:30, 40:60] == 1).all()


def test_a_natural_region_split_gives_its_part_to_a_region_of_its_own(world: Path):
    path = str(world)
    revision = own.load(path)["revision"]
    listing = own.change(path, {"action": "split", "revision": revision, "id": "phys_0001",
                                "name": "The Far Shore", "shape": {"ring": _box(6, 30, 50, 60)}})
    row = listing["regions"][0]
    assert row["kind"] == "natural" and row["from"] == "phys_0001"
    natural = own.natural_map(path)
    assert (natural[6:30, 50:60] == -1).all() and (natural[6:30, 35:50] == 1).all()
    assert own.own_masks(path)[row["id"]][6:30, 50:60].all()


def test_an_edit_for_a_region_the_world_lost_waits_and_can_be_dropped(world: Path):
    path = str(world)
    document = own.load(path)
    document["natural"].append({"op": "hide", "region": "phys_0040"})
    (world / own.FILE).write_text(json.dumps(document))
    listing = own.listing_for(path)
    assert listing["waiting"] == 1
    listing = own.change(path, {"action": "forget", "revision": listing["revision"]})
    assert listing["waiting"] == 0


def test_the_field_packs_the_edited_map_the_land_and_each_region(world: Path):
    _create(world, "West Coast", _box(6, 30, 10, 14))
    payload = own.field_payload(str(world))
    assert payload[:4] == own.FIELD_MAGIC
    length = int.from_bytes(payload[4:8], "little")
    header = json.loads(payload[8:8 + length])
    assert header["regions"] == ["own_0001"]
    size = header["width"] * header["height"]
    assert len(payload) == 8 + length + size * 3 + (size + 7) // 8


# ---------------------------------------------------------------------------
# Where they are read
# ---------------------------------------------------------------------------

def test_the_gazetteer_lists_and_opens_an_own_region(world: Path):
    from world.gazetteer import build_gazetteer_entry, build_gazetteer_index
    _create(world, "West Coast", _box(6, 30, 10, 22), kind="cultural")
    entries = {row["id"]: row for row in build_gazetteer_index(str(world))["entries"]}
    entry = entries["lands:own_0001"]
    assert entry["name"] == "West Coast" and entry["kind_label"] == "Cultural region"
    dossier = build_gazetteer_entry(str(world), "lands:own_0001")
    related = {row["id"] for row in dossier["related"]}
    # The realm and the capital inside it, and the natural region it lies on.
    assert "realms:C1" in related and "cities:C1" in related and "lands:phys_0000" in related


def test_a_hidden_natural_region_leaves_the_gazetteer(world: Path):
    from world.gazetteer import build_gazetteer_index
    own.change(str(world), {"action": "hide", "revision": 0, "id": "phys_0001"})
    ids = {row["id"] for row in build_gazetteer_index(str(world))["entries"]}
    assert "lands:phys_0001" not in ids and "lands:phys_0000" in ids


def test_the_map_names_carry_an_own_region_along_its_long_axis(world: Path):
    from world.world_labels import world_features
    _create(world, "West Coast", _box(6, 30, 10, 14))
    features, _land = world_features(str(world))
    region = next(row for row in features if row["kind"] == "author_region")
    assert region["name"]["name"] == "West Coast" and len(region.get("path") or []) >= 2


def test_the_geojson_layer_holds_each_region_as_a_multipolygon(world: Path):
    _create(world, "West Coast", _box(6, 30, 10, 14), kind="historical")
    features = own.geojson_features(str(world))
    assert features[0]["properties"]["type"] == "Author region"
    assert features[0]["properties"]["kind"] == "historical"
    assert features[0]["geometry"]["type"] == "MultiPolygon"
    ring = features[0]["geometry"]["coordinates"][0][0]
    assert ring[0] == ring[-1]


def test_a_region_marked_for_the_atlas_has_a_plate_framed_on_it(world: Path):
    from types import SimpleNamespace
    from world.author_plates import plan
    from world.sphere import Grid
    _create(world, "West Coast", _box(6, 30, 10, 14))
    own.change(str(world), {"action": "update", "revision": 1, "id": "own_0001", "plate": True})
    land = np.load(world / "world_data.npz")["land"]
    cfg = SimpleNamespace(plate_region_km=1500.0, plate_width_region=1200)
    plates, note = plan([], Grid(W, H, 6371.0), cfg, land, str(world), None)
    assert note and plates[0]["title"] == "West Coast"
    assert plates[0]["subject"] == {"own_region": "own_0001"}


def test_the_vault_gets_a_page_per_region_and_loses_a_deleted_ones(world: Path):
    _create(world, "West Coast", _box(6, 30, 10, 14))
    assert own.write_vault_pages(str(world)) == 1
    page = world / "codex" / "_generated" / "lands" / "West Coast (own_0001).md"
    assert page.is_file() and "Cultural region" in page.read_text(encoding="utf-8")
    own.change(str(world), {"action": "delete", "revision": 1, "id": "own_0001"})
    own.write_vault_pages(str(world))
    assert not page.exists()


def test_the_routes_list_change_and_pack_the_regions(world: Path):
    from studio_routes.world_actions import dispatch_world_action_route
    from studio_routes.world_read import dispatch_world_read_route
    from tests.test_gazetteer import WORLD_ID
    root = str(world.parent)
    base = f"/api/worlds/{WORLD_ID}/own-regions"
    listing = dispatch_world_read_route(base, query={}, worlds_root=root)
    assert listing.status == 200 and listing.body["regions"] == []
    made = dispatch_world_action_route(base, worlds_root=root, body={
        "action": "create", "revision": 0, "name": "West Coast", "shape": {"ring": _box(6, 30, 10, 14)}})
    assert made.status == 200 and made.body["regions"][0]["name"] == "West Coast"
    assert made.body["i18n"]["message"]["key"] == "Added {name}."
    stale = dispatch_world_action_route(base, worlds_root=root, body={
        "action": "delete", "revision": 0, "id": "own_0001"})
    assert stale.status == 409 and stale.body["conflict"]["revision"] == 1
    field = dispatch_world_read_route(f"{base}/field", query={}, worlds_root=root)
    assert field.status == 200


def test_a_description_is_kept_only_when_the_author_writes_one(world: Path):
    """Old own_regions.json files have no description. Loading them must
    not add the key and must not rewrite the file."""
    own.load(str(world))
    assert not (world / own.FILE).exists()
    made = _create(world, "Westwater", _box(10, 20, 20, 35))
    row = next(item for item in made["regions"] if item["name"] == "Westwater")
    assert "description" not in row
    path = world / own.FILE
    before = path.read_bytes()
    own.load(str(world))
    assert path.read_bytes() == before
    updated = own.change(str(world), {
        "action": "update", "revision": made["revision"], "id": row["id"],
        "description": "a deep lake and a purple dragon",
    })
    saved = next(item for item in updated["regions"] if item["id"] == row["id"])
    assert saved["description"] == "a deep lake and a purple dragon"
    cleared = own.change(str(world), {
        "action": "update", "revision": updated["revision"], "id": row["id"],
        "description": "   ",
    })
    assert "description" not in next(item for item in cleared["regions"] if item["id"] == row["id"])
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["regions"][0]["surprise"] = "nope"
    path.write_text(json.dumps(raw), encoding="utf-8")
    held = path.read_bytes()
    loaded = own.load(str(world))
    assert path.read_bytes() == held
    assert "surprise" not in loaded["regions"][0]
    assert "description" not in loaded["regions"][0]
    born = _create(world, "Named", _box(22, 30, 20, 35), description="hills")
    named = next(item for item in born["regions"] if item["name"] == "Named")
    assert named["description"] == "hills"
    blank = _create(world, "Quiet", _box(4, 8, 40, 48), description="")
    quiet = next(item for item in blank["regions"] if item["name"] == "Quiet")
    assert "description" not in quiet
