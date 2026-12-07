"""Stories act only on settings the chosen workshop can build."""
from world.shaped_story import read_workshop_story


def fields(shape, text):
    return {key: value for cue in read_workshop_story(shape, text)["proposals"]
            for key, value in cue["fields"].items()}


def test_shapes_translate_the_same_words_to_their_own_controls():
    assert fields("ringworld", "a cold ring with a dim sun") == {"brightness": "400"}
    assert fields("torus", "fast spin and long seasons") == {
        "controls": "advanced", "torus_spin": "override", "torus_spin_hours": 2,
        "torus_year_earth_days": 900}
    assert fields("flat", "a flat world with a wall of ice at the edge") == {"flat_edge": "walled"}
    assert fields("flat", "a flat world without a wall of ice") == {}
    assert fields("torus", "a rotation period of 15 hours")["torus_spin_hours"] == 15
    assert fields("flat", "two suns and 60% land") == {"flat_sun": "twin", "target_land_fraction": .6}


def test_limits_are_reported_and_empty_or_conflicting_choices_are_neutral():
    assert read_workshop_story("flat", "ice wall and several moons")["unavailable"] == ["several moons", "ice"]
    assert read_workshop_story("ringworld", "long seasons")["unavailable"] == ["long seasons"]
    assert read_workshop_story("ringworld", "a hot ring under a dim sun")["proposals"] == []
    for shape in ("flat", "torus", "ringworld"):
        assert read_workshop_story(shape, "") == {"proposals": [], "unavailable": []}
