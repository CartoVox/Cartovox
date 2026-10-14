"""Saved ruin landmarks use painted artwork without abandoning occupied towns."""
import copy
import json
import shutil
from types import SimpleNamespace

import numpy as np
import pytest

from world import cartography as c, map_painted_stamps as mps, render_studio as rs
from world.lore_map import build_lore_overlay
from test_render_studio import world


def landmark(kind='sunken', *, ident='ruin', lon=0, lat=0, name='Recorded site'):
    return {'id': ident, 'name': name, 'kind': kind, 'category': 'wonders', 'lon': lon, 'lat': lat}


def source(*records):
    return SimpleNamespace(columns=360, rows=180, seed=17,
                           cartography_lore={'features': list(records), 'routes': []})


def plan(*, painted=True, styles=None, overrides=None, cells=None):
    return {'resolution': {'width': 512, 'height': 256}, 'map_style': 'illustrated',
            'window': {'whole_world': cells is None, **({'cells': cells} if cells else {})},
            'appearance': {'stamp_style': 'painted' if painted else 'drawn',
                           'layer_styles': {'landmarks': styles or {}},
                           'landmark_styles': overrides or {}}}


def draw(src, recipe, origin=(0, 0), size=(512, 256), cache=None):
    window = SimpleNamespace(source=src, plan=recipe, origin=origin, size=size)
    return c.landmarks(window, {} if cache is None else cache)


@pytest.mark.parametrize('kind', ['sunken', 'ruins', 'ruins marker', 'Ruined castle', 'drowned ruins'])
def test_structurally_typed_ruins_reach_the_existing_painted_sprite(kind, monkeypatch):
    selected = []
    original = mps.PaintedStamps.place
    def place(self, subject, *args):
        selected.append(subject)
        return original(self, subject, *args)
    monkeypatch.setattr(mps.PaintedStamps, 'place', place)
    src = source(landmark(kind))
    before = copy.deepcopy(src.cartography_lore)
    painted = draw(src, plan())
    plain = draw(src, plan(painted=False))
    assert selected == ['ruins'] and painted[..., 3].any()
    assert not np.array_equal(painted, plain)
    assert src.cartography_lore == before  # IDs, kind and coordinates are read only.


@pytest.mark.parametrize('kind', ['story_pins', 'town', 'castle', 'lost kingdom', 'abandoned route'])
def test_names_and_occupied_or_ambiguous_kinds_do_not_create_ruins(kind):
    src = source(landmark(kind, name='The Ruined City'))
    assert np.array_equal(draw(src, plan()), draw(src, plan(painted=False)))


@pytest.mark.parametrize('styles,overrides', [
    ({'symbol': 'square'}, {}),
    ({}, {'ruin': {'symbol': 'star'}}),
    ({'color': '#ff0000'}, {}),
    ({}, {'ruin': {'color': '#123456'}}),
    ({}, {'ruin': {'visible': False}}),
])
def test_explicit_marker_and_color_or_visibility_controls_keep_their_behavior(styles, overrides):
    src = source(landmark())
    painted = draw(src, plan(styles=styles, overrides=overrides))
    geometric = draw(src, plan(painted=False, styles=styles, overrides=overrides))
    assert np.array_equal(painted, geometric)


def test_ruin_size_control_grows_the_visible_artwork():
    src = source(landmark())
    small = draw(src, plan(overrides={'ruin': {'size': .5}}))[..., 3]
    large = draw(src, plan(overrides={'ruin': {'size': 3}}))[..., 3]
    assert np.count_nonzero(large) > np.count_nonzero(small) > 0


@pytest.mark.parametrize('cells', [None, [180, 60, 200, 80], [350, 70, 370, 110]])
def test_whole_and_regional_painted_ruins_are_identical_across_tiles(cells):
    records = [landmark(lon=179.99), landmark('ruins marker', ident='region', lon=10, lat=20),
               landmark('ruins', ident='seam-region', lon=-175)]
    src, recipe = source(*records), plan(cells=cells)
    whole = draw(src, recipe)
    tiled = np.zeros_like(whole)
    cache = {}
    for y in range(0, 256, 64):
        for x in range(0, 512, 128):
            tiled[y:y+64, x:x+128] = draw(src, recipe, (x, y), (128, 64), cache)
    assert np.array_equal(whole, tiled) and whole[..., 3].any()
    if cells is None:
        assert whole[:, 0, 3].any() and whole[:, -1, 3].any()


@pytest.mark.parametrize('painted,styles', [(True, {}), (False, {}), (True, {'symbol': 'square'})])
def test_seam_window_uses_the_saved_landmarks_equivalent_longitude(painted, styles):
    src = source(landmark(lon=-175))
    pixels = draw(src, plan(painted=painted, styles=styles, cells=[350, 70, 370, 110]))
    assert pixels[100:140, 370:400, 3].any()
    assert not pixels[:, :200, 3].any()


def test_catalog_reads_generated_authored_and_imported_ruin_kinds_without_name_inference(world, tmp_path):
    root = tmp_path / 'catalog'
    shutil.copytree(world, root)
    summary = json.loads((root / 'world_summary.json').read_text())
    summary['places_of_power'] = [{'id': 'generated', 'name': 'Drowned site', 'kind': 'sunken', 'lat': 2, 'lon': 20}]
    (root / 'world_summary.json').write_text(json.dumps(summary))
    (root / 'overrides.json').write_text(json.dumps({'custom_pois': [
        {'id': 'authored', 'name': 'Broken gate', 'kind': 'Ruined castle', 'lat': 5, 'lon': -10},
        {'id': 'untyped', 'name': 'Ruins in a name alone', 'lat': -5, 'lon': 10},
    ]}))
    (root / 'terrain_import_recipe.json').write_text(json.dumps({'drawn_canvas': {'markers': [
        {'type': 'ruins', 'name': 'Imported site', 'lat': 0, 'lon': 179.9},
    ]}}))
    src = rs.Source(str(root))
    src.cartography_lore = build_lore_overlay(str(root), prepare=False)
    records = {row['id']: row for row in c.lore_records(src, 'landmarks')}
    assert records['generated']['kind'] == 'sunken'
    assert records['authored']['kind'] == 'Ruined castle'
    assert records['imported_marker_1']['kind'] == 'ruins marker'
    assert records['untyped']['kind'] == 'story_pins'
    image = draw(src, plan())
    assert image[..., 3].any()
    # Occupied settlement data has not acquired a ruin state or new members.
    assert c.settlement_records(src, 512)[0] == c.settlement_records(rs.Source(str(root)), 512)[0]
