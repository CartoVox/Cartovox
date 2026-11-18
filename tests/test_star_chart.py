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
