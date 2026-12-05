"""Printable star charts of a world's own sky (world/star_chart.py)."""
import math

import numpy as np
import pytest

from test_weather_year import build_world
from world import star_chart as sc


@pytest.fixture
def world(tmp_path):
    return build_world(str(tmp_path))


def test_the_catalogue_is_the_observatorys(world):
    from world import sky_observatory as sky
    data = sc.catalogue(world)
    seen = sky.view(world, day=0, hour=0, lat=0, lon=0, layer="stars")
    assert data["stars"] == seen["catalogue"]
    assert [f["edges"] for f in data["figures"]] == [f["edges"] for f in seen["constellations"]]
    # The ecliptic leans from the equator by the planet's tilt.
    _ra, dec = sc._radec(data["ecliptic"])
    assert abs(float(np.max(dec)) - 23.4) < 0.2
    assert data["moon_path"] is not None


def test_the_brightest_stars_are_named_by_what_they_mean(world):
    from world import sky_observatory as sky
    stars = sc.catalogue(world)["stars"]
    named = sorted((row for row in stars if row.get("name")), key=lambda row: row["magnitude"])
    brightest = sorted(stars, key=lambda row: row["magnitude"])[:len(sky.STAR_MEANINGS)]
    assert [row["id"] for row in named] == [row["id"] for row in brightest]
    assert len({row["name"] for row in named}) == len(named)
    # Made in a tongue, not the English the meanings are written in.
    assert not {row["name"] for row in named} & {english for _words, _others, english in sky.STAR_MEANINGS}
    assert all(row["meaning"] for row in named)
    seen = sky.view(world, day=0, hour=0, lat=0, lon=0, layer="stars")
    above = {row["id"]: row for row in seen["stars"]}
    assert all(above[row["id"]]["name"] == row["name"] for row in named if row["id"] in above)


def test_a_pole_star_is_named_only_when_one_stands_close_and_bright():
    stars = [{"id": 1, "declination_deg": 87.5, "magnitude": 2.0},
             {"id": 2, "declination_deg": 89.5, "magnitude": 5.5},
             {"id": 3, "declination_deg": -80.0, "magnitude": 1.0}]
    assert sc.pole_star(stars, True)["id"] == 1
    assert sc.pole_star(stars, False) is None


def test_projection_puts_each_pole_at_the_centre():
    x, y, distance = sc._project([0.0, 90.0], [90.0, 0.0], True)
    assert abs(x[0]) < 1e-9 and abs(y[0]) < 1e-9 and distance[1] == 90.0
    # Looking up at the south pole, right ascension turns the other way.
    nx, ny, _ = sc._project([90.0], [0.0], True)
    sx, sy, _ = sc._project([90.0], [0.0], False)
    assert math.isclose(ny[0], -sy[0], abs_tol=1e-9)


@pytest.mark.parametrize("kind, fmt", [("north", "svg"), ("both", "pdf"), ("tonight", "png")])
def test_charts_draw(world, kind, fmt):
    body = sc.draw(world, kind, fmt, language="fr",
                   place={"lat": 40.0, "lon": 10.0, "day": 100, "hour": 2, "name": "Cost $5"})
    assert body[:4] in (b"<?xm", b"%PDF", b"\x89PNG")


def test_the_route_answers_a_file_or_a_reason(world):
    from studio_routes.observatory import get_star_chart
    ok = get_star_chart("w1", world, {"kind": ["south"], "format": ["svg"]}, {})
    assert ok.status == 200 and ok.content_type == "image/svg+xml"
    assert get_star_chart("w1", world, {"kind": ["east"]}, {}).status == 400
    assert get_star_chart("w1", world, {"format": ["gif"]}, {}).status == 400


def test_unnamed_figures_take_names_from_the_worlds_tongues(world):
    from world import sky_observatory as sky
    cfg, setup = sky._saved_sky(world)
    named = sky.named_setup(world, cfg, {**setup, "constellation_names": ["The River Treaty"]})
    names = named["constellation_names"]
    # The author's own name stays first; every other figure has one.
    assert names[0] == "The River Treaty" and len(names) == sky.FIGURE_COUNT
    assert len(set(names)) == len(names)
    seen = sky.view(world, layer="stars")
    assert [row["name"] for row in seen["constellations"]] == list(
        sky.named_setup(world, cfg, setup)["constellation_names"])


def test_the_degrees_stand_inside_the_rim_and_the_months_outside(world):
    """The handout's two scales never print over each other: the degrees of
    right ascension inside the rim, the month numbers outside it."""
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib.figure import Figure
    data = sc.catalogue(world)
    months = [{"label": str(index + 1), "ra": index * 30.0, "day": 1.0} for index in range(12)]
    axes = Figure().add_subplot()
    sc._hemisphere(axes, data, True, sc.INKS["print"], "en", months)
    reach = 90.0 + sc.CHART_REACH_DEG
    degrees = [math.hypot(*text.get_position()) for text in axes.texts if text.get_text().endswith("°")]
    numbers = [math.hypot(*text.get_position()) for text in axes.texts
               if text.get_text() in {row["label"] for row in months}]
    assert len(degrees) == 12 and len(numbers) == 12
    assert max(degrees) < reach < min(numbers)


def test_the_wall_poster_shares_the_print_plan_cmyk_and_measured_file(world):
    from pathlib import Path

    from pypdf import PdfReader
    from studio_routes.world_exports import get_star_poster, get_star_poster_plan
    from world import pdf_cmyk
    from world.sky_observatory import revision, save

    if not pdf_cmyk.available():
        pytest.skip(pdf_cmyk.UNAVAILABLE)
    planets = [{"name": f"Planet {index}", "distance_au": 2.4 + .4 * index}
               for index in range(1, 16)]
    planets.append({"name": "Wandering Pearl", "distance_au": 9.0})
    save(world, {"revision": revision(world), "setup": {
        "constellation_names": ["The River Treaty"],
        "planets": planets,
        "belt_inner_au": 1.8, "belt_outer_au": 2.1,
    }})
    query = {"size": ["custom"], "page_width": ["20"], "page_height": ["32"],
             "page_unit": ["in"], "colour": ["cmyk"], "orrery": ["1"], "day": ["40"]}
    plan = get_star_poster_plan("w1", world, query, {}).body
    assert plan["predicted"]["vector_artwork"] and plan["cmyk_available"]
    assert plan["predicted"]["width_in"] == 32. and plan["predicted"]["height_in"] == 20.
    assert plan["measured"] is None

    response = get_star_poster("w1", world, query, {})
    assert response.status == 200
    assert response.download_name.endswith("_star_poster-cmyk.pdf")
    reader = PdfReader(response.path)
    page, = reader.pages
    assert float(page.mediabox.width) == pytest.approx(32 * 72)
    assert float(page.mediabox.height) == pytest.approx(20 * 72)
    text = page.extract_text()
    for label in ("Northern sky", "Southern sky", "Apparent magnitude", "The River Treaty",
                  "Orrery", "Planet 15", "Wandering Pearl", "Asteroid belt"):
        assert label in " ".join(text.split())
    intention, = reader.trailer["/Root"]["/OutputIntents"]
    assert intention.get_object()["/OutputConditionIdentifier"] == "FOGRA39"
    measured = get_star_poster_plan("w1", world, query, {}).body["measured"]
    assert measured["vector_artwork"] and measured["fonts_embedded"] and measured["fonts"]
    assert measured["pages"] == 1 and not measured["optional_content"]
    assert not measured["images"] and measured["min_image_dpi"] is None
    assert measured["colour"] == "cmyk" and measured["output_intent"]["components"] == 4
    assert get_star_poster_plan("w1", world, {**query, "day": ["41"]}, {}).body["measured"] is None
    target = Path(response.path)
    target.rename(target.with_suffix(".checked.pdf"))
    target.write_bytes(b"the previously checked file has been replaced")
    assert get_star_poster_plan("w1", world, query, {}).body["measured"] is None


def test_wall_poster_without_inset_uses_the_exact_srgb_preset(world):
    from pypdf import PdfReader

    result = sc.export_poster(world, size="poster-18x24", colour="srgb")
    facts = result["preflight"]
    assert facts["page_in"] == [24., 18.] and facts["fonts_embedded"]
    assert facts["colour"] == "rgb" and facts["output_intent"] is None
    assert "Orrery" not in PdfReader(result["path"]).pages[0].extract_text()


def test_orrery_key_breaks_at_the_separator_not_after_it():
    from world.orrery_chart import _key_lines

    assert _key_lines("This world · 1.6 AU", 40) == ["This world · 1.6 AU"]
    assert _key_lines("This world · 1.6 AU", 12) == ["This world", "1.6 AU"]
    assert all(not line.endswith("·") for line in _key_lines("Very long planet name · 12.5 AU", 12))
