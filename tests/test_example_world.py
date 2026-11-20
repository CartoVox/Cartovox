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
    assert state["cost"]["seconds"] == [80, 300]
    assert state["cost"]["estimated_mb"] == 275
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


# --- the example the installer ships ----------------------------------------

def _built_example(root):
    """A finished example world with a cache, a revision and a drawn plate."""
    import json
    import numpy as np
    directory = _world(root, "eofordal-1234abcd", example=True)
    update_manifest(str(directory), {"name": "Eofordal"})
    np.savez_compressed(directory / "world_data.npz", land=np.ones((4, 8), bool))
    (directory / "world_config.json").write_text(json.dumps(
        {"seed": RECIPE["seed"], "out_dir": str(directory)}))
    (directory / "world_summary.json").write_text(json.dumps(
        {"atlas_plates": [{"file": "00-world", "path": "plates/00-world.webp"}]}))
    (directory / "plates").mkdir()
    (directory / "plates" / "00-world.webp").write_bytes(b"plate")
    (directory / "atlas-provenance.json").write_text("{}")
    (directory / ".stage-cache").mkdir()
    (directory / ".stage-cache" / "products.json").write_text("{}")
    (directory / "revisions").mkdir()
    (directory / "revisions" / "r0001.json").write_text("{}")
    return directory


def test_the_packed_example_leaves_caches_history_and_plates_behind(tmp_path):
    import zipfile
    from world.example_world import ARCHIVE_RECORD, pack_example
    built = _built_example(tmp_path / "build")
    archive = tmp_path / "example-world.zip"
    record = pack_example(str(built), str(archive))
    names = set(zipfile.ZipFile(archive).namelist())
    assert {"world.json", "world_data.npz", "world_config.json", ARCHIVE_RECORD} <= names
    assert not any(name.startswith((".stage-cache/", "revisions/", "plates/")) for name in names)
    # Provenance would vouch for plates that are not there.
    assert "atlas-provenance.json" not in names
    assert record["archive_bytes"] == archive.stat().st_size
    with_plates = pack_example(str(built), str(tmp_path / "with-plates.zip"), plates=True)
    assert "plates/00-world.webp" in zipfile.ZipFile(tmp_path / "with-plates.zip").namelist()
    assert with_plates["files"] > record["files"]


def test_only_a_finished_example_is_packed(tmp_path):
    from world.example_world import pack_example
    ordinary = _world(tmp_path, "world_a")
    with pytest.raises(ValueError):
        pack_example(str(ordinary), str(tmp_path / "x.zip"))


def test_the_shipped_example_opens_as_a_world_of_the_authors_own(tmp_path, monkeypatch):
    # Its collection card is kept with the author's data, not the library.
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    from world.example_world import install_example, pack_example, plates_missing
    archive = tmp_path / "example-world.zip"
    pack_example(str(_built_example(tmp_path / "build")), str(archive))
    library = tmp_path / "library"
    world_id = install_example(str(library), str(archive))
    world = library / world_id
    manifest = load_manifest(str(world))
    assert world_id.startswith("eofordal-") and manifest["id"] == world_id
    assert manifest[MANIFEST_KEY] is True and manifest["project_status"] == "completed"
    # A first revision of its own: the build machine's history stayed behind.
    assert manifest["active_revision"]
    assert any((world / "revisions").iterdir())
    assert example_state(str(library))["status"] == "ready"
    # Its plates are drawn after it opens.
    assert plates_missing(str(world))
    assert not any(name.endswith(".unpacking") for name in __import__("os").listdir(library))


@pytest.mark.parametrize("compatible_ink", [True, False])
def test_install_rebinds_the_opening_picture_and_readings_to_the_new_world(tmp_path, monkeypatch, compatible_ink):
    from world import example_world, kept_answers, render_cache
    from world.presentation import look, viewing_projection

    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(example_world, "_packed_catalog", lambda *_: {
        "views": [{"id": "relief", "resolution": {"tiles": {"size": 512}}}]
    })
    built = _built_example(tmp_path / "build")
    archive = tmp_path / "example.zip"
    example_world.pack_example(str(built), str(archive), opening_map=b"rendered relief",
                               opening_frame=b"vector relief",
                               opening_reads={"calendars": {"cultures": []}})
    library = tmp_path / "worlds"
    from world import map_tiles
    if not compatible_ink:
        monkeypatch.setattr(map_tiles, "VERSION", "changed-ink")
    ident = example_world.install_example(str(library), str(archive))
    world = str(library / ident)
    assert ident != built.name
    key = render_cache.picture_key("relief", ("scaled", 1, None), look(world),
                                   render_cache.view_records(world, "relief"),
                                   viewing_projection(world), True, 0.0, False, False)
    assert render_cache.lookup(world, key) == b"rendered relief"
    from studio_routes.world_map_reads import _kept_picture
    catalog = kept_answers.kept(world, "maps", lambda: pytest.fail("cold catalog"), parts=ident)
    assert bool(catalog["views"][0].get("opening_frame")) == compatible_ink
    assert not (library / ident / example_world.OPENING_FRAME).exists()
    query = {"projection": ["world"], "opening_frame": ["1"]}
    def serve():
        return _kept_picture(world, query, "relief", ("scaled", 1, None),
                             lambda: pytest.fail("unnecessary redraw")).body
    assert serve() == (b"vector relief" if compatible_ink else b"rendered relief")
    monkeypatch.setattr(map_tiles, "revision", lambda *_: "edited-ground")
    assert serve() == b"rendered relief"
    query.pop("opening_frame")
    assert serve() == b"rendered relief"
    assert kept_answers.kept(world, "calendars", lambda: pytest.fail("cold read"),
                             parts=ident) == {"cultures": []}
    (library / ident / "world_lore.json").write_text('{"cultures": []}')
    assert not kept_answers.held(world, "calendars", parts=ident)


def test_the_route_installs_the_example_and_reports_missing_plates(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    from world.example_world import pack_example
    archive = tmp_path / "example-world.zip"
    pack_example(str(_built_example(tmp_path / "build")), str(archive))
    library = tmp_path / "library"
    library.mkdir()
    with patch("world.example_world.bundled_archive", return_value=str(archive)), \
            patch("studio_routes.jobs.post_atlas_render_variants") as plates, \
            patch("studio_routes.jobs.post_generate") as generate:
        response = post_example_world({}, _context(library))
    assert response.status == 200 and response.body["status"] == "installed"
    assert response.body["plates"] == "missing"
    generate.assert_not_called()
    plates.assert_not_called()
    assert find_example(str(library)) == response.body["world_id"]


def test_a_copy_without_the_archive_says_so(tmp_path):
    assert example_state(str(tmp_path))["bundled"] is False
