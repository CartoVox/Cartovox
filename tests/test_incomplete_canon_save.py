"""A canon save whose later stages fail says so instead of looking complete.

``reapply_to_world`` writes the canon, then redraws what is built from it:
city plans, handbooks, the name registry, the library entry. A failure in one
of those used to be a ``print`` on the server, and the author saw "Saved".
"""

import pytest

from studio_routes.world_mutations import INCOMPLETE_HEADER, patch_lore_overrides
from tests.professionalization_world import build_professionalization_world
from world.lore_override import get_lore_overrides, lore_overrides_revision, reapply_to_world


@pytest.fixture
def world(tmp_path):
    path = build_professionalization_world(tmp_path / "library", world_id="w1")
    reapply_to_world(str(path))
    return str(path)


def _broken_handbooks(*_args, **_kwargs):
    raise OSError("disk full")


def test_a_failed_stage_is_reported_and_the_canon_is_kept(world, monkeypatch):
    import world.handbook as handbook
    monkeypatch.setattr(handbook, "build_handbooks", _broken_handbooks)
    overrides = get_lore_overrides(world)
    overrides.setdefault("trade", {})["currency_system"] = "stamped river bronze"

    response = patch_lore_overrides("w1", world, {
        "overrides": overrides, "revision": lore_overrides_revision(world)}, {})

    assert response.status == 200
    assert response.headers == {INCOMPLETE_HEADER: "1"}
    assert response.body["incomplete"] == ["The realm handbooks were not rebuilt."]
    assert get_lore_overrides(world)["trade"]["currency_system"] == "stamped river bronze"


def test_a_clean_save_carries_no_flag(world):
    response = patch_lore_overrides("w1", world, {
        "overrides": get_lore_overrides(world), "revision": lore_overrides_revision(world)}, {})
    assert response.status == 200
    assert not response.headers
    assert "incomplete" not in response.body


def test_strict_callers_still_stop(world, monkeypatch):
    import world.handbook as handbook
    monkeypatch.setattr(handbook, "build_handbooks", _broken_handbooks)
    with pytest.raises(RuntimeError, match="handbook rebuild failed"):
        reapply_to_world(world, strict=True)
