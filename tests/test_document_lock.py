"""Real child processes, reentrancy and abandoned OS locks."""
import multiprocessing
from pathlib import Path
import pytest
from world.document_lock import DocumentBusy, lock_path, document_lock


def worker(directory, entered, release):
    with document_lock(directory):
        entered.set();release.wait(5)


def test_another_process_waits_and_can_retry_after_release(tmp_path):
    context=multiprocessing.get_context('spawn')
    entered=context.Event();release=context.Event()
    child=context.Process(target=worker,args=(str(tmp_path),entered,release))
    child.start()
    try:
        assert entered.wait(5)
        with pytest.raises(DocumentBusy):
            with document_lock(tmp_path,timeout=.1):pass
        release.set();child.join(5);assert child.exitcode==0
        with document_lock(tmp_path,timeout=.1):
            with document_lock(tmp_path,timeout=0):pass
    finally:
        release.set()
        if child.is_alive():child.terminate()
        child.join(5)


def test_process_death_releases_lock_without_deleting_inode(tmp_path):
    context=multiprocessing.get_context('spawn');entered=context.Event();release=context.Event()
    child=context.Process(target=worker,args=(str(tmp_path),entered,release));child.start()
    try:
        assert entered.wait(5)
        inode=lock_path(tmp_path).stat().st_ino
        child.terminate();child.join(5)
        with document_lock(tmp_path,timeout=.1):pass
        assert lock_path(tmp_path).stat().st_ino==inode
    finally:
        if child.is_alive():child.terminate()
        child.join(5)


def test_symlink_cannot_redirect_lock_and_body_failure_releases(tmp_path):
    outside=tmp_path/'outside';outside.write_text('keep')
    with document_lock(tmp_path):pass
    lock_path(tmp_path).unlink()
    lock_path(tmp_path).symlink_to(outside)
    with pytest.raises(ValueError):
        with document_lock(tmp_path):pass
    assert outside.read_text()=='keep'
    lock_path(tmp_path).unlink()
    with pytest.raises(RuntimeError):
        with document_lock(tmp_path):raise RuntimeError('test interrupted')
    with document_lock(tmp_path,timeout=0):pass
