"""The import interview: what a map cannot say, asked as plain settings.

What these tests defend:

* an unanswered interview changes nothing -- every question's first option
  sets no field, so existing worlds stay reproducible;
* the questions asked depend on what the map already carries: a numeric
  grid is not asked how high it is, painted mountains are not asked where
  to rise, and only a map with climate classes is asked how far to follow
  them;
* every answer maps onto real config fields inside their declared ranges;
* answers to questions that were never asked are recorded as ignored, not
  silently applied.
"""

import dataclasses

import pytest

from world import import_interview as ii
from world.config import CONFIG, LIMITS, SETTING_CHOICES


FIELDS = {f.name for f in dataclasses.fields(CONFIG)}


def _ids(interview):
    return [q["id"] for q in interview["questions"]]


def test_every_question_leads_with_a_neutral_option_and_real_fields():
    for kind in ("land-water", "colour-map", "heightfield", "hypsometric-map",
                 "elevation-metres", "transparent-mask", "contour-map"):
        interview = ii.build_interview(
            kind, {"readable": True, "classes": {"forest": 0.3, "mountains": 0.1}})
        assert interview["schema_version"] == ii.SCHEMA_VERSION
        for question in interview["questions"]:
            first = question["options"][0]
            assert first["id"] == "keep" and first["settings"] == {}
            assert question["default"] == "keep"
            for option in question["options"][1:]:
                assert option["settings"], option["id"]
                for field, value in option["settings"].items():
                    assert field in FIELDS, field
                    if field in SETTING_CHOICES:
                        assert value in {c for c, _ in SETTING_CHOICES[field]}
                    elif field in LIMITS:
                        low, high = LIMITS[field]
                        assert low <= value <= high, (field, value)
                    else:
                        assert isinstance(value, float), (field, value)
        assert interview["settings_fields"] == sorted(interview["settings_fields"])


def test_a_bare_coastline_is_asked_where_its_mountains_rise():
    interview = ii.build_interview("land-water", {"readable": False})
    ids = _ids(interview)
    assert ids[0] == "relief_placement"
    assert "class_steer" not in ids
    assert {"peak_height", "relief_character", "sea_depth", "wetness",
            "warmth"} <= set(ids)
    peak = next(q for q in interview["questions"] if q["id"] == "peak_height")
    # No painted ranges, so the range height is not touched.
    assert all("terrain_range_height_m" not in o["settings"] for o in peak["options"])


def test_painted_mountains_replace_the_placement_question_with_range_height():
    interview = ii.build_interview(
        "colour-map", {"readable": True, "classes": {"mountains": 0.12, "forest": 0.4}})
    ids = _ids(interview)
    assert "relief_placement" not in ids
    assert "class_steer" in ids
    peak = next(q for q in interview["questions"] if q["id"] == "peak_height")
    towering = next(o for o in peak["options"] if o["id"] == "towering")
    assert towering["settings"]["terrain_range_height_m"] == 3200.0
    assert towering["settings"]["terrain_land_max_m"] == 9500.0


def test_a_numeric_grid_is_only_asked_about_climate_and_how_much_to_invent():
    """A grid in metres answers every question about its own ground.

    How many settlements to invent around the author's own is not a question
    about the ground, so it is asked whatever the map is made of.
    """
    interview = ii.build_interview("elevation-metres", {"readable": False})
    assert _ids(interview) == ["wetness", "warmth", "settlement_fill"]


def test_a_drawing_with_painted_cover_is_asked_how_far_to_follow_it():
    interview = ii.build_interview("heightfield", {"readable": False},
                                   drawn=True, painted_classes=["forest", "desert"])
    assert "class_steer" in _ids(interview)
    assert interview["context"]["climate_classes"] == ["desert", "forest"]
    steer = next(q for q in interview["questions"] if q["id"] == "class_steer")
    assert "painted" in steer["why"]
    # Painting only mountains gives no climate class and no steer question.
    without = ii.build_interview("heightfield", None, drawn=True,
                                 painted_classes=["mountains"])
    assert "class_steer" not in _ids(without)
    assert without["context"]["painted_mountains"] is True


def test_answers_resolve_to_settings_and_ignore_what_was_not_asked():
    interview = ii.build_interview("land-water", {"readable": False})
    resolved = ii.resolve_answers({
        "relief_placement": "coastal",
        "peak_height": "towering",
        "wetness": "keep",
        "class_steer": "closely",          # not asked for a silhouette
        "warmth": "volcanic",              # no such answer
    }, interview)
    assert resolved["answers"] == {"relief_placement": "coastal",
                                   "peak_height": "towering", "wetness": "keep"}
    assert resolved["settings"] == {"terrain_relief_placement": "coastal",
                                    "terrain_land_max_m": 9500.0}
    assert {row["question"] for row in resolved["ignored"]} == {"class_steer", "warmth"}
    assert "relief_character" in resolved["unanswered"]
    assert any("Along the coasts" in line for line in resolved["lines"])
    assert "3 questions answered" in ii.summarise(resolved)


def test_bad_answer_payloads_are_harmless():
    interview = ii.build_interview("colour-map", {"readable": True, "classes": {"forest": 1}})
    for bad in (None, [], "coastal", {"peak_height": 3}, {3: "x"}):
        resolved = ii.resolve_answers(bad, interview)
        assert resolved["answers"] == {} and resolved["settings"] == {}
    assert ii.summarise(resolved).startswith("No interview answers")
    too_many = {f"q{i}": "keep" for i in range(40)}
    assert len(ii.resolve_answers(too_many, interview)["ignored"]) == ii.MAX_ANSWERS


# ---------------------------------------------------------------------------
# Measurements: the numbers an author already has
# ---------------------------------------------------------------------------

def test_a_map_offers_measurements_alongside_its_worded_questions():
    """An author with a scale bar should not have to round it into a bucket."""
    interview = ii.build_interview("land-water", {"readable": False})
    rows = {row["id"]: row for row in interview["measurements"]}
    assert set(rows) == {"map_width", "peak_height_m", "ocean_depth_m",
                         "land_share", "axial_tilt", "day_length",
                         "year_length", "gravity", "pressure"}
    for row in rows.values():
        assert row["kind"] == "number"
        assert row["default"] is None, "blank is the default, so it sets nothing"
        assert row["units"] and all(
            {"id", "label", "factor"} <= set(unit) for unit in row["units"])
        assert row["min"] < row["max"]
        assert row["why"], row["id"]
    # Every measurement lands on a field the sheet already exposes.
    from dataclasses import fields as dataclass_fields
    from world.config import PlanetConfig

    known = {field.name for field in dataclass_fields(PlanetConfig)}
    for row in rows.values():
        assert row["field"] in known, row["id"]
        assert row["field"] in interview["settings_fields"]


def test_a_grid_in_metres_is_not_asked_for_heights_it_already_carries():
    """The same rule the worded questions follow."""
    interview = ii.build_interview("elevation-metres")
    offered = {row["id"] for row in interview["measurements"]}
    assert "peak_height_m" not in offered and "ocean_depth_m" not in offered
    assert "map_width" in offered, "scale is still unknown from a height grid"


def test_earths_own_numbers_resolve_to_earths_own_settings():
    """The arithmetic, checked against the planet everyone can look up."""
    interview = ii.build_interview("land-water", {"readable": False})
    resolved = ii.resolve_answers({"measurements": {
        "map_width": {"value": 40075, "unit": "km"},
        "peak_height_m": {"value": 8849, "unit": "m"},
        "ocean_depth_m": {"value": 5600, "unit": "m"},
        "land_share": {"value": 29, "unit": "pct"},
        "axial_tilt": {"value": 23.4, "unit": "deg"},
        "day_length": {"value": 24, "unit": "h"},
        "gravity": {"value": 1, "unit": "g"},
    }}, interview)
    settings = resolved["settings"]
    # A whole-world map's width is the circumference, so radius = width / 2pi.
    assert settings["radius_km"] == pytest.approx(6378.1, abs=0.5)
    assert settings["terrain_land_max_m"] == 8849
    # Typed as a depth, stored as a negative elevation.
    assert settings["abyssal_floor_m"] == -5600
    assert settings["target_land_fraction"] == pytest.approx(0.29)
    assert settings["axial_tilt_deg"] == pytest.approx(23.4)
    assert settings["day_length_hours"] == 24
    assert settings["gravity"] == pytest.approx(9.80665)
    assert len(resolved["measurements"]) == 7
    assert "measurements given" in ii.summarise(resolved)


def test_the_same_world_measures_the_same_in_miles_or_feet():
    """A scale bar in miles must not build a different planet."""
    interview = ii.build_interview("land-water", {"readable": False})
    metric = ii.resolve_answers({"measurements": {
        "map_width": {"value": 40075, "unit": "km"},
        "peak_height_m": {"value": 8849, "unit": "m"},
    }}, interview)["settings"]
    imperial = ii.resolve_answers({"measurements": {
        "map_width": {"value": 24901, "unit": "mi"},
        "peak_height_m": {"value": 29032, "unit": "ft"},
    }}, interview)["settings"]
    assert imperial["radius_km"] == pytest.approx(metric["radius_km"], rel=1e-3)
    assert imperial["terrain_land_max_m"] == pytest.approx(
        metric["terrain_land_max_m"], rel=1e-3)


def test_a_typed_number_wins_the_field_a_bucket_also_sets():
    """The author who typed 4,200 m meant 4,200 m, not "towering"."""
    interview = ii.build_interview("land-water", {"readable": False})
    resolved = ii.resolve_answers({
        "peak_height": "towering",
        "measurements": {"peak_height_m": {"value": 4200, "unit": "m"}},
    }, interview)
    assert resolved["settings"]["terrain_land_max_m"] == 4200
    # Both are recorded, so the build log says what happened rather than
    # showing one number and having applied another.
    assert any("Towering" in line for line in resolved["lines"])
    assert any("4200 m" in line for line in resolved["lines"])


def test_a_blank_box_sets_nothing_and_is_not_an_error():
    """The guarantee the whole interview rests on."""
    interview = ii.build_interview("land-water", {"readable": False})
    resolved = ii.resolve_answers({"measurements": {
        "gravity": {"value": "", "unit": "ms2"},
        "day_length": {"value": None},
        "map_width": {},
    }}, interview)
    assert resolved["settings"] == {}
    assert resolved["ignored"] == []
    assert len(resolved["unmeasured"]) == len(interview["measurements"])


def test_a_number_the_world_cannot_be_built_from_is_refused_not_clamped():
    """Clamping builds a world the author did not ask for and never says so."""
    interview = ii.build_interview("land-water", {"readable": False})
    resolved = ii.resolve_answers({"measurements": {
        "gravity": {"value": 999, "unit": "ms2"},        # past the question
        "map_width": {"value": 600, "unit": "km"},       # past the field
        "land_share": {"value": 29, "unit": "pct"},      # fine
    }}, interview)
    assert resolved["settings"] == {"target_land_fraction": pytest.approx(0.29)}
    reasons = {row["question"]: row["reason"] for row in resolved["ignored"]}
    assert set(reasons) == {"gravity", "map_width"}
    assert "outside 0.5-40" in reasons["gravity"]
    # The refusal names the field and the derived value, not just the input.
    assert "radius_km" in reasons["map_width"] and "800" in reasons["map_width"]


def test_measurement_payloads_cannot_break_the_resolver():
    interview = ii.build_interview("land-water", {"readable": False})
    for bad in (None, [], "8000", 5, {"map_width": "wide"},
                {"map_width": {"value": float("nan")}},
                {"map_width": {"value": float("inf")}},
                {3: {"value": 1}}, {"nope": {"value": 1}}):
        resolved = ii.resolve_answers({"measurements": bad}, interview)
        assert resolved["settings"] == {}
        assert isinstance(resolved["measurements"], dict)
