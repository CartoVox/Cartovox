"""Atlas plates drawn side by side within a memory allowance (world.performance).

Drawing plates at once is only allowed because a plate is the same file
however many are drawn beside it: the stamps each plate uses come from the
stamp's own random stream, not from one stream shared in drawing order.
"""
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from world import atlas, performance
from world.brushes import BrushLibrary


def test_plates_drawn_side_by_side_match_the_recorded_plates(tmp_path):
    import test_atlas_stage_parity as parity
    expected = json.loads(parity.FIXTURE.read_text(encoding="utf-8"))["environments"].get(
        parity._environment())
    if expected is None:
        pytest.skip("no parity plates recorded for this imaging environment")
    atlas._LIB_CACHE.clear()          # every plate races to build the same stamps
    with ThreadPoolExecutor(max_workers=len(parity.CASES)) as pool:
        futures = {name: pool.submit(parity._render, tmp_path / f"{name}.png", mode=case["mode"],
                                     companion=tmp_path / f"{name}-unlabelled.png", region=case["region"])
                   for name, case in parity.CASES.items()}
        results = {name: future.result() for name, future in futures.items()}
    assert results == expected


def _pixels(image):
    return (image.size, image.tobytes()) if image is not None else None


def test_a_stamp_does_not_depend_on_which_was_asked_for_first():
    first, second = BrushLibrary(seed=7), BrushLibrary(seed=7)
    a1, b1 = first.get("mountain", 0.5, False, size=40), first.get("conifer", (84, 114, 96), size=24)
    b2, a2 = second.get("conifer", (84, 114, 96), size=24), second.get("mountain", 0.5, False, size=40)
    assert _pixels(a1) == _pixels(a2) and _pixels(b1) == _pixels(b2)
    assert _pixels(BrushLibrary(seed=8).get("mountain", 0.5, False, size=40)) != _pixels(a1)


def test_many_plates_asking_at_once_all_get_the_whole_stamp():
    library, start = BrushLibrary(seed=3), threading.Barrier(12)

    def ask(_):
        start.wait()
        return _pixels(library.get("broad", (100, 140, 80), size=30, variant=2))

    with ThreadPoolExecutor(max_workers=12) as pool:
        seen = list(pool.map(ask, range(12)))
    assert seen[0] is not None and len(set(map(repr, seen))) == 1


def test_plates_are_admitted_while_they_fit_together():
    gb = performance.GB
    assert performance.admits([], 40 * gb, 32 * gb, 3)                      # alone, even if too big
    assert performance.admits([10 * gb], 20 * gb, 32 * gb, 3)
    assert not performance.admits([10 * gb], 23 * gb, 32 * gb, 3)
    assert not performance.admits([5 * gb, 5 * gb, 5 * gb], 5 * gb, 32 * gb, 3)


def test_the_allowance_is_kept_per_computer_and_bounded(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path))
    monkeypatch.delenv(performance.ENV, raising=False)
    monkeypatch.setattr("world.plate_memory.machine_memory", lambda: (30 * performance.GB, 64 * performance.GB))
    assert performance.describe()["memory_allowance_gb"] is None and performance.allowance_bytes() == 0
    assert performance.save({"memory_allowance_gb": 32})["memory_allowance_gb"] == 32
    assert performance.allowance_bytes() == 32 * performance.GB
    assert json.loads((tmp_path / performance.FILENAME).read_text()) == {"memory_allowance_gb": 32}
    for bad in (2, 65, 12.5, True, "16"):
        with pytest.raises(ValueError):
            performance.save({"memory_allowance_gb": bad})
    assert performance.save({"memory_allowance_gb": None})["memory_allowance_gb"] is None
    monkeypatch.setenv(performance.ENV, "24")
    assert performance.allowance_bytes() == 24 * performance.GB
    # A fixed-resource build (memory guard off) never sizes plates by it.
    assert performance.plate_budget(SimpleNamespace(atlas_memory_guard=True)) == 24 * performance.GB
    assert performance.plate_budget(SimpleNamespace(atlas_memory_guard=False)) is None


def test_the_allowance_plans_every_plate_the_same_whatever_is_free(monkeypatch):
    """With an allowance a plate's size is fixed by the allowance, not the moment."""
    from world.plate_memory import plan_plate
    import world.plate_memory as memory
    cfg = SimpleNamespace(atlas_supersample=3, atlas_memory_guard=True, plate_max_dimension=12000)
    plans = []
    for free in (4, 40):
        monkeypatch.setattr(memory, "machine_memory", lambda free=free: (free * performance.GB, 64 * performance.GB))
        plans.append(atlas._preflight(cfg, 4200, 60, 90, report=lambda _p: None, budget_bytes=16 * performance.GB))
    assert plans[0] == plans[1] == plan_plate(4200, 60, 90, 3, budget_bytes=16 * performance.GB)
