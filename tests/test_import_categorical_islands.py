"""Flat blue/white masks keep islands; ambiguous blue channels stay water."""
import base64
import io

import numpy as np
import pytest
from PIL import Image, ImageDraw

from world import import_workshop as iw, map_rivers

BLUE = (0, 0, 255)
WHITE = (255, 255, 255)
OPERATIONS = [{"op": "despeckle", "min_cells": 8}]


def categorical_archipelago(width=900, height=600):
    """Reusable browser fixture: known islands, strait and one sub-cutoff speck."""
    image = Image.new("RGB", (width, height), BLUE)
    pen = ImageDraw.Draw(image)
    # Two large islands separated by a narrow open-ocean strait.
    pen.rectangle((90, 90, 180, 320), fill=WHITE)
    pen.rectangle((185, 90, 280, 320), fill=WHITE)
    # A resolvable, long thin island that ink cleanup used to delete.
    pen.rectangle((450, 80, 640, 83), fill=WHITE)
    pen.ellipse((420, 200, 780, 510), fill=WHITE)
    # Small islands above the explicit 8-cell cutoff; also a four-cell speck.
    for x, y in ((350, 150), (700, 110), (760, 160)):
        pen.rectangle((x, y, x + 4, y + 5), fill=WHITE)
    pen.rectangle((320, 100, 321, 101), fill=WHITE)
    truth = np.asarray(image)[..., 0] > 128
    data = io.BytesIO()
    image.save(data, format="PNG")
    return data.getvalue(), truth


def _full(result):
    data = base64.b64decode(result["land_mask_data_url"].split(",", 1)[1])
    return np.asarray(Image.open(io.BytesIO(data)).convert("L")) >= 128


def _prepared(result):
    return np.asarray(Image.open(io.BytesIO(result["data"])))[..., 0] >= 128


def test_island_cores_and_strait_survive_actual_inspect_and_generation():
    data, truth = categorical_archipelago()
    for mode in ("author", "generated", "water"):
        seen = iw.inspect(data, "islands.png", OPERATIONS, import_rivers=mode,
                          complete_world=False)
        land = _full(seen)
        assert seen["using_kind"] == "land-water"
        assert seen["interpretation"]["categorical_coastline"]
        assert land[81, 460:630].all(), "long white island treated as a pen mark"
        assert land[151:155, 351:354].all(), "resolvable small island erased"
        assert not land[110:300, 182].any(), "ocean strait filled as a river"
        assert not land[100:102, 320:322].any(), "explicit size cutoff ignored"
        prepared = iw.prepare_generation(data, "islands.png", OPERATIONS,
                                          import_rivers=mode)
        assert np.array_equal(_prepared(prepared), land)
        if mode != "water":
            assert seen["map_rivers"]["count"] == 0
            assert seen["map_rivers"]["ambiguous_water_cells"] > 0
            assert any("No rivers were inferred" in warning
                       for warning in seen["interpretation"]["warnings"])
            assert prepared["report"]["interpretation"]["warnings"][0] == seen["interpretation"]["warnings"][0]
        else:
            assert seen["map_rivers"]["enabled"] is False
        # Actual working pixels must agree with authored cores, not just with
        # another detector. The 8-cell speck is intentionally removed.
        cores = truth.copy()
        cores[100:102, 320:322] = False
        assert np.mean(land == cores) > 0.995


def _river_sheet(shape):
    image = Image.new("RGB", (900, 600), BLUE)
    pen = ImageDraw.Draw(image)
    pen.ellipse((120, 80, 780, 520), fill=WHITE)
    if shape == "tree":
        for points in ([(560, 240), (450, 290), (300, 340), (130, 370)],
                       [(500, 170), (450, 290)], [(260, 430), (300, 340)]):
            pen.line(points, fill=BLUE, width=4)
    elif shape == "loop":
        pen.ellipse((350, 230, 490, 370), outline=BLUE, width=4)
        pen.line([(350, 300), (130, 370)], fill=BLUE, width=4)
    else:  # A delta island between two branches, connected to open ocean.
        pen.line([(480, 200), (350, 290), (130, 350)], fill=BLUE, width=4)
        pen.line([(350, 290), (230, 430), (130, 350)], fill=BLUE, width=4)
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def test_white_blue_inland_tree_is_still_inferred_and_carried():
    data = _river_sheet("tree")
    author = iw.inspect(data, "tree.png", OPERATIONS, complete_world=False)
    water = iw.inspect(data, "tree.png", OPERATIONS, import_rivers="water",
                       complete_world=False)
    assert author["interpretation"]["categorical_coastline"]
    assert author["map_rivers"]["count"] >= 3
    assert author["map_rivers"]["ambiguous_water_cells"] == 0
    assert _full(author).sum() > _full(water).sum()
    prepared = iw.prepare_generation(data, "tree.png", OPERATIONS)
    assert np.array_equal(_full(author), _prepared(prepared))
    assert prepared["report"]["map_rivers"]["count"] == author["map_rivers"]["count"]


@pytest.mark.parametrize("shape", ["loop", "delta"])
def test_loop_and_delta_are_explicit_ambiguities_kept_as_water(shape):
    data = _river_sheet(shape)
    seen = iw.inspect(data, f"{shape}.png", OPERATIONS, complete_world=False)
    water = iw.inspect(data, f"{shape}.png", OPERATIONS, import_rivers="water",
                       complete_world=False)
    assert seen["map_rivers"]["count"] == 0
    assert seen["map_rivers"]["ambiguous_water_cells"] > 0
    assert np.array_equal(_full(seen), _full(water))
    assert any("river loop or delta" in w for w in seen["interpretation"]["warnings"])


def test_standalone_default_river_reader_keeps_old_loop_interpretation():
    source = iw.read_source(_river_sheet("loop"), "loop.png")
    cleaned = iw.apply_operations(source, [])
    land, _ = iw._land_for_kind(cleaned, "land-water", .5, .22, [])
    legacy = map_rivers.read_from_map(land, cleaned["rgb"])
    guarded = map_rivers.read_from_map(land, cleaned["rgb"], preserve_separate_banks=True)
    assert legacy["count"] > 0
    assert "ambiguous_water_cells" not in legacy
    assert guarded["count"] == 0


@pytest.mark.parametrize("change", ["alpha", "mosaic", "vector", "gray", "tint", "noisy", "photo"])
def test_categorical_gate_rejects_unqualified_sources(change):
    data, _ = categorical_archipelago()
    source = iw.apply_operations(iw.read_source(data, "map.png"), [])
    assert iw._categorical_blue_white(source)
    rgb = source["rgb"].copy()
    if change == "alpha":
        source["alpha"] = source["alpha"].copy()
        source["alpha"][0, 0] = .999
    elif change in ("mosaic", "vector"):
        source[change] = {"source": change}
    elif change == "gray":
        rgb[:] = source["field"][..., None]
    elif change == "tint":
        rgb[:] = np.linspace(.2, .9, rgb.shape[1])[None, :, None] * np.array([1, .9, .8])
    elif change == "noisy":
        rgb[::10] = np.random.default_rng(721).random(rgb[::10].shape)
    else:
        rgb *= np.linspace(.45, 1, rgb.shape[1])[None, :, None]
    source["rgb"] = rgb
    assert not iw._categorical_blue_white(source)


def test_explicit_heightfield_does_not_use_categorical_guard(monkeypatch):
    data, _ = categorical_archipelago()
    seen = iw.inspect(data, "map.png", OPERATIONS, kind="heightfield", sea_level=.5,
                      complete_world=False)
    prepared = iw.prepare_generation(data, "map.png", OPERATIONS, kind="heightfield", sea_level=.5)
    monkeypatch.setattr(iw, "_categorical_blue_white", lambda _: False)
    before = iw.inspect(data, "map.png", OPERATIONS, kind="heightfield", sea_level=.5,
                        complete_world=False)
    prep_before = iw.prepare_generation(data, "map.png", OPERATIONS, kind="heightfield", sea_level=.5)
    assert np.array_equal(_full(seen), _full(before))
    assert prepared["data"] == prep_before["data"]
    assert "categorical_coastline" not in seen["interpretation"]
    assert "ambiguous_water_cells" not in seen["map_rivers"]


def test_requested_inversion_and_stricter_size_cutoff_are_honored():
    data, _ = categorical_archipelago()
    source = iw.read_source(data, "map.png")
    cleaned = iw.apply_operations(source, [])
    normal, _, _ = iw._confirmed_land(cleaned, "land-water", .5, .22, [])
    inverted, _, _ = iw._confirmed_land(cleaned, "land-water", .5, .22, [{"op": "invert"}])
    assert np.array_equal(inverted, ~normal)
    strict, _, _ = iw._confirmed_land(cleaned, "land-water", .5, .22,
                                     [{"op": "despeckle", "min_cells": 40}])
    assert not strict[151:155, 351:354].any()
    assert strict[81, 460:630].all()


@pytest.mark.parametrize("mode", [None, "water"])
def test_generation_adapter_and_saved_foundation_replay_keep_islands(tmp_path, mode):
    from dataclasses import replace
    import hashlib
    import json
    from studio_routes.jobs import _terrain_upload
    from world.config import CONFIG
    from world.sphere import Grid
    from world.terrain_import import import_heightfield
    from world.world_recipe import _terrain_from_world

    data, _ = categorical_archipelago()
    seen = iw.inspect(data, "islands.png", OPERATIONS, import_rivers=mode,
                      complete_world=False)
    upload = {
        "name": "islands.png",
        "data_url": "data:image/png;base64," + base64.b64encode(data).decode(),
        "interpretation": {"kind": seen["using_kind"], "requested_kind": "auto",
                           "confirmed": True, "operations": OPERATIONS,
                           "sea_level": seen["sea_level"], "complete_world": False,
                           "import_rivers": mode},
    }
    adapted = _terrain_upload(upload, str(tmp_path))
    assert np.array_equal(_prepared(adapted["preparation"]), _full(seen))
    report = adapted["preparation"]["report"]
    assert report["source_sha256"] == hashlib.sha256(data).hexdigest()
    assert report["map_rivers"]["count"] == 0
    # Unanswered, a strait-only silhouette keeps its water as water.
    assert report["map_rivers"]["mode"] == "water"
    assert not report["map_rivers"].get("placed")
    path = tmp_path / adapted["filename"]
    path.write_bytes(adapted["bytes"])
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps(report))
    (tmp_path / "source_map_original.png").write_bytes(data)
    recipe_upload = _terrain_from_world(str(tmp_path), {}, [], embed=True)
    recipe_upload["interpretation"]["confirmed"] = True
    recipe_prepared = _terrain_upload(recipe_upload, str(tmp_path))
    assert np.array_equal(_prepared(recipe_prepared["preparation"]), _full(seen))
    assert recipe_prepared["preparation"]["report"]["map_rivers"]["count"] == 0
    cfg = replace(CONFIG, out_dir=str(tmp_path), width=900, height=600,
                  terrain_heightmap_path=str(path), terrain_image_mode="land-water",
                  terrain_sea_level_fraction=.5, terrain_sea_level_auto=False)
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    initial = import_heightfield(cfg, grid)
    replay = import_heightfield(cfg, grid)
    assert np.array_equal(initial.land, _full(seen))
    assert np.array_equal(replay.land, initial.land)
    saved = json.loads((tmp_path / "terrain_import_recipe.json").read_text())
    assert saved["interpretation"]["categorical_coastline"]
    assert saved["map_rivers"] == report["map_rivers"]


def test_guarded_river_bank_components_join_across_longitude_seam():
    land = np.zeros((100, 200), dtype=bool)
    land[20:90, :65] = land[20:90, -65:] = True
    # A real drawn inland river crossing the seam, from head to the north sea.
    land[19:65, :2] = land[19:65, -2:] = False
    water = ~land
    legacy = map_rivers.read_rivers(water, wrap_x=True, max_width_cells=6)
    guarded = map_rivers.read_rivers(water, wrap_x=True, max_width_cells=6,
                                     preserve_separate_banks=True)
    assert legacy["count"] > 0
    assert guarded["count"] == legacy["count"]
    assert guarded["ambiguous_water_cells"] == 0
    assert np.array_equal(guarded["river_mask"], legacy["river_mask"])


def test_categorical_gate_coverage_and_two_plateau_limits_are_bounded():
    rgb = np.empty((100, 100, 3), dtype=float)
    rgb[:50] = np.asarray(WHITE) / 255
    rgb[50:] = np.asarray(BLUE) / 255
    source = {"rgb": rgb, "alpha": np.ones((100, 100))}
    rgb[:5] = .5
    assert iw._categorical_blue_white(source), "95% flat convention is included"
    rgb[5, :1] = .5
    assert not iw._categorical_blue_white(source), "less than 95% must keep ordinary cleanup"
    rgb[:] = np.asarray(BLUE) / 255
    rgb[:1] = 1
    assert not iw._categorical_blue_white(source), "less than 2% white is not qualified"
    rgb[:] = 1
    rgb[:1] = np.asarray(BLUE) / 255
    assert not iw._categorical_blue_white(source), "less than 2% blue is not qualified"


def test_blue_ink_on_white_paper_keeps_noncolour_reader_contract(monkeypatch):
    image = Image.new("RGB", (900, 600), WHITE)
    pen = ImageDraw.Draw(image)
    pen.rectangle((130, 100, 780, 500), outline=BLUE, width=6)
    pen.text((400, 290), "ISLAND", fill=BLUE)
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    data = stream.getvalue()
    source = iw.read_source(data, "blue-outline.png")
    assert iw._categorical_blue_white(iw.apply_operations(source, []))
    seen = iw.inspect(data, "blue-outline.png", OPERATIONS, kind="auto",
                      complete_world=False)
    assert seen["interpretation"]["method"] in ("line-art", "drawn-outline")
    assert "categorical_coastline" not in seen["interpretation"]
    assert "ambiguous_water_cells" not in seen["map_rivers"]
    monkeypatch.setattr(iw, "_categorical_blue_white", lambda _: False)
    before = iw.inspect(data, "blue-outline.png", OPERATIONS, kind="auto",
                        complete_world=False)
    assert np.array_equal(_full(seen), _full(before))
    assert seen["reading_label"] == before["reading_label"]
    assert seen["map_rivers"] == before["map_rivers"]
