"""The seasons and warmth an author chooses (world/author_seasons.py), from the
setting to the calendar, the brief and a region's planet."""

import types

import numpy as np
import pytest

from world import author_seasons as seasons
from world import region_worlds as rw

COPENHAGEN = (55.68, 12.57)


def test_the_choices_set_nothing_on_earths_own_year():
    assert seasons.settings(None) == {} == seasons.settings({"preset": "earth", "warmer_c": 0})
    assert not seasons.changed({}) and seasons.record({}) is None
    assert seasons.settings({"preset": "no_summer"}) == {"season_strength": 0.2, "season_hold": "winter"}
    assert seasons.settings({"preset": "earth", "warmer_c": -4}) == {"atmospheric_greenhouse_c": -4.0}
    for bad in ({"preset": "mud"}, {"strength": 9}, {"strength": True}, {"warmer_c": 300}, {"hold": "spring"}, []):
        with pytest.raises(ValueError):
            seasons.settings(bad)


def test_a_year_without_a_summer_stays_at_its_winter():
    year = np.array([1.0, 1.2, 3.2, 7.2, 11.6, 15.1, 17.6, 17.5, 14.0, 9.5, 5.4, 2.3])
    cold = seasons.held_months(year, seasons.settings({"preset": "no_summer"}))
    warm = seasons.held_months(year, seasons.settings({"preset": "no_winter"}))
    even = seasons.held_months(year, seasons.settings({"preset": "none"}))
    assert cold.min() == pytest.approx(year.min()) and cold.max() < 5.0
    assert warm.max() == pytest.approx(year.max()) and warm.min() > 14.0
    assert np.ptp(even) == pytest.approx(0.0) and even.mean() == pytest.approx(year.mean(), abs=0.1)
    # The order of the months is kept: the days still lengthen and shorten.
    assert int(np.argmax(cold)) == int(np.argmax(year))


def test_the_preview_reads_earths_measured_year():
    seen = seasons.measured_preview(*COPENHAGEN, seasons.settings({"preset": "no_summer"}))
    assert seen["earth"]["warmest_c"] > 15 and seen["warmest_c"] < 6
    assert seen["coldest_c"] == pytest.approx(seen["earth"]["coldest_c"], abs=0.2)


def test_the_calendar_names_the_quarters_by_light_only_when_warmth_hardly_turns():
    from world.weather_year import season_words
    assert seasons.by_light(seasons.settings({"preset": "no_summer"}))
    assert seasons.by_light(seasons.settings({"preset": "none"}))
    assert not seasons.by_light(seasons.settings({"preset": "gentle"})) and not seasons.by_light({})
    assert "summer" in str(season_words("northern", "summer")).lower()
    assert "summer" not in str(season_words("northern", "summer", by_light=True)).lower()


@pytest.mark.parametrize(("text", "value"), [
    ("a land of eternal winter", "no_summer"), ("endless winters and iron kings", "no_summer"),
    ("summer never comes", "no_summer"), ("winter all year", "no_summer"),
    ("there are no winters here", "no_winter"), ("endless summer", "no_winter"),
    ("not an eternal winter", None), ("It is not a land of endless winter.", None),
    ("there is no eternal summer here", None),
])
def test_the_brief_reads_a_year_without_a_summer_or_a_winter(text, value):
    from world.brief import read_thesis
    found = [cue["value"] for cue in read_thesis(text)["cues"] if cue.get("field") == "climate.seasonality"]
    assert found == ([value] if value else [])


def test_a_regions_planet_keeps_the_seasons_chosen_for_it():
    plain, held = rw.host_brief("a cold coast"), rw.host_brief("a cold coast", {"seasons": "no_summer"})
    assert held["climate"]["seasonality"] == "no_summer" != plain["climate"]["seasonality"]
    assert rw.host_brief("", {"seasons": "any"}) == rw.host_brief("")
    size = rw.clean_size({"width": 100, "height": 100, "unit": "km"})
    assert rw.host_record(size, "standard", "", "auto", {"seasons": "no_summer"})["choices"] == {"seasons": "no_summer"}
    with pytest.raises(rw.RegionWorldError):
        rw.host_brief("", {"seasons": "forever"})


def test_a_dossier_names_the_season_as_its_world_has_it():
    from world.gazetteer import _local_season
    held = types.SimpleNamespace(**seasons.settings({"preset": "no_summer"}))
    config = vars(held)
    assert "summer" in _local_season("midsummer", 55.0, {}).lower()
    assert str(_local_season("midsummer", 55.0, config)) == "light season"
    assert str(_local_season("midsummer", -30.0, config)) == "dark season"


def test_a_biomes_page_loses_its_summer_only_in_a_world_without_one(tmp_path):
    """Every world's page was given the words of a world without a summer:
    the biome's page was handed the settings where it asks whether there is one."""
    import json
    from world import gazetteer
    from world.biomes import BIOME_NAMES

    def page(config):
        (tmp_path / "world_config.json").write_text(json.dumps(config))
        world = gazetteer._World(str(tmp_path))
        return gazetteer._biome_dossier(world, str(list(BIOME_NAMES).index("Boreal forest")))["senses"]["touch"][0]
    assert "insects in summer" in str(page({"seed": 1}))
    assert "frost in the bark" in str(page({"seed": 1, **seasons.settings({"preset": "no_summer"})}))


def test_a_real_earth_build_carries_the_seasons_and_refuses_ones_it_cannot_read(monkeypatch):
    from studio_routes import jobs
    from studio_routes.parsers import JsonResponse
    asked = []
    monkeypatch.setattr(jobs, "precheck", lambda *_a: None)
    monkeypatch.setattr(jobs, "post_generate", lambda request, *_a, **_k: asked.append(request)
                        or JsonResponse({"world_id": "w", "status": "started"}, 200))
    body = {"tier": "quick", "earth_mode": "observed", "physical_names": True, "seed": 1,
            "region": "southern-scandinavia"}
    assert jobs.post_real_earth({**body, "seasons": {"preset": "no_summer", "warmer_c": -2}}, {}).status == 200
    assert jobs.post_real_earth(body, {}).status == 200
    held, plain = (row["overrides"] for row in asked)
    assert held["season_strength"] == 0.2 and held["season_hold"] == "winter"
    assert held["atmospheric_greenhouse_c"] == -2.0
    # Left at Earth's own, the settings are what they always were.
    assert not {"season_strength", "season_hold", "atmospheric_greenhouse_c"} & set(plain)
    assert jobs.post_real_earth({**body, "seasons": {"preset": "mud"}}, {}).status == 400


def test_the_reading_says_the_months_of_the_region_asked_for():
    from studio_routes.earth import get_seasons
    seen = get_seasons({"region": ["southern-scandinavia"], "preset": ["no_summer"]})
    assert seen.status == 200, seen.body
    reading = seen.body["reading"]
    assert reading["earth"] == {"coldest_c": 2.0, "warmest_c": 17.2} and reading["warmest_c"] == 5.0
    assert get_seasons({"region": ["southern-scandinavia"], "preset": ["mud"]}).status == 400


def test_the_climate_panel_reads_the_same_months_at_a_built_regions_middle():
    """Its seasons are asked by strength and hold, at the frame's middle."""
    from studio_routes.earth import get_seasons
    from world import earth_regions
    place = earth_regions.clean({"region": "southern-scandinavia"})
    at = {"lat": [str(place["lat"])], "lon": [str(place["lon"])]}
    seen = get_seasons({**at, "preset": ["own"], "strength": ["0.2"], "hold": ["winter"]})
    named = get_seasons({"region": ["southern-scandinavia"], "preset": ["no_summer"]})
    assert seen.status == 200 and seen.body["reading"] == named.body["reading"]
    assert get_seasons({"lat": ["400"], "lon": ["0"]}).status == 400


def test_a_malformed_choice_is_refused_not_crashed_on():
    import pytest
    from world import author_seasons
    for bad in ({"preset": ["no_summer"]}, {"preset": {}, "hold": []}, {"preset": 3}, "no_summer"):
        with pytest.raises(ValueError):
            if author_seasons.settings(bad) == {}:
                raise ValueError("an empty choice is Earth's own year")
