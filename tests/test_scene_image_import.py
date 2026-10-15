"""Imported city/encounter images keep their source and an explicit world link."""
import base64
import io

import pytest
from PIL import Image

from world import scene_projects as scenes, map_documents
from world.scene_image_import import background
from studio_routes.scenes import dispatch_scene_route


def image_url(size=(640, 480), kind='PNG'):
    output = io.BytesIO()
    Image.new('RGB', size, '#aec0a1').save(output, format=kind)
    return f'data:image/{"jpeg" if kind == "JPEG" else "png"};base64,' + base64.b64encode(output.getvalue()).decode()


@pytest.mark.parametrize('size,kind', [((640, 480), 'PNG'), ((400, 800), 'JPEG'), ((900, 200), 'PNG')])
def test_existing_map_saves_and_reopens_without_cropping(tmp_path, monkeypatch, size, kind):
    monkeypatch.setattr(scenes, 'data_root', lambda: str(tmp_path))
    result = dispatch_scene_route('POST', '/api/scenes', body={'name': 'My city', 'image': image_url(size, kind)})
    assert result.status == 201
    scene = result.body['scene']
    assert scene['imported_map']
    folder = scenes.resolve(scene['id'])
    doc = map_documents.read_document(folder, 'composition')
    appearance = doc['settings']['appearance']
    reference = appearance['reference']
    assert (reference['width'], reference['height']) == size
    assert reference['locked'] and reference['export'] and reference['opacity'] == 1
    from world.map_scene import ratio
    x, y = ratio(appearance['scene']['canvas'])
    assert reference['width_percent'] * size[1] / size[0] <= 100 * y / x + 1e-6
    assert appearance['scene']['grid'] == 'none'
    restored = scenes.import_backup(base64.b64encode(scenes.export_backup(scene['id'])).decode())
    assert map_documents.read_document(scenes.resolve(restored['id']), 'composition')['settings'] == doc['settings']


def test_link_is_validated_before_an_import_becomes_visible(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, 'data_root', lambda: str(tmp_path))
    chosen = {'world_id': 'world_owned', 'world_created_at': 12, 'region_id': 'region_owned'}
    monkeypatch.setattr('world.scene_links.choose', lambda value: chosen)
    scene = scenes.create('Own map', image=image_url(), link={'world_id': 'world_owned', 'region_id': 'region_owned'})
    assert scene['link'] == chosen and scene['link_revision'] == 1
    def unavailable(value):
        raise ValueError('The selected world is unavailable')
    monkeypatch.setattr('world.scene_links.choose', unavailable)
    rejected = dispatch_scene_route('POST', '/api/scenes', body={'name': 'Other', 'image': image_url(), 'link': {'world_id': 'missing'}})
    assert rejected.status == 400
    assert len(list(scenes.root().glob('scene_*'))) == 1


@pytest.mark.parametrize('data', ['data:image/svg+xml;base64,PHN2Zz4=', 'data:image/png;base64,bm90IGEgbWFw', 'data:image/png;base64,!'])
def test_invalid_image_cannot_create_a_scene(tmp_path, monkeypatch, data):
    monkeypatch.setattr(scenes, 'data_root', lambda: str(tmp_path))
    assert dispatch_scene_route('POST', '/api/scenes', body={'name': 'Broken', 'image': data}).status == 400
    # The library lock initialises the empty namespace before the transaction;
    # a refused image leaves nothing in it: no scene, staging folder or trash.
    library = scenes.root()
    assert not library.exists() or not any(library.iterdir())


def test_pixel_bound_is_checked_before_decode():
    with pytest.raises(ValueError, match='16 million'):
        background('Oversized', image_url((5000, 4000)))
