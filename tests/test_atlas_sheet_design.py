"""Selected atlas formats preserve saved geography and readable lettering."""
import json
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image
import pytest

from professionalization_world import build_professionalization_world
from test_atlas_variants import _tiny_plate_inputs
from world import atlas, deferred_atlas
from world.atlas_freshness import sources
from world.map_catalog import build_map_catalog
from world.plates import select_plate_formats
from world.override import _chosen_plates, _generation_atlas_request
from world.presentation import project_band
from studio_routes.world_map_reads import world_plate_records


def test_formats_are_independent_copies_and_rectangle_keeps_both_poles():
    plates = [dict(kind="world", file="00-world", region=(-40, 70, -180, 180)),
              dict(kind="continent", file="01-testland"),
              dict(kind="region", file="10-westhaven")]
    before = json.dumps(plates)
    chosen = select_plate_formats(plates, dict(
        world_format="both", projection="robinson", include_regions=False))
    assert [p["file"] for p in chosen] == [
        "00-world", "00-world-rectangular", "01-testland"]
    assert chosen[0]["projection"] == "robinson"
    assert chosen[1]["projection"] == "equirectangular"
    assert chosen[1]["region"] == (-90, 90, -180, 180)
    assert "projection" not in chosen[2]
    assert json.dumps(plates) == before
    assert [p["file"] for p in select_plate_formats(plates, dict(
        world_format="rectangular", include_continents=False, include_regions=False))] == [
        "00-world-rectangular"]
    assert not select_plate_formats(plates, dict(
        include_world=False, include_continents=False, include_regions=False))


def test_new_generation_and_deferred_generation_share_the_requested_formats(tmp_path):
    (grid, cfg, elev, land, hydro, biome, canopy, civ, settle, names) = _tiny_plate_inputs()
    simulation = SimpleNamespace(land=land, elev=elev, hyd=hydro, civ=civ,
                                 fant=None, settle=settle)
    plan = dict(include_world=True, include_continents=False, include_regions=False,
                world_format="both", projection="robinson", label_output="both")
    for enabled in (True, False):
        request = _generation_atlas_request(enabled, None, plan, None, True)
        ctx = SimpleNamespace(grid=grid, cfg=cfg, atlas_request=request,
                              out_dir=str(tmp_path), step=lambda message: None)
        plates = _chosen_plates(ctx, simulation, names)
        assert [p["file"] for p in plates] == ["00-world", "00-world-rectangular"]
        assert [p["projection"] for p in plates] == ["robinson", "equirectangular"]
        assert all(p["label_output"] == "both" for p in plates)


def test_cancelled_selected_generation_keeps_a_resumable_plan(tmp_path):
    root = build_professionalization_world(tmp_path)
    original = (root / "plates/00-world.png").read_bytes()
    result = deferred_atlas.render_saved_atlas_variants(
        str(root), label_output="unlabelled", stop_callback=lambda: True,
        atlas_options=dict(include_world=True, include_continents=False,
                           include_regions=False, world_format="rectangular"))
    assert result["stopped"] is True
    assert result["completed"] == []
    waiting = result["atlas_render"]["deferred"]
    assert [(p["file"], p["projection"], p["label_output"]) for p in waiting] == [
        ("00-world-rectangular", "equirectangular", "unlabelled")]
    assert result["atlas_render"]["available_later"] is True
    assert (root / "plates/00-world.png").read_bytes() == original


@pytest.mark.parametrize("mode", ["world", "continent", "region"])
def test_sheet_omits_compass_and_scale_in_both_lettering_variants(tmp_path, mode):
    (grid, cfg, elev, land, hydro, biome, canopy, civ, settle, names) = _tiny_plate_inputs()
    with patch.object(atlas, "_compass") as compass, patch.object(atlas, "_scalebar") as scale:
        atlas.render_atlas(grid, cfg, elev, land, hydro, biome, canopy,
                           str(tmp_path / "named.png"), civ=civ, settle=settle, names=names,
                           width_px=420, mode=mode, companion_path=str(tmp_path / "bare.png"))
    compass.assert_not_called()
    scale.assert_not_called()
    with Image.open(tmp_path / "named.png") as named, Image.open(tmp_path / "bare.png") as bare:
        assert named.size == bare.size


@pytest.mark.parametrize("mode,turn,margin", [("continent", 0., True), ("region", 35., False)])
def test_saved_compass_and_scale_on_both_plate_variants(tmp_path, mode, turn, margin):
    from studio_routes.world_mutations import patch_atlas_plate_edits
    from world.atlas_plate_edits import PlateLook

    grid, cfg, elev, land, hydro, biome, canopy, civ, settle, names = _tiny_plate_inputs()
    cfg.out_dir = str(tmp_path)
    cfg.atlas_margin = margin
    stem = "12-shore"
    named, bare = tmp_path / f"{stem}.png", tmp_path / f"{stem}-unlabelled.png"
    options = dict(civ=civ, settle=settle, names=names, width_px=420, mode=mode,
                   region=(10., 70., -40., 80.), rotation=turn, companion_path=str(bare))

    def render():
        atlas.render_atlas(grid, cfg, elev, land, hydro, biome, canopy, str(named), **options)
        return [np.asarray(Image.open(p).convert("RGB")) for p in (named, bare)]

    before = render()
    for enabled in (True, False):
        answer = patch_atlas_plate_edits("w", str(tmp_path), {"plate": stem, "compass_scale": enabled}, {})
        assert answer.status == 200
        assert PlateLook.for_plate(str(tmp_path), stem).compass_scale is enabled
        with patch.object(atlas, "_compass", wraps=atlas._compass) as compass, \
             patch.object(atlas, "_scalebar", wraps=atlas._scalebar) as scale:
            images = render()
        if enabled:
            assert compass.call_count == scale.call_count == 2
            assert compass.call_args.args[-1] == pytest.approx(-np.deg2rad(turn))
            frame = atlas.PLATE_AUDITS[str(named)]["frame"]
            height, width = frame["height"], frame["width"]
            assert images[0].shape[0] == frame["sheet_height"] > before[0].shape[0]
            dx = (frame["east"] - frame["west"]) / frame.get("drawn_width", width)
            dy = (frame["north"] - frame["south"]) / frame.get("drawn_height", height)
            lat = (frame["north"] + frame["south"]) / 2.
            km = grid.radius_km * np.deg2rad(np.hypot(dx * np.cos(np.deg2rad(lat)) * np.cos(np.deg2rad(turn)),
                                                       dy * np.sin(np.deg2rad(turn))))
            assert scale.call_args.args[3] == pytest.approx(1. / km, rel=1e-6)
            added = images[0].shape[0] - before[0].shape[0]
            np.testing.assert_array_equal(images[0][height:height + added], images[1][height:height + added])
        else:
            compass.assert_not_called()
            scale.assert_not_called()
            for actual, original in zip(images, before):
                np.testing.assert_array_equal(actual, original)


def test_small_scale_bar_fits_and_letters_fractional_kilometres():
    from PIL import ImageDraw
    draw = ImageDraw.Draw(Image.new("RGB", (240, 50)))
    with patch.object(draw, "rectangle", wraps=draw.rectangle) as box, \
         patch.object(draw, "text", wraps=draw.text) as label:
        atlas._scalebar(draw, 10, 30, 200., 120, atlas._font(12))
    assert max(call.args[0][2] for call in box.call_args_list) <= 130
    assert "0.5 km" in [call.args[1] for call in label.call_args_list]


@pytest.mark.parametrize("projection", ["equal-earth", "robinson", "mollweide", "gott",
                                        "cahill", "waterman", "icosahedron", "orthographic",
                                        "winkel-tripel", "sinusoidal", "goode-homolosine"])
@pytest.mark.parametrize("rows", [(0, 18), (3, 15)])
def test_projected_label_coordinates_match_the_painted_geography(projection, rows):
    grid = _tiny_plate_inputs()[0]
    r0, r1 = rows
    W, H = 720, (r1 - r0) * 20
    south, north = 90 - r1 * 10, 90 - r0 * 10
    xy, lookup, ppc = atlas._projected_label_frame(
        grid, projection, W, H, r0, r1, 0, grid.w, south, north)
    # A marked source cell must carry its label through the same projection,
    # including a cropped latitude band and the two-disk layout.
    row, col = 7, 23
    pixels = np.zeros((H, W, 3), dtype=np.uint8)
    pixels[(row-r0)*20:(row-r0+1)*20, col*20:(col+1)*20] = (240, 30, 50)
    painted = project_band(Image.fromarray(pixels), projection, south, north,
                           background=(0, 0, 0))
    x, y = xy(row, col)
    assert painted.getpixel((int(x), int(y)))[0] > 200
    yy, xx = int(y / ppc), int(x / ppc)
    assert lookup[2][yy, xx]
    assert lookup[0][yy, xx] == row-r0
    assert lookup[1][yy, xx] == col
    assert not lookup[2][0, 0]


@pytest.mark.parametrize("projection", ["robinson", "orthographic", "winkel-tripel", "sinusoidal",
                                        "goode-homolosine"])
def test_world_projects_the_shared_base_before_placing_crisp_type(tmp_path, projection):
    (grid, cfg, elev, land, hydro, biome, canopy, civ, settle, names) = _tiny_plate_inputs()
    order = []
    real_project, real_labels = project_band, atlas._draw_labels

    def project(*args, **kwargs):
        order.append("geography")
        return real_project(*args, **kwargs)

    def labels(*args, **kwargs):
        order.append("labels")
        assert callable(kwargs["projected_xy"])
        assert kwargs["cell_lookup"][2].any()
        return real_labels(*args, **kwargs)

    with patch("world.presentation.project_band", side_effect=project), \
            patch.object(atlas, "_draw_labels", side_effect=labels):
        atlas.render_atlas(grid, cfg, elev, land, hydro, biome, canopy,
                           str(tmp_path / "named.png"), civ=civ, settle=settle, names=names,
                           width_px=420, mode="world", projection=projection,
                           companion_path=str(tmp_path / "bare.png"))
    assert order == ["geography", "labels"]


def test_saved_world_draws_selected_formats_and_preserves_unselected_sheets(tmp_path):
    root = build_professionalization_world(tmp_path)
    # Keep the integration inexpensive while exercising real saved inputs,
    # painting, publishing, provenance and catalog reads.
    config_path = root / "world_config.json"
    config = json.loads(config_path.read_text())
    config.update(plate_width_world=420, plate_width_continent=420,
                  plate_width_region=420, atlas_supersample=1, atlas_memory_guard=False)
    config_path.write_text(json.dumps(config))
    unrelated = root / "plates/01-keep-me.png"
    Image.new("RGB", (80, 40), "green").save(unrelated)
    original = unrelated.read_bytes()
    inputs_before = sources(str(root))
    fields_before = (root / "world_data.npz").read_bytes()
    options = dict(include_world=True, include_continents=False, include_regions=False,
                   world_format="both", projection="robinson")
    result = deferred_atlas.render_saved_atlas_variants(
        str(root), label_output="both", atlas_options=options)
    assert result["completed_plate_count"] == 2
    assert len(result["completed"]) == 4
    assert sources(str(root)) == inputs_before
    assert (root / "world_data.npz").read_bytes() == fields_before
    assert unrelated.read_bytes() == original
    records = {p["file"]: p for p in result["completed"]}
    assert records["00-world"]["projection"] == "robinson"
    assert records["00-world-rectangular"]["projection"] == "equirectangular"
    assert records["00-world-rectangular"]["region"] == (-90, 90, -180, 180)
    for stem in ("00-world", "00-world-rectangular"):
        # Drawn sheets are kept as lossless WebP (world/sheet_files.py).
        with Image.open(root / f"plates/{stem}.webp") as named, \
                Image.open(root / f"plates/{stem}-unlabelled.webp") as bare:
            assert named.size == bare.size
    assert not (root / "plates/00-world.png").exists()
    assert (root / "plates/00-world.webp").read_bytes() != (
        root / "plates/00-world-rectangular.webp").read_bytes()
    catalog = build_map_catalog(root.name, str(root))
    world_views = {v["download_name"]: v for v in catalog["views"] if v.get("kind") == "world"}
    assert world_views["00-world.png"]["projection"]["id"] == "robinson"
    assert world_views["00-world-rectangular.png"]["projection"]["id"] == "equirectangular"
    response = world_plate_records(root.name, str(root))
    assert response["atlas_generation_available"] is True
    assert any("Stretched rectangle" in p["title"] for p in response["plates"])
    # Adding the canonical sheet's companion must not erase the other
    # world's-format records or silently switch its chosen projection.
    (root / "plates/00-world-unlabelled.webp").unlink()
    summary_path = root / "world_summary.json"
    summary = json.loads(summary_path.read_text())
    summary["atlas_plates"] = [p for p in summary["atlas_plates"]
                               if p["file"] != "00-world-unlabelled"]
    summary_path.write_text(json.dumps(summary))
    deferred_atlas.render_unlabelled_world_plate(str(root))
    summary = json.loads(summary_path.read_text())
    assert len(summary["atlas_plates"]) == 4
    companion = next(p for p in summary["atlas_plates"] if p["file"] == "00-world-unlabelled")
    assert companion["projection"] == "robinson"


def test_saved_world_without_previous_sheets_can_generate_a_rectangle(tmp_path):
    root = build_professionalization_world(tmp_path)
    summary_path = root / "world_summary.json"
    summary = json.loads(summary_path.read_text())
    summary["atlas_plates"] = []
    summary_path.write_text(json.dumps(summary))
    for image in (root / "plates").glob("*.png"):
        image.unlink()
    config_path = root / "world_config.json"
    config = json.loads(config_path.read_text())
    config.update(plate_width_world=420, atlas_supersample=1, atlas_memory_guard=False)
    config_path.write_text(json.dumps(config))
    result = deferred_atlas.render_saved_atlas_variants(
        str(root), label_output="unlabelled", atlas_options=dict(
            include_world=True, include_continents=False, include_regions=False,
            world_format="rectangular"))
    assert result["completed_plate_count"] == 1
    assert not (root / "plates/00-world.webp").exists()
    assert (root / "plates/00-world-rectangular-unlabelled.webp").is_file()


def test_changed_world_shape_cannot_offer_a_mismatched_old_companion(tmp_path):
    root = build_professionalization_world(tmp_path)
    path = root / "world_config.json"
    config = json.loads(path.read_text())
    config.update(plate_width_world=420, atlas_supersample=1, atlas_memory_guard=False)
    path.write_text(json.dumps(config))
    companion = root / "plates/00-world-unlabelled.png"
    Image.new("RGB", (192, 96), "navy").save(companion)
    old_pixels = companion.read_bytes()
    summary_path = root / "world_summary.json"
    summary = json.loads(summary_path.read_text())
    summary["atlas_plates"].append(dict(summary["atlas_plates"][0],
        file="00-world-unlabelled", source_file="00-world", variant="unlabelled",
        path="plates/00-world-unlabelled.png", projection="equirectangular"))
    summary_path.write_text(json.dumps(summary))
    deferred_atlas.render_saved_atlas_variants(str(root), label_output="named",
        atlas_options=dict(include_world=True, include_continents=False, include_regions=False,
                           world_format="projected", projection="robinson"))
    assert not companion.exists()
    assert next((root / "plates/retired").glob("*.png")).read_bytes() == old_pixels
    active = world_plate_records(root.name, str(root))["plates"]
    assert [p["variant"] for p in active if p["kind"] == "world"] == ["named"]


def test_equal_earth_poles_clear_the_frame_in_the_picture_and_its_coordinate_map():
    from world.presentation import forward_fraction, project_band

    size = (720, 360)
    paper = (238, 228, 202)
    ground = (30, 80, 100)
    picture = project_band(Image.new("RGB", size, ground), "equal-earth", -90, 90, background=paper)
    to_pixel, from_pixel = atlas.projected_sheet("equal-earth", *size, -90, 90)
    for lat in (90, -90):
        fx, fy = forward_fraction("equal-earth", 0, lat)
        x, y = to_pixel(fx, fy)
        direction = 1 if lat > 0 else -1
        assert min(y, size[1] - y) >= 10
        assert picture.getpixel((round(x), round(y) - 3 * direction)) == paper
        assert picture.getpixel((round(x), round(y) + 3 * direction)) == ground
        np.testing.assert_allclose(from_pixel(x, y), (fx, fy), atol=1e-8)
