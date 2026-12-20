"""A build cancelled while it is still being set up ends as any cancel does
(REGION-CANCEL, 20 Dec 2026): its folder goes and the job says ``cancelled``.

Before, the first report after Cancel (the setup's log lines) raised outside
the build steps' own handler, the spawned child recorded a failed build, the
region sheet stayed on its planet and the host folder was left behind.
"""
from types import SimpleNamespace

import pytest

from world import job_runners
from world.jobs import GenerationCancelled


class _Handle:
    def __init__(self):
        self.ended = None

    def cancelled(self, error, step, line, **_kwargs):
        self.ended = ("cancelled", str(error), str(step), line)

    def fail(self, error, *_args, **_kwargs):
        self.ended = ("failed", str(error))


def _spec(folder, *, host):
    from world.region_worlds import MANIFEST_KEY
    return SimpleNamespace(out_dir=str(folder), world_id=folder.name, refinement_root=None,
                           manifest_extras={MANIFEST_KEY: {"level": "standard"}} if host else None)


def _stopped_in_setup(folder):
    def steps(handle, spec):
        folder.mkdir()
        (folder / "manifest.json").write_text("{}")
        raise GenerationCancelled("Cancelled by the author")
    return steps


def test_a_host_planet_cancelled_in_setup_is_deleted_and_cancelled(tmp_path, monkeypatch):
    folder = tmp_path / "worlds" / "host-1"
    folder.parent.mkdir()
    monkeypatch.setattr(job_runners, "_build_generation_steps", _stopped_in_setup(folder))
    monkeypatch.setattr("world.manager.rebuild_index", lambda: None)
    handle = _Handle()
    job_runners._build_generation(handle, _spec(folder, host=True))
    assert handle.ended[0] == "cancelled"
    assert "unfinished planet was deleted" in handle.ended[2]
    assert not folder.exists()


def test_a_new_world_cancelled_in_setup_goes_to_the_trash_and_is_cancelled(tmp_path, monkeypatch):
    folder = tmp_path / "worlds" / "world-1"
    folder.parent.mkdir()
    trashed = []
    monkeypatch.setattr(job_runners, "_build_generation_steps", _stopped_in_setup(folder))
    monkeypatch.setattr("world.manager.delete_world", lambda world_id: trashed.append(world_id) or True)
    handle = _Handle()
    job_runners._build_generation(handle, _spec(folder, host=False))
    assert handle.ended[0] == "cancelled" and trashed == ["world-1"]


def test_a_refinement_cancelled_in_setup_is_cancelled(tmp_path, monkeypatch):
    folder = tmp_path / "refining" / "world-1"
    folder.parent.mkdir()
    monkeypatch.setattr(job_runners, "_build_generation_steps", _stopped_in_setup(folder))
    spec = SimpleNamespace(out_dir=str(folder), world_id="world-1",
                           refinement_root=str(tmp_path / "world-1"), manifest_extras=None)
    handle = _Handle()
    job_runners._build_generation(handle, spec)
    assert handle.ended[:2] == ("cancelled", "Cancelled by the author")


def test_other_setup_errors_still_fail_as_before(tmp_path, monkeypatch):
    def refused(handle, spec):
        raise ValueError("This brief cannot be composed")
    monkeypatch.setattr(job_runners, "_build_generation_steps", refused)
    with pytest.raises(ValueError):
        job_runners._build_generation(_Handle(), _spec(tmp_path / "w", host=False))
