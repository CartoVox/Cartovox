"""Phase 3.2 contracts for named and no-label illustrated world plates."""

from dataclasses import replace
import os
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageChops, ImageDraw
import pytest

from world import atlas, deferred_atlas
from world.config import CONFIG
from world.plates import (plate_output_paths, plate_progress_label,
                          plate_variant_records, reset_plate_dir,
                          simulated_plate_count)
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


@pytest.mark.parametrize("mode,world_name", [
    ("continent", None), ("region", None), ("continent", "Variant World"),
])
def test_a_titled_plate_prints_a_world_subtitle_only_with_a_world_name(
        tmp_path, monkeypatch, mode, world_name):
    grid, cfg, elev, land, hyd, biome, canopy, civ, settle, names = _tiny_plate_inputs()
    if world_name is None:
        names.pop("world")
    lettering = []
    draw_text = ImageDraw.ImageDraw.text

    def record(draw, xy, text, *args, **kwargs):
        lettering.append(text)
        return draw_text(draw, xy, text, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", record)
    atlas.render_atlas(grid, cfg, elev, land, hyd, biome, canopy,
                       str(tmp_path / "plate.png"), civ=civ, settle=settle,
                       names=names, mode=mode, title="Northern range", width_px=420)
    assert "NORTHERN RANGE" in lettering
    subtitles = [text for text in lettering if text.startswith(f"a {mode} of ")]
    assert subtitles == ([f"a {mode} of {world_name}"] if world_name else [])


def _render(path, *, label_mode="full", companion_path=None, mode="world"):
    (grid, cfg, elevation, land, hydrology, biome, canopy,
     civilization, settlement, names) = _tiny_plate_inputs()
    return atlas.render_atlas(
        grid, cfg, elevation, land, hydrology, biome, canopy, str(path),
        civ=civilization, settle=settlement, names=names,
        width_px=420, title=None, mode=mode, seed=17,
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
    companion_audit = {
        key: value for key, value in atlas.PLATE_AUDITS[str(unlabelled)].items()
        if key not in ("stages", "stage_total_seconds", "render_plan")}
    assert atlas.PLATE_AUDITS[str(unlabelled)]["render_plan"]["width_px"] == returned.width
    assert companion_audit == {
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


def test_continent_pair_uses_the_same_shared_base_contract(tmp_path):
    named = tmp_path / "01-testland.png"
    unlabelled = tmp_path / "01-testland-unlabelled.png"

    with patch.object(atlas, "_preflight", wraps=atlas._preflight) as preflight:
        _render(named, companion_path=unlabelled, mode="continent")

    assert preflight.call_count == 1
    assert named.is_file() and unlabelled.is_file()
    assert atlas.PLATE_AUDITS[str(named)]["label_mode"] == "full"
    assert atlas.PLATE_AUDITS[str(unlabelled)]["label_mode"] == "none"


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
    # Progress names the plate as the author knows it, not its lettered copies.
    assert plate_progress_label(plate) == "World"
    assert plate_progress_label({**plate, "title": "Eofordal"}) == "Eofordal"


def test_unlabelled_only_plate_is_still_one_completed_authored_sheet(tmp_path):
    plates = tmp_path / "plates"
    plates.mkdir()
    plate = {
        "kind": "continent", "file": "01-testland", "mode": "continent",
        "label_output": "unlabelled",
    }
    paths = plate_output_paths(plate, str(plates))
    assert paths["named"] is None
    assert paths["unlabelled"].endswith("01-testland-unlabelled.webp")
    Image.new("RGB", (8, 4)).save(paths["unlabelled"])

    records = plate_variant_records(
        plate, str(tmp_path), paths["named"], {}, paths["unlabelled"])

    assert [(row["variant"], row["source_file"]) for row in records] == [
        ("unlabelled", "01-testland")]
    assert simulated_plate_count(records) == 1
    assert plate_progress_label(plate) == "Testland"


def test_saved_world_can_add_missing_continent_companion_with_current_title(tmp_path):
    plates = tmp_path / "plates"
    plates.mkdir()
    named = plates / "01-old-name.png"
    Image.new("RGB", (420, 210)).save(named)
    summary = {
        "names": {"world": "Current World", "continents": {"L1": "New Name"}},
        "atlas_plates": [{
            "kind": "continent", "file": "01-old-name", "title": "Old Name",
            "mode": "continent", "region": [-20, 20, 10, 50],
            "width_px": 420, "variant": "named", "label_mode": "full",
            "path": "plates/01-old-name.png",
        }],
        "atlas_render": {"completed_count": 1, "output_count": 1},
    }
    (tmp_path / "world_summary.json").write_text(
        json.dumps(summary), encoding="utf-8")
    inputs = {
        "summary": summary, "cfg": replace(CONFIG, plate_max_continents=1),
        "grid": object(), "elevation": object(), "land": object(),
        "hydrology": object(), "biome_id": object(), "canopy": object(),
        "civilization": object(), "fantasy": object(), "settlement": object(),
        "tectonics": object(), "names": summary["names"],
    }
    calls = []

    def fake_render(*args, **kwargs):
        output = Path(args[7])
        Image.new("RGB", (8, 4)).save(output)
        # In-plate stage progress is a closure the loop makes per plate; the
        # rest of the call is what this test pins.
        assert callable(kwargs.pop("progress"))
        # So is the hook that keeps the sheet's memory plan for the record.
        assert callable(kwargs.pop("memory_report"))
        calls.append({"path": output.name, **kwargs})
        deferred_atlas.atlas.PLATE_AUDITS[str(output)] = {
            "label_mode": kwargs["label_mode"]}

    current = [{
        "kind": "continent", "file": "01-new-name", "title": "New Name",
        "mode": "continent", "region": [-20, 20, 10, 50],
        "width_px": 420,
    }]
    with patch.object(deferred_atlas, "_saved_atlas_inputs", return_value=inputs), \
            patch.object(deferred_atlas, "choose_plates", return_value=current), \
            patch.object(deferred_atlas.atlas, "render_atlas", side_effect=fake_render):
        result = deferred_atlas.render_saved_atlas_variants(
            str(tmp_path), label_output="unlabelled", missing_only=True)

    assert calls == [{
        "path": "01-old-name-unlabelled.webp",
        "civ": inputs["civilization"], "fantasy": inputs["fantasy"],
        "settle": inputs["settlement"], "tec": inputs["tectonics"],
        "names": inputs["names"], "region": (-20, 20, 10, 50),
        "width_px": 420, "title": "New Name", "mode": "continent",
        "seed": CONFIG.seed, "label_mode": "none", "companion_path": None,
        "source_grid_limit": False,
        # A continent sheet has no subject region to outline.
        "subject": None,
    }]
    saved = json.loads((tmp_path / "world_summary.json").read_text())
    assert {row["variant"] for row in saved["atlas_plates"]} == {
        "named", "unlabelled"}
    assert saved["atlas_render"]["completed_count"] == 1
    assert saved["atlas_render"]["output_count"] == 2
    assert result["completed_plate_count"] == 1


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


def test_a_named_plate_records_which_faces_lettered_it(tmp_path):
    # AS-003: a sheet says whether its type came from the author's own faces,
    # the bundled ones, the host or Matplotlib's fallback.
    named = tmp_path / "00-world.png"
    _render(named)
    faces = atlas.PLATE_AUDITS[str(named)]["lettering_faces"]
    assert set(faces) == {"display", "body", "italic"}
    assert all(row["source"] in {"author assets", "bundled", "host", "matplotlib",
                                 "Pillow default"} for row in faces.values())


def test_the_face_source_is_named_by_where_the_file_was_found(tmp_path, monkeypatch):
    found = {
        "display": os.path.join(atlas._ASSET_FONT_DIR, "EBGaramond-SemiBold.ttf"),
        "body": os.path.join(atlas._VENDOR_FONT_DIR, "Newsreader-Variable.ttf"),
        "italic": "/System/Library/Fonts/Supplemental/Georgia Italic.ttf",
    }
    monkeypatch.setattr(atlas, "_face_path", lambda style: found[style])
    assert atlas.lettering_faces() == {
        "display": {"file": "EBGaramond-SemiBold.ttf", "source": "author assets"},
        "body": {"file": "Newsreader-Variable.ttf", "source": "bundled"},
        "italic": {"file": "Georgia Italic.ttf", "source": "host"},
    }
    monkeypatch.setattr(atlas, "_face_path", lambda style: None)
    assert atlas.lettering_faces()["body"] == {"file": None, "source": "Pillow default"}


def test_a_plate_drawn_as_webp_has_the_pixels_of_the_png(tmp_path):
    # Plates are kept as lossless WebP (world/sheet_files.py).
    _render(tmp_path / "00-world.png")
    _render(tmp_path / "00-world.webp")
    assert (tmp_path / "00-world.webp").read_bytes()[8:12] == b"WEBP"
    with Image.open(tmp_path / "00-world.png") as png, \
            Image.open(tmp_path / "00-world.webp") as webp:
        assert webp.mode == png.mode
        assert ImageChops.difference(png, webp).getbbox() is None
