"""Harness cleanup cannot follow a symlink into another library."""
from e2e.library_state import OWNER, reset_library


def test_reset_removes_all_journey_state_but_preserves_external_targets(tmp_path):
    root = tmp_path / 'harness'; root.mkdir()
    (root / OWNER).write_text(str(root.resolve()))
    for name in ('worlds/generated-world', 'world-collection/rare-card', 'drawing-drafts/new', 'unknown/cache'):
        file = root / name; file.parent.mkdir(parents=True, exist_ok=True); file.write_text(name)
    external = tmp_path / 'unrelated'; external.mkdir()
    (external / 'edited-world').write_text('Keep authored data')
    (root / 'linked-library').symlink_to(external, target_is_directory=True)
    reset_library(root)
    assert list(root.iterdir()) == [root / OWNER]
    assert (external / 'edited-world').read_text() == 'Keep authored data'


def test_unowned_library_is_never_cleaned(tmp_path):
    import pytest
    (tmp_path / OWNER).write_text('some other owner')
    authored = tmp_path / 'world.json'; authored.write_text('Keep authored data')
    with pytest.raises(ValueError, match='not owned'):
        reset_library(tmp_path)
    assert authored.read_text() == 'Keep authored data'


def test_library_drain_joins_warm_writer_started_by_finishing_generation(tmp_path):
    import threading

    from e2e.library_state import drain_library_writers

    root = tmp_path / 'harness'
    root.mkdir()
    (root / OWNER).write_text(str(root.resolve()))
    release_generation = threading.Event()
    release_write = threading.Event()
    joining_generation = threading.Event()
    joining_writer = threading.Event()

    def write():
        release_write.wait()
        (root / 'late-cache').write_text('finished')

    def build():
        release_generation.wait()
        writer.start()

    class ObservedThread(threading.Thread):
        def __init__(self, name, target, joining):
            super().__init__(name=name, target=target, daemon=True)
            self.joining = joining

        def join(self, timeout=None):
            self.joining.set()
            super().join(timeout)

    writer = ObservedThread('kept-answers-fixture', write, joining_writer)
    generation = ObservedThread('cartovox-generation-fixture', build, joining_generation)
    issues = []

    def clean():
        try:
            drain_library_writers(timeout=5)
            reset_library(root)
        except BaseException as error:
            issues.append(error)

    generation.start()
    cleaner = threading.Thread(target=clean, daemon=True)
    cleaner.start()
    try:
        assert joining_generation.wait(5)
        release_generation.set()
        assert joining_writer.wait(5)
        assert cleaner.is_alive()
    finally:
        release_generation.set()
        release_write.set()
        cleaner.join(5)
        generation.join(5)
        writer.join(5)
    assert not cleaner.is_alive()
    assert not issues
    assert list(root.iterdir()) == [root / OWNER]


def test_library_drain_reports_only_its_unfinished_writers():
    import threading

    import pytest

    from e2e.library_state import drain_library_writers

    release = threading.Event()
    unrelated = threading.Thread(name='unrelated-test-thread', target=release.wait)
    writer = threading.Thread(name='cartovox-open-warm', target=release.wait)
    unrelated.start()
    writer.start()
    try:
        with pytest.raises(TimeoutError, match=r"\['cartovox-open-warm'\]"):
            drain_library_writers(timeout=0)
        assert unrelated.is_alive()
    finally:
        release.set()
        writer.join(5)
        unrelated.join(5)
