"""Map appearance changes paint and legends, never scientific fields."""
from __future__ import annotations

import hashlib
import io
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from world.config import CONFIG
from world.map_appearance import MAP_STYLES, grade_hex, ramp_stops, style_options
from world.presentation import load_presentation, save_presentation
from world.render import render_relief
from world.sphere import Grid
from tests.test_dynamic_maps import _saved_world


def test_style_patch_preserves_projection_and_rejects_unknown_style(tmp_path):
    from studio_routes.world_mutations import patch_presentation
    save_presentation(str(tmp_path), {"projection": "robinson"})
    result = patch_presentation('w', str(tmp_path), {"map_style": "parchment"}, {})
    assert result.status == 200
    assert result.body["projection"] == "robinson"
    assert result.body["map_style"] == "parchment"
    assert {option["id"] for option in result.body["style_options"]} == set(MAP_STYLES)
    before = (tmp_path / 'presentation.json').read_bytes()
    result = patch_presentation('w', str(tmp_path), {"map_style": "../../oops", "projection": "mollweide"}, {})
    assert result.status == 400
    assert (tmp_path / 'presentation.json').read_bytes() == before
    save_presentation(str(tmp_path), {"projection": "mollweide"})
    assert load_presentation(str(tmp_path))["map_style"] == "parchment"


def test_graphical_relief_is_offered_as_a_saved_world_view_option():
    option = next(row for row in style_options() if row["id"] == "graphical")
    assert option["label"] == "Graphical relief"
    assert "landcover" in option["note"] and "luminous coasts" in option["note"]
    assert len(option["swatches"]) >= 5


def test_graphical_relief_combines_landcover_terrain_and_coastal_light(tmp_path):
    from world.biomes import BIOME_INDEX

    grid = Grid(48, 24, 6371.0)
    elevation = np.full((24, 48), -4800.0)
    land = np.zeros(elevation.shape, dtype=bool)
    land[4:20, 10:38] = True
    elevation[land] = 260.0
    # A real terrain ridge, rather than random texture, supplies the relief.
    elevation[7:17, 23:26] = np.linspace(900.0, 3600.0, 10)[:, None]
    elevation[4:20, 9] = -75.0
    elevation[4:20, 38] = -75.0

    biome = np.full(elevation.shape, BIOME_INDEX["ocean"], dtype=np.int16)
    biome[land] = BIOME_INDEX["hot_desert"]
    biome[4:20, 10:22] = BIOME_INDEX["temperate_rain"]
    canopy = np.zeros(elevation.shape, dtype=np.float32)
    canopy[4:20, 10:22] = .9
    blank = np.zeros(elevation.shape, dtype=bool)
    hydro = SimpleNamespace(
        lake=blank.copy(), salt_pan=blank.copy(),
        lake_id=np.full(elevation.shape, -1, dtype=np.int32),
        lake_regime_id=np.zeros(elevation.shape, dtype=np.int8),
        lake_depth_m=np.zeros(elevation.shape, dtype=np.float32),
        lake_outlet=blank.copy(), lake_nodes=[],
        is_river=blank.copy(), drainage_km2=np.zeros(elevation.shape),
        river_reaches=[], rivers=[], deltas=[], land=land,
    )
    cfg = replace(
        CONFIG, draw_graticule=False, draw_titles=False,
        data_map_detail_scale=1, data_map_coast_detail=0.0,
    )
    before = (elevation.tobytes(), land.tobytes(), biome.tobytes(), canopy.tobytes())
    rich_path = tmp_path / "graphical.png"
    fallback_path = tmp_path / "graphical-without-landcover.png"
    render_relief(
        grid, cfg, elevation, land, hydro, rich_path,
        map_style="graphical", biome_id=biome, canopy=canopy,
    )
    render_relief(
        grid, cfg, elevation, land, hydro, fallback_path,
        map_style="graphical",
    )
    rich = np.asarray(Image.open(rich_path).convert("RGB"))
    fallback = np.asarray(Image.open(fallback_path).convert("RGB"))

    forest, desert = rich[12, 15], rich[12, 32]
    assert int(forest[1]) > int(forest[0])
    assert int(desert[0]) > int(desert[1])
    assert np.abs(forest.astype(int) - desert.astype(int)).sum() > 45
    assert not np.array_equal(rich, fallback)
    # The saved coast produces a bright shelf edge against the abyssal ocean.
    assert int(rich[12, 9].sum()) > int(rich[12, 2].sum()) + 45
    assert before == (
        elevation.tobytes(), land.tobytes(), biome.tobytes(), canopy.tobytes())


@pytest.mark.parametrize('style', MAP_STYLES)
def test_classes_and_painted_pixels_use_the_same_palette(tmp_path, style):
    from world.dynamic_map_controls import dynamic_map_spec
    from world.dynamic_maps import render_dynamic_map
    _saved_world(str(tmp_path))
    archive = tmp_path / 'world_data.npz'
    before = hashlib.sha256(archive.read_bytes()).digest()
    original = dynamic_map_spec(str(tmp_path), 'precipitation')
    save_presentation(str(tmp_path), {'map_style': style})
    spec = dynamic_map_spec(str(tmp_path), 'precipitation')
    assert [(row['key'], row['value']) for row in spec['categories']] == [
        (row['key'], row['value']) for row in original['categories']]
    body = render_dynamic_map(str(tmp_path), 'precipitation', rivers=False, lakes=False)
    pixels = np.asarray(Image.open(io.BytesIO(body)))
    # The fixture has 800 mm rain: the fixed 725–974 mm class, far from a coast.
    row = next(row for row in spec['categories'] if row['value'] == 8)
    assert tuple(pixels[5, 8, :3]) == tuple(bytes.fromhex(row['color'][1:]))
    assert hashlib.sha256(archive.read_bytes()).digest() == before


def test_switching_styles_invalidates_all_drawing_caches_and_preserves_data(tmp_path):
    from world.upsample import render_scaled_source, scaled_source_cache_key
    from world.dynamic_maps import render_dynamic_map
    from world.map_catalog import _relief_scale
    _saved_world(str(tmp_path))
    numeric = (tmp_path / 'world_data.npz').read_bytes()
    paths, keys, dynamic, gradients = [], [], [], []
    for style in ('natural', 'tropical', 'natural'):
        save_presentation(str(tmp_path), {'map_style': style})
        keys.append(scaled_source_cache_key(str(tmp_path), 'relief', 1))
        path = render_scaled_source(str(tmp_path), 'relief', 1)
        paths.append(Path(path).read_bytes())
        dynamic.append(render_dynamic_map(str(tmp_path), 'biomes', rivers=False, lakes=False))
        gradients.append(_relief_scale(str(tmp_path))['gradient'])
    assert keys[0] != keys[1]
    assert paths[0] != paths[1] and paths[0] == paths[2]
    assert dynamic[0] != dynamic[1] and dynamic[0] == dynamic[2]
    assert gradients[0] != gradients[1] and gradients[0] == gradients[2]
    assert (tmp_path / 'world_data.npz').read_bytes() == numeric


def test_scaled_graphical_relief_reads_saved_landcover_without_resimulation(tmp_path):
    from world.upsample import render_scaled_source

    _saved_world(str(tmp_path))
    archive = tmp_path / "world_data.npz"
    before = hashlib.sha256(archive.read_bytes()).digest()
    save_presentation(str(tmp_path), {"map_style": "graphical"})
    output = Path(render_scaled_source(str(tmp_path), "relief", 1))
    pixels = np.asarray(Image.open(output).convert("RGB"))

    assert pixels.shape == (12, 24, 3)
    assert len(np.unique(pixels.reshape(-1, 3), axis=0)) > 8
    assert hashlib.sha256(archive.read_bytes()).digest() == before


def test_card_globe_and_projection_export_follow_saved_style(tmp_path):
    from studio_routes.world_map_reads import get_world_file
    from studio_routes.world_exports import get_projection
    _saved_world(str(tmp_path))
    Image.new('RGB', (24, 12), 'red').save(tmp_path / '01_relief.png')
    save_presentation(str(tmp_path), {'map_style': 'verdant', 'projection': 'robinson'})
    card = get_world_file('w', str(tmp_path), {'projection': ['world'], 'caption': ['0']}, {'path': '01_relief.png'})
    globe = get_world_file('w', str(tmp_path), {'appearance': ['verdant']}, {'path': '01_relief.png'})
    export = get_projection('w', str(tmp_path), {'source': ['relief'], 'projection': ['mollweide']}, {'kind': 'projection'})
    for response in (card, globe, export):
        # The projected card is served from the kept pictures, as bytes.
        source = response.path if hasattr(response, 'path') else io.BytesIO(response.body)
        pixels = np.asarray(Image.open(source).convert('RGB'))
        # Drawn from the saved fields in the saved style, never the red file.
        # (The 30 degree graticule that used to be ruled over this tiny sheet
        # added colours of its own; Delta V9 draws none.)
        assert len(np.unique(pixels.reshape(-1, 3), axis=0)) > 6
        assert not (pixels == (255, 0, 0)).all(axis=-1).any()
    raw = get_world_file('w', str(tmp_path), {}, {'path': '01_relief.png'})
    assert raw.path == str(tmp_path / '01_relief.png')


@pytest.mark.parametrize("sheet", ["01_relief", "02_biomes"])
def test_styled_map_open_preserves_the_delivered_sheet_and_seal(tmp_path, sheet):
    from studio_routes.world_map_reads import get_world_file
    from world import publication
    from world.upsample import invalidate_scaled_cache

    _saved_world(str(tmp_path))
    (tmp_path / "world_config.json").write_text('{"seed":7}')
    saved = tmp_path / "projection_sources" / f"{sheet}.png"
    saved.parent.mkdir()
    Image.new("RGB", (24, 12), "red").save(saved)
    before = saved.read_bytes()
    (tmp_path / saved.name).write_bytes(before)
    publication.begin(tmp_path)
    publication.writing(tmp_path)
    publication.finish(tmp_path, validated=lambda: {
        "passed": True, "integrity_passed": True, "schema_version": 1,
        "counts": {"pass": 1, "warning": 0, "error": 0}, "checks": [],
    })
    save_presentation(str(tmp_path), {"map_style": "verdant", "projection": "robinson"})
    response = get_world_file("w", str(tmp_path), {"projection": ["world"], "caption": ["0"]},
                              {"path": saved.name})
    source = response.path if hasattr(response, "path") else io.BytesIO(response.body)
    with Image.open(source) as image:
        colors = np.asarray(image.convert("RGB")).reshape(-1, 3)
        assert len(np.unique(colors, axis=0)) > 5
    displayed = saved.with_name(f"{sheet}@1x.png")
    assert displayed.is_file() and publication.verify(tmp_path)["verified"]
    invalidate_scaled_cache(str(tmp_path))
    assert not displayed.exists()
    assert saved.read_bytes() == before and publication.verify(tmp_path)["verified"]


def test_palette_breakpoints_and_class_identifiers_are_stable():
    from world.biomes import BIOMES
    from world.custom_biomes import PLACEHOLDER_COLOUR, SLOT_KEYS
    slots = {key: rgb for key, _, rgb in BIOMES if key in SLOT_KEYS}
    assert slots == dict.fromkeys(SLOT_KEYS, PLACEHOLDER_COLOUR)
    baseline = ramp_stops('classic')
    for style in MAP_STYLES:
        land, sea = ramp_stops(style)
        assert [v for v, _ in land] == [v for v, _ in baseline[0]]
        assert [v for v, _ in sea] == [v for v, _ in baseline[1]]
        colors = [grade_hex('#%02x%02x%02x' % rgb, style)
                  for key, _, rgb in BIOMES if key not in SLOT_KEYS]
        assert len(set(colors)) == len(colors)


@pytest.mark.parametrize('style', ['dusk', 'tropical', 'ember', 'aurora'])
def test_scalar_scale_grades_with_the_field_renderer(tmp_path, style):
    from world.dynamic_map_controls import dynamic_map_spec
    from world.dynamic_maps import render_dynamic_map
    _saved_world(str(tmp_path))
    old = dynamic_map_spec(str(tmp_path), 'temperature')['value_scale']
    before = render_dynamic_map(str(tmp_path), 'temperature')
    save_presentation(str(tmp_path), {'map_style': style})
    new = dynamic_map_spec(str(tmp_path), 'temperature')['value_scale']
    after = render_dynamic_map(str(tmp_path), 'temperature')
    assert old['minimum'] == new['minimum'] and old['maximum'] == new['maximum']
    assert new['gradient'] == [grade_hex(color, style) for color in old['gradient']]
    assert before != after


def test_returning_to_a_palette_returns_to_the_same_addresses(tmp_path):
    """A look names its pictures; the time it was saved does not.

    The revision used to be the save time of presentation.json, so a return
    to a look -- or merely a change of projection -- made every map new to
    the browser and to the server's cache, and each was drawn again.
    """
    from world.map_catalog import build_map_catalog
    _saved_world(str(tmp_path))
    revisions, urls = [], []
    for updates in ({'map_style': 'natural'}, {'map_style': 'tropical'},
                    {'map_style': 'natural'}, {'shallows': 'flat'}):
        save_presentation(str(tmp_path), updates)
        catalog = build_map_catalog('w', str(tmp_path))
        revisions.append(catalog['presentation']['appearance_revision'])
        urls.append(next(view['url'] for view in catalog['views'] if view['id'] == 'relief'))
    assert revisions[0] == revisions[2] and urls[0] == urls[2]
    assert len({revisions[0], revisions[1], revisions[3]}) == 3
    assert len({urls[0], urls[1], urls[3]}) == 3


def test_png_only_world_does_not_offer_a_palette_it_cannot_draw(tmp_path):
    from world.map_catalog import build_map_catalog
    Image.new('RGB', (24, 12), 'blue').save(tmp_path / '01_relief.png')
    assert build_map_catalog('old', str(tmp_path))['presentation']['style_options'] == []


def test_map_name_style_validates_and_survives_other_appearance_edits(tmp_path):
    from studio_routes.world_mutations import patch_presentation
    from world.map_name_style import DEFAULT
    from world.presentation import appearance_revision

    world = str(tmp_path)
    revision = appearance_revision(world)
    assert "map_names" not in load_presentation(world)
    settings = {"scale": 150, "font": "sans", "outline": "thin", "background": "on", "opacity": 20}
    saved = patch_presentation("fixture", world, {"map_names": settings}, {})
    assert saved.status == 200 and saved.body["map_names"] == settings
    assert appearance_revision(world) == revision, "a name style must not invalidate the terrain"
    for bad in ({"scale": 74}, {"opacity": True}, {"font": []}, {"outline": "thick"}, {"background": None}):
        status = patch_presentation("fixture", world, {"map_names": bad}, {})
        assert status.status == 400 and "i18n" in status.body
        assert load_presentation(world)["map_names"] == settings
    save_presentation(world, {"projection": "equirectangular"})
    assert load_presentation(world)["map_names"] == settings
    save_presentation(world, {"map_names": DEFAULT})
    assert "map_names" not in load_presentation(world)
