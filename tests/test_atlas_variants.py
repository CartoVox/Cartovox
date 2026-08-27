"""Phase 3.2 contracts for named and no-label illustrated world plates."""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageChops
import pytest

from world import atlas
from world.config import CONFIG
from world.plates import (plate_progress_label, plate_variant_records,
                          reset_plate_dir, simulated_plate_count)
from world.project_backup import _world_files
from world.sphere import Grid


def _tiny_plate_inputs():
    height, width = 18, 36
    grid = Grid(width, height, 6371.0)
    land = np.zeros((height, width), dtype=bool)
    land[4:15, 6:30] = True
    elevation = np.where(land, 520.0, -2400.0)
    hydrology = SimpleNamespace(
        is_river=np.zeros_like(land),
        drainage_km2=np.zeros_like(elevation),
        lake=np.zeros_like(land),
        salt_pan=np.zeros_like(land),
        rivers=[], river_reaches=[], deltas=[],
    )
    civilization = SimpleNamespace(
        cradles=[{"row": 9, "col": 15}], secondary=[], towns=[])
    realm = np.full(land.shape, -1, dtype=np.int16)
    realm[land] = 0
    settlement = SimpleNamespace(
        realm=realm, roads=[], road_class=[], sea_lanes=[],
        sea_lane_ends=[], forts=[])
    names = {
        "world": "Variant World",
        "continents": {"L1": "Testland"},
        "realms": {"C1": "Test Realm"},
        "cities": {"C1": "Anchor"},
        "ocean_sites": [], "water_sites": [], "lake_sites": [],
        "ranges": {}, "rivers": {}, "powers": {},
    }
    cfg = replace(
        CONFIG, atlas_supersample=1, atlas_memory_guard=False,
        atlas_margin=True, atlas_label_profile="balanced")
    return (grid, cfg, elevation, land, hydrology,
            np.zeros_like(realm), np.zeros_like(elevation),
            civilization, settlement, names)


def _render(path, *, label_mode="full", companion_path=None):
    (grid, cfg, elevation, land, hydrology, biome, canopy,
     civilization, settlement, names) = _tiny_plate_inputs()
    return atlas.render_atlas(
        grid, cfg, elevation, land, hydrology, biome, canopy, str(path),
        civ=civilization, settle=settlement, names=names,
        width_px=420, title=None, mode="world", seed=17,
        label_mode=label_mode,
        companion_path=str(companion_path) if companion_path else None,
    )


def test_companion_shares_the_expensive_base_and_sheet_dimensions(tmp_path):
    named = tmp_path / "00-world.png"
    unlabelled = tmp_path / "00-world-unlabelled.png"

    with patch.object(atlas, "_preflight", wraps=atlas._preflight) as preflight:
        returned = _render(named, companion_path=unlabelled)

    assert preflight.call_count == 1
    assert named.is_file() and unlabelled.is_file()
    with Image.open(named) as named_image, Image.open(unlabelled) as bare_image:
        assert named_image.size == bare_image.size == returned.size
        assert ImageChops.difference(named_image, bare_image).getbbox() is not None
    assert atlas.PLATE_AUDITS[str(named)]["label_mode"] == "full"
    assert atlas.PLATE_AUDITS[str(unlabelled)] == {
        "schema_version": 1,
        "profile": "balanced",
        "mode": "world",
        "label_mode": "none",
        "offered": 0,
        "placed": 0,
        "dropped_count": 0,
        "by_class": {},
        "dropped": [],
        "clipped": 0,
        "overlaps": 0,
        "misplaced": [],
    }


def test_label_mode_none_bypasses_labels_named_legend_and_cartouche(tmp_path):
    output = tmp_path / "00-world-unlabelled.png"
    with patch.object(atlas, "_draw_labels") as labels, patch.object(
            atlas, "_legend") as legend, patch.object(
            atlas, "_plate_heading") as heading:
        _render(output, label_mode="none")

    labels.assert_not_called()
    legend.assert_not_called()
    heading.assert_not_called()
    assert output.is_file()


def test_invalid_label_mode_fails_before_rendering(tmp_path):
    with pytest.raises(ValueError, match="label_mode"):
        _render(Path(tmp_path) / "invalid.png", label_mode="titles-only")


def test_variant_records_do_not_double_the_simulated_plate_count(tmp_path):
    plates = tmp_path / "plates"
    plates.mkdir()
    named = plates / "00-world.png"
    companion = plates / "00-world-unlabelled.png"
    Image.new("RGB", (8, 4)).save(named)
    Image.new("RGB", (8, 4)).save(companion)
    plate = {"kind": "world", "file": "00-world", "mode": "world"}

    records = plate_variant_records(plate, str(tmp_path), str(named))

    assert [(row["variant"], row["label_mode"], row["path"])
            for row in records] == [
        ("named", "full", "plates/00-world.png"),
        ("unlabelled", "none", "plates/00-world-unlabelled.png"),
    ]
    assert simulated_plate_count(records) == 1
    assert "named + no labels" in plate_progress_label(plate)


def test_plate_reset_and_project_backup_treat_companion_as_normal_output(tmp_path):
    plates = tmp_path / "plates"
    plates.mkdir()
    companion = plates / "00-world-unlabelled.png"
    Image.new("RGB", (8, 4)).save(companion)
    assert "plates/00-world-unlabelled.png" in {
        relative for _source, relative in _world_files(str(tmp_path))
    }

    reset_plate_dir(str(plates))

    assert not companion.exists()
