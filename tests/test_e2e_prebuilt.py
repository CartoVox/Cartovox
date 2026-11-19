"""A browser shard builds a journey's world once and copies it after.

The copy has to be the build: the same files, in the folder the build
wrote, returning what the build returned. Anything else -- a destination
already holding an author's brief, a build with callbacks -- builds for
real, as it always did.
"""
from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from e2e import prebuilt


@dataclasses.dataclass(frozen=True)
class _Config:
    seed: int
    out_dir: str


@pytest.fixture
def builds(monkeypatch, tmp_path):
    import generate

    calls = []

    def fake_build(cfg, **options):
        calls.append((cfg.seed, options))
        folder = Path(cfg.out_dir)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "world_data.npz").write_bytes(f"seed {cfg.seed}".encode())
        (folder / "maps").mkdir(exist_ok=True)
        (folder / "maps" / "relief.png").write_bytes(b"png")
        return {"seed": cfg.seed}

    monkeypatch.setattr(generate, "build_world", fake_build)
    monkeypatch.setattr(prebuilt, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(prebuilt, "_RESULTS", {})
    monkeypatch.setattr(prebuilt, "COUNTS", {"built": 0, "copied": 0})
    monkeypatch.delenv("ATLAS_E2E_PREBUILT", raising=False)
    return calls


def test_the_second_build_of_a_world_is_a_copy_of_the_first(builds, tmp_path):
    cfg = _Config(seed=11, out_dir=str(tmp_path / "worlds" / "w"))
    first = prebuilt.build_world(cfg, atlas_enabled=False)
    before = sorted(p.relative_to(cfg.out_dir) for p in Path(cfg.out_dir).rglob("*"))
    import shutil
    shutil.rmtree(cfg.out_dir)  # the library reset between journeys
    second = prebuilt.build_world(cfg, atlas_enabled=False)
    assert len(builds) == 1
    assert first == second == {"seed": 11}
    assert sorted(p.relative_to(cfg.out_dir) for p in Path(cfg.out_dir).rglob("*")) == before
    assert (Path(cfg.out_dir) / "world_data.npz").read_bytes() == b"seed 11"
    assert prebuilt.COUNTS == {"built": 1, "copied": 1}


def test_another_configuration_or_options_is_another_build(builds, tmp_path):
    folder = tmp_path / "worlds" / "w"
    prebuilt.build_world(_Config(11, str(folder)), atlas_enabled=False)
    import shutil
    shutil.rmtree(folder)
    prebuilt.build_world(_Config(12, str(folder)), atlas_enabled=False)
    shutil.rmtree(folder)
    prebuilt.build_world(_Config(11, str(folder)), atlas_enabled=True)
    assert [seed for seed, _ in builds] == [11, 12, 11]


def test_a_destination_that_already_holds_something_builds_for_real(builds, tmp_path):
    folder = tmp_path / "worlds" / "w"
    prebuilt.build_world(_Config(11, str(folder)))
    # The world is still there (or an author's brief was saved into it).
    prebuilt.build_world(_Config(11, str(folder)))
    assert len(builds) == 2


def test_callbacks_or_the_switch_build_for_real(builds, tmp_path, monkeypatch):
    import shutil
    folder = tmp_path / "worlds" / "w"
    prebuilt.build_world(_Config(11, str(folder)))
    shutil.rmtree(folder)
    prebuilt.build_world(_Config(11, str(folder)), log_callback=print)
    shutil.rmtree(folder)
    monkeypatch.setenv("ATLAS_E2E_PREBUILT", "0")
    prebuilt.build_world(_Config(11, str(folder)))
    assert len(builds) == 3


def test_the_journeys_that_build_a_world_use_the_copying_build():
    """A journey file that imports the real build directly rebuilds its
    world for every journey and layout; these three are the exceptions:
    one builds in a legacy source tree, one into each test's own folder,
    one is the opt-in capacity journey."""
    root = Path(__file__).parent / "e2e"
    direct = sorted(path.name for path in root.glob("test_*.py")
                    if "from generate import build_world" in path.read_text(encoding="utf-8"))
    assert direct == ["test_earth_acceptance.py", "test_large_rebuild_flow.py",
                      "test_sealed_runoff_flow.py"]
