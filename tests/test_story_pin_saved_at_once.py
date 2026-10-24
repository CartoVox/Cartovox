"""A new story pin is saved with the author's words at once, and the next
rebuild is the one that puts it in the world (R01, hands-on round 2026-10-24)."""

import json

import pytest

from world.manifest import ensure_manifest, load_manifest, record_revision
from world.override import add_story_pin, get_world_overrides, unbuilt_story_pins

PIN = "edit_lantern_observatory"


def _pin(**changes):
    pin = {"id": PIN, "name": "Lantern Observatory", "lat": 37.82, "lon": -31.37,
           "kind": "Observatory", "magical": False,
           "description": "Keepers chart the moon from the highest peak."}
    pin.update(changes)
    return pin


@pytest.fixture
def world(tmp_path):
    folder = tmp_path / "w1"
    folder.mkdir()
    (folder / "world_config.json").write_text(json.dumps({"width": 40, "height": 20}))
    ensure_manifest(str(folder), world_id="w1", name="Lantern Sea", seed=1)
    # The world as its last rebuild left it: no story pins yet.
    record_revision(str(folder), kind="generation", label="Built")
    return folder


def test_a_pin_is_saved_at_once_and_waits_for_a_rebuild(world):
    assert unbuilt_story_pins(str(world)) == []
    saved = add_story_pin(str(world), _pin())
    assert saved["id"] == PIN and saved["enabled"] is True
    pins = get_world_overrides(str(world))["custom_pois"]
    assert [(row["name"], row["kind"], row["magical"], row["description"]) for row in pins] == [
        ("Lantern Observatory", "Observatory", False, "Keepers chart the moon from the highest peak.")]
    # In the saved edits, not yet in the world.
    assert unbuilt_story_pins(str(world)) == [PIN]
    # The next rebuild records the edits it was made from; then it is built.
    record_revision(str(world), kind="resimulate", label="Story rebuilt")
    assert unbuilt_story_pins(str(world)) == []


def test_a_place_of_magic_and_a_plain_landmark_keep_what_the_author_chose(world):
    add_story_pin(str(world), _pin(magical=True))
    add_story_pin(str(world), _pin(id="edit_quiet_cairn_0001", name="Quiet Cairn", kind="",
                                   magical="yes", description=""))
    rows = {row["name"]: row for row in get_world_overrides(str(world))["custom_pois"]}
    assert rows["Lantern Observatory"]["magical"] is True
    # Only an explicit yes is magic; no kind reads as a landmark.
    assert rows["Quiet Cairn"]["magical"] is False
    assert rows["Quiet Cairn"]["kind"] == "Landmark"


@pytest.mark.parametrize("changes, words", [
    ({"name": "  "}, "name"),
    ({"lat": 95}, "latitude"),
    ({"lon": "east"}, "latitude"),
    ({"id": "pin-1"}, "identity"),
    ({"name": "x" * 121}, "at most 120"),
])
def test_a_pin_that_cannot_be_saved_says_why_and_saves_nothing(world, changes, words):
    with pytest.raises(ValueError, match=words):
        add_story_pin(str(world), _pin(**changes))
    assert get_world_overrides(str(world))["custom_pois"] == []


def test_the_same_pin_is_not_saved_twice(world):
    add_story_pin(str(world), _pin())
    with pytest.raises(ValueError, match="already saved"):
        add_story_pin(str(world), _pin())


def test_the_route_saves_against_the_revision_the_editor_opened(world):
    from studio_routes.world_mutations import WORLD_MUTATION_ROUTES

    route = next(row for row in WORLD_MUTATION_ROUTES if row.pattern.endswith("/story-pins"))
    assert route.expression.match("/api/worlds/w1/story-pins")
    assert not route.expression.match("/api/worlds/w1/story-pins/players")
    revision = load_manifest(str(world))["active_revision"]
    stale = route.adapter("w1", str(world), {"active_revision": "r9999", "pin": _pin()}, {})
    assert stale.status == 409 and get_world_overrides(str(world))["custom_pois"] == []
    answer = route.adapter("w1", str(world), {"active_revision": revision, "pin": _pin()}, {})
    assert answer.status == 200
    assert answer.body["pin"]["id"] == PIN
    assert answer.body["unbuilt_story_pins"] == [PIN]
    assert route.adapter("w1", str(world), {"active_revision": revision,
                                            "pin": _pin(name="")}, {}).status == 400


def test_the_edit_list_names_the_pins_not_in_the_world_yet(world):
    from studio_routes.world_reference_reads import get_edits

    add_story_pin(str(world), _pin())
    answer = get_edits("w1", str(world), {}, {})
    assert answer.status == 200
    assert answer.body["unbuilt_story_pins"] == [PIN]
    assert [row["id"] for row in answer.body["operations"]] == [PIN]


def test_the_rebuild_review_counts_a_saved_pin_as_the_change_it_makes(tmp_path):
    from tests.test_sculpt_preview import _world
    from world.sculpt_review import review_world

    built = _world(tmp_path)
    revision = record_revision(str(built), kind="generation", label="Built")["id"]
    add_story_pin(str(built), _pin())
    # Nothing pending in the browser: the saved pin is what the rebuild adds.
    review = review_world(str(built), built.name, {}, "append", revision)
    assert review["changes"] == {"added": 1, "changed": 0, "removed": 0}
    assert review["plan"]["needs"]["stage"] == "lore"
    # Once a rebuild has made it, there is nothing left for one to do.
    after = record_revision(str(built), kind="resimulate", label="Story rebuilt")["id"]
    review = review_world(str(built), built.name, {}, "append", after)
    assert review["changes"] == {"added": 0, "changed": 0, "removed": 0}
