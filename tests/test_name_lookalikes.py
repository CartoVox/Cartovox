"""Important names stay clear of look-alikes: a name a reader could take for
a more important one is drawn again, deterministically."""
from __future__ import annotations

from types import SimpleNamespace

from world.naming import LookAlikes, build_name_registry
from world.names import NameForge


def test_lookalikes_high_is_the_naming_studios_test_and_strict_adds_shape():
    alikes = LookAlikes()
    alikes.add("Kaipakihi")
    # Same five letters first, or a phonetic similarity of 0.82 or more.
    assert alikes.high("Kaipaora") and alikes.high("Waipakihi")
    assert not alikes.high("Rongomai")
    # Strict: same first letter and ending at nearly the same length, or a
    # similar shape from the same first letter.
    assert not alikes.high("Kumotihi") and alikes.strict("Kumotihi")
    assert alikes.strict("Kaimakiti")
    assert not alikes.strict("Rongomai") and not alikes.strict("Tumoana")
    # Scaffolding is not the name: "The Kaipakihi" is the same word.
    assert alikes.high("The Kaipakihi")


class _Tongue:
    """Draws the next name of a list, whatever the seed."""

    def __init__(self, names):
        self.names = list(names)

    def compose(self, rng, kind):
        name = self.names.pop(0)
        return {"name": name, "stem": name, "roots": [{"form": name[:3]}]}


def _forge():
    forge = NameForge.__new__(NameForge)
    forge.seed, forge.cfg = 7, SimpleNamespace()
    forge._skeletons, forge._openings, forge._names, forge._heads = set(), set(), set(), {}
    forge._alikes, forge._major_alikes = LookAlikes(), LookAlikes()
    return forge


def test_a_name_gives_way_to_the_more_important_names_before_it():
    forge = _forge()
    assert forge._fresh(_Tongue(["Kaipakihi"]), ("realm", "C1"), "realm")["name"] == "Kaipakihi"
    # A second realm that looks like the first is drawn again.
    assert forge._fresh(_Tongue(["Waipakihi", "Rongomai"]), ("realm", "C2"), "realm")["name"] == "Rongomai"
    # A major name avoids even the shape of one: same first letter and ending.
    assert forge._fresh(_Tongue(["Kumotihi", "Tumoana"]), ("river", "R1"), "river")["name"] == "Tumoana"
    # A town gives way to them by the Naming studio's own test...
    assert forge._fresh(_Tongue(["Kaipakira", "Hinemoa"]), ("city", "t1"), "city")["name"] == "Hinemoa"
    # ...and a town is not one of them: a later river stays clear of it too.
    assert forge._fresh(_Tongue(["Hinemoana", "Pukeroa"]), ("river", "R2"), "river")["name"] == "Pukeroa"
    assert forge._major_alikes.high("Rongomai") and not forge._major_alikes.high("Hinemoa")


def test_a_major_draft_checks_the_full_name_screen_once(monkeypatch):
    forge = _forge()
    forge._fresh(_Tongue(["Hinemoa"]), ("city", "t1"), "city")
    screened = []
    high = forge._alikes.high

    def count(word):
        screened.append(word)
        return high(word)

    monkeypatch.setattr(forge._alikes, "high", count)
    result = forge._fresh(_Tongue(["Hinemoana", "Pukeroa"]), ("river", "R2"), "river")
    assert result["name"] == "Pukeroa"
    assert screened == ["Hinemoana", "Pukeroa"]


def test_what_counts_as_major_matches_the_naming_studio():
    major = NameForge._is_major
    assert major(("realm", "C3")) and major(("city", "C3")) and major(("sea", "O1"))
    assert not major(("city", "t4")) and not major(("city", "s2"))
    assert not major(("plain", ("region", 3, 9)))
    assert major(("continuity", "rivers", "R2")) and not major(("continuity", "cities", "t9"))
    assert not major(("continuity", "physiography", "phys_0001"))


def test_a_people_named_from_its_own_hearth_is_not_a_collision():
    named = {"cities": {"C1": "Motuta", "C2": "Pellaran"},
             "realms": {"C1": "Kingdom of Ranui", "C2": "Hold of Wendor"},
             "cultures": {"C1": "The Motuta", "C2": "The Motutai", "C3": "The Morvish"},
             "etymology": {"realms": {"C1": {"stem": "Ranui"}, "C2": {"stem": "Wendor"}}}}
    records = {row["id"]: row for row in build_name_registry(named, 7)["records"]}
    # A people named for its own city is one name in two forms...
    assert all(c["with"] != "cultures:C1" for c in records["cities:C1"]["conflicts"])
    # ...but a people that looks like another people's city is flagged...
    assert any(c["with"] == "cultures:C2" for c in records["cities:C1"]["conflicts"])
    # ...and "The" is not the first three letters of every people's name.
    assert all(c["with"] != "cultures:C3" for c in records["cultures:C1"]["conflicts"])
