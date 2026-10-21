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
