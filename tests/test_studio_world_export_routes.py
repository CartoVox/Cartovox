"""Phase 5.2 saved-world export route extraction."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from unittest.mock import patch

from studio_routes.parsers import FileResponse
from studio_routes.registry import route_inventory
from world.ui_text import Text, error_body
from studio_routes.world_exports import (
    WORLD_EXPORT_ROUTES, dispatch_world_export_route,
)


WORLD_ID = "world_exports"


def _world(root: Path) -> Path:
    world = root / WORLD_ID
    world.mkdir()
    return world


def _dispatch(root: Path, suffix: str, query=None):
    return dispatch_world_export_route(
        f"/api/worlds/{WORLD_ID}/{suffix}",
        query=query or {}, worlds_root=str(root))


def test_export_registry_is_unique_governed_and_matches_examples():
    patterns = [route.pattern for route in WORLD_EXPORT_ROUTES]
    # 14 before the bound PDF atlas added its file and its plan; 17 with KML,
    # 18 with the hexcrawl sheet, 19 with the offline interactive map, 20
    # with the MBTiles pyramid.
    # 21 with a campaign's player handout.
    # 21, then the GeoPackage and the textured glTF terrain; 24 with a
    # campaign's player vault; 25 with the reader's companion; 26 with a
    # campaign's player atlas; 27 with its token sheet; 29 with the layered
    # vector map as SVG and as PDF; 30 with the Lexicon as CSV or Markdown;
    # 31 with the greyscale heightmap.
    assert len(patterns) == len(set(patterns))
    assert '/api/worlds/{world_id}/export/foundry-module' in patterns
    inventory = {
        row["pattern"] for row in route_inventory() if row["method"] == "GET"
    }
    assert set(patterns) <= inventory
    for route in WORLD_EXPORT_ROUTES:
        path = route.pattern.replace("{world_id}", WORLD_ID)
        assert route.expression.fullmatch(path), route.pattern


def test_export_dispatch_validates_one_immediate_world_child(tmp_path):
    assert dispatch_world_export_route(
        "/api/not-an-export", query={}, worlds_root=str(tmp_path)) is None
    missing = dispatch_world_export_route(
        "/api/worlds/missing/export/svg", query={},
        worlds_root=str(tmp_path))
    assert missing.status == 404 and missing.body == error_body(Text("World not found"))
    traversal = dispatch_world_export_route(
        "/api/worlds/../export/svg", query={}, worlds_root=str(tmp_path))
    assert traversal.status == 400
    assert traversal.body == {"error": "Invalid world"}


def test_foundry_export_route_returns_unique_zip_and_useful_missing_source_error(tmp_path):
    world = _world(tmp_path)
    with patch('world.foundry_module.export', return_value=str(world / 'unique.zip')) as exporter:
        response = _dispatch(tmp_path, 'export/foundry-module')
    assert isinstance(response, FileResponse)
    assert response.download_name == f'{WORLD_ID}_foundry_module.zip'
    assert response.content_type == 'application/zip'
    exporter.assert_called_once_with(str(world))
    with patch('world.foundry_module.export', side_effect=FileNotFoundError('Saved town map missing')):
        missing = _dispatch(tmp_path, 'export/foundry-module')
    assert missing.status == 404 and 'Saved town map missing' in missing.body['error']
    from world.foundry_module import NotReady
    with patch('world.foundry_module.export', side_effect=NotReady('World is running')):
        busy = _dispatch(tmp_path, 'export/foundry-module')
    assert busy.status == 409 and busy.body['reason'] == 'foundry_not_ready'


def test_static_exports_keep_download_names_and_content_types(tmp_path):
    world = _world(tmp_path)
    fixtures = {
        "export/geojson": (
            "world_features.geojson", f"{WORLD_ID}_features.geojson",
            "application/geo+json"),
        "export/vector_zip": (
            "vectors_bundle.zip", f"{WORLD_ID}_vectors_bundle.zip",
            "application/zip"),
        "handbooks/zip": (
            "realm_handbooks.zip", f"{WORLD_ID}_realm_handbooks.zip",
            "application/zip"),
    }
    for suffix, (filename, download_name, content_type) in fixtures.items():
        (world / filename).write_bytes(b"fixture")
        response = _dispatch(tmp_path, suffix)
        assert isinstance(response, FileResponse)
        assert response.path == str(world / filename)
        assert response.download_name == download_name
        assert response.content_type == content_type

    (world / "world_features.geojson").unlink()
    missing = _dispatch(tmp_path, "export/geojson")
    assert missing.status == 404 and missing.body == {"error": "GeoJSON not found"}


def test_obsidian_vault_is_packed_from_the_codex_folder_as_it_is_now(tmp_path):
    world = _world(tmp_path)
    missing = _dispatch(tmp_path, "codex/zip")
    assert missing.status == 404
    (world / "codex" / "_generated").mkdir(parents=True)
    (world / "codex" / "_generated" / "Realm.md").write_text("# Realm", encoding="utf-8")
    (world / "codex_vault.zip").write_bytes(b"a stale copy from an older build")
    first = _dispatch(tmp_path, "codex/zip")
    assert isinstance(first, FileResponse)
    assert first.download_name == f"{WORLD_ID}_obsidian_vault.zip"
    assert first.content_type == "application/zip"
    assert first.path == str(world / ".export-cache" / "obsidian_vault.zip")
    with zipfile.ZipFile(first.path) as archive:
        # The pages, then the export record the vault sync reads back to
        # tell the author's edits from CartoVox's (world/vault_sync.py).
        assert archive.namelist() == [
            "Compendium/_generated/Realm.md", "Compendium/.cartovox/vault-export.json"]
    # A note written after the build is in the next download.
    (world / "codex" / "My notes.md").write_text("mine", encoding="utf-8")
    second = _dispatch(tmp_path, "codex/zip")
    with zipfile.ZipFile(second.path) as archive:
        assert archive.read("Compendium/My notes.md") == b"mine"


def test_projection_export_preserves_source_selection_and_legacy_alias(tmp_path):
    world = _world(tmp_path)
    source = world / "projection_sources" / "01_relief.png"
    source.parent.mkdir()
    source.write_bytes(b"png")

    with patch("world.projection.export_projection_image") as export:
        response = _dispatch(tmp_path, "export/mercator")
    assert isinstance(response, FileResponse)
    assert response.download_name == f"{WORLD_ID}_01_relief_mercator.png"
    export.assert_called_once_with(
        str(source), response.path, projection="mercator")

    unsupported = _dispatch(
        tmp_path, "export/projection",
        {"projection": ["mercator"], "source": ["unknown"]})
    assert unsupported.status == 400
    assert unsupported.body == {
        "error": "Unsupported Web Mercator (spherical) source"}

    invalid = _dispatch(
        tmp_path, "export/projection", {"projection": ["impossible"]})
    assert invalid.status == 400
    assert invalid.body == {
        "error": "Projection must be Stretched (equirectangular), Mercator, Equal Earth, "
                 "Mollweide, Robinson, Orthographic, Winkel tripel, Sinusoidal, Interrupted Goode "
                 "homolosine, the Gott double-sided disk, the Cahill or "
                 "Waterman butterfly, or the polyhedral icosahedron",
    }


def test_the_stretched_sheet_is_a_picture_export_of_its_own(tmp_path):
    """A tester in the Stretched projection "didn't [see] any save option,
    rather gave all other projection choice and not the current projection"."""
    world = _world(tmp_path)
    source = world / "projection_sources" / "01_relief.png"
    source.parent.mkdir()
    from PIL import Image
    Image.new("RGB", (40, 20), (12, 80, 140)).save(source)

    for name in ("equirectangular", "stretched"):
        response = _dispatch(tmp_path, "export/projection",
                             {"projection": [name], "source": ["relief"]})
        assert isinstance(response, FileResponse), response
        assert response.download_name == f"{WORLD_ID}_01_relief_stretched.png"
        with Image.open(response.path) as exported:
            # The sheet itself: nothing warped, nothing framed, nothing lost.
            assert exported.size == (40, 20)
            assert exported.info["Projection"] == "Stretched (equirectangular)"
            assert exported.convert("RGB").getpixel((0, 0)) == (12, 80, 140)


def test_svg_export_can_refresh_legacy_vectors(tmp_path):
    world = _world(tmp_path)
    rebuilt = world / "vectors" / "world_map.svg"
    rebuilt.parent.mkdir()
    rebuilt.write_text("<svg/>", encoding="utf-8")
    with (
        patch("world.upsample.svg_needs_rebuild", return_value=True),
        patch("world.upsample.render_saved_svg", return_value=str(rebuilt)),
    ):
        response = _dispatch(tmp_path, "export/svg")
    assert isinstance(response, FileResponse)
    assert response.path == str(rebuilt)
    assert response.download_name == f"{WORLD_ID}_world_map.svg"
    assert response.content_type == "image/svg+xml"


def test_svg_export_keeps_its_filename_with_custom_map_names(tmp_path):
    from studio_routes.parsers import BinaryResponse
    from world.presentation import save_presentation

    world = _world(tmp_path)
    drawing = world / "vectors" / "world_map.svg"
    drawing.parent.mkdir()
    drawing.write_text('<svg xmlns="http://www.w3.org/2000/svg"></svg>', encoding="utf-8")
    save_presentation(str(world), {"map_names": {"scale": 150}})
    with patch("world.upsample.svg_needs_rebuild", return_value=False):
        response = _dispatch(tmp_path, "export/svg")
    assert isinstance(response, BinaryResponse)
    assert response.download_name == f"{WORLD_ID}_world_map.svg"
    assert response.content_type == "image/svg+xml"


def test_svg_export_says_why_a_missing_map_could_not_be_redrawn(tmp_path):
    _world(tmp_path)
    with patch("world.upsample.render_saved_svg",
               side_effect=FileNotFoundError("world_data.npz is missing")):
        missing = _dispatch(tmp_path, "export/svg")
    assert missing.status == 404
    assert "could not be redrawn" in missing.body["error"]
    assert "world_data.npz is missing" in missing.body["error"]

    with patch("world.upsample.render_saved_svg",
               side_effect=ValueError("archive member elevation is truncated")):
        broken = _dispatch(tmp_path, "export/svg")
    assert broken.status == 500
    assert "truncated" in broken.body["error"]


def test_svg_export_falls_back_to_the_older_drawing_of_the_same_world(tmp_path):
    world = _world(tmp_path)
    older = world / "vectors" / "world_map.svg"
    older.parent.mkdir()
    older.write_text("<svg>" + "<rect/>" * 20 + "</svg>", encoding="utf-8")
    with patch("world.upsample.render_saved_svg",
               side_effect=ValueError("archive member elevation is truncated")):
        response = _dispatch(tmp_path, "export/svg")
    assert isinstance(response, FileResponse)
    assert response.path == str(older)


def test_vector_map_routes_pass_the_choices_and_name_the_file(tmp_path):
    world = _world(tmp_path)
    target = world / "exports" / "vector_map.pdf"
    target.parent.mkdir()
    target.write_bytes(b"%PDF-")
    seen = {}

    def fake(world_dir, **options):
        seen.update(options)
        return {"path": str(target), "content_type": "application/pdf",
                "edges": options["edges"] or "margins", "colour": options["colour"] or "srgb"}

    with patch("world.vector_map.export_vector_map", side_effect=fake):
        response = _dispatch(tmp_path, "export/vector-map/pdf", query={
            "projection": ["robinson"], "land": ["biomes"], "size": ["a2"],
            "layers": ["land,labels,winds"], "centre_lon": ["30"],
            "wind_season": ["midsummer"], "graticule_step": ["1"], "edges": ["bleed"],
            "realm_palette": ["heraldic"], "lang": ["fr"]})
    assert isinstance(response, FileResponse)
    # A print-ready sheet is told apart by name, as the atlas's is.
    assert response.download_name == f"{WORLD_ID}_vector_map-print.pdf"
    assert response.content_type == "application/pdf"
    assert seen == {"fmt": "pdf", "projection": "robinson", "centre_lon": "30",
                    "land": "biomes", "layers": "land,labels,winds", "size": "a2",
                    "wind_season": "midsummer",
                    # The grid's step joined the choices in 6622388b5.
                    "graticule_step": "1", "edges": "bleed",
                    # The realm palette joined them in d0a312064.
                    "realm_palette": "heraldic",
                    # An exact poster's sides and the print colour, in 1.1.3.
                    "page_width": None, "page_height": None, "page_unit": None,
                    "colour": None,
                    # The wall map's look (DM2), in 1.1.3.
                    "style": None, "lang": "fr"}
    # An exact custom poster in print colour is named as the atlas's CMYK is.
    seen.clear()
    with patch("world.vector_map.export_vector_map", side_effect=fake), \
            patch("world.pdf_cmyk.available", return_value=True):
        response = _dispatch(tmp_path, "export/vector-map/pdf", query={
            "size": ["custom"], "page_width": ["20"], "page_height": ["30"],
            "page_unit": ["in"], "colour": ["cmyk"]})
    assert response.download_name == f"{WORLD_ID}_vector_map-cmyk.pdf"
    assert (seen["size"], seen["page_width"], seen["page_height"], seen["page_unit"],
            seen["colour"]) == ("custom", "20", "30", "in", "cmyk")
    # Without the colour profile, CMYK is refused in words, as the atlas refuses it.
    with patch("world.pdf_cmyk.available", return_value=False):
        refused = _dispatch(tmp_path, "export/vector-map/pdf", query={"colour": ["cmyk"]})
    assert refused.status == 409 and refused.body["reason"] == "cmyk_unavailable"


def test_a_flat_worlds_heightmap_gives_its_kilometres_not_a_globes_projection(tmp_path):
    import numpy as np
    from PIL import Image
    world = _world(tmp_path)
    np.savez(world / "world_data.npz", elevation=np.linspace(-4000.0, 3000.0, 12 * 24).reshape(12, 24))
    for edge, projection, words in (("sea", "flat_sheet", "A flat world's sheet"),
                                    ("ring", "ring_sheet", "Unrolled ring floor")):
        (world / "world_config.json").write_text(json.dumps({
            "world_shape": "flat", "flat_edge": edge, "flat_width_km": 6000.0, "flat_height_km": 3000.0}))
        with Image.open(_dispatch(tmp_path, "export/heightmap", query={"bits": ["16"]}).path) as image:
            scale, said = json.loads(image.text["cartovox:heightmap"]), image.text["Description"]
        assert (scale["projection"], scale["width_km"], scale["height_km"]) == (projection, 6000.0, 3000.0)
        assert words in said and "24 x 12, 6000 x 3000 km." in said and "quirectangular" not in said


def test_heightmap_route_writes_a_16_bit_png_with_its_scale(tmp_path):
    import numpy as np
    from PIL import Image
    world = _world(tmp_path)
    elevation = np.linspace(-4000.0, 3000.0, 12 * 24, dtype=np.float32).reshape(12, 24)
    np.savez(world / "world_data.npz", elevation=elevation)
    response = _dispatch(tmp_path, "export/heightmap", query={"bits": ["16"]})
    assert isinstance(response, FileResponse)
    assert response.download_name == f"{WORLD_ID}_heightmap_16bit.png"
    assert response.content_type == "image/png"
    with Image.open(response.path) as image:
        assert image.mode in ("I;16", "I;16B", "I")
        assert image.size == (24, 12)
        scale = json.loads(image.text["cartovox:heightmap"])
        levels = np.asarray(image)
    assert scale["bits"] == 16 and scale["low_m"] == -4000.0 and scale["high_m"] == 3000.0
    back = scale["low_m"] + levels.astype(np.float64) * scale["metres_per_step"]
    assert np.abs(back - elevation).max() <= scale["metres_per_step"]
    assert levels.min() == 0 and levels.max() == 65535
    eight = _dispatch(tmp_path, "export/heightmap", query={"bits": ["8"]})
    with Image.open(eight.path) as image:
        assert image.mode == "L"
        assert json.loads(image.text["cartovox:heightmap"])["sea_level_grey"] == round(4000 / 7000 * 255)
    refused = _dispatch(tmp_path, "export/heightmap", query={"bits": ["12"]})
    assert refused.status == 400
    empty = tmp_path / "other"
    empty.mkdir()
    missing = dispatch_world_export_route("/api/worlds/other/export/heightmap", query={},
                                          worlds_root=str(tmp_path))
    assert missing.status == 404


def test_vector_map_route_says_why_a_choice_is_refused(tmp_path):
    _world(tmp_path)
    refused = _dispatch(tmp_path, "export/vector-map/svg", query={"land": ["texture"]})
    assert refused.status == 400
    assert "elevation bands" in refused.body["error"]
    missing = _dispatch(tmp_path, "export/vector-map/svg")
    assert missing.status == 404 and "world_data.npz" in missing.body["error"]
    assert _dispatch(tmp_path, "export/vector-map/png") is None


def test_project_backup_requires_a_committed_revision(tmp_path):
    world = _world(tmp_path)
    manifest = {
        "project_status": "completed", "active_revision": None,
    }
    (world / "world.json").write_text(json.dumps(manifest), encoding="utf-8")
    refused = _dispatch(tmp_path, "export/project_backup")
    assert refused.status == 409
    assert refused.body == error_body(Text("Only a committed world can be backed up"))

    manifest["active_revision"] = "revision_1"
    (world / "world.json").write_text(json.dumps(manifest), encoding="utf-8")
    archive = world / "project.atlas"
    with patch(
            "world.project_backup.export_project_backup",
            return_value=str(archive)) as export:
        response = _dispatch(tmp_path, "export/project_backup")
    export.assert_called_once_with(str(world), include_cache=False)
    assert isinstance(response, FileResponse)
    assert response.download_name == f"{WORLD_ID}_project.cartovox"
    assert response.content_type == "application/zip"


def test_generated_scientific_and_writing_exports_keep_contracts(tmp_path):
    world = _world(tmp_path)
    generated = world / "generated.zip"
    with patch(
            "world.scientific_export.export_scientific_bundle",
            return_value=str(generated)) as export:
        response = _dispatch(tmp_path, "export/scientific_zip")
    export.assert_called_once_with(str(world))
    assert response.download_name == f"{WORLD_ID}_scientific_data.zip"

    for target in ("scrivener", "ellipsus"):
        with patch(
                "world.writing_interchange.export_writing_bundle",
                return_value=str(generated)) as export:
            response = _dispatch(tmp_path, f"export/{target}")
        export.assert_called_once_with(str(world), target)
        assert response.download_name == f"{WORLD_ID}_{target}_transfer.zip"
        assert response.content_type == "application/zip"

    with patch(
            "world.scientific_export.export_scientific_bundle",
            side_effect=FileNotFoundError("fields missing")):
        missing = _dispatch(tmp_path, "export/scientific_zip")
    assert missing.status == 404 and missing.body == {"error": "fields missing"}


def test_the_interactive_map_is_a_download_named_for_the_world(tmp_path):
    world = _world(tmp_path)
    with patch("world.interactive_map.build", return_value={"html": "<!doctype html>"}) as build:
        response = _dispatch(tmp_path, "export/interactive", {"source": ["biomes"]})
    build.assert_called_once_with(str(world), "biomes")
    assert isinstance(response, FileResponse)
    assert response.download_name == f"{WORLD_ID}_interactive_map.html"
    assert response.path == str(world / "exports" / "interactive-map-biomes.html")
    with patch("world.interactive_map.build", side_effect=FileNotFoundError("no sheet")):
        missing = _dispatch(tmp_path, "export/interactive")
    assert missing.status == 404


def test_map_tiles_are_a_download_named_for_the_world_and_sheet(tmp_path):
    world = _world(tmp_path)
    with patch("world.mbtiles.build") as build:
        response = _dispatch(tmp_path, "export/mbtiles", {"source": ["biomes"]})
    target = str(world / "exports" / "biomes.mbtiles")
    assert build.call_args.args[:3] == (str(world), target, "biomes")
    assert isinstance(response, FileResponse)
    assert response.download_name == f"{WORLD_ID}_biomes.mbtiles"
    assert response.path == target


def test_free_reader_download_is_standalone_and_rejects_redirected_export_folder(tmp_path):
    world = _world(tmp_path)
    response = _dispatch(tmp_path, 'export/free-reader')
    assert isinstance(response, FileResponse) and response.download_name == 'CartoVox-Reader.html'
    assert "connect-src 'none'" in Path(response.path).read_text()
    outside = tmp_path / 'outside'; outside.mkdir()
    import shutil
    shutil.rmtree(world / 'exports')
    (world / 'exports').symlink_to(outside, target_is_directory=True)
    refused = _dispatch(tmp_path, 'export/free-reader')
    assert refused.status == 400 and list(outside.iterdir()) == []


def test_geojson_download_filters_mixed_geometries_without_changing_the_source(tmp_path):
    import json
    from studio_routes.world_exports import get_geojson
    properties = [{"type": "Land"}, {"type": "River Reach"}, {"kind": "river"},
                  {"type": "Road"}, {"kind": "place"}]
    source = {"type": "FeatureCollection", "name": "My map", "features": [
        {"type": "Feature", "properties": props, "geometry": None} for props in properties]}
    path = tmp_path / "world_features.geojson"
    path.write_text(json.dumps(source))
    for choice, indices in (("rivers", [1, 2]), ("outline", [0]), ("all", list(range(5)))):
        result = get_geojson("example", str(tmp_path), {"features": [choice]}, {})
        assert json.loads(Path(result.path).read_text()) == {
            **source, "features": [source["features"][index] for index in indices]}
    assert get_geojson("map", str(tmp_path), {"features": ["unknown"]}, {}).status == 400
    assert json.loads(path.read_text()) == source
