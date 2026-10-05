"""Phone notes are read, reviewed and undone without touching their source."""
import hashlib
from pathlib import Path
import pytest
from world import notes_inbox as inbox, vault_sync
from tests.professionalization_world import build_professionalization_world


@pytest.fixture
def capture(tmp_path,monkeypatch):
    data=tmp_path/'data';data.mkdir();monkeypatch.setattr(inbox.paths,'data_root',lambda:data)
    root=data/'inbox';root.mkdir();(root/'Phone.md').write_text('# Phone\nA ferry at dawn.')
    world=build_professionalization_world(tmp_path/'library')
    return root,world


def test_review_apply_retry_changed_capture_and_undo_keep_source(capture):
    root,world=capture;source=(root/'Phone.md').read_bytes()
    before=hashlib.sha256((world/'world_data.npz').read_bytes()).hexdigest()
    review=inbox.preview(str(world));assert len(review['items'])==1
    assert review['items'][0]['owner']=='author' and review['items'][0]['status']=='new'
    assert not (world/'codex'/'Notes inbox').exists()
    saved=inbox.apply(str(world),{'token':review['token']});assert len(saved['applied'])==1
    original=list((world/'codex'/'Notes inbox').glob('*.md'))[0]
    assert original.read_text()=='# Phone\nA ferry at dawn.'
    assert inbox.preview(str(world))['items']==[]
    (root/'Phone.md').write_text('# Phone\nA different ferry.')
    review=inbox.preview(str(world));inbox.apply(str(world),{'token':review['token']})
    assert len(list((world/'codex'/'Notes inbox').glob('*.md')))==2
    vault_sync.undo(str(world))
    assert len(list((world/'codex'/'Notes inbox').glob('*.md')))==1
    assert original.read_bytes()==source and (root/'Phone.md').read_text().endswith('different ferry.')
    assert hashlib.sha256((world/'world_data.npz').read_bytes()).hexdigest()==before


def test_changed_source_or_author_copy_requires_new_review(capture):
    root,world=capture;review=inbox.preview(str(world))
    (root/'Phone.md').write_text('arrived after review')
    with pytest.raises(vault_sync.Conflict):inbox.apply(str(world),{'token':review['token']})
    assert not (world/'codex'/'Notes inbox').exists()
    review=inbox.preview(str(world));inbox.apply(str(world),{'token':review['token']})
    page=next((world/'codex'/'Notes inbox').glob('*.md'));page.write_text('author expanded this')
    review=inbox.preview(str(world));item=review['items'][0]
    assert item['options']==['keep','copy'] and item['default']=='keep'
    with pytest.raises(ValueError):inbox.apply(str(world),{'token':review['token'],'decisions':{item['id']:'mine'}})
    inbox.apply(str(world),{'token':review['token'],'decisions':{item['id']:'copy'}})
    assert page.read_text()=='author expanded this'
    assert len(list(page.parent.glob('*.md')))==2


def test_capture_never_suggests_deletions_from_last_vault_export(capture):
    _root,world=capture
    from world.codex import pack_codex_vault
    pack_codex_vault(str(world))
    review=inbox.preview(str(world))
    assert all(item['status']!='missing' and item['path'].startswith('Notes inbox/') for item in review['items'])


def test_native_picker_is_only_path_selection_entry_and_preference_moves(capture,tmp_path):
    _root,world=capture
    chosen=tmp_path/'cloud';chosen.mkdir();(chosen/'Capture.txt').write_text('plain phone note')
    inbox.choose(chosen)
    assert inbox.status()['path']==str(chosen)
    review=inbox.preview(str(world));assert review['items'][0]['title'].startswith('Capture')
    from world.paths import _copy_world_library
    destination=tmp_path/'moved';destination.mkdir()
    _copy_world_library(inbox.paths.data_root(),destination)
    assert (destination/inbox.PREFERENCE).exists() and (destination/'inbox'/'Phone.md').exists()


def test_symlink_non_utf8_oversized_and_damaged_preferences_refuse(capture,tmp_path):
    root,world=capture
    outside=tmp_path/'outside.md';outside.write_text('private')
    (root/'Link.md').symlink_to(outside)
    with pytest.raises(ValueError,match='regular'):inbox.preview(str(world))
    (root/'Link.md').unlink();(root/'Phone.md').write_bytes(b'\xff')
    with pytest.raises(ValueError,match='UTF-8'):inbox.preview(str(world))
    (root/'Phone.md').write_bytes(b'x'*(inbox.MAX_PAGE+1))
    with pytest.raises(ValueError,match='limits'):inbox.status()
    (inbox.paths.data_root()/inbox.PREFERENCE).write_text('[]')
    with pytest.raises(ValueError,match='damaged'):inbox.status()
    (inbox.paths.data_root()/inbox.PREFERENCE).write_text('{damaged')
    with pytest.raises(ValueError,match='damaged'):inbox.status()
