"""What a saved scene's card in the library needs (hands-on U04).

Two cards could both read "My scene · Ljosgardr" with nothing else to tell
them apart. The library listing now says when each scene's map was last
saved and which version that is, and a thumbnail route draws that version.
"""
import pytest

from world import scene_projects as scenes, map_documents as docs, scene_hierarchy
from studio_routes import scenes as routes
from studio_routes.scenes import dispatch_scene_route
from test_map_objects import item


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, 'data_root', lambda: str(tmp_path))
    routes._THUMBNAILS.clear()
    return tmp_path


def test_the_listing_dates_each_scene_by_its_last_saved_map(library):
    first = scenes.create('My scene')
    second = scenes.create('My scene')
    folder = scenes.resolve(second['id'])
    document = docs.read_document(folder, 'composition')
    document['settings']['appearance']['objects'] = [item(kind='castle', y=40)]
    saved = docs.save_document(folder, document)
    rows = {row['id']: row for row in dispatch_scene_route('GET', '/api/scenes').body['scenes']}
    assert rows[first['id']]['map_revision'] == 1
    assert rows[second['id']]['map_revision'] == 2
    assert rows[second['id']]['modified_at'] >= rows[first['id']]['modified_at']
    assert rows[second['id']]['modified_at'] == docs.read_document(folder, 'composition')['saved_at']
    assert saved


def test_the_hierarchy_still_reads_plain_scene_rows(library):
    # The dates are added for the library's cards only: the hierarchy
    # compares saved scene records, and a dated row is not one.
    parent = scenes.create('Keep')
    child = scenes.create('Hall', parent_id=parent['id'])
    assert 'modified_at' not in scenes.listing()['scenes'][0]
    children = scene_hierarchy.read(parent['id'])['children']
    assert [row['id'] for row in children] == [child['id']]


def test_a_thumbnail_is_a_small_picture_of_the_saved_version(library):
    scene = scenes.create('Tower', 'wide')
    url = f"/api/scenes/{scene['id']}/thumbnail"
    picture = dispatch_scene_route('GET', url)
    assert picture.status == 200 and picture.content_type == 'image/png'
    assert picture.body.startswith(b'\x89PNG')
    width = int.from_bytes(picture.body[16:20], 'big')
    assert width == routes.THUMBNAIL_WIDTH
    # One version, one picture: asked again, it is not drawn again.
    assert dispatch_scene_route('GET', url).body is picture.body
    folder = scenes.resolve(scene['id'])
    document = docs.read_document(folder, 'composition')
    document['settings']['appearance']['objects'] = [item(kind='castle', y=40)]
    docs.save_document(folder, document)
    assert dispatch_scene_route('GET', url).body != picture.body


def test_a_missing_scene_has_no_thumbnail(library):
    assert dispatch_scene_route('GET', '/api/scenes/scene_' + '0' * 32 + '/thumbnail').status == 404
