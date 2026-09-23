"""The test run may not write into, delete from or move out of the real library."""
import os
import shutil
from pathlib import Path

import pytest

from library_roots import REAL_LIBRARY_ROOTS
from world.paths import LIBRARY_FOLDERS, project_root, user_data_root

ROOT = Path(__file__).resolve().parents[1]


def test_every_library_folder_is_guarded_in_the_checkout_and_the_installed_app():
    for base in (project_root(), user_data_root()):
        for name in LIBRARY_FOLDERS:
            assert os.path.realpath(str(Path(base) / name)) in REAL_LIBRARY_ROOTS
    assert {"worlds", "scenes", "structure-library", "artwork-library",
            "style-library"} <= set(LIBRARY_FOLDERS)


@pytest.mark.parametrize("folder", ["worlds", "scenes", "style-library"])
def test_removal_and_moves_out_of_the_real_library_are_refused(folder, tmp_path):
    # Nothing here exists; the guard refuses before the call reaches the disk.
    target = ROOT / folder / "never-created-by-a-test"
    for attempt in (lambda: shutil.rmtree(target),
                    lambda: os.unlink(target),
                    lambda: os.remove(target),
                    lambda: os.rmdir(target),
                    lambda: shutil.move(str(target), str(tmp_path / "moved")),
                    lambda: os.replace(target, tmp_path / "moved"),
                    lambda: os.replace(tmp_path / "staged", target),
                    lambda: os.rename(target, tmp_path / "moved")):
        with pytest.raises(AssertionError, match="real library"):
            attempt()


def test_the_same_calls_still_work_everywhere_else(tmp_path):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    (scratch / "a.txt").write_text("a", encoding="utf-8")
    os.replace(scratch / "a.txt", scratch / "b.txt")
    os.unlink(scratch / "b.txt")
    shutil.rmtree(scratch)
    assert not scratch.exists()
