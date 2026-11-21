"""Drawing-density tiers for the saved sheets that were Original-only (C-26).

A tier of a saved sheet is the same page drawn again from the saved world at
a multiple of its own size. The claim that makes that honest is checked
here: drawn at 1x from what the world saved, each sheet is the sheet the
world kept, byte for byte, so 2x-4x differ from it only in density.
"""

import io
import json
import os
import shutil
import subprocess
import tempfile
import textwrap
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image

from world import render, sheet_density
from world.sphere import Grid


ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
W, H = 72, 36


def _fields():
    rng = np.random.default_rng(991)
    lat = np.linspace(80, -80, H)[:, None]
    lon = np.linspace(-175, 175, W)[None, :]
    elevation = (1800 * np.sin(np.deg2rad(lon) * 2) * np.cos(np.deg2rad(lat))
                 + rng.normal(0, 200, (H, W)) - 300)
    land = elevation > 0
    plate_id = ((lon + 180) // 60 + 6 * (lat < 0)).astype(np.int16) % 7
    plate_id = np.broadcast_to(plate_id, (H, W)).copy()
    boundary = np.zeros((H, W), np.int8)
    boundary[:, ::12] = 1
    boundary[::9, :] = 3
    return {
        "elevation": elevation.astype(np.float32),
        "land": land,
        "is_river": land & (rng.random((H, W)) > 0.9),
        "lake": np.zeros((H, W), bool),
        "canopy": np.clip(rng.random((H, W)), 0, 1).astype(np.float32),
        "realm": np.where(land, (lon > 0).astype(np.int32)
                          + np.zeros((H, W), np.int32), -1).astype(np.int32),
        "fantasy_id": np.zeros((H, W), np.int16),
        "fantasy_intensity": np.zeros((H, W), np.float32),
        "plate_id": plate_id,
        "boundary_type": boundary,
        "plate_velocity_east": rng.normal(0, 1, (H, W)).astype(np.float32),
        "plate_velocity_north": rng.normal(0, 1, (H, W)).astype(np.float32),
        "biome_id": np.where(land, 3 + (lat > 30).astype(int), 0)
        .astype(np.int8) + np.zeros((H, W), np.int8),
        "glacial_intensity": np.clip(np.abs(lat) / 80, 0, 1)
        .astype(np.float32) + np.zeros((H, W), np.float32),
        "coastal_tidal_range_m": np.where(
            ~land, rng.random((H, W)) * 6, 0).astype(np.float32),
        "sst_anomaly": rng.normal(0, 2, (H, W)).astype(np.float32),
        "current_u": np.where(land, 0, np.cos(np.deg2rad(lat)) * 0.4
                              + np.zeros((H, W))).astype(np.float32),
        "current_v": np.where(land, 0, np.sin(np.deg2rad(lon)) * 0.2
                              + np.zeros((H, W))).astype(np.float32),
    }


def _provenance(plate_count=7):
    return {"plate_count": plate_count, "plate_motion": {"primary_ridges": [
        {"location": {"latitude_deg": 12.5, "longitude_deg": -40.0}},
        {"location": {"latitude_deg": -30.0, "longitude_deg": 95.5}},
    ]}}


def _anchors(provenance):
    rows = []
    for ridge in provenance["plate_motion"]["primary_ridges"]:
        lat = np.deg2rad(ridge["location"]["latitude_deg"])
        lon = np.deg2rad(ridge["location"]["longitude_deg"])
        rows.append({"xyz": [np.cos(lat) * np.cos(lon),
                             np.cos(lat) * np.sin(lon), np.sin(lat)]})
    return rows


def _generate(world: Path, fields: dict) -> None:
    """Write the saved sheets the way generation does (world.override)."""
    grid = Grid(W, H, 6371.0)
    land = fields["land"]
    provenance = _provenance()
    tectonics = SimpleNamespace(
        plates=range(provenance["plate_count"]), plate_id=fields["plate_id"],
        btype=fields["boundary_type"], vel_e=fields["plate_velocity_east"],
        vel_n=fields["plate_velocity_north"],
        primary_ridge_anchors=_anchors(provenance))
    render.render_plates(grid, tectonics, land, str(world / "04_tectonics.png"))
    render.render_biome_legend(grid, land, fields["biome_id"],
                               str(world / "05_biome_key.png"))
    render.render_currents(grid, land, SimpleNamespace(
        sst_anomaly=fields["sst_anomaly"].astype(float),
        current_u=fields["current_u"].astype(float),
        current_v=fields["current_v"].astype(float)),
        str(world / "11_ocean_currents.png"), elev=fields["elevation"])
    tidal = fields["coastal_tidal_range_m"]
    render.render_scalar(
        grid, land, tidal, str(world / "16_tidal_range.png"),
        "Typical coastal tidal range", "viridis", "metres, low to high tide",
        vmin=0, vmax=max(4.0, float(np.percentile(tidal[tidal > 0], 99))))
    render.render_scalar(
        grid, land, fields["glacial_intensity"],
        str(world / "18_glacial_legacy.png"), "Cold-phase glacial legacy",
        "Blues", "maximum reconstructed ice influence (0 to 1)",
        vmin=0, vmax=1, mask_ocean=True)
    relief = Image.fromarray(np.dstack([
        np.where(land, 150, 40), np.where(land, 130, 80),
        np.where(land, 90, 160)]).astype(np.uint8)).resize((W * 2, H * 2))
    (world / "projection_sources").mkdir(exist_ok=True)
    relief.save(world / "projection_sources" / "01_relief.png")
    render.render_globes(grid, relief, str(world / "03_globes.png"))


@pytest.fixture(scope="module")
def world():
    with tempfile.TemporaryDirectory() as root:
        path = Path(root) / "sheet_world"
        path.mkdir()
        fields = _fields()
        np.savez_compressed(path / "world_data.npz", **fields)
        (path / "world_config.json").write_text(
            json.dumps({"radius_km": 6371.0}), encoding="utf-8")
        (path / "world_summary.json").write_text(
            json.dumps({"names": {}}), encoding="utf-8")
        (path / "tectonic_provenance.json").write_text(
            json.dumps(_provenance()), encoding="utf-8")
        _generate(path, fields)
        from world.styles import render_saved_derived_style
        for key in ("political", "realms"):
            render_saved_derived_style(str(path), key)
        yield path


def _pixels(path) -> np.ndarray:
    with Image.open(path) as image:
        return np.asarray(image.convert("RGB"))


def _redraw(world, view, scale):
    target = world / f"redraw-{view}@{scale}.png"
    sheet_density.draw(str(world), view, scale, str(target))
    return target


@pytest.mark.parametrize("view", ["tectonics", "biome_key", "tides",
                                  "glacial", "globes"])
def test_a_sheet_drawn_again_at_1x_is_the_sheet_the_world_kept(world, view):
    original = sheet_density.original_path(str(world), view)
    assert np.array_equal(_pixels(_redraw(world, view, 1)), _pixels(original))


def test_currents_are_retraced_from_the_saved_single_precision_field(world):
    # Streamlines integrate the saved float32 field rather than the float64
    # one generation held, so a few start a pixel apart; the rest is equal.
    redraw = _pixels(_redraw(world, "currents", 1))
    original = _pixels(sheet_density.original_path(str(world), "currents"))
    assert redraw.shape == original.shape
    assert (redraw != original).any(axis=-1).mean() < 0.02


def test_a_denser_currents_plate_is_the_whole_world_n_times_larger(world):
    # The currents are a bare plate now: no page or frame, the world edge
    # to edge at every density.
    original = sheet_density.original_path(str(world), "currents")
    with Image.open(original) as image:
        width, height = image.size
    assert width == 2 * height
    with Image.open(_redraw(world, "currents", 2)) as image:
        assert image.size == (width * 2, height * 2)


@pytest.mark.parametrize("view", ["tectonics", "tides", "glacial"])
def test_a_denser_figure_is_the_same_page_exactly_n_times_larger(world, view):
    from world.map_frame import plate_frame

    original = sheet_density.original_path(str(world), view)
    with Image.open(original) as image:
        width, height = image.size
    for scale in (2, 3):
        drawn = _redraw(world, view, scale)
        with Image.open(drawn) as image:
            assert image.size == (width * scale, height * scale)
        # The world sits in the same place on the page, so markers and the
        # cell inspector read a denser sheet with the saved sheet's frame.
        saved = plate_frame(str(world), os.path.basename(original))
        dense = plate_frame(str(world), drawn.name)
        assert saved and dense
        for key in saved:
            assert abs(saved[key] - dense[key]) < 0.002, key


def test_the_legend_sheet_and_the_globes_scale_with_the_page(world):
    with Image.open(world / "05_biome_key.png") as image:
        width, height = image.size
    with Image.open(_redraw(world, "biome_key", 2)) as image:
        # Its page is cropped to its contents, and each edge rounds to a
        # pixel on its own.
        assert abs(image.width - 2 * width) <= 2
        assert abs(image.height - 2 * height) <= 2

    relief_2x = world / "relief-2x.png"
    with Image.open(world / "projection_sources" / "01_relief.png") as relief:
        relief.resize((relief.width * 2, relief.height * 2)).save(relief_2x)
    with patch("world.upsample.render_scaled_source",
               return_value=str(relief_2x)) as scaled:
        drawn = _redraw(world, "globes", 2)
    scaled.assert_called_once_with(str(world), "relief", 2)
    with Image.open(world / "03_globes.png") as saved, Image.open(drawn) as dense:
        assert dense.size == (saved.width * 2, saved.height * 2)


def test_figure_density_is_scoped_to_its_block_and_its_thread():
    from matplotlib import pyplot as plt

    seen = {}

    def other_thread():
        fig, _ax = render._base_fig(None)
        seen["other"] = fig.dpi
        plt.close(fig)

    with render.figure_density(3):
        fig, _ax = render._base_fig(None)
        seen["inside"] = fig.dpi
        plt.close(fig)
        worker = threading.Thread(target=other_thread)
        worker.start()
        worker.join()
    fig, _ax = render._base_fig(None)
    seen["after"] = fig.dpi
    plt.close(fig)
    assert seen == {"inside": 330, "other": 110, "after": 110}


def test_styles_are_drawn_at_multiples_of_the_saved_sheet(world):
    from world.styles import draw_saved_derived_style

    saved = world / "styles" / "style_political.png"
    before = saved.read_bytes()
    assert np.array_equal(
        np.asarray(draw_saved_derived_style(str(world), "political")),
        _pixels(saved))
    with Image.open(_redraw(world, "style_political", 2)) as image:
        assert image.size == (2880, 1440)
    assert saved.read_bytes() == before


def test_scale_one_is_the_saved_file_itself(world):
    for view in ("tectonics", "globes", "style_realms"):
        assert sheet_density.render_sheet(str(world), view, 1) == (
            sheet_density.original_path(str(world), view))


def test_denser_sheets_are_cached_invalidated_and_share_the_display_budget(world):
    from world.upsample import (cleanup_scaled_cache, invalidate_scaled_cache,
                                is_rebuildable_scaled_cache_path,
                                scaled_cache_usage)

    path = sheet_density.render_sheet(str(world), "glacial", 2)
    assert os.path.basename(path) == "__sheet_glacial@2x.png"
    assert is_rebuildable_scaled_cache_path(
        f"projection_sources/{os.path.basename(path)}")
    assert is_rebuildable_scaled_cache_path(
        f"projection_sources/{os.path.basename(path)}.cache.json")
    assert not is_rebuildable_scaled_cache_path("04_tectonics.png")
    stamp = os.stat(path).st_mtime_ns
    assert sheet_density.render_sheet(str(world), "glacial", 2) == path
    assert os.stat(path).st_mtime_ns == stamp
    usage = scaled_cache_usage(str(world))
    assert usage["entry_count"] >= 1

    with Image.open(path) as image:
        text = image.text
    assert "nothing below one cell was simulated" in text["Description"]
    assert json.loads(text["Comment"])["scale_basis"] == "original_sheet"

    # A re-simulation rewrites the saved fields: the drawing is stale.
    before = sheet_density.cache_key(str(world), "glacial", 2)
    data = world / "world_data.npz"
    os.utime(data, ns=(stamp + 10**9, stamp + 10**9))
    assert sheet_density.cache_key(str(world), "glacial", 2) != before
    sheet_density.render_sheet(str(world), "glacial", 2)

    assert cleanup_scaled_cache(str(world), max_bytes=0,
                                min_age_seconds=0)["removed"]
    sheet_density.render_sheet(str(world), "tides", 2)
    removed = invalidate_scaled_cache(str(world))
    assert removed["removed_files"] >= 2
    assert not sheet_density.cache_records(str(world))


def test_a_sheet_whose_inputs_were_not_saved_is_refused(world):
    with tempfile.TemporaryDirectory() as root:
        bare = Path(root) / "bare"
        shutil.copytree(world, bare)
        (bare / "tectonic_provenance.json").unlink()
        with pytest.raises(FileNotFoundError, match="tectonic_provenance"):
            sheet_density.render_sheet(str(bare), "tectonics", 2)


def test_the_catalog_offers_tiers_or_says_why_not(world):
    from world.map_catalog import build_map_catalog

    with tempfile.TemporaryDirectory() as root:
        copy = Path(root) / "sheet_world"
        shutil.copytree(world, copy)
        for filename in ("15_winds_1_midwinter.png", "12_civilisation.png",
                         "imported_map.png"):
            Image.new("RGB", (40, 20), "white").save(copy / filename)
        (copy / "styles" / "style_ink.png").write_bytes(
            (copy / "styles" / "style_political.png").read_bytes())
        (copy / "tectonic_provenance.json").unlink()
        views = {view["id"]: view for view in
                 build_map_catalog("sheet_world", str(copy))["views"]}

    glacial = views["glacial"]["resolution"]
    assert glacial["mode"] == "sheet_redraw" and glacial["selector"] is True
    assert glacial["default_selection"] == "original"
    assert glacial["scale_basis"] == "original_sheet"
    assert glacial["supported_scales"] == [1, 2, 3, 4]
    assert glacial["current_scale"] == 1
    assert glacial["endpoint"] == "/api/worlds/sheet_world/scaled-map"
    assert glacial["scale_basis_dimensions"] == glacial["source_dimensions"]
    assert "nothing below it" in glacial["honesty"]["notice"]
    assert views["glacial"]["contract"]["resolution"][
        "drawing_density_selectable"] is True
    assert views["globes"]["resolution"]["mode"] == "sheet_redraw"
    assert "relief drawn at the same" in (
        views["globes"]["resolution"]["honesty"]["notice"])
    assert views["style_political"]["resolution"]["mode"] == "sheet_redraw"

    reasons = {view_id: views[view_id]["resolution"].get("reason")
               for view_id in ("wind_midwinter", "civilization",
                               "imported_map")}
    assert views["style_ink"]["resolution"]["mode"] == "sheet_redraw"
    assert reasons == {
        "wind_midwinter": "seasonal_fields_saved_coarse",
        "civilization": "traced_rivers_not_saved",
        "imported_map": "authored_picture",
    }
    # Interactive plate colour/fill needs the saved grid, not the optional
    # provenance report used to reconstruct the older captioned sheet.
    assert views["tectonics"]["resolution"]["mode"] == "saved_field_rerender"
    assert views["tectonics"]["resolution"]["selector"] is True
    for view_id in reasons:
        assert views[view_id]["resolution"]["mode"] == "original_only"
        assert views[view_id]["resolution"]["selector"] is False


def test_the_route_serves_a_denser_sheet_with_its_validator(world):
    import studio
    from tests.test_scaled_map_api import _handler

    handler = _handler("/api/worlds/sheet_world/scaled-map"
                       "?view=tides&scale=2&world_revision=abc")
    with patch("world.paths.worlds_root", lambda: world.parent), \
            patch.object(studio.StudioHandler, "_trusted_host",
                         return_value=True):
        handler.do_GET()
    path, _args, kwargs = handler.file_responses[-1]
    assert os.path.basename(path) == "__sheet_tides@2x.png"
    assert kwargs["etag"] == sheet_density.etag(str(world), "tides", 2)
    assert kwargs["content_type"] == "image/png"

    handler = _handler("/api/worlds/sheet_world/scaled-map?view=tides&scale=5")
    with patch("world.paths.worlds_root", lambda: world.parent), \
            patch.object(studio.StudioHandler, "_trusted_host",
                         return_value=True):
        handler.do_GET()
    assert handler.json_responses[-1][1] == 400


# ---------------------------------------------------------------------------
# The dashboard's density control
# ---------------------------------------------------------------------------

def _node(source: str):
    detail = (ROOT / "web" / "map-detail.js").as_posix()
    workspace = (ROOT / "web" / "map-workspace.js").as_posix()
    density = (ROOT / "web" / "map-density.js").as_posix()
    result = subprocess.run([NODE, "-e", textwrap.dedent(f"""
        globalThis.AtlasMapDensity = require({json.dumps(density)});
        const mapDetail = require({json.dumps(detail)});
        const workspace = require({json.dumps(workspace)});
        {source}
    """)], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


SHEET = """
  const sheet = {mode:'sheet_redraw', selector:true, supported_scales:[1,2,3,4],
    current_scale:1, default_selection:'original', view:'tectonics',
    endpoint:'/api/worlds/a/scaled-map',
    scale_basis:'original_sheet', scale_basis_dimensions:{width:1760,height:946},
    simulation_dimensions:{width:360,height:180}};
  const view = {id:'tectonics', resolution: sheet};
  const state = {activeWorldId:'a', mapDetailSelections:{}};
  const controller = mapDetail.create({state, storage:{getItem:()=> '4'},
    mapDensity: globalThis.AtlasMapDensity, mapWorkspace: workspace,
    mapViewUrl: () => '/api/worlds/a/file/04_tectonics.png?world_revision=r'});
"""


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_sheet_opens_as_saved_even_when_best_quality_is_on():
    result = _node(SHEET + """
      process.stdout.write(JSON.stringify({
        capable: Boolean(controller.capability(view)),
        selection: controller.selection(view),
        target: controller.target(view),
        globe: controller.globeTextureUrl(view),
      }));
    """)
    assert result["capable"] is True
    assert result["selection"] == "original"
    assert result["target"] == {
        "url": "/api/worlds/a/file/04_tectonics.png?world_revision=r",
        "scale": 1, "original": True}
    # The globe endpoint strips sheet furniture before texturing the sphere.
    assert result["globe"] == "/api/worlds/a/file/04_tectonics.png?world_revision=r&globe=1"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_auto_measures_a_sheet_against_its_own_width():
    result = _node("""
      const capability = {endpoint:'/api/worlds/a/scaled-map', view:'tectonics',
        supported_scales:[1,2,3,4], scale_basis_dimensions:{width:1760,height:946},
        simulation_dimensions:{width:360,height:180}};
      const base = {viewId:'tectonics', capability, originalScale:1,
        originalUrl:'/api/worlds/a/file/04_tectonics.png?world_revision=r',
        viewportWidth:1200, devicePixelRatio:2, currentScale:1,
        selection:'auto'};
      process.stdout.write(JSON.stringify({
        fit: workspace.detailTarget({...base, mapZoom:0.7}),
        zoomed: workspace.detailTarget({...base, mapZoom:2}),
        explicit: workspace.detailTarget({...base, selection:'3', mapZoom:1}),
      }));
    """)
    # 1200 px x 0.7 x 2 = 1680 < 1760: the saved sheet already covers it.
    assert result["fit"]["original"] is True
    # Against the 360-cell grid this would ask for 4x at any zoom.
    assert result["zoomed"] == {
        "url": "/api/worlds/a/scaled-map?world_revision=r&view=tectonics&scale=3",
        "scale": 3, "original": False}
    assert result["explicit"]["scale"] == 3


def test_best_quality_keeps_to_maps_drawn_from_the_grid():
    source = (ROOT / "web" / "map-catalog.js").read_text(encoding="utf-8")
    assert "capability?.mode !== 'sheet_redraw'" in source
    detail = (ROOT / "web" / "map-detail.js").read_text(encoding="utf-8")
    for reason in ("seasonal_fields_saved_coarse", "traced_rivers_not_saved",
                   "authored_picture", "required_saved_fields_missing"):
        assert f"{reason}:" in detail


# ---------------------------------------------------------------------------
# Styles redrawn from the saved world draw generation's main rivers
# ---------------------------------------------------------------------------

def _solved_hydrology():
    from dataclasses import replace

    from tests.test_hydrography import _island_grid
    from world.config import CONFIG
    from world.hydrology import Hydrology

    grid, elevation, land = _island_grid(96, 48)
    cfg = replace(CONFIG, width=grid.w, height=grid.h, erosion_passes=0,
                  river_threshold_km2=1.0, river_convergence_min=0.0)
    return Hydrology(grid, cfg, elevation, land,
                     np.full(elevation.shape, 1600.0),
                     np.full(elevation.shape, 12.0)).run()


def test_the_saved_graph_gives_back_the_traced_main_rivers_in_rank_order():
    from world.hydrology_export import build_hydrology_graph, saved_main_rivers

    hydro = _solved_hydrology()
    assert len(hydro.rivers) > 1
    graph = json.loads(json.dumps(build_hydrology_graph(hydro)))
    assert list(graph)[-1] == "main_rivers"
    rivers = saved_main_rivers("", graph)
    assert [river["mouth"] for river in rivers] == [
        int(river["mouth"]) for river in hydro.rivers]
    for saved, traced in zip(rivers, hydro.rivers):
        assert saved["path"].tolist() == np.asarray(traced["path"]).tolist()
        assert saved["drainage_km2"] == pytest.approx(
            traced["drainage_km2"], abs=1e-3)

    # A graph written before the ranking was kept still gives courses, not
    # an empty list the styles would fill with every river cell.
    del graph["main_rivers"]
    fallback = saved_main_rivers("", graph)
    assert {river["mouth"] for river in fallback} == {
        int(river["mouth"]) for river in hydro.rivers}


def test_a_redrawn_style_draws_the_main_rivers_as_lines(world):
    from world import styles
    from world.hydrology_export import saved_main_rivers

    with tempfile.TemporaryDirectory() as root:
        copy = Path(root) / "sheet_world"
        shutil.copytree(world, copy)
        land = _fields()["land"]
        row = H // 2
        columns = [col for col in range(W) if land[row, col]][:12]
        cells = [row * W + col for col in columns]
        (copy / "hydrology_graph.json").write_text(json.dumps({
            "river_reaches": [
                {"id": 0, "cells": cells[:7], "upstream_reaches": [],
                 "downstream_reach": 1, "length_km": 700.0},
                {"id": 1, "cells": cells[6:], "upstream_reaches": [0],
                 "downstream_reach": -1, "length_km": 500.0}],
            "main_rivers": [{"head": cells[0], "mouth": cells[-1],
                             "drainage_km2": 90000.0}],
        }), encoding="utf-8")
        rivers = saved_main_rivers(str(copy))
        assert [river["path"].tolist() for river in rivers] == [cells]
        with patch.object(styles._Sheet, "river_lines",
                          autospec=True, side_effect=lambda sheet, img, *a, **k:
                          (seen.append([r["path"].tolist() for r in
                                        sheet.hydro.rivers]), img)[1]) as lines:
            seen = []
            styles.draw_saved_derived_style(str(copy), "grimdark")
        assert lines.called and seen == [[cells]]


def test_generation_defers_styles_and_completed_styles_record_source_provenance():
    from world.styles import (mark_derived_style_current,
                              saved_derived_style_needs_refresh)

    source = (ROOT / "world" / "override.py").read_text(encoding="utf-8")
    assert 'stats["style_render"] = deferred_style_state(o)' in source
    assert "for skey, (sname, renderer) in STYLE_RENDERERS.items()" not in source
    with tempfile.TemporaryDirectory() as root:
        styles_dir = Path(root) / "styles"
        styles_dir.mkdir()
        Image.new("RGB", (4, 2)).save(styles_dir / "style_grimdark.png")
        assert saved_derived_style_needs_refresh(root, "grimdark")
        mark_derived_style_current(str(styles_dir), "grimdark")
        assert not saved_derived_style_needs_refresh(root, "grimdark")
