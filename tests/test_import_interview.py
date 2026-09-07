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


def test_a_numeric_grid_is_only_asked_about_climate():
    interview = ii.build_interview("elevation-metres", {"readable": False})
    assert _ids(interview) == ["wetness", "warmth"]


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
