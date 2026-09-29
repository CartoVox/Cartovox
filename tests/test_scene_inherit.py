"""A child scene follows its parent's place, sun and dark until it sets its own."""
import hashlib
import json

import pytest

from studio_routes.scenes import dispatch_scene_route
from world import map_documents as docs, scene_inherit as inherit, scene_projects as scenes
from world.scene_height import DEFAULT as SUN


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, 'data_root', lambda: str(tmp_path))
    return tmp_path


LINK = {'world_id': 'w1', 'world_created_at': 1.0, 'world_revision': 'r1', 'world_name': 'Aster',
        'region_id': '', 'region_name': '', 'feature_id': 'f1', 'feature_name': 'Ashford'}


def appearance(identifier, document='composition'):
    return docs.read_document(scenes.resolve(identifier), document)['settings']['appearance']


def save_map(identifier, **changes):
    """Save the scene's main map through the route, as the studio does."""
    folder = scenes.resolve(identifier)
    current = docs.read_document(folder, 'composition')
    settings = dict(current['settings'])
    settings['appearance'] = {**settings['appearance'], **changes}
    response = dispatch_scene_route('POST', f'/api/scenes/{identifier}/map-documents', body={
        'id': 'composition', 'revision': current['revision'], 'name': current['name'], 'settings': settings})
    assert response.status == 200, response.body
    return response


def evening():
    return {'scene_sun': {**SUN, 'enabled': True, 'azimuth': 260.0, 'altitude': 12.0},
            'lighting': {'enabled': True, 'darkness': .6, 'shade': '#101830',
                         'lights': [{'id': 'lamp', 'name': 'Lamp', 'x': 20, 'y': 20}]}}


def test_a_new_child_starts_in_its_parents_place_time_and_dark(library):
    town = scenes.create('Ashford')
    folder = scenes.resolve(town['id'])
    meta = scenes.metadata(folder)
    meta.update(link=LINK, link_revision=1)
    (folder / 'scene.json').write_text(json.dumps(meta))
    save_map(town['id'], **evening())
    inn = scenes.create('The inn', 'square', town['id'])
    meta = scenes.metadata(scenes.resolve(inn['id']))
    assert meta['inherit'] == ['place', 'sun', 'lighting'] and meta['link'] == LINK
    child = appearance(inn['id'])
    assert child['scene_sun']['azimuth'] == 260 and child['scene_sun']['enabled'] is True
    # The dark, not the lamps: a lamp stands on the parent's sheet.
    assert child['lighting']['darkness'] == .6 and child['lighting']['lights'] == []
    assert child['scene']['canvas'] == 'square'
    assert dispatch_scene_route('GET', f"/api/scenes/{inn['id']}/hierarchy").body['inherit'] == list(inherit.PARTS)


def test_the_parents_changes_reach_every_child_that_follows_until_it_sets_its_own(library):
    town = scenes.create('Ashford')
    inn = scenes.create('The inn', 'square', town['id'])
    cellar = scenes.create('The cellar', 'square', inn['id'])
    save_map(town['id'], **evening())
    for identifier in (inn['id'], cellar['id']):
        assert appearance(identifier)['scene_sun']['azimuth'] == 260
        assert appearance(identifier)['lighting']['shade'] == '#101830'
    # The inn sets its own sun: it stops following the sun, but not the dark.
    save_map(inn['id'], scene_sun={**appearance(inn['id'])['scene_sun'], 'azimuth': 90.0})
    assert scenes.metadata(scenes.resolve(inn['id']))['inherit'] == ['place', 'lighting']
    # The cellar follows the inn, so it has the inn's own sun now.
    assert appearance(cellar['id'])['scene_sun']['azimuth'] == 90
    save_map(town['id'], scene_sun={**appearance(town['id'])['scene_sun'], 'azimuth': 200.0},
             lighting={**appearance(town['id'])['lighting'], 'darkness': .3})
    assert appearance(inn['id'])['scene_sun']['azimuth'] == 90
    assert appearance(inn['id'])['lighting']['darkness'] == .3
    assert appearance(cellar['id'])['lighting']['darkness'] == .3
    # Following the sun again takes the parent's back, and passes it on.
    revision = dispatch_scene_route('GET', f"/api/scenes/{inn['id']}/hierarchy").body['revision']
    response = dispatch_scene_route('POST', f"/api/scenes/{inn['id']}/hierarchy",
                                    body={'revision': revision, 'inherit': ['place', 'sun', 'lighting']})
    assert response.status == 200 and response.body['inherit'] == ['place', 'sun', 'lighting']
    assert appearance(inn['id'])['scene_sun']['azimuth'] == 200
    assert appearance(cellar['id'])['scene_sun']['azimuth'] == 200
    stale = dispatch_scene_route('POST', f"/api/scenes/{inn['id']}/hierarchy",
                                 body={'revision': revision, 'inherit': []})
    assert stale.status == 409
    top = dispatch_scene_route('POST', f"/api/scenes/{town['id']}/hierarchy", body={'revision': 0, 'inherit': []})
    assert top.status == 400


def test_the_place_follows_the_parent_and_a_hand_made_link_keeps_its_own(library):
    town = scenes.create('Ashford')
    inn = scenes.create('The inn', 'square', town['id'])
    folder = scenes.resolve(town['id'])
    meta = scenes.metadata(folder)
    meta.update(link=LINK, link_revision=1)
    (folder / 'scene.json').write_text(json.dumps(meta))
    inherit.propagate(folder)
    assert scenes.metadata(scenes.resolve(inn['id']))['link'] == LINK
    inherit.own_place(scenes.resolve(inn['id']))
    meta.update(link={**LINK, 'feature_id': 'f2', 'feature_name': 'Brindle'}, link_revision=2)
    (folder / 'scene.json').write_text(json.dumps(meta))
    inherit.propagate(folder)
    assert scenes.metadata(scenes.resolve(inn['id']))['link'] == LINK


def fingerprint(folder):
    return {path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(folder.rglob('*')) if path.is_file()}


def test_scenes_that_follow_nothing_are_left_exactly_as_they_were(library):
    town = scenes.create('Ashford')
    older = scenes.create('An older child', 'square', town['id'])
    # A child made before following existed has no "inherit" at all.
    folder = scenes.resolve(older['id'])
    meta = scenes.metadata(folder)
    meta.pop('inherit')
    (folder / 'scene.json').write_text(json.dumps(meta))
    lone = scenes.create('Elsewhere')
    before = {name: fingerprint(scenes.resolve(identifier)) for name, identifier in
              (('older', older['id']), ('lone', lone['id']))}
    save_map(town['id'], **evening())
    after = {name: fingerprint(scenes.resolve(identifier)) for name, identifier in
             (('older', older['id']), ('lone', lone['id']))}
    assert after == before
    assert dispatch_scene_route('GET', f"/api/scenes/{older['id']}/hierarchy").body['inherit'] == []


def test_a_new_map_in_a_child_keeps_following_and_takes_the_parents_sun(library):
    town = scenes.create('Ashford')
    save_map(town['id'], **evening())
    inn = scenes.create('The inn', 'square', town['id'])
    folder = scenes.resolve(inn['id'])
    current = docs.read_document(folder, 'composition')
    settings = {**current['settings'], 'appearance': {**current['settings']['appearance'], 'scene_sun': dict(SUN)}}
    response = dispatch_scene_route('POST', f"/api/scenes/{inn['id']}/map-documents", body={
        'id': 'upstairs', 'revision': 0, 'name': 'Upstairs', 'settings': settings})
    assert response.status == 200, response.body
    # A new map had no sun of its own before: it is not the author's choice.
    assert scenes.metadata(folder)['inherit'] == ['place', 'sun', 'lighting']
    assert appearance(inn['id'], 'upstairs')['scene_sun']['azimuth'] == 260
    # The reply is the version that now stands, so the next save is not a conflict.
    assert response.body['document']['revision'] == docs.read_document(folder, 'upstairs')['revision'] == 2
    assert response.body['document']['settings']['appearance']['scene_sun']['azimuth'] == 260


def test_a_map_that_fell_behind_keeps_following_until_the_author_sets_the_sun(library):
    town = scenes.create('Ashford')
    inn = scenes.create('The inn', 'square', town['id'])
    folder = scenes.resolve(inn['id'])
    # The town turns to evening but the inn's map misses it (a failed update).
    save_map(town['id'], **evening())
    current = docs.read_document(folder, 'composition')
    stale = {**current['settings'], 'appearance': {**current['settings']['appearance'], 'scene_sun': dict(SUN)}}
    docs.save_document(folder, {'id': 'composition', 'revision': current['revision'], 'name': current['name'],
                                'settings': stale})
    # Saving the inn for something else is not setting its sun.
    save_map(inn['id'], objects=[])
    assert scenes.metadata(folder)['inherit'] == ['place', 'sun', 'lighting']
    save_map(town['id'], scene_sun={**appearance(town['id'])['scene_sun'], 'azimuth': 200.0})
    assert appearance(inn['id'])['scene_sun']['azimuth'] == 200
    # Setting it is.
    save_map(inn['id'], scene_sun={**appearance(inn['id'])['scene_sun'], 'azimuth': 45.0})
    assert scenes.metadata(folder)['inherit'] == ['place', 'lighting']
