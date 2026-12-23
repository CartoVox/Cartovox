"""Every download is named with the extension its content needs.

A tester's downloads arrived with no extension (Delta V12). The rule lives
in world/download_names.py, the server applies it to every
Content-Disposition, web/shared-helpers.js applies the same table to every
name the page gives, and desktop/downloads.py to every save dialog.
"""
import ast
import json
from pathlib import Path
import re

import pytest

import studio
from node_helpers import WEB, run_commonjs
from world.download_names import (
    FILE_TYPES, KNOWN_EXTENSIONS, content_type_for, download_name, extension_for,
    name_extension,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("name, content_type, expected", [
    # A name without an extension gets its content type's.
    ("Ashen Reach - Relief", "image/png", "Ashen Reach - Relief.png"),
    ("heightmap", "image/png", "heightmap.png"),
    ("rebuild map", "application/zip", "rebuild map.zip"),
    ("Ashen Reach", "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
     "Ashen Reach.docx"),
    # What only looks like an extension is not one.
    ("Map v1.5", "image/png", "Map v1.5.png"),
    ("Relief - Mercator - 40.5° E", "image/png", "Relief - Mercator - 40.5° E.png"),
    ("Mr. Smith", "text/markdown", "Mr. Smith.md"),
    # Parameters, case and other spellings of a type.
    ("plates", "Image/PNG; charset=binary", "plates.png"),
    ("archive", "application/x-zip-compressed", "archive.zip"),
    ("photo", "image/jpg", "photo.jpg"),
    # A known extension is kept, whatever the type says: the author's own
    # .jpg, and the app's own kinds.
    ("map.jpg", "image/png", "map.jpg"),
    ("Map.PNG", "image/png", "Map.PNG"),
    ("ashen_project.cartovox", "application/zip", "ashen_project.cartovox"),
    ("scene.atlas-scene", "application/zip", "scene.atlas-scene"),
    ("ashen_rebuild-map.npz", "application/octet-stream", "ashen_rebuild-map.npz"),
    # A Universal VTT map is JSON, sent as such, under its own extension.
    ("Harbour.dd2vtt", "application/json", "Harbour.dd2vtt"),
    ("ashen.atlas-collection.zip", "application/zip", "ashen.atlas-collection.zip"),
    # A style pack keeps its own extension, not "Vellmora.cvxstyle.zip".
    ("Vellmora.cvxstyle", "application/zip", "Vellmora.cvxstyle"),
    # A type that says nothing leaves the name as it is.
    ("notes", "application/octet-stream", "notes"),
    ("notes", "", "notes"),
    # Made safe for every desktop.
    ("folder/sub\\a:b?.zip", "application/zip", "a-b-.zip"),
    ("con", "text/csv", "con_.csv"),
    ("map.", "image/png", "map.png"),
    ("\x00\x1f", "application/pdf", "download.pdf"),
    ("", "image/png", "download.png"),
])
def test_download_name_gives_the_content_types_extension_when_the_name_has_none(
        name, content_type, expected):
    assert download_name(name, content_type) == expected


def test_a_long_name_keeps_its_extension():
    named = download_name("Ashen Reach " * 40, "image/png")
    assert len(named) <= 180 and named.endswith(".png")


def test_every_content_type_has_one_extension_it_gives():
    for extension, kind in FILE_TYPES:
        assert name_extension(f"x.{extension}") == extension
        if kind:
            assert content_type_for(f"x.{extension}") == kind
            assert extension_for(kind) in KNOWN_EXTENSIONS
    assert extension_for("application/octet-stream") is None
    assert extension_for(None) is None


def test_the_page_uses_the_same_table_and_rule_as_the_server():
    cases = [
        ["Ashen Reach - Relief", "image/png"], ["map.jpg", "image/png"],
        ["Map v1.5", "image/png"], ["40.5° E", "image/png"], ["archive", "application/x-zip-compressed"],
        ["scene.atlas-scene", "application/zip"], ["Lantern Ruin.cvxshare", "application/zip"], ["notes", "application/octet-stream"],
        ["Ashen", "text/markdown; charset=utf-8"], ["", "application/pdf"], ["map.", "image/png"],
        ["journey", "application/gpx+xml"], ["Ashen", "model/obj"],
    ]
    result = run_commonjs(WEB / "shared-helpers.js", f"""
      const cases = {json.dumps(cases)};
      return {{table: api.FILE_TYPES, names: cases.map(([name, type]) => api.downloadName(name, type))}};
    """)
    assert [tuple(row) for row in result["table"]] == list(FILE_TYPES)
    assert result["names"] == [download_name(name, kind) for name, kind in cases]


def test_save_blob_names_a_blob_by_its_type():
    result = run_commonjs(WEB / "shared-helpers.js", """
      const links = [];
      const doc = {createElement: () => { const link = {click() {}}; links.push(link); return link; }};
      const urls = {createObjectURL: () => 'blob:x', revokeObjectURL() {}};
      api.saveBlob(new Blob(['x'], {type: 'image/png'}), 'Ashen Reach - Relief', {document: doc, URL: urls, attach: false});
      api.saveBlob(new Blob(['x'], {type: 'image/png'}), 'map.jpg', {document: doc, URL: urls, attach: false});
      return links.map(link => link.download);
    """)
    assert result == ["Ashen Reach - Relief.png", "map.jpg"]


# ---- the server ------------------------------------------------------------

class _Recorder(studio.StudioHandler):
    """A handler with no socket: records what _send_file would send."""

    def __init__(self):  # noqa: D401 - deliberately skips the socket setup
        import io
        self.sent = {}
        self.wfile = io.BytesIO()
        self.headers = {}

    def send_response(self, code, message=None):
        self.sent["status"] = code

    def send_header(self, key, value):
        self.sent[key] = value

    def end_headers(self):
        pass


def _disposition(tmp_path, stored, download, content_type=None):
    path = tmp_path / stored
    path.write_bytes(b"bytes")
    handler = _Recorder()
    handler._send_file(str(path), download_name=download, content_type=content_type)
    fallback, extended = handler.sent["Content-Disposition"].split("; filename*=", 1)
    return (handler.sent["Content-Type"], fallback.removeprefix('attachment; filename="')[:-1],
            studio.urllib.parse.unquote(extended.removeprefix("UTF-8''")))


@pytest.mark.parametrize("stored, download, content_type, expected", [
    ("relief.png", "Ashen Reach - Relief", None, ("image/png", "Ashen Reach - Relief.png")),
    ("render.zip", "ashen_render", None, ("application/zip", "ashen_render.zip")),
    ("book.docx", "Ashen", "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
     (None, "Ashen.docx")),
    ("map.svg", "ashen_world_map.svg", "image/svg+xml", ("image/svg+xml", "ashen_world_map.svg")),
    ("data.bin", "ashen_rebuild-map.npz", "application/octet-stream", (None, "ashen_rebuild-map.npz")),
])
def test_every_attachment_the_server_sends_ends_in_its_extension(tmp_path, stored, download,
                                                                 content_type, expected):
    sent_type, fallback, name = _disposition(tmp_path, stored, download, content_type)
    assert name == expected[1] and fallback == expected[1]
    if expected[0]:
        assert sent_type == expected[0]


def test_a_name_without_ascii_letters_keeps_its_extension_in_the_fallback(tmp_path):
    _type, fallback, name = _disposition(tmp_path, "atlas.pdf", "Ангмар", "application/pdf")
    assert name == "Ангмар.pdf"
    assert fallback == "download.pdf"


def test_download_formats_are_named_by_the_apps_table_not_the_platforms(monkeypatch):
    # Python's mimetypes reads the Windows registry, which can call a zip
    # application/x-zip-compressed or know nothing of .gpkg.
    monkeypatch.setattr(studio.mimetypes, "guess_type", lambda path: ("application/x-registry", None))
    assert studio.static_content_type("a/render.zip") == "application/zip"
    assert studio.static_content_type("a/plate.png") == "image/png"
    assert studio.static_content_type("a/features.gpkg") == "application/geopackage+sqlite3"
    assert studio.static_content_type("a/index.html") == "text/html; charset=utf-8"


#: Every route that sends a file as an attachment, with the name it gives
#: (the source of its ``download_name``) and the content type it says. A
#: name built in the route ends in a literal extension; the few that are
#: computed are named for where they come from.
ROUTE_NAMES = {
    # A flat world's features in km (world/flat_library.py).
    ("animation_exports.py", "get_animation"): ["_saved_as(path, query_value(query, 'name', ''))"],
    # Named when made, always .zip (world/web_exports.py download_name).
    ("web_exports.py", "get_web_export"): ["name"],
    # Named with its extension when made (world/large_maps.py run_export).
    ("large_maps.py", "_download"): ["name"],
    # A large PNG map printed as a tiled poster; the walk finds it in the
    # route and in its nested reader both.
    ("large_maps.py", "get_large_map_poster"): [
        "f\"{name.rsplit('.', 1)[0]} poster {shape['across']}x{shape['down']}.pdf\""],
    ("large_maps.py", "read"): [
        "f\"{name.rsplit('.', 1)[0]} poster {shape['across']}x{shape['down']}.pdf\""],
    # name is world-tour.html or world-tour-players.html.
    ("world_tour.py", "get_world_tour_page"): ["f\"{stem}_{name.replace('-', '_')}\""],
    ("collection.py", "dispatch_collection_route"): ["identifier + '.cartovox'"],
    ("world_exports.py", "_saved_file"): ["download_name"],
    ("world_exports.py", "get_projection"): ["f'{_stem(world_dir)}_{output_name}'"],
    ("world_exports.py", "get_heightmap"): [
        "f'{_stem(world_dir)}_rebuild-map.npz'",
        "f'{_stem(world_dir)}_heightmap_{bits}bit{suffix}.png'"],
    # Shared by the saved SVG and the styled SVG returned in memory.
    ("world_exports.py", "get_svg"): ["download_name"],
    ("world_exports.py", "get_vector_map"): [
        "f'{_stem(world_dir)}_vector_map{suffix}.{fmt}'"],
    # The night-sky wall poster (B8/DM3), always a PDF; suffix marks CMYK.
    ("world_exports.py", "get_star_poster"): [
        "f'{_stem(world_dir)}_star_poster{suffix}.pdf'"],
    # The polyhedral World map sheet (c6ab114b), named with the format it was made in.
    ("world_exports.py", "get_polyhedral_map"): ["f\"{_stem(world_dir)}_polyhedral_map.{result['format']}\""],
    # Paper globe gores, named with the format they were made in.
    ("world_exports.py", "get_globe_gores"): ["f\"{_stem(world_dir)}_globe_gores.{result['format']}\""],
    # The schematic network map, named with the format it was made in.
    ("world_exports.py", "get_schematic_map"): ["f\"{_stem(world_dir)}_schematic_map.{result['format']}\""],
    ("world_exports.py", "geojson_download"): ["f'{_stem(world_dir)}_{name}.geojson'"],
    ("world_exports.py", "get_geopackage"): ["f'{_stem(world_dir)}_features.gpkg'"],
    ("world_exports.py", "get_foundry_module"): ["f'{_stem(world_dir)}_foundry_module.zip'"],
    ("world_exports.py", "get_free_reader"): ["FILENAME"],
    ("world_exports.py", "get_reader_packet"): ["f'{_stem(world_dir)}_reader_companion.zip'"],
    ("world_exports.py", "get_player_vault"): ["f'{_stem(world_dir)}_player_vault.zip'"],
    # The player-safe chronicle (U8), as PDF or Markdown.
    ("world_exports.py", "get_player_chronicle"): ["f'{_stem(world_dir)}_player_chronicle.{fmt}'"],
    ("world_exports.py", "get_player_atlas"): [
        "f'{_stem(world_dir)}_player_atlas_{page}{atlas_file_suffix(True, edges)}.pdf'"],
    ("world_exports.py", "get_token_sheet"): [
        "f\"{_stem(world_dir)}_tokens_{page}{('_every_character' if every else '')}.pdf\""],
    ("world_exports.py", "get_mesh"): ["f'{_stem(world_dir)}_{name}.{kind}'"],
    ("world_exports.py", "get_kml"): ["f'{_stem(world_dir)}_places.kml'"],
    ("world_exports.py", "get_lexicon_export"): ["f'{_stem(world_dir)}_{what}.{extension}'"],
    ("world_exports.py", "get_offline_web_map"): ["name"],
    ("world_exports.py", "get_world_website"): ["name"],
    ("world_exports.py", "get_world_bible"): ["f'{stem}.{format}'"],
    ("world_exports.py", "get_interactive"): ["f'{_stem(world_dir)}_interactive_map.html'"],
    ("world_exports.py", "get_player_handout"): ["f'{_stem(world_dir)}_player_handout.html'"],
    ("world_exports.py", "get_campaign_board"): ["f'{_stem(world_dir)}_campaign_board.md'"],
    ("world_exports.py", "get_mbtiles"): ["f'{_stem(world_dir)}_{source}.mbtiles'"],
    ("world_exports.py", "get_xyz_tiles"): ["f'{_stem(world_dir)}_{source}_tiles.zip'"],
    ("world_exports.py", "get_map_pack"): ["f'{_stem(world_dir)}_map_pack.zip'"],
    ("world_exports.py", "get_vector_zip"): ["name"],
    ("world_exports.py", "get_vtt_map"): [
        "f'{_stem(world_dir)}.atlas-collection.zip' if kind == 'atlas' else f'{_stem(world_dir)}_{kind}_map.zip'"],
    ("world_exports.py", "get_hexcrawl"): [
        "f'{_stem(world_dir)}_hexcrawl_{size:g}km.zip'",
        # The hex key booklet, the GM's or the players' (suffix -players).
        "f\"{_stem(world_dir)}_hex_key{suffix.replace('-', '_')}_{size:g}km.pdf\""],
    # Both the saved and the freshly made zip: <stem>_realm_handbooks.zip.
    ("world_exports.py", "get_handbooks_zip"): ["download_name", "download_name"],
    # fmt is pdf or md.
    ("world_exports.py", "get_session_sheet"): ["f'{_stem(world_dir)}_session_sheet.{fmt}'"],
    # A city plan or atlas plate printed as a tiled poster.
    ("world_map_reads.py", "get_plate_poster"): [
        "f\"{stem} poster {shape['across']}x{shape['down']}.pdf\""],
    ("world_exports.py", "_hex_map"): [
        "f'{_stem(world_dir)}_hexmap_{size:g}km.png'",
        "f'{_stem(world_dir)}_hexmap_{size:g}km_poster.pdf'"],
    # A saved edition and a fresh one carry the same world-named name.
    ("world_exports.py", "get_pdf_atlas"): [
        "f'{_stem(world_dir)}_atlas_{page}{atlas_file_suffix(labelled, edges, colour)}.pdf'",
        "f'{_stem(world_dir)}_atlas_{page}{atlas_file_suffix(labelled, edges, colour)}.pdf'"],
    ("world_exports.py", "get_project_backup"): ["f'{_stem(world_dir)}_project.cartovox'"],
    ("world_exports.py", "get_scientific_zip"): ["f'{_stem(world_dir)}_scientific_data.zip'"],
    ("world_exports.py", "get_terrain_kit"): ["f'{_stem(world_dir)}_terrain_kit.zip'"],
    ("world_exports.py", "_writing_export"): ["f'{_stem(world_dir)}_{target}_transfer.zip'"],
    ("world_exports.py", "get_codex_zip"): ["f'{_stem(world_dir)}_obsidian_vault.zip'"],
    # The destination presets' aligned layers (K8 [g]).
    ("world_exports.py", "get_export_layers"): ["f'{_stem(world_dir)}_layers.zip'"],
    # Seasonal plates (K8 [f], world/seasonal_plates.py resolve_download): one of
    # "<world>_seasonal_plates.zip|.gif|.json" from a fixed list.
    ("seasonal_plates.py", "get_seasonal_plates_download"): ["download_name"],
    ("world_manuscript_reads.py", "get_manuscript_export"): ["result['download_name']"],
    # The game engine pack (world/engine_pack.py): "<world>_<engine>_terrain_<size>.zip".
    ("world_exports.py", "get_engine_pack"): ["result['download_name']"],
    # Streamed portable tracing draft (IM-1 part A): <stem>.cartovox-trace.json.
    ("uploads.py", "dispatch_upload_route"): ["download_name"],
    ("continent_reads.py", "get_continent_engine_pack"): ["result['download_name']"],
    ("region_world_reads.py", "get_region_engine_pack"): ["result['download_name']"],
    # Interlocking map tiles (world/print_tiles.py), one helper for the World,
    # continent and region maps: "<map>_map_tiles_<shape>_<count>.zip".
    ("world_exports.py", "print_tiles_response"): ["result['download_name']"],
    ("world_map_reads.py", "_projected"): ["response.download_name"],
    ("world_map_reads.py", "get_world_file"): ["os.path.basename(file_path) if page else None"],
    ("world_tools.py", "get_render_download"): ["f'{export_stem(world_dir)}_{name}.zip'"],
    ("world_tools.py", "get_render_psd"): ["f'{export_stem(world_dir)}_{name}.{suffix}'"],
    ("world_tools.py", "get_tester_download"): ["f'{name}.zip'"],
    # A world's style as a .cvxstyle file (world/style_packs.py download_name).
    ("style_packs.py", "get_style_pack_file"): ["name"],
}


def _route_downloads():
    found = {}
    for path in sorted((ROOT / "studio_routes").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for function in ast.walk(tree):
            if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in ast.walk(function):
                if not (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "FileResponse"):
                    continue
                keywords = {keyword.arg: keyword.value for keyword in node.keywords}
                if "download_name" in keywords:
                    found.setdefault((path.name, function.name), []).append(
                        (ast.unparse(keywords["download_name"]), keywords.get("content_type")))
    return found


def test_every_attachment_route_is_pinned_with_its_name():
    found = _route_downloads()
    assert {key: sorted(name for name, _type in rows) for key, rows in found.items()} == {
        key: sorted(names) for key, names in ROUTE_NAMES.items()}


def test_a_literal_extension_matches_the_content_type_its_route_says():
    for key, rows in _route_downloads().items():
        for name, content_type in rows:
            literal = re.search(r"\.([a-z0-9-]+)['\"]$", name.split(" if ")[0])
            if not literal:
                continue
            extension = literal.group(1)
            assert extension in KNOWN_EXTENSIONS, (key, name)
            if isinstance(content_type, ast.Constant):
                said = content_type.value.split(";")[0]
                # A type that says nothing (the rebuild map) leaves the name to say it.
                expected = None if said == "application/octet-stream" else said
                assert content_type_for(f"x.{extension}") == expected, (key, name)


def test_manuscript_exports_name_their_files_with_their_format():
    source = (ROOT / "world" / "manuscript" / "export.py").read_text(encoding="utf-8")
    for extension in ('"-insights" if appendix else "") + ".docx"', '".md"', '".html"', '".epub"',
                      '"_scrivener.zip"'):
        assert f'stem + {extension}' in source or f'stem + ({extension}' in source


# ---- the page ----------------------------------------------------------------

#: Download names the page computes rather than spells out, and where each
#: one's extension comes from.
COMPUTED_PAGE_NAMES = {
    ("app-shell.js", "filename"): "downloadName(), from the response's type",
    ("shared-helpers.js", "downloadName(filename, blob?.type)"): "the helper itself",
    ("campaign.js", "playerAtlasName(campaign)"): "ends ' — player atlas.pdf'",
    ("library.js", "filename"): "card.id + '.png' or '.cartovox'",
    ("empire-sim.js", "filename"): "downloadTextFile's callers pass names ending '.csv' (chronicle) or '.json' (history)",
    ("seasonal-plates-export.js", "record.zip_name"): "the export record's name, ending _seasonal_plates.zip",
    ("seasonal-plates-export.js", "record.gif_name"): "the export record's name, ending _seasonal_plates.gif",
    ("seasonal-plates-export.js", "(record.zip_name || 'seasonal_plates.zip').replace(/\\.zip$/i, '.json')"):
        "the zip's name with .json",
    ("lineage-editor.js", "filename"): "`${kind}-tree.svg`",
    ("family-chart.js", "`${t('family-tree')}.${fmt}`"): "fmt is png or pdf",
    ("globe-turntable.js", "name"): "`<world>-spinning-globe.<format>`: gif, webp, mp4 or webm",
    ("map-catalog.js", "downloadName"): "the map catalogue's file names (map-detail.js downloadName)",
    ("map-exports.js", "served"):
        "attachmentName(): the server's Content-Disposition name, else one ending .zip or .pdf",
    ("web-exports.js", "file.name"):
        "a finished web map's or world website's name, which world/web_exports.py ends .zip (download_name)",
    ("map-exports.js", "attachmentName(response, `world-bible.${format}`)"):
        "format is pdf or epub",
    ("render-oblique.js", "session.entry.name + '-flyover.' + format"):
        "format is webp, mp4 or zip for the image sequence",
    ("map-view-picture.js", "name"): "fileName() ends '.png'",
    ("render-artwork-library.js", "name"): "'cartovox-artwork-library.json'",
    ("render-structure-library.js", "name"): "'cartovox-structure-library.json' and '.structure-library.json'",
    ("colour-ramp-studio.js", "name"): "'<world>-colour-ramps.json'",
    ("style-packs.js", "filename"): "'<name>.cvxstyle'",
    ("scene-iso-view.js", "name"): "localised isometric title and width ending in .png",
    ("scene-hotspots.js", "destination.name"): "an imported attachment's own file name",
    ("tabletop.js", "destination.name"): "an imported attachment's own file name",
    ("world-hotspots.js", "target.name"): "an imported attachment's own file name",
    ("world-canvas-files.js", "result.name"): "'drawn-world.png'",
    ("sky-observatory.js", "`${t('orrery')}.${format}`"): "format is svg or pdf (world/orrery_chart.py FORMATS)",
    ("weather-year.js", "`${t('wind-map')}${disc?.face ? `-${disc.face}` : ''}.${format}`"): "format is png or svg (world/wind_map.py FORMATS)",
    ("generation-jobs.js", "file.name"):
        "a finished large map's name, which world/large_maps.py gives through download_name() and its format",
    ("world-recipe.js", "fileName(recipe)"): "ends '.atlas-recipe.json'",
    ("body-maps.js", "name"): "'<body>-map.png', -disc.png, -height.png, -radar.png, -map.svg or .geojson",
    ("story-canvas.js", "fileName(s.work?.title, format, player)"):
        "'<title>-story-canvas[-players].<format>', format png, svg, pdf, json or canvas (the Export menu)",
    ("props-studio.js", "fileName(params)"):
        "the Props Studio's '<kind>-<paper>.<format>', format png or pdf (world/props_studio.py download_name)",
    ("voxels.js", "filename"): "ends '.png'",
    ("voxels.js", "name"): "the flight video, ends '-flight.mp4' or '-flight.webm'",
    ("flythrough.js", "name"): "Explore in 3D's flight video, ends '-flight.mp4' or '-flight.webm'",
    ("map-exports.js", "`treasure-map${query.get('players') === '1' ? '-players' : ''}.${query.get('format')}`"):
        "format is png or pdf",
    ("flag-editor.js", "`${name.replace(/[^a-zA-Z0-9_-]/g,'_')}-flag.${format}`"): "format is svg or png",
    ("travel.js", "`journey-${slug(result.start?.name) || 'start'}-to-${slug(result.end?.name) || 'end'}.${kind}`"):
        "kind is csv or gpx",
    # The V15 city builder's downloads.
    ("city-panels.js", "filename"): "`${name}.${kind}`, kind svg or png (the illustrated sheet)",
    ("city-export.js", "filename"):
        "ends `.${out.ext}`: png, zip, svg, pdf, dd2vtt or geojson; city-oblique.js passes '(tilted view).png' or '(isometric view).png';"
        " a square battle map picture is battleMapName() + '.png' (its columns x rows before it)",
    ("weather-year.js", "`${t('weather-year')}-${Helpers.safeFilename(label)}.${extension}`"): "extension is mp4 or webm",
    ("sky-observatory.js",
     "`${kind==='tonight'?'tonights-sky':kind==='both'?'planisphere':kind==='handout'?'star-chart-handout':`${kind}ern-star-chart`}.${format}`"):
        "format is svg, png or pdf (the chart menu's kind:format)",
    ("sky-constellation-editor.js", "`star-chart-handout.${format}`"):
        "format is pdf or png (the handout menu)",
    ("vtt-exporters.js", "attachmentName(res, FALLBACK_NAMES[kind] || 'world-roll20.zip')"):
        "Content-Disposition filename (`<world>_fgu.mod`, `_owlbear.zip`, `_roll20.zip`) or its fallback",
    ("dynasty-studio.js", "`dynasty-poster.${format}`"):
        "format is svg or pdf",
    ("campaign-war.js", "name"):
        "the war animator's video, `<title>.${format}`, format gif, mp4 or webm",
    ("tongue-studio.js", "fontFile()"):
        "the conlang studio's script font, `<tongue>-script[-<weight>].ttf`",
    ("city-occupants.js", "filename"): "people-<building anchor>.pdf, the printable occupant card",
    ("city-gazetteer.js", "filename"):
        "saveBlob()'s name: the city gazetteer's `${name}.csv` or `${name}.md`",
    ("sky-dates.js", "`natal-sky-${String(session.character || 'character').replace(/[^A-Za-z0-9_-]+/g, '-')}.${format}`"):
        "the natal sky wheel, format svg or pdf",
    ("tracing-drafts.js", "filename"):
        "portable tracing draft file, `${stem}.cartovox-trace.json`",
    ("empire-sim.js", "filename"):
        "downloadTextFile()'s name: the Empire Builder's `cartovox-chronicle-yr<year>.csv` "
        "or `cartovox-history-yr<year>.json`",
}


def _page_download_names():
    pattern = re.compile(r"\.download\s*=\s*([^;\n]+?)\s*;|setAttribute\('download',\s*([^)]+)\)")
    for path in sorted(WEB.glob("*.js")):
        source = path.read_text(encoding="utf-8")
        for match in pattern.finditer(source):
            yield path.name, (match.group(1) or match.group(2)).strip()


def test_every_name_the_page_gives_a_download_ends_in_an_extension():
    computed = set()
    for file, expression in _page_download_names():
        if expression == "''":
            continue  # the server's Content-Disposition names it
        literal = re.search(r"\.([a-z0-9-]+)[`'\"]$", expression)
        if literal:
            assert literal.group(1) in KNOWN_EXTENSIONS, (file, expression)
        else:
            computed.add((file, expression))
    assert computed == set(COMPUTED_PAGE_NAMES)


def test_an_in_memory_download_is_sent_under_its_name():
    """A BinaryResponse with a download name is an attachment like a file:
    the VTT packs were built named and then sent with no name at all."""
    from studio_routes.parsers import BinaryResponse

    handler = _Recorder()
    handler._send_registered_response(BinaryResponse(
        b"PK", "application/zip", cache_control="no-store", download_name="Valoria_owlbear.zip"))
    assert handler.sent["Content-Disposition"] == (
        'attachment; filename="Valoria_owlbear.zip"; filename*=UTF-8\'\'Valoria_owlbear.zip')
    # Ring system one-page sheet (studio_routes/world_exports.py get_ring_system_sheet).
    handler_sheet = _Recorder()
    handler_sheet._send_registered_response(BinaryResponse(
        b"<svg/>", "image/svg+xml; charset=utf-8", cache_control="no-store",
        download_name="lyra-crown_ring_system_sheet.svg"))
    assert handler_sheet.sent["Content-Disposition"] == (
        'attachment; filename="lyra-crown_ring_system_sheet.svg"; '
        "filename*=UTF-8''lyra-crown_ring_system_sheet.svg")
