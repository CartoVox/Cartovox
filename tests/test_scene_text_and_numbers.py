"""Scene files read back on Windows, and scene requests with absurd numbers are refused."""
import pathlib

import pytest

from studio_routes.scenes import dispatch_scene_route
from world import scene_fog, scene_hotspots, scene_projects as scenes, scene_views

NAME = 'Álfheim’s gate'


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, 'data_root', lambda: str(tmp_path))
    return tmp_path


@pytest.fixture
def windows_locale(monkeypatch):
    """``read_text()`` without an encoding decodes as Windows' cp1252 does."""
    real = pathlib.Path.read_text

    def read_text(self, encoding=None, errors=None, **extra):
        return real(self, encoding or 'cp1252', errors, **extra)
    monkeypatch.setattr(pathlib.Path, 'read_text', read_text)


def viewpoint(**changes):
    return {'id': 'v1', 'name': NAME, 'document': 'composition', 'level': 0, 'mode': 'plan', 'zoom': 1,
            'x': 50, 'y': 50, 'view': 'auto', **changes}


def test_scene_files_with_accents_read_back_under_a_windows_locale(library, windows_locale):
    scene = scenes.create(NAME)
    folder = scenes.resolve(scene['id'])
    assert scenes.metadata(folder)['name'] == NAME
    saved = scene_views.save(scene['id'], {'revision': 0, 'action': 'save_view', 'view': viewpoint()})
    assert scene_views.read(scene['id'])['viewpoints'][0]['name'] == NAME == saved['viewpoints'][0]['name']
    target = {'id': scene['id'], 'name': NAME, 'created_at': scenes.metadata(folder)['created_at']}
    other = scenes.create('Elsewhere')
    scene_hotspots.save(other['id'], {'revision': 0, 'pins': [
        {'id': 'p1', 'document': 'composition', 'label': NAME, 'x': 10, 'y': 10,
         'target': target, 'source_target': None}]})
    assert scene_hotspots.read_folder(scenes.resolve(other['id']))['pins'][0]['label'] == NAME
    scene_fog.save(scene['id'], {'revision': 0, 'document': 'composition', 'action': 'reveal',
                                 'points': [[10, 10], [60, 10], [60, 60]]})
    assert scene_fog.read_folder(folder)['revision'] == 1


HUGE = 10 ** 400                                       # past any float: math.isfinite() overflows


@pytest.mark.parametrize('field', ['x', 'y'])
def test_a_viewpoint_far_off_the_sheet_is_refused_not_a_crash(library, field):
    scene = scenes.create('Tavern')
    response = dispatch_scene_route('POST', f"/api/scenes/{scene['id']}/views", body={
        'revision': 0, 'action': 'save_view', 'view': viewpoint(**{field: HUGE})})
    assert response.status == 400 and 'number from 0 to 100' in response.body['error']
    with pytest.raises(ValueError):
        scene_views.clean_viewpoint(viewpoint(**{field: -HUGE}))


def test_hotspots_fog_and_parents_with_huge_numbers_are_refused(library):
    scene = scenes.create('Tavern')
    other = scenes.create('Street')
    folder = scenes.resolve(other['id'])
    target = {'id': other['id'], 'name': 'Street', 'created_at': scenes.metadata(folder)['created_at']}
    pin = {'id': 'p1', 'document': 'composition', 'label': 'Out', 'x': HUGE, 'y': 10,
           'target': target, 'source_target': None}
    response = dispatch_scene_route('POST', f"/api/scenes/{scene['id']}/hotspots", body={'revision': 0, 'pins': [pin]})
    assert response.status == 400
    for body in ({'action': 'sight', 'x': HUGE, 'y': 5},
                 {'action': 'reveal', 'points': [[HUGE, 1], [5, 5], [1, 5]]}):
        response = dispatch_scene_route('POST', f"/api/scenes/{scene['id']}/fog",
                                        body={'revision': 0, 'document': 'composition', **body})
        assert response.status == 400, body
    # A whole-number creation time is still a creation time, however large;
    # it no longer crashes the check, it just names no live scene.
    far = {**pin, 'x': 10, 'target': {**target, 'created_at': HUGE}}
    response = dispatch_scene_route('POST', f"/api/scenes/{scene['id']}/hotspots", body={'revision': 0, 'pins': [far]})
    assert response.status in (200, 400)
    nan = {**pin, 'x': 10, 'target': {**target, 'created_at': float('inf')}}
    response = dispatch_scene_route('POST', f"/api/scenes/{scene['id']}/hotspots", body={'revision': 0, 'pins': [nan]})
    assert response.status == 400
