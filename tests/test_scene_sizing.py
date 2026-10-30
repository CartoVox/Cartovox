"""A blank scene is made at the size it is played at (hands-on R15).

A new scene was always forty columns of five feet, 200 ft across, so a
60 ft chamber had to be drawn as 30% of a sheet. The library's form now
sends the scene's width and grid, and the scene starts on that grid.
"""
import pytest

from world import scene_projects as scenes, map_documents as docs
from studio_routes.scenes import dispatch_scene_route


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, 'data_root', lambda: str(tmp_path))
    return tmp_path


def scene_settings(identifier):
    return docs.read_document(scenes.resolve(identifier), 'composition')['settings']['appearance']['scene']


def test_a_chamber_starts_on_its_own_grid(library):
    made = dispatch_scene_route('POST', '/api/scenes', body={
        'name': 'Upper chamber', 'canvas': 'square', 'grid': {'columns': 12, 'cell_size': 5, 'unit': 'ft'}})
    assert made.status == 201
    scene = scene_settings(made.body['scene']['id'])
    assert (scene['columns'], scene['cell_size'], scene['unit']) == (12, 5, 'ft')
    assert scene['columns'] * scene['cell_size'] == 60


def test_a_metre_grid_keeps_its_fraction(library):
    made = scenes.create('Courtyard', grid={'columns': 20, 'cell_size': 1.5, 'unit': 'm'})
    scene = scene_settings(made['id'])
    assert (scene['columns'], scene['cell_size'], scene['unit']) == (20, 1.5, 'm')


def test_a_scene_without_a_size_keeps_the_battle_map_default(library):
    scene = scene_settings(scenes.create('Default')['id'])
    assert (scene['columns'], scene['cell_size'], scene['unit']) == (40, 5, 'ft')


@pytest.mark.parametrize('grid', [
    # A drawn scene starts at ten columns; only a region's campaign table
    # (R5) may be narrower.
    {'columns': 6, 'cell_size': 5, 'unit': 'ft'},
    {'columns': 1, 'cell_size': 5, 'unit': 'ft'},
    {'columns': 12, 'cell_size': 5, 'unit': 'yards'},
    {'columns': 12.5, 'cell_size': 5, 'unit': 'ft'},
    {'columns': 12, 'cell_size': 5, 'unit': 'ft', 'canvas': 'wide'},
    [12, 5, 'ft'],
])
def test_a_grid_the_scene_cannot_hold_is_refused_and_nothing_is_made(library, grid):
    assert dispatch_scene_route('POST', '/api/scenes', body={'name': 'Bad', 'grid': grid}).status == 400
    assert scenes.listing()['scenes'] == []
