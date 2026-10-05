"""Plotline/character metadata is durable author content, separate from prose."""
import hashlib
import json
from pathlib import Path

import pytest

from world.manuscript import create_book, create_chapter, read_chapter, update_manuscript
from world.manuscript.base import ManuscriptError
from world.manuscript.scenes import normalise_scene, normalise_scene_tags


@pytest.fixture
def book(tmp_path):
    (tmp_path / 'world_data.npz').write_bytes(b'unchanged physical inputs')
    create_book(str(tmp_path), 'Book')
    create_chapter(str(tmp_path), 'Book', 'First',
                   markdown='Opening.\n\n<!-- atlas:scene id=s1 -->\n\nThe vow.\n')
    return tmp_path


def set_details(book, details):
    return update_manuscript(str(book), {'action': 'set_scene', 'book': 'Book',
        'chapter': 'First', 'scene': 's1', 'details': details})


def test_plotlines_and_participants_round_trip_without_rewriting_prose_or_world(book):
    original = read_chapter(str(book), 'Book', 'First')
    before = hashlib.sha256((book / 'world_data.npz').read_bytes()).hexdigest()
    result = set_details(book, {'plotlines': ['The vow', ' THE VOW ', 'Sea voyage'],
                               'characters': 'Mara, Íñigo, Mara', 'pov': 'Mara'})
    scene = result['book']['chapters'][0]['scenes'][1]
    assert scene['plotlines'] == ['The vow', 'Sea voyage']
    assert scene['characters'] == ['Mara', 'Íñigo']
    reread = read_chapter(str(book), 'Book', 'First')
    assert reread['scenes'][1]['plotlines'] == scene['plotlines']
    assert reread['scenes'][1]['characters'] == scene['characters']
    assert reread['markdown'] == original['markdown'] and reread['version'] == original['version']
    manifest = json.loads((book / 'codex/novels/Book/manuscript.json').read_text())
    assert manifest['chapters'][0]['scenes'][0]['plotlines'] == scene['plotlines']
    assert hashlib.sha256((book / 'world_data.npz').read_bytes()).hexdigest() == before
    set_details(book, {'title': 'Renamed scene'})
    assert read_chapter(str(book), 'Book', 'First')['scenes'][1]['plotlines'] == scene['plotlines']
    set_details(book, {'plotlines': '', 'characters': []})
    cleared = read_chapter(str(book), 'Book', 'First')['scenes'][1]
    assert cleared['plotlines'] == cleared['characters'] == []


@pytest.mark.parametrize('bad', [True, {'name': 'bad'}, ['valid', 5], ['x' * 81], ['name, second'],
                               [f'Plot {i}' for i in range(17)]])
def test_invalid_tags_leave_manifest_and_prose_unchanged(book, bad):
    paths = [book / 'codex/novels/Book/manuscript.json', book / 'codex/novels/Book/First.md']
    before = [path.read_bytes() for path in paths]
    with pytest.raises(ManuscriptError):
        set_details(book, {'plotlines': bad})
    assert [path.read_bytes() for path in paths] == before


def test_old_and_damaged_metadata_has_explicit_bounded_tag_defaults():
    assert normalise_scene({'id': 'open'})['plotlines'] == []
    assert normalise_scene({'id': 'open', 'characters': 7})['characters'] == []
    assert normalise_scene_tags(['Name', ' name ', '\x00', 'Café']) == ['Name', 'Café']
    assert len(normalise_scene_tags([f'Plot {i}' for i in range(40)])) == 16


def test_writing_transfer_preserves_scene_plotlines_and_participants(tmp_path):
    from test_gazetteer import build_world
    from world.manuscript.export import export_book
    from world.manuscript.transfer import read_transfer
    world = build_world(tmp_path)
    create_book(str(world), 'Book')
    create_chapter(str(world), 'Book', 'First', markdown='A promise.\n')
    update_manuscript(str(world), {'action': 'set_scene', 'book': 'Book', 'chapter': 'First',
        'scene': 'open', 'details': {'plotlines': ['The vow'], 'characters': ['Mara', 'Íñigo']}})
    before = (world / 'world_data.npz').read_bytes()
    exported = export_book(str(world), 'Book', 'scrivener')
    transfer = read_transfer(Path(exported['path']).read_bytes())
    scene = transfer['sections'][0]['scenes'][0]
    assert scene['plotlines'] == ['The vow'] and scene['characters'] == ['Mara', 'Íñigo']
    assert transfer['sections'][0]['markdown'] == 'A promise.\n'
    assert (world / 'world_data.npz').read_bytes() == before
