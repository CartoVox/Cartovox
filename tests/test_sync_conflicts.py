"""Visible provider editions, review races and lossless bounded resolution."""
import json
from pathlib import Path
import pytest
from world import sync_conflicts as sync


@pytest.mark.parametrize('name,provider',[('lore_overrides (Mara conflicted copy 2026-10-05).json','Dropbox'),('lore_overrides.sync-conflict-20261005-120000-DEVICE.json','Syncthing'),('lore_overrides 2.json','iCloud numbered edition'),('.lore_overrides.json.icloud','iCloud download placeholder')])
def test_provider_names_detect_canonical_author_file(tmp_path,name,provider):
    (tmp_path/'lore_overrides.json').write_text('{}')
    (tmp_path/name).write_text('{"notes":"both"}')
    report=sync.scan(tmp_path)
    assert not report['writable'] and report['conflicts'][0]['provider']==provider
    assert report['conflicts'][0]['canonical']=='lore_overrides.json'


def test_ordinary_numbered_notes_and_derived_cache_are_not_conflicts(tmp_path):
    (tmp_path/'Chapter.md').write_text('one');(tmp_path/'Chapter 2.md').write_text('two')
    cache=tmp_path/'.render-cache';cache.mkdir();(cache/'x (conflicted copy).png').write_bytes(b'x')
    assert sync.scan(tmp_path)['writable']


def test_keep_current_retains_both_json_editions_and_backup_recovery(tmp_path):
    (tmp_path/'lore_overrides.json').write_text('{"notes":"current"}')
    name='lore_overrides (conflicted copy).json';(tmp_path/name).write_text('{"notes":"incoming"}')
    review=sync.preview(tmp_path,name)
    assert review['choices']==['keep-current']
    result=sync.resolve(tmp_path,name,review['token'],'keep-current')
    assert result['writable'] and (tmp_path/'lore_overrides.json').read_text()=='{"notes":"current"}'
    preserved=tmp_path/result['recovery']
    assert (preserved/'incoming.json').read_text()=='{"notes":"incoming"}'
    assert (preserved/'source-edition.json').read_text()=='{"notes":"incoming"}'
    from world.project_backup import _world_files
    assert any(relative.endswith('incoming.json') for _,relative in _world_files(str(tmp_path)))


def test_markdown_choice_preserves_canonical_before_publication(tmp_path):
    (tmp_path/'Page.md').write_text('# Current\nmy edition')
    name='Page.sync-conflict-20261005-120000-DEVICE.md';(tmp_path/name).write_text('# Incoming\nphone edition')
    review=sync.preview(tmp_path,name)
    result=sync.resolve(tmp_path,name,review['token'],'use-incoming')
    assert (tmp_path/'Page.md').read_text().startswith('# Incoming')
    recovery=tmp_path/result['recovery']
    assert (recovery/'canonical-at-resolution.md').read_text().startswith('# Current')
    (tmp_path/'Page.md').write_text('later in-place editor')
    assert (recovery/'incoming.md').read_text().startswith('# Incoming')


def test_changed_review_refuses_and_leaves_originals(tmp_path):
    (tmp_path/'Page.md').write_text('current')
    name='Page (conflicted copy).md';(tmp_path/name).write_text('incoming')
    review=sync.preview(tmp_path,name);(tmp_path/'Page.md').write_text('new current')
    with pytest.raises(sync.SyncConflict):sync.resolve(tmp_path,name,review['token'],'use-incoming')
    assert (tmp_path/name).read_text()=='incoming' and (tmp_path/'Page.md').read_text()=='new current'


def test_symlink_and_placeholder_never_promoted(tmp_path):
    (tmp_path/'Page.md').write_text('current');(tmp_path/'Page (conflicted copy).md').symlink_to(tmp_path/'Page.md')
    report=sync.scan(tmp_path);assert report['conflicts'][0]['error']
    with pytest.raises(ValueError):sync.preview(tmp_path,'Page (conflicted copy).md')
    (tmp_path/'.Page.md.icloud').write_bytes(b'placeholder')
    with pytest.raises(ValueError,match='Download'):sync.preview(tmp_path,'.Page.md.icloud')


def test_managed_chapter_copies_keep_history_with_their_editor(tmp_path):
    book=tmp_path/'codex'/'novels'/'book-test';book.mkdir(parents=True)
    (book/'Chapter.md').write_text('current book text')
    incoming=book/'Chapter (conflicted copy).md';incoming.write_text('incoming book text')
    report=sync.preview(tmp_path,incoming.relative_to(tmp_path).as_posix())
    assert report['choices']==['keep-current'] and 'their own editors' in report['note']


def test_last_moment_incoming_replacement_is_preserved(tmp_path,monkeypatch):
    (tmp_path/'Page.md').write_text('current')
    name='Page (conflicted copy).md';incoming=tmp_path/name;incoming.write_text('incoming')
    review=sync.preview(tmp_path,name);original=sync.os.rename
    def race(source,target):
        if Path(source)==incoming:incoming.write_text('arrived after review')
        return original(source,target)
    monkeypatch.setattr(sync.os,'rename',race)
    with pytest.raises(sync.SyncConflict,match='incoming edition changed'):
        sync.resolve(tmp_path,name,review['token'],'use-incoming')
    assert (tmp_path/'Page.md').read_text()=='current'
    assert incoming.read_text()=='arrived after review'
    assert any(path.read_text()=='incoming' for path in (tmp_path/'.sync-preserved').glob('*/incoming.md'))
    assert any(path.read_text()=='arrived after review' for path in (tmp_path/'.sync-preserved').glob('*/source-edition.md'))
    incoming.write_text('later in-place edit')
    assert any(path.read_text()=='arrived after review' for path in (tmp_path/'.sync-preserved').glob('*/source-edition.md'))


def test_arriving_canonical_edition_is_never_replaced(tmp_path,monkeypatch):
    current=tmp_path/'Page.md';current.write_text('current')
    name='Page (conflicted copy).md';(tmp_path/name).write_text('incoming')
    review=sync.preview(tmp_path,name);original=sync.os.rename
    def race(source,target):
        result=original(source,target)
        if Path(source)==current:current.write_text('arrived during publication')
        return result
    monkeypatch.setattr(sync.os,'rename',race)
    with pytest.raises(sync.SyncConflict,match='arrived during publication'):
        sync.resolve(tmp_path,name,review['token'],'use-incoming')
    assert current.read_text()=='arrived during publication'
    assert any(path.read_text()=='current' for path in (tmp_path/'.sync-preserved').glob('*/canonical-at-resolution.md'))
    assert any(path.read_text()=='incoming' for path in (tmp_path/'.sync-preserved').glob('*/incoming.md'))


def test_canonical_changed_at_capture_is_restored_without_sharing_recovery_inode(tmp_path,monkeypatch):
    current=tmp_path/'Page.md';current.write_text('current')
    name='Page (conflicted copy).md';(tmp_path/name).write_text('incoming')
    review=sync.preview(tmp_path,name);original=sync.os.rename
    def race(source,target):
        if Path(source)==current:current.write_text('last-minute current')
        return original(source,target)
    monkeypatch.setattr(sync.os,'rename',race)
    with pytest.raises(sync.SyncConflict,match='current edition changed'):
        sync.resolve(tmp_path,name,review['token'],'use-incoming')
    assert current.read_text()=='last-minute current'
    current.write_text('later author edit')
    assert any(path.read_text()=='last-minute current' for path in (tmp_path/'.sync-preserved').glob('*/canonical-at-resolution.md'))


def test_failed_new_text_publication_restores_prior_canonical(tmp_path,monkeypatch):
    current=tmp_path/'Page.md';current.write_text('current')
    name='Page (conflicted copy).md';(tmp_path/name).write_text('incoming')
    review=sync.preview(tmp_path,name);original=sync._publish_copy
    def fail(source,target):
        if source.name=='incoming.md':raise OSError('disk unavailable')
        return original(source,target)
    monkeypatch.setattr(sync,'_publish_copy',fail)
    with pytest.raises(OSError,match='disk unavailable'):
        sync.resolve(tmp_path,name,review['token'],'use-incoming')
    assert current.read_text()=='current'
    assert any(path.read_text()=='incoming' for path in (tmp_path/'.sync-preserved').glob('*/incoming.md'))


def test_rebuild_rollback_does_not_remove_session_or_recovery(tmp_path):
    from world.precommit_hold import PreCommitHold
    from world.storage import classify_path, backup_excludes
    hold=PreCommitHold(str(tmp_path))
    marker=tmp_path/'.cartovox-edit-session.json';marker.write_text('{}')
    recovery=tmp_path/sync.PRESERVED;recovery.mkdir();(recovery/'incoming.md').write_text('retained')
    hold.restore()
    assert marker.exists() and (recovery/'incoming.md').read_text()=='retained'
    assert classify_path('.sync-preserved/incoming.md')=='authored'
    assert backup_excludes('.cartovox-edit-session.json')
