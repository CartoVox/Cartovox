"""Mountain guide: the author marks where mountains go and the generator
builds its own ranges there (world/mountain_guide.py).

The tester asked "here are my mountains, can you base YOUR mountains on my
placement". These pin the three halves of the answer: the marks are read the
same way from a painted record and from an import's picture; the tectonics
build belts there and keep their own ranges low elsewhere; and the review
measures the finished ground instead of restating the request.
"""
import io
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image

from world import mountain_guide as mg
from world.config import CONFIG
from world.sphere import Grid
from world.tectonics import Tectonics

SEED = 4242


def _stroke(points, width=300.0, strength="mountains"):
    return {"points": [{"lat": lat, "lon": lon} for lat, lon in points],
            "width_km": width, "strength": strength}


def _record(*strokes, own=False):
    return {"mode": mg.MODE, "id": "edit_mountain_guide_1", "strokes": list(strokes),
            "own_ranges": own}


@pytest.fixture(scope="module")
def built():
    """The same seed at 360x180, plain and with a belt across its largest land."""
    from world.analysis import label_components
    cfg = replace(CONFIG, seed=SEED, width=360, height=180)
    grid = Grid(360, 180, cfg.radius_km)
    plain = Tectonics(grid, cfg, np.random.default_rng(SEED))
    plain_elev = plain.run()
    _labels, components = label_components(grid, plain.land)
    biggest = max(components, key=lambda row: row["area_km2"])
    cells = np.asarray(biggest["cells"])
    lat = float(np.median(grid.lat2d_deg[cells[:, 0], cells[:, 1]]))
    lon = float(np.median(grid.lon2d_deg[cells[:, 0], cells[:, 1]]))
    record = _record(_stroke([(lat - 6, lon - 10), (lat, lon), (lat + 5, lon + 10)], 420.0))
    guide = mg.build_guide(grid, [record])
    guided = Tectonics(grid, cfg, np.random.default_rng(SEED), mountain_guide=guide)
    guided_elev = guided.run()
    return grid, guide, plain, plain_elev, guided, guided_elev


def test_records_are_validated_before_they_are_kept():
    good = _record(_stroke([(10, 20), (12, 30)]))
    assert mg.validate(good)[0]["strength"] == "mountains"
    for bad, words in (({"mode": mg.MODE}, "list of painted strokes"),
                       (_record(_stroke([])), "at least one point"),
                       (_record(_stroke([(0, 0)], strength="volcano")), "strength"),
                       (_record(_stroke([(0, 0)], width=5.0)), "width"),
                       (_record(_stroke([(95, 0)])), "not a point")):
        with pytest.raises(ValueError, match=words):
            mg.validate(bad)


def test_a_point_marks_a_round_patch_and_the_stronger_mark_stands():
    grid = Grid(180, 90, 6371.0)
    level = mg.stroke_levels(grid, mg.validate(_record(
        _stroke([(0, 0)], 1000.0, "hills"), _stroke([(0, 0)], 400.0, "high"))))
    assert set(np.unique(level)) == {0, 1, 3}
    cell_km = np.pi * 6371.0 / 90
    hills_km2 = float(grid.cell_area_km2[level > 0].sum())
    assert hills_km2 == pytest.approx(np.pi * 500.0 ** 2, rel=0.25)
    assert level[45, 90] == 3 or level[44, 89] == 3
    assert (level == 3).sum() < (level == 1).sum()
    assert cell_km > 0


def test_nothing_marked_is_no_guide_at_all():
    grid = Grid(120, 60, 6371.0)
    assert mg.build_guide(grid, []) is None
    assert mg.build_guide(grid, [{"mode": "raise", "lat": 0, "lon": 0}]) is None
    assert mg.build_guide(grid, [{**_record(_stroke([(0, 0)])), "enabled": False}]) is None
    assert mg.build_guide(grid, [_record()]) is None


def test_painted_strokes_are_rolled_back_to_the_tectonic_frame():
    grid = Grid(120, 60, 6371.0)
    record = _record(_stroke([(0, 0)], 400.0))
    published = mg.build_guide(grid, [record]).level
    shifted = mg.build_guide(grid, [record], seam_shift=10).level
    assert np.array_equal(np.roll(shifted, 10, axis=1), published)
    cfg = replace(CONFIG, width=120, height=60)
    assert mg.published_shift(grid, cfg, {"seam_shift_cells": 20, "grid_width": 240}) == 10
    assert mg.published_shift(grid, cfg, None) == 0
    assert mg.published_shift(grid, replace(cfg, terrain_heightmap_path="x.png"),
                              {"seam_shift_cells": 20}) == 0


def test_the_generator_builds_its_belt_where_the_author_marked(built):
    grid, guide, plain, plain_elev, guided, guided_elev = built
    plain_review = mg.review(grid, guide.level, plain_elev, plain.land)
    review = mg.review(grid, guide.level, guided_elev, guided.land)
    # Most of the marked land stands as mountains; it did not before.
    assert review["mountain_share_above_1500m"] >= 0.8
    assert review["mountain_share_above_1500m"] > plain_review["mountain_share_above_1500m"] + 0.3
    # Away from it the plates' own ranges stand lower.
    assert review["outside_share_above_1500m"] < 0.7 * plain_review["outside_share_above_1500m"]
    # A guide raises ranges; it does not make or drown land.
    assert abs(float(guided.land.mean()) - float(plain.land.mean())) < 0.01


def test_the_belt_has_ranges_across_it_not_one_dome(built):
    """Ridged: within the belt, crests (higher than both neighbours across
    some direction) are commoner than on a smooth dome of the same mask."""
    grid, guide, _plain, _plain_elev, guided, guided_elev = built
    marked = (guide.level > 0) & guided.land
    e = np.asarray(guided_elev, dtype=np.float64)
    n, s = np.roll(e, 1, 0), np.roll(e, -1, 0)
    east, west = np.roll(e, -1, 1), np.roll(e, 1, 1)
    crest = ((e > n) & (e > s)) | ((e > east) & (e > west))
    assert crest[marked].mean() > 0.2
    relief = e - grid.smooth_km(e, 150.0)
    assert float(np.std(relief[marked])) > 250.0


def test_own_ranges_keeps_the_generators_belts_everywhere():
    guide = mg.MountainGuide(np.ones((4, 4), np.int8), True, ["painted"])
    assert mg.own_ranges_kept(guide, np.zeros((4, 4))) == 1.0
    quiet = mg.own_ranges_kept(mg.MountainGuide(guide.level, False, []), np.zeros((4, 4)))
    assert np.allclose(quiet, mg.OWN_RANGES_SHARE)
    assert mg.own_ranges_kept(None, None) == 1.0


def _png(rgba):
    out = io.BytesIO()
    Image.fromarray(np.asarray(rgba, dtype=np.uint8), mode="RGBA").save(out, format="PNG")
    return out.getvalue()


def test_a_painted_picture_reads_its_strengths_by_tone():
    field = np.ones((20, 30))
    alpha = np.zeros((20, 30))
    for column, name in ((5, "hills"), (15, "mountains"), (25, "high")):
        field[:, column - 2:column + 2] = mg.PAINT_GREY[name] / 255.0
        alpha[:, column - 2:column + 2] = 1.0
    level, how = mg.picture_levels({"field": field, "alpha": alpha}, "by-tone")
    assert how == "the picture's opaque marks"
    assert level[10, 5] == 1 and level[10, 15] == 2 and level[10, 25] == 3
    assert level[10, 10] == 0
    single, _ = mg.picture_levels({"field": field, "alpha": alpha}, "high")
    assert set(np.unique(single)) == {0, 3}
    ink, how = mg.picture_levels({"field": np.where(alpha > 0, 0.1, 0.95), "alpha": None},
                                 "mountains")
    assert how == "dark marks on a light picture" and ink[10, 15] == 2 and ink[10, 10] == 0


def test_an_import_reads_marks_on_the_main_maps_sheet():
    land = np.zeros((40, 80), bool)
    land[10:30, 10:70] = True
    main = {"field": land.astype(float), "rgb": None, "alpha": None, "kind": "image",
            "shape": [40, 80]}
    rgba = np.zeros((40, 80, 4), np.uint8)
    rgba[18:22, 15:65] = (60, 40, 30, 255)
    read = mg.read_picture(_png(rgba), "ranges.png", main, [], land, {"strength": "mountains"})
    assert read["level"].shape == land.shape
    assert read["level"][20, 40] == 2 and read["level"][5, 40] == 0
    assert read["report"]["marked_land_share"] == pytest.approx(200 / 1200, abs=0.02)
    assert read["preview"].startswith("data:image/png")
    with pytest.raises(ValueError, match="No marks"):
        mg.read_picture(_png(np.zeros((40, 80, 4))), "empty.png", main, [], land, {})
    sea = np.zeros((40, 80, 4), np.uint8)
    sea[2:5, 2:20] = (0, 0, 0, 255)
    with pytest.raises(ValueError, match="over the sea"):
        mg.read_picture(_png(sea), "sea.png", main, [], land, {})


def test_the_sidecar_round_trips_and_fits_the_grid(tmp_path):
    level = np.zeros((40, 80), np.int8)
    level[10:20, 10:30] = 2
    source = str(tmp_path / "source.png")
    mg.write_sidecar(mg.sidecar_path(source), level, {"own_ranges": True, "filename": "a.png"})
    loaded = mg.load_sidecar(source, 160, 80)
    assert loaded["level"].shape == (80, 160) and loaded["own_ranges"] is True
    assert int(loaded["level"].max()) == 2
    grid = Grid(160, 80, 6371.0)
    guide = mg.build_guide(grid, [], source=source)
    assert guide.sources == ["import"] and guide.own_ranges
    assert mg.load_sidecar(str(tmp_path / "other.png"), 160, 80) is None


def test_belts_on_imported_land_keep_the_coast_and_quiet_the_rest():
    grid = Grid(120, 60, 6371.0)
    land = np.zeros((60, 120), bool)
    land[15:45, 20:100] = True
    elevation = np.where(land, 300.0, -2000.0)
    elevation[20, 30] = 3000.0
    relief = np.zeros(land.shape)
    relief[28:32, 40:80] = 2500.0
    guide = mg.MountainGuide((relief > 0).astype(np.int8) * 2, False, ["import"])
    out, report = mg.lay_on_import(grid, elevation, land, relief, guide)
    assert np.array_equal(out > 0, land)
    assert out[30, 60] > 2500.0
    assert out[20, 30] == pytest.approx(mg.QUIET_KNEE_M + (3000.0 - mg.QUIET_KNEE_M) * mg.QUIET_SHARE)
    assert report["applied"] and report["quiet_share"] == mg.QUIET_SHARE
    kept, _ = mg.lay_on_import(grid, elevation, land, relief,
                               mg.MountainGuide(guide.level, True, []))
    assert kept[20, 30] == pytest.approx(3000.0)


def test_the_review_lists_what_it_could_not_honour_and_why():
    grid = Grid(120, 60, 6371.0)
    land = np.zeros((60, 120), bool)
    land[10:50, 10:60] = True
    level = np.zeros((60, 120), np.int8)
    level[25:30, 15:55] = 2          # on land, raised
    level[25:30, 75:110] = 3         # over the sea
    elevation = np.where(land, 200.0, -3000.0)
    elevation[25:30, 15:55] = 2600.0
    review = mg.review(grid, level, elevation, land, sources=["painted"])
    assert review["mountain_share_above_1500m"] == pytest.approx(1.0)
    assert review["marked_over_sea_km2"] > 0
    assert len(review["belts"]) == 2
    [missed] = review["unhonoured"]
    assert missed["strength"] == "high" and "over the sea" in missed["reason"]
    assert review["outside_share_above_1500m"] == 0.0


def test_the_sculpt_pass_leaves_a_guide_record_to_the_tectonics():
    from world.override import apply_elevation_nudges
    grid = Grid(60, 30, 6371.0)
    elevation = np.linspace(-1000.0, 1000.0, 60 * 30).reshape(30, 60)
    out = apply_elevation_nudges(grid, elevation.copy(), [_record(_stroke([(0, 0)]))])
    assert np.array_equal(out, elevation)


def _coast_png():
    land = np.zeros((48, 96), np.uint8)
    yy, xx = np.mgrid[:48, :96]
    land[((xx - 48) / 32) ** 2 + ((yy - 24) / 18) ** 2 < 1] = 255
    out = io.BytesIO()
    Image.fromarray(land, mode="L").save(out, format="PNG")
    return out.getvalue()


def test_an_import_carries_the_guide_to_the_foundation_and_the_build(tmp_path):
    from world import import_workshop as iw
    from world.job_runners import write_terrain_files
    rgba = np.zeros((48, 96, 4), np.uint8)
    rgba[22:26, 30:66] = (mg.PAINT_GREY["mountains"],) * 3 + (255,)
    guides = {"mountains": {"data": _png(rgba), "filename": "painted mountain guide.png",
                            "strength": "by-tone", "on_sheet": True}}
    prepared = iw.prepare_generation(_coast_png(), "coast.png", kind="land-water",
                                     guides=guides)
    guide = prepared["mountain_guide"]
    assert int(guide["level"].max()) == 2 and guide["report"]["strength"] == "by-tone"
    assert prepared["report"]["guides"]["layers"]["mountains"]["marked_land_share"] > 0
    plain = iw.prepare_generation(_coast_png(), "coast.png", kind="land-water")
    assert "mountain_guide" not in plain and prepared["data"] == plain["data"]

    class Spec:
        terrain_bytes = prepared["data"]
        terrain_preparation = prepared
        terrain_filename = "source_heightfield.png"
        terrain_source_filename = "coast.png"
        terrain_source_bytes = b""
    write_terrain_files(str(tmp_path), Spec)
    source = str(tmp_path / "source_heightfield.png")
    loaded = mg.load_sidecar(source, 192, 96)
    assert loaded is not None and int(loaded["level"].max()) == 2
    # A rebuild without the guide takes the sidecar away again.
    Spec.terrain_preparation = plain
    write_terrain_files(str(tmp_path), Spec)
    assert mg.load_sidecar(source, 192, 96) is None


def test_a_belt_stands_on_imported_land_over_the_generated_sea(tmp_path):
    """Epoch 103 gives author land over the generated world's sea rolling
    ground with no ranges of its own (terrain_import.land_over_sea); the
    guide is how mountains get there, and it must raise them on that ground."""
    from world.terrain_import import import_heightfield
    cfg = replace(CONFIG, seed=SEED, width=360, height=180)
    grid = Grid(360, 180, cfg.radius_km)
    reference = Tectonics(grid, cfg, np.random.default_rng(SEED)).run()
    lat, lon = grid.lat2d_deg, grid.lon2d_deg
    # The author's continent: a broad oval, wherever the seed put its sea.
    author = ((lat / 30.0) ** 2 + (lon / 60.0) ** 2) < 1.0
    rgb = np.zeros((*author.shape, 3), np.uint8)
    rgb[author] = (255, 255, 255)
    rgb[~author] = (40, 80, 200)
    source = str(tmp_path / "coast.png")
    Image.fromarray(rgb).save(source)
    level = mg.stroke_levels(grid, mg.validate(_record(_stroke([(0, -35), (5, 0), (0, 35)], 500.0))))
    level = np.where(author, level, 0).astype(np.int8)
    mg.write_sidecar(mg.sidecar_path(source), level, {"own_ranges": False})
    on_sea = (level > 0) & (reference <= 0)
    assert on_sea.sum() > 0.3 * (level > 0).sum()

    def built(guided):
        build_cfg = replace(cfg, terrain_heightmap_path=source,
                            terrain_image_mode="land-water", out_dir=str(tmp_path))
        guide = mg.build_guide(grid, [], source=source) if guided else None
        tec = Tectonics(grid, build_cfg, np.random.default_rng(SEED), mountain_guide=guide)
        elevation = tec.run()
        result = import_heightfield(build_cfg, grid, reference_elevation=elevation,
                                    mountain_guide=None if guide is None
                                    else (guide, tec.mountain_guide_relief_m))
        return np.asarray(result.elevation, dtype=np.float64)

    plain, guided = built(False), built(True)
    assert np.array_equal(plain > 0, guided > 0)
    raised = float(np.mean(guided[on_sea] >= 1500.0))
    assert raised >= 0.7
    assert raised > float(np.mean(plain[on_sea] >= 1500.0)) + 0.3


# ---------------------------------------------------------------------------
# The guide travels with its world
# ---------------------------------------------------------------------------

def _imported_world(directory, *, width=180, height=90):
    """A saved imported world: a foundation, its mountain guide, saved ground."""
    import dataclasses
    import json
    from world.manifest import ensure_manifest, update_manifest
    directory.mkdir(parents=True)
    (directory / "source_heightfield.png").write_bytes(_coast_png())
    level = np.zeros((height, width), np.int8)
    level[40:50, 60:130] = 2
    mg.write_sidecar(mg.sidecar_path(str(directory / "source_heightfield.png")), level,
                     {"own_ranges": True, "filename": "ranges.png", "strength": "mountains"})
    elevation = np.tile(np.linspace(-3000, 4200, width, dtype=np.float32), (height, 1))
    plates = np.zeros((height, width), np.int16)
    plates[:, width // 2:] = 1
    np.savez_compressed(directory / "world_data.npz", elevation=elevation, land=elevation > 0,
                        plate_id=plates)
    cfg = dataclasses.replace(CONFIG, seed=991, width=width, height=height, out_dir=str(directory),
                              terrain_heightmap_path="source_heightfield.png",
                              terrain_image_mode="land-water")
    (directory / "world_config.json").write_text(json.dumps(dataclasses.asdict(cfg)))
    (directory / "world_summary.json").write_text(json.dumps({"cradles": []}))
    ensure_manifest(str(directory), world_id=directory.name, seed=991, name="Guided",
                    resolved_config=cfg, project_status="completed")
    update_manifest(str(directory), {"active_revision": "r0003"})
    return level


def _guide_in(directory):
    """The guide the world in ``directory`` builds with, found from its config."""
    with np.load(mg.foundation_sidecar(str(directory)), allow_pickle=False) as archive:
        return np.asarray(archive["level"])


def _twofold(cfg, *, tier):
    return replace(cfg, width=2 * cfg.width, height=2 * cfg.height), {}


@pytest.mark.parametrize("terrain_mode", ["recipe", "keep_ground"])
def test_a_resolution_upgrade_carries_the_guide(tmp_path, monkeypatch, terrain_mode):
    from world import resolution_upgrade
    monkeypatch.setattr(resolution_upgrade, "enforce_studio_quality", _twofold)
    level = _imported_world(tmp_path / "source")
    resolution_upgrade.prepare_resolution_upgrade(
        str(tmp_path / "source"), str(tmp_path / "target"), "target", terrain_mode=terrain_mode)
    assert np.array_equal(_guide_in(tmp_path / "target"), level)
    # The finer world reads it fitted to its own grid.
    foundation = mg.foundation_sidecar(str(tmp_path / "target"))[:-len(mg.SIDECAR_SUFFIX)]
    loaded = mg.load_sidecar(foundation, 360, 180)
    assert loaded["own_ranges"] and (loaded["level"] == 2).sum() == 4 * (level == 2).sum()


def test_a_rebuild_snapshot_keeps_the_guide_and_its_undo_puts_it_back(tmp_path):
    from world import terrain_snapshot as snapshot
    world = tmp_path / "world"
    level = _imported_world(world)
    data = snapshot.capture(str(world))
    with np.load(io.BytesIO(data), allow_pickle=False) as archive:
        assert np.array_equal(archive["mountain_level"], level)
    before = snapshot.remember_files(str(world))
    snapshot.install(str(world), data)
    # The world now builds on the snapshot, and its guide sits beside it.
    assert mg.foundation_sidecar(str(world)).endswith(snapshot.FILENAME + mg.SIDECAR_SUFFIX)
    assert np.array_equal(_guide_in(world), level)
    # Kept again from the snapshot world (or exported), it is still there.
    with np.load(io.BytesIO(snapshot.capture(str(world))), allow_pickle=False) as archive:
        assert np.array_equal(archive["mountain_level"], level)
    snapshot.restore_files(str(world), before)
    assert not (world / (snapshot.FILENAME + mg.SIDECAR_SUFFIX)).exists()
    # A world with no guide installs none, and clears a stale one.
    plain = tmp_path / "plain"
    _imported_world(plain)
    (plain / ("source_heightfield.png" + mg.SIDECAR_SUFFIX)).unlink()
    (plain / (snapshot.FILENAME + mg.SIDECAR_SUFFIX)).write_bytes(b"stale")
    snapshot.install(str(plain), snapshot.capture(str(plain)))
    assert not (plain / (snapshot.FILENAME + mg.SIDECAR_SUFFIX)).exists()


def test_revisions_keep_the_snapshot_guide():
    from world.manifest import AUTHORITATIVE_FILES
    from world.terrain_snapshot import FILENAME, FOUNDATION_FILES
    from world.world_reproduction import DATA_FILES
    name = FILENAME + mg.SIDECAR_SUFFIX
    assert name in AUTHORITATIVE_FILES and name in FOUNDATION_FILES
    # A saved-world bundle leaves it out: the snapshot carries it itself.
    assert name not in DATA_FILES


def test_a_kept_previous_version_and_a_project_backup_carry_the_guide(tmp_path):
    from world.project_backup import export_project_backup, import_project_backup
    from world.version_update import keep_previous_version
    source = tmp_path / "worlds" / "guided"
    level = _imported_world(source)
    keep_previous_version(str(source), str(tmp_path / "worlds" / "kept"), "kept",
                          "Guided (Delta V13)")
    assert np.array_equal(_guide_in(tmp_path / "worlds" / "kept"), level)
    backup = export_project_backup(str(source), output_path=str(tmp_path / "guided.zip"))
    restored = tmp_path / "restored"
    restored.mkdir()
    world_id = import_project_backup(str(backup), str(restored))["world_id"]
    assert np.array_equal(_guide_in(restored / world_id), level)


def test_a_rebuild_draft_and_the_copy_it_saves_carry_the_guide(tmp_path, monkeypatch):
    from pathlib import Path
    from tests.test_rebuild_drafts import Handle, submission
    from world import rebuild_drafts as drafts
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path))
    source = tmp_path / "worlds" / "guided"
    level = _imported_world(source)
    _folder, state, _new = drafts.reserve(source, submission(), "d" * 32)

    def simulate(world_id, seed, preset, overrides, **kwargs):
        target = Path(kwargs["output_dir"])
        # The draft rebuilds with the guide.
        assert np.array_equal(_guide_in(target), level)
        with np.load(target / "world_data.npz") as data:
            fields = {key: data[key] for key in data.files}
        np.savez_compressed(target / "world_data.npz", **fields)
    monkeypatch.setattr("world.override.resimulate_with_overrides", simulate)
    handle = Handle()
    drafts.run(handle, source, state["id"])
    assert handle.done and not handle.error, handle.error
    # Saved as a separate world (the duplicate), it keeps it.
    accepted = drafts.act(source, state["id"], "accept")
    assert np.array_equal(_guide_in(source.parent / accepted["target_id"]), level)


def test_the_saved_simulation_is_not_reused_when_the_guide_changes(tmp_path):
    from world.stage_checkpoint import _referenced_files
    level = _imported_world(tmp_path / "world")
    cfg = replace(CONFIG, out_dir=str(tmp_path / "world"),
                  terrain_heightmap_path="source_heightfield.png")
    before = _referenced_files(cfg)
    mg.write_sidecar(mg.foundation_sidecar(str(tmp_path / "world")), np.minimum(level, 1), {})
    assert _referenced_files(cfg) != before


# ---------------------------------------------------------------------------
# A region brief's mountains
# ---------------------------------------------------------------------------

def test_a_region_briefs_mountains_reach_the_guide():
    from world.region_briefs import terrain_operations
    from world.terrain_protection import polygon_mask, protection_polygon
    grid = Grid(360, 180, 6371.0)
    brief = {"id": "spine", "shape": "rect", "lat": 10.0, "lon": 20.0,
             "lat_span_deg": 8.0, "lon_span_deg": 30.0, "text": "a spine of mountains"}
    record, = terrain_operations([brief])
    assert mg.is_guide(record) and record["from_region_brief"] == "spine"
    stroke, = mg.validate(record)
    assert stroke["strength"] == "mountains"
    # Laid along the long side, as wide as the short one.
    assert stroke["width_km"] == pytest.approx(8.0 * 111.0, rel=0.01)
    guide = mg.build_guide(grid, [record])
    assert guide.sources == ["described"]
    # A sentence about one region keeps the world's own ranges standing; the
    # author's own guide still decides when there is one.
    assert guide.own_ranges
    painted = _record(_stroke([(-30, 60)], 400.0))
    both = mg.build_guide(grid, [painted, record])
    assert not both.own_ranges and both.sources == ["painted", "described"]
    lat, lon = grid.lat2d_deg, grid.lon2d_deg
    marked = guide.level > 0
    assert marked[(np.abs(lat - 10) < 3) & (np.abs(lon - 20) < 12)].all()
    assert not marked[(np.abs(lat - 10) > 6) | (np.abs(lon - 20) > 17)].any()
    # Hills and peaks are the guide's strengths too; a volcano still stamps.
    for text, strength in (("rolling hills", "hills"), ("jagged peaks", "high")):
        row, = terrain_operations([{**brief, "text": text}])
        assert row["strokes"][0]["strength"] == strength
    volcano, = terrain_operations([{**brief, "text": "a volcano"}])
    assert volcano["mode"] == "delta"
    # A polygon is marked exactly as drawn.
    corners = [{"lat": 0.0, "lon": 0.0}, {"lat": 0.0, "lon": 30.0}, {"lat": 20.0, "lon": 15.0}]
    shaped, = terrain_operations([{"id": "tri", "shape": "polygon", "lat": 0.0, "lon": 0.0,
                                   "points": corners, "text": "mountains"}])
    assert np.array_equal(mg.stroke_levels(grid, mg.validate(shaped)) > 0,
                          polygon_mask(grid, protection_polygon({"polygon": corners})))


def test_a_briefs_mountains_stamp_only_where_a_guide_cannot_build():
    from world.region_briefs import terrain_operations
    brief = {"id": "spine", "shape": "circle", "lat": 0.0, "lon": 0.0, "radius_km": 300.0,
             "text": "mountains"}
    stamp, = terrain_operations([brief], mountain_guide=False)
    assert stamp["mode"] == "delta" and stamp["delta_m"] > 0
    # An explicit height picks the nearest strength.
    high, = terrain_operations([{**brief, "terrain_amount_m": 4000.0}])
    assert high["strokes"][0]["strength"] == "high"


def test_a_briefs_mountains_are_built_by_the_tectonics(built):
    """The same belt asked for in words stands as the painted one does."""
    from world.region_briefs import terrain_operations
    grid, guide, plain, plain_elev, _guided, _guided_elev = built
    rows, cols = np.nonzero(guide.level)
    brief = {"id": "belt", "shape": "circle", "radius_km": 500.0, "text": "mountains",
             "lat": float(np.median(grid.lat2d_deg[rows, cols])),
             "lon": float(np.median(grid.lon2d_deg[rows, cols]))}
    record, = terrain_operations([brief])
    described = mg.build_guide(grid, [record])
    cfg = replace(CONFIG, seed=SEED, width=360, height=180)
    tec = Tectonics(grid, cfg, np.random.default_rng(SEED), mountain_guide=described)
    elevation = tec.run()
    review = mg.review(grid, described.level, elevation, tec.land)
    before = mg.review(grid, described.level, plain_elev, plain.land)
    assert review["mountain_share_above_1500m"] > before["mountain_share_above_1500m"] + 0.2
    # Its ranges elsewhere stand: the brief asked for one belt, not fewer.
    assert review["outside_share_above_1500m"] >= 0.8 * before["outside_share_above_1500m"]
