"""Saved sailing evidence, page delivery and refresh behavior."""
import json
import shutil
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from world import sailing_chart, sheet_density
from world.map_catalog import build_map_catalog


def fields(shape=(36, 72), wind_shape=(18, 36)):
    land = np.zeros(shape, bool)
    land[8:26, 20:29] = True
    land[10:30, 43:53] = True
    lake = np.zeros(shape, bool)
    lake[13:16, 23:26] = True
    values = dict(elevation=np.where(land, 200., -1000.), land=land, lake=lake,
                  current_u=np.ones(shape), current_v=np.zeros(shape),
                  seasonal_frame_version=np.array(2))
    for index, season in enumerate(sailing_chart.SEASONS):
        values[f"season_{season}_wind_u"] = np.full(wind_shape, (8., -8., 4., -4.)[index])
        values[f"season_{season}_wind_v"] = np.full(wind_shape, (2., -2., -3., 3.)[index])
    return values


@pytest.fixture
def world(tmp_path):
    np.savez_compressed(tmp_path / "world_data.npz", **fields())
    (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": 6371.}))
    (tmp_path / "world_summary.json").write_text(json.dumps({"names": {
        "waters": {"W1": "Author's Narrows"}, "water_sites": [
            {"kind": "strait", "name": "Old name", "row": 19, "col": 35},
            {"kind": "bay", "name": "A bay", "row": 20, "col": 10}]}}))
    (tmp_path / "atlas_source.json").write_text(json.dumps({"settlement": {
        "sea_lanes": [[[19, 28], [19, 35], [19, 43]], [[5, 70], [5, 71], [5, 0], [5, 1]]],
        "sea_lane_drawn": ["author-lane", None], "sea_lane_names": ["Kept lane", None]}}))
    return tmp_path


def test_catalog_offers_lazy_sheet_and_truthful_evidence(world):
    chart = next(row for row in build_map_catalog("test", str(world))["views"] if row["id"] == "sailing_chart")
    assert chart["available"]
    assert "scaled-map?view=sailing_chart&scale=1" in chart["url"]
    assert chart["original_url"] == chart["url"]
    assert chart["layout"] == "seasonal-panel"
    assert not chart["inspectable"]
    assert chart["resolution"]["mode"] == "sheet_redraw"
    assert chart["resolution"]["scale_basis_dimensions"] == {"width": 1760, "height": 1320}
    assert chart["contract"]["visual_encoding"]["legend"]["mode"] == "embedded"
    assert "authored_override" in chart["contract"]["evidence"]["included_classes"]
    assert chart["contract"]["cache"]["key"]["function"] == "world.sheet_density.cache_key"
    assert "transport_source.json" in chart["contract"]["source"]["artifacts"]
    assert "not knots" in chart["contract"]["evidence"]["known_limitations"][0]


def test_a_world_without_open_sea_does_not_offer_blank_sailing_panels(tmp_path):
    values = fields()
    values["land"] = np.ones_like(values["land"])
    np.savez_compressed(tmp_path / "world_data.npz", **values)
    chart = next(row for row in build_map_catalog("test", str(tmp_path))["views"] if row["id"] == "sailing_chart")
    assert not chart["available"] and "url" not in chart
    assert chart["source_issue"] == sailing_chart.NO_SEA
    # Lakes alone are not a sea either.
    values["land"] = ~values["lake"]
    np.savez_compressed(tmp_path / "world_data.npz", **values)
    assert sailing_chart.source_issue(str(tmp_path)) == sailing_chart.NO_SEA


@pytest.mark.skipif(not shutil.which("node"), reason="node is required for map actions")
def test_catalog_original_open_and_download_actions_use_the_live_sheet_route(world):
    from tests.test_map_detail_module import _run
    # A stale placeholder cannot replace the freshly composed Original.
    Image.new("RGB", (2, 2)).save(world / "__sailing_chart.png")
    chart = next(row for row in build_map_catalog("test", str(world))["views"] if row["id"] == "sailing_chart")
    result = _run("""
      const view=""" + json.dumps(chart) + """;
      const actions=[];
      const controller=mapDetail.create({document,body:document.body,state:{},elements,Image,
        storage:{},setMapActionLink:(link,href,name)=>actions.push([link.id,href,name||null])});
      controller.updateDrawingActions(view,{url:view.url,scale:1});
      process.stdout.write(JSON.stringify(actions));
    """)
    assert result == [["open", chart["url"], None], ["download", chart["url"], "sailing_directions.png"]]


def test_sources_preserve_authored_names_lanes_and_reject_different_grid(world):
    before = (world / "atlas_source.json").read_bytes()
    lanes, straits, recorded, named = sailing_chart.saved_context(str(world), (36, 72))
    assert recorded and named and len(lanes) == 2
    assert straits == [("Author's Narrows", -2.5, -7.5)]
    assert (world / "atlas_source.json").read_bytes() == before
    source = json.loads(before)
    source["grid"] = {"width": 80, "height": 40}
    (world / "atlas_source.json").write_text(json.dumps(source))
    with pytest.raises(ValueError, match="different world grid"):
        sailing_chart.saved_context(str(world), (36, 72))


def test_winds_keep_their_samples_and_legacy_cropped_extent():
    values = fields((37, 73))
    x, y = sailing_chart.wind_coordinates(values, (37, 73))
    assert x[-1] == pytest.approx(175.)
    values["seasonal_frame_version"] = np.array(1)
    x, y = sailing_chart.wind_coordinates(values, (37, 73))
    assert x[0] == pytest.approx(-180 + 360 / 73)
    assert x[-1] == pytest.approx(-180 + 71 * 360 / 73)
    assert y[-1] == pytest.approx(90 - 35 * 180 / 37)


def test_vector_arrows_exclude_lakes_and_land_without_averaging_directions():
    ocean = np.array([[True, False, True], [False, True, False]])
    u = np.array([[8., -8., 3.], [0., -3., 0.]])
    v = np.zeros_like(u)
    x, y, sampled_u, sampled_v = sailing_chart.vector_samples(u, v, np.array([-120, 0, 120]), np.array([45, -45]), ocean)
    np.testing.assert_array_equal(sampled_u, [8., 3., -3.])
    np.testing.assert_array_equal(sampled_v, 0)
    np.testing.assert_array_equal(x, [-120, 120, 0])


@pytest.mark.parametrize("problem", ["missing", "nan", "shape"])
def test_incomplete_or_invalid_winds_are_unavailable_without_annual_fallback(world, problem):
    values = fields()
    if problem == "missing":
        del values["season_spring_wind_u"]
    elif problem == "nan":
        values["season_spring_wind_u"][0, 0] = np.nan
    else:
        values["season_spring_wind_u"] = np.zeros((2, 3))
    np.savez_compressed(world / "world_data.npz", **values)
    chart = next(row for row in build_map_catalog("test", str(world))["views"] if row["id"] == "sailing_chart")
    assert not chart["available"] and chart["source_issue"]
    with pytest.raises((ValueError, FileNotFoundError)):
        sheet_density.render_sheet(str(world), "sailing_chart", 1)


def test_render_cache_refreshes_names_lanes_and_seasons_and_preserves_sources(world):
    source = (world / "atlas_source.json").read_bytes()
    path = sheet_density.render_sheet(str(world), "sailing_chart", 1)
    with Image.open(path) as image:
        assert image.size == (1760, 1320)
        assert json.loads(image.info["Comment"])["simulation_resolution_unchanged"]
    assert sheet_density.is_cache_filename(Path(path).name)
    assert any(row["scale"] == 1 and row["view"] == "sailing_chart" for row in sheet_density.cache_records(str(world)))
    old_key = sheet_density.cache_key(str(world), "sailing_chart", 1)
    summary = json.loads((world / "world_summary.json").read_text())
    summary["names"]["waters"]["W1"] = "New Author Narrows"
    (world / "world_summary.json").write_text(json.dumps(summary))
    assert sheet_density.cache_key(str(world), "sailing_chart", 1) != old_key
    before = Path(path).read_bytes()
    assert sheet_density.render_sheet(str(world), "sailing_chart", 1) == path
    assert Path(path).read_bytes() != before
    assert (world / "atlas_source.json").read_bytes() == source
    old_key = sheet_density.cache_key(str(world), "sailing_chart", 1)
    (world / "atlas_source.json").write_text(json.dumps({"settlement": {"sea_lanes": []}}))
    assert sheet_density.cache_key(str(world), "sailing_chart", 1) != old_key
    values = fields(); values["season_spring_wind_u"] *= -1
    old_key = sheet_density.cache_key(str(world), "sailing_chart", 1)
    np.savez_compressed(world / "world_data.npz", **values)
    assert sheet_density.cache_key(str(world), "sailing_chart", 1) != old_key


def test_missing_route_and_name_records_are_reported_without_fabrication(world):
    (world / "atlas_source.json").unlink()
    (world / "world_summary.json").unlink()
    assert sailing_chart.saved_context(str(world), (36, 72)) == ([], [], False, False)
    assert sailing_chart.source_issue(str(world)) is None


def test_modern_transport_records_take_precedence_over_old_atlas(world):
    source = {"schema_version": 1, "grid": {"width": 72, "height": 36, "radius_km": 6371.},
              "names": {"cities": {}}, "settlement": {"sea_lanes": [[[5, 2], [5, 3]]],
                  "sea_lane_drawn": ["new-author-lane"], "sea_lane_names": ["New lane"]}}
    (world / "transport_source.json").write_text(json.dumps(source))
    lanes, *_ = sailing_chart.saved_context(str(world), (36, 72))
    assert len(lanes) == 1
    np.testing.assert_array_equal(lanes[0], [[5, 2], [5, 3]])


def test_sheet_route_keeps_the_four_panel_page_unwarped(world):
    from studio_routes.world_map_reads import get_scaled_map
    from studio_routes.parsers import FileResponse
    response = get_scaled_map("test", str(world), {"view": ["sailing_chart"], "scale": ["1"],
                                                   "projection": ["mollweide"], "centre_lon": ["90"]}, {})
    assert isinstance(response, FileResponse)
    assert Path(response.path).name == "__sheet_sailing_chart@1x.png"
    assert response.etag == sheet_density.etag(str(world), "sailing_chart", 1)


def test_http_download_serves_the_lazy_chart_with_its_cache_validator(world):
    from tests.test_scaled_map_api import _handler
    from unittest.mock import patch
    import studio
    handler = _handler(f"/api/worlds/{world.name}/scaled-map?view=sailing_chart&scale=1")
    with patch("world.paths.worlds_root", lambda: world.parent), patch.object(
            studio.StudioHandler, "_trusted_host", return_value=True):
        handler.do_GET()
    path, _, options = handler.file_responses[-1]
    assert Path(path).is_file()
    assert options["content_type"] == "image/png"
    assert options["etag"] == sheet_density.etag(str(world), "sailing_chart", 1)


def test_summary_bookkeeping_and_formatting_do_not_invalidate_the_chart(world):
    before = sheet_density.cache_key(str(world), "sailing_chart", 1)
    summary = json.loads((world / "world_summary.json").read_text())
    summary["atlas_plates"] = [{"kind": "world", "width_px": 3600}]
    (world / "world_summary.json").write_text(json.dumps(summary, indent=4))
    assert sheet_density.cache_key(str(world), "sailing_chart", 1) == before


@pytest.mark.parametrize("file,value", [
    ("atlas_source.json", {"grid": [1]}),
    ("atlas_source.json", {"settlement": [1]}),
    ("atlas_source.json", {"settlement": {"sea_lanes": {"a": []}}}),
    ("world_summary.json", {"names": {"waters": [1], "water_sites": [{"kind": "strait"}]}}),
    ("world_summary.json", {"names": {"water_sites": {"a": {}}}}),
])
def test_malformed_optional_records_leave_the_chart_unavailable_and_return_422(world, file, value):
    from studio_routes.world_map_reads import get_scaled_map
    from studio_routes.parsers import JsonResponse
    (world / file).write_text(json.dumps(value))
    chart = next(row for row in build_map_catalog("test", str(world))["views"] if row["id"] == "sailing_chart")
    assert not chart["available"] and chart["source_issue"]
    response = get_scaled_map("test", str(world), {"view": ["sailing_chart"], "scale": ["1"]}, {})
    assert isinstance(response, JsonResponse) and response.status == 422


def test_a_denser_chart_changes_drawing_density_only(world):
    original = (world / "world_data.npz").read_bytes()
    path = sheet_density.render_sheet(str(world), "sailing_chart", 2)
    with Image.open(path) as image:
        assert image.size == (3520, 2640)
    assert (world / "world_data.npz").read_bytes() == original
