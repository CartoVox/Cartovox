"""The example world: a finished project a newcomer can look at.

The behaviour worth pinning is not "a world gets built" -- that is the ordinary
generation path -- but the three answers the Create screen depends on, and the
two races that made the offer lie during development.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from studio_routes.jobs import post_example_world
from studio_routes.parsers import JsonResponse
from world.example_world import (COST, MANIFEST_KEY, NAME, RECIPE,
                                 example_state, find_example)
from world.manifest import ensure_manifest, load_manifest, update_manifest


def _world(root, name, *, example=False, status="completed", revision="r0001"):
    directory = root / name
    directory.mkdir(parents=True)
    ensure_manifest(str(directory), world_id=name, seed=1, preset="balanced",
                    project_status=status)
    updates = {}
    if revision:
        updates["active_revision"] = revision
    if example:
        updates[MANIFEST_KEY] = True
    if updates:
        update_manifest(str(directory), updates)
    return directory


# --- the marker ------------------------------------------------------------

def test_the_marker_survives_the_manifest_allow_list(tmp_path):
    """`update_manifest` drops unlisted keys silently, which cost a debugging
    cycle: the example was built, marked, and still reported as absent."""
    directory = _world(tmp_path, "world_a", example=True)
    assert load_manifest(str(directory))[MANIFEST_KEY] is True


def test_an_ordinary_world_is_never_mistaken_for_the_example(tmp_path):
    _world(tmp_path, "world_a")
    _world(tmp_path, "world_b")
    assert find_example(str(tmp_path)) is None


def test_the_example_is_found_by_its_marker_not_by_a_remembered_id(tmp_path):
    _world(tmp_path, "world_a")
    _world(tmp_path, "world_zzz", example=True)
    # Deliberately not the first or the newest; a library restored from a
    # backup has neither its original order nor its original ids.
    assert find_example(str(tmp_path)) == "world_zzz"


def test_a_missing_library_is_not_an_error(tmp_path):
    assert find_example(str(tmp_path / "nothing-here")) is None


# --- the three answers Create renders --------------------------------------

def test_an_empty_library_offers_the_example_with_its_cost_stated(tmp_path):
    state = example_state(str(tmp_path))
    assert state["status"] == "absent"
    assert state["world_id"] is None
    assert state["name"] == NAME
    # The cost is part of the offer, not a surprise after the click.
    assert state["cost"]["text"] == COST["text"]
    assert state["cost"]["seconds"] == [70, 300]
    assert state["cost"]["estimated_mb"] == 310
    assert state["recipe"]["tier"] == RECIPE["tier"] == "quick"


def test_a_finished_example_is_ready_to_open(tmp_path):
    _world(tmp_path, "world_a", example=True)
    state = example_state(str(tmp_path))
    assert state["status"] == "ready"
    assert state["world_id"] == "world_a"


def test_a_running_build_reports_building_from_its_manifest(tmp_path):
    _world(tmp_path, "world_a", example=True, status="generating",
           revision=None)
    assert example_state(str(tmp_path))["status"] == "building"


def test_a_running_build_reports_building_from_the_job_registry(tmp_path):
    """A project can be complete on disk a moment before the job releases it."""
    _world(tmp_path, "world_a", example=True)
    state = example_state(str(tmp_path), busy_world_ids=["world_a"])
    assert state["status"] == "building"


def test_an_abandoned_example_is_reported_rather_than_silently_replaced(
        tmp_path):
    # Completed but with no committed revision: the build stopped partway.
    _world(tmp_path, "world_a", example=True, revision=None)
    state = example_state(str(tmp_path))
    assert state["status"] == "unusable"
    assert state["world_id"] == "world_a"


# --- the route -------------------------------------------------------------

def _context(root):
    return {"worlds_root": lambda: str(root)}


def test_a_second_example_is_refused_with_the_one_that_exists(tmp_path):
    _world(tmp_path, "world_a", example=True)
    response = post_example_world({}, _context(tmp_path))
    assert response.status == 409
    assert response.body["world_id"] == "world_a"
    assert "already has an example world" in response.body["error"]


def test_second_window_can_follow_the_same_example_without_building_another(tmp_path):
    _world(tmp_path, "world_a", example=True, status="generating", revision=None)
    with patch("studio_routes.jobs.post_generate") as generate:
        result = post_example_world({"open_existing": True}, _context(tmp_path))
        assert result.status == 200 and result.body["status"] == "building"
        assert result.body["world_id"] == "world_a"
        update_manifest(str(tmp_path / "world_a"), {"project_status": "completed", "active_revision": "r0001"})
        result = post_example_world({"open_existing": True}, _context(tmp_path))
        assert result.status == 200 and result.body["status"] == "ready"
        generate.assert_not_called()


def test_simultaneous_welcome_clicks_launch_one_example(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    together = Barrier(2)

    def open_from_window(_):
        together.wait(timeout=5)
        return post_example_world({"open_existing": True}, _context(tmp_path))

    started = JsonResponse({"status": "started", "world_id": "world_new"}, 200)
    with patch("studio_routes.jobs.post_generate", return_value=started) as generate, ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(open_from_window, range(2)))
    assert sorted(reply.body["status"] for reply in replies) == ["building", "started"]
    assert all(reply.status == 200 and reply.body["world_id"] == "world_new" for reply in replies)
    generate.assert_called_once()


def test_the_route_builds_the_fixed_recipe_and_marks_it_for_the_runner(
        tmp_path):
    started = JsonResponse({"status": "started", "world_id": "world_new"}, 200)
    with patch("studio_routes.jobs.post_generate",
               return_value=started) as generate:
        response = post_example_world({}, _context(tmp_path))

    assert response is started
    body, _context_arg = generate.call_args.args
    assert body == RECIPE
    assert generate.call_args.kwargs["manifest_extras"] == {MANIFEST_KEY: True}


def test_the_marker_is_written_before_the_runner_gets_there(tmp_path):
    """The race that made the offer lie.

    The generation runner writes its manifest several seconds in, after the
    config is resolved. A status read taken straight after the POST used to
    answer "absent", so the Create screen offered to build a second one.
    """
    started = JsonResponse({"status": "started", "world_id": "world_new"}, 200)
    with patch("studio_routes.jobs.post_generate", return_value=started):
        post_example_world({}, _context(tmp_path))

    # Immediately afterwards, with no runner having run at all.
    assert find_example(str(tmp_path)) == "world_new"
    assert example_state(str(tmp_path))["status"] == "building"


def test_a_refused_launch_leaves_no_marked_project_behind(tmp_path):
    busy = JsonResponse({"error": "one at a time"}, 409)
    with patch("studio_routes.jobs.post_generate", return_value=busy):
        response = post_example_world({}, _context(tmp_path))

    assert response.status == 409
    # Nothing was started, so nothing may claim to be the example.
    assert find_example(str(tmp_path)) is None


@pytest.mark.parametrize("field", ["seed", "preset", "tier", "atlas"])
def test_the_recipe_is_fixed_so_every_install_sees_the_same_world(field):
    """Support and documentation talk about one specific world."""
    assert field in RECIPE
    assert RECIPE["seed"] == 20260914
    assert RECIPE["atlas"] is True
    assert RECIPE["atlas_options"]["quality"] == "draft"


# --- built here, never shipped ---------------------------------------------

def test_the_installer_carries_no_built_example():
    """CartoVox 1.0.2 builds the example on the author's computer; the
    packed archive (71 MB in the Mac bundle) left the installer."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    spec = (root / "desktop" / "build" / "cartovox.spec").read_text(encoding="utf-8")
    build = (root / "desktop" / "build" / "build.py").read_text(encoding="utf-8")
    for source in (spec, build):
        for archive_marker in ("example-world", "example_archive", "build_example_world"):
            assert archive_marker not in source.lower()
    assert not (root / "tools" / "build_example_world.py").exists()
