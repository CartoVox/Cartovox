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


def test_legacy_scene_transaction_cannot_invert_project_mutex(tmp_path):
    """A scene read holds the legacy mutex while a direct save wants both."""
    import threading
    from world.document_lock import document_lock
    from world.map_documents import LOCK
    ready=threading.Event();attempting=threading.Event();inside=threading.Event();errors=[]
    def legacy():
        try:
            with LOCK:
                ready.set();assert attempting.wait(1)
                # Previously the other worker could hold the project mutex
                # while waiting for LOCK, leaving this nested read stuck.
                inside.wait(.1)
                with document_lock(tmp_path,timeout=.5):pass
        except BaseException as error:errors.append(error)
    def direct():
        try:
            assert ready.wait(1);attempting.set()
            with document_lock(tmp_path,timeout=1):
                inside.set()
                with LOCK:pass
        except BaseException as error:errors.append(error)
    workers=[threading.Thread(target=legacy),threading.Thread(target=direct)]
    for worker in workers:worker.start()
    for worker in workers:worker.join(2);assert not worker.is_alive()
    assert not errors and inside.is_set()


def test_waiting_read_is_reentrant_and_releases_after_failure(tmp_path):
    with pytest.raises(RuntimeError, match='reading failed'):
        with document_lock(tmp_path, timeout=None):
            with document_lock(tmp_path, timeout=0):
                raise RuntimeError('reading failed')
    with document_lock(tmp_path, timeout=0):
        pass


def test_waiting_read_acquires_after_other_process_dies(tmp_path):
    import threading
    context = multiprocessing.get_context('spawn')
    entered, release = context.Event(), context.Event()
    child = context.Process(target=worker, args=(str(tmp_path), entered, release))
    child.start()
    acquired, errors = threading.Event(), []

    def read():
        try:
            with document_lock(tmp_path, timeout=None):
                acquired.set()
        except BaseException as error:
            errors.append(error)

    reader = threading.Thread(target=read)
    try:
        assert entered.wait(5)
        inode = lock_path(tmp_path).stat().st_ino
        reader.start()
        assert not acquired.wait(.1)
        child.terminate()
        child.join(5)
        reader.join(5)
        assert acquired.is_set() and not reader.is_alive() and not errors
        assert lock_path(tmp_path).stat().st_ino == inode
    finally:
        if child.is_alive():
            child.terminate()
        child.join(5)
        if reader.ident is not None:
            reader.join(5)
