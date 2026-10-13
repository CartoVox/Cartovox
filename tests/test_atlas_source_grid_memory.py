"""Coarse automatic atlas pages stay bounded while saved editions keep size."""
from dataclasses import replace
import json
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image

from world import atlas, deferred_atlas, stage_checkpoint
from world.config import CONFIG
from world.generation_quality import apply_atlas_finish
from world.plate_memory import plan_plate, saved_plate_width, source_grid_limit
from world.plates import plate_variant_records


@pytest.mark.parametrize("shape,edge", [((180, 360), 1200), ((360, 720), 2400),
                                       ((720, 1440), 0), ((1080, 2160), 0)])
def test_source_grid_limits_only_coarse_automatic_pages(shape, edge):
    assert source_grid_limit(shape) == edge
    plan = plan_plate(4800, 180, 360, 3, budget_bytes=int(200e9), source_shape=shape)
    assert plan.width_px == (edge or 4800)
    assert plan.supersample == 3
    assert plan.requested_width_px == 4800 and plan.requested_height_px == 2400
    assert plan.requested_peak_bytes == 25_920_000_000
    assert plan.peak_bytes <= plan.requested_peak_bytes
    assert plan.reduced == bool(edge)
    if edge:
        assert "source grid" in plan.reasons[0]
        assert max(plan.width_px, plan.height_px) <= edge


def test_a_portrait_crop_keeps_its_whole_frame_and_aspect_within_the_source_bound():
    plan = plan_plate(4200, 150, 50, 3, source_shape=(180, 360))
    assert (plan.width_px, plan.height_px) == (400, 1200)
    assert plan.supersample == 3
    assert plan.height_px / plan.width_px == 3
    assert (plan.requested_width_px, plan.requested_height_px) == (4200, 12600)


def test_preflight_uses_whole_source_not_a_regional_crop_and_keeps_fixed_resource_opt_out():
    cfg = replace(CONFIG, atlas_supersample=3)
    full_crop = atlas._preflight(cfg, 3600, 50, 80, budget_bytes=int(200e9), source_shape=(720, 1440))
    sketch_crop = atlas._preflight(cfg, 3600, 50, 80, budget_bytes=int(200e9), source_shape=(180, 360))
    assert full_crop.width_px == 3600 and sketch_crop.width_px == 1200
    fixed = atlas._preflight(replace(cfg, atlas_memory_guard=False), 3600, 50, 80,
                             source_shape=(180, 360))
    assert fixed.width_px == 3600 and fixed.supersample == 3 and not fixed.reduced


def test_draft_changes_sampling_without_being_silently_reported_as_publication():
    cfg = apply_atlas_finish(CONFIG, "draft")
    plan = atlas._preflight(cfg, cfg.plate_width_world, 180, 360,
                            budget_bytes=int(200e9), source_shape=(180, 360))
    assert plan.requested_width_px == 2400 and plan.width_px == 1200
    assert plan.requested_supersample == plan.supersample == 1


def test_plan_report_checkpoint_and_renderer_agree_before_allocating(tmp_path):
    cfg = replace(CONFIG, atlas_memory_guard=True)
    grid = SimpleNamespace(w=360, h=180)
    plates = [{"file": "00-world", "width_px": 4800, "region": None}]
    with patch("world.plate_memory.memory_budget_bytes", return_value=int(200e9)):
        report = atlas.atlas_memory_report(grid, cfg, plates, budget_bytes=int(200e9))
        checkpoint = stage_checkpoint.plate_plan(plates[0], grid, cfg)
    plan = report["plates"][0]
    assert checkpoint == [plan["width_px"], plan["height_px"], plan["supersample"]]
    assert plan["source_grid"] == {"width": 360, "height": 180}
    assert report["reduced_count"] == 1
    assert report["peak_bytes"] == 1_620_000_000


def test_source_bounded_render_matches_explicit_effective_size_pixel_for_pixel(tmp_path):
    from tests.test_atlas_stage_parity import _rich_plate_inputs
    (grid, cfg, elevation, land, hydro, biome, canopy, civ, settlement, fantasy,
     tectonics, names) = _rich_plate_inputs()
    cfg = replace(cfg, atlas_memory_guard=True)
    before = [values.tobytes() for values in (elevation, land, biome, canopy)]
    adaptive, reference = tmp_path / "automatic.png", tmp_path / "explicit.png"
    plans = []
    for path, width, bounded in ((adaptive, 1600, True), (reference, 1200, False)):
        atlas.render_atlas(grid, cfg, elevation, land, hydro, biome, canopy, str(path),
                           civ=civ, settle=settlement, fantasy=fantasy, tec=tectonics, names=names,
                           width_px=width, mode="world", seed=23, title="Same authored frame",
                           budget_bytes=int(200e9), source_grid_limit=bounded,
                           memory_report=plans.append)
    with Image.open(adaptive) as a, Image.open(reference) as b:
        assert a.size == b.size and a.width == 1200
        assert a.mode == b.mode and a.tobytes() == b.tobytes()
    assert plans[0].requested_width_px == 1600 and plans[1].requested_width_px == 1200
    assert [values.tobytes() for values in (elevation, land, biome, canopy)] == before
    assert atlas.PLATE_AUDITS[str(adaptive)]["render_plan"]["source_max_dimension"] == 1200


def test_completed_records_keep_requested_and_effective_sizes_for_exports(tmp_path):
    path = tmp_path / "plate.png"
    Image.new("RGB", (1200, 655)).save(path)
    plan = plan_plate(4800, 180, 360, 3, source_shape=(180, 360)).as_dict()
    records = plate_variant_records({"kind": "world", "file": "00-world", "width_px": 4800},
                                    str(tmp_path), str(path), {str(path): {"render_plan": plan}})
    assert records[0]["width_px"] == 1200 and records[0]["requested_width_px"] == 4800
    assert records[0]["render_plan"]["supersample"] == 3


def test_legacy_saved_png_is_the_size_authority_for_companions(tmp_path):
    folder = tmp_path / "plates"; folder.mkdir()
    Image.new("RGB", (1800, 900)).save(folder / "00-world.png")
    assert saved_plate_width(str(tmp_path), {"file": "00-world", "width_px": 4800}) == 1800
    assert saved_plate_width(str(tmp_path), {"file": "missing", "width_px": 4800}) is None


def test_a_copied_saved_fixture_draws_deferred_draft_and_records_effective_size(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    world = build_professionalization_world(tmp_path, world_id="copied_source")
    summary_path = world / "world_summary.json"
    summary = json.loads(summary_path.read_text())
    summary["atlas_render"] = {"deferred": [{"kind": "world", "file": "00-world",
        "title": "Copied source", "mode": "world", "region": None, "width_px": 4800}]}
    summary_path.write_text(json.dumps(summary))
    archive_before = (world / "world_data.npz").read_bytes()
    result = deferred_atlas.render_deferred_atlas(str(world), quality="draft")
    assert not result["deferred"]
    saved = json.loads(summary_path.read_text())
    records = saved["atlas_plates"]
    assert all(row["width_px"] == 1200 for row in records)
    assert all(row["requested_width_px"] == 2400 for row in records)
    assert all(row["render_plan"]["supersample"] == 1 for row in records)
    assert saved["atlas_render"]["memory"]["plates"][0]["width_px"] == 1200
    assert (world / "world_data.npz").read_bytes() == archive_before


def test_an_extreme_coarse_frame_defers_before_working_surface_allocation(tmp_path):
    grid = SimpleNamespace(w=360, h=180)
    shape = (180, 360)
    with patch("world.atlas_stages.prepare_fields") as allocations:
        with pytest.raises(MemoryError, match="choose a wider frame"):
            atlas.render_atlas(grid, CONFIG, np.zeros(shape), np.zeros(shape, bool),
                None, np.zeros(shape, int), np.zeros(shape), str(tmp_path / "extreme.png"),
                region=(-90, 90, 0, 1), width_px=4200, budget_bytes=int(200e9))
    allocations.assert_not_called()
    assert not (tmp_path / "extreme.png").exists()
