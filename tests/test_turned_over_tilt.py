"""An axial tilt past 90 degrees: a planet turned over, as Uranus is.

A tester wanted a planet tilted 97 degrees, like Uranus, and the setting
stopped at 90. The tilt now runs to 180, stored as the author typed it, and
follows the IAU convention: past 90 the planet lies turned over and spins
against its orbit. Two things carry that through the whole pipeline:

* ``orbit.effective_obliquity`` -- the tilt the seasons see. Every reader
  linear in the tilt (the ITCZ's swing, daylight, the noon sun, the midnight
  sun, the UV and desert-ground suns) takes it, so 97 degrees has the
  seasons of 83 and never a negative tangent's "no daylight at midsummer".
* ``config.rotation_sign`` -- reads the rotation direction and the tilt, so
  every Coriolis term, the wave climate and the lunar day see the spin.

A tilt of 90 or less is handed back unchanged by both, which is what keeps
every existing world byte-identical (the field-hash proof in the release
notes); these tests pin the arithmetic.
"""

from __future__ import annotations

import math
from types import SimpleNamespace

import numpy as np
import pytest

from world import brief as B
from world import gazetteer as gz
from world.config import (CONFIG, LIMITS, PlanetConfig, clamp_field,
                          config_schema, rotation_sign, spin_direction)
from world.orbit import (annual_insolation_by_latitude, effective_obliquity,
                         fixed_orbital_state, is_turned_over, solar_declination)


# --- the tilt the seasons see ------------------------------------------------

@pytest.mark.parametrize("tilt", [0.0, 0.5, 23.4, 24.5, 62.0, 89.999, 90.0])
def test_a_tilt_up_to_90_is_handed_back_unchanged(tilt):
    assert effective_obliquity(tilt) == tilt
    assert not is_turned_over(tilt)


@pytest.mark.parametrize("tilt, seen", [(97.0, 83.0), (97.8, 82.2),
                                        (135.0, 45.0), (177.4, 2.6),
                                        (180.0, 0.0)])
def test_past_90_the_seasons_see_the_tilt_folded_back(tilt, seen):
    assert effective_obliquity(tilt) == pytest.approx(seen)
    assert is_turned_over(tilt)


def test_the_sun_of_a_97_degree_world_is_the_sun_of_an_83_degree_one():
    phases = np.linspace(0.0, 1.0, 37)
    np.testing.assert_allclose(solar_declination(97.0, phases),
                               solar_declination(83.0, phases), atol=1e-12)
    lat = np.deg2rad(np.linspace(-89.0, 89.0, 61))
    np.testing.assert_allclose(
        annual_insolation_by_latitude(lat, fixed_orbital_state(PlanetConfig(axial_tilt_deg=97.0))),
        annual_insolation_by_latitude(lat, fixed_orbital_state(PlanetConfig(axial_tilt_deg=83.0))),
        rtol=1e-9)


# --- the spin ----------------------------------------------------------------

@pytest.mark.parametrize("tilt, direction, sign", [
    (24.5, "prograde", 1.0), (24.5, "retrograde", -1.0),
    (90.0, "prograde", 1.0), (90.0, "retrograde", -1.0),
    (97.0, "prograde", -1.0), (97.0, "retrograde", 1.0),
    (177.4, "prograde", -1.0), (180.0, "retrograde", 1.0),
])
def test_a_turned_over_planet_spins_against_its_orbit(tilt, direction, sign):
    cfg = PlanetConfig(axial_tilt_deg=tilt, rotation_direction=direction)
    assert rotation_sign(cfg) == sign
    # A saved world_config.json reads the same.
    assert rotation_sign({"axial_tilt_deg": tilt, "rotation_direction": direction}) == sign
    assert spin_direction(cfg) == ("retrograde" if sign < 0 else "prograde")


def test_a_bare_direction_still_reads_as_it_always_did():
    assert rotation_sign("retrograde") == -1.0
    assert rotation_sign("prograde") == 1.0
    assert rotation_sign(None) == 1.0
    assert rotation_sign("prograde", tilt=97.0) == -1.0


def test_every_spin_reader_sees_the_turned_over_spin():
    from world.coastal_erosion import wave_climate
    from world.sphere import Grid
    from world.tides import semidiurnal_period_hours
    grid = Grid(72, 36, 6371.0)
    turned = PlanetConfig(axial_tilt_deg=97.0)
    retro = PlanetConfig(axial_tilt_deg=83.0, rotation_direction="retrograde")
    for a, b in zip(wave_climate(grid, turned), wave_climate(grid, retro)):
        np.testing.assert_array_equal(a, b)
    assert semidiurnal_period_hours(26.0, 27.3, 1.0, turned) == \
        semidiurnal_period_hours(26.0, 27.3, 1.0, "retrograde")


# --- the bounds ----------------------------------------------------------------

def test_the_tilt_reaches_180_and_no_further():
    assert LIMITS["axial_tilt_deg"] == (0.0, 180.0)
    assert clamp_field("axial_tilt_deg", 97.0) == (97.0, False)
    assert clamp_field("axial_tilt_deg", 200.0) == (180.0, True)
    schema = {f["name"]: f for g in config_schema(CONFIG) for f in g["fields"]}
    assert schema["axial_tilt_deg"]["max"] == 180.0


def test_the_import_interview_asks_up_to_180():
    from world.import_interview import build_interview
    rows = {row["id"]: row for row in
            build_interview("land-water", {"readable": False})["measurements"]}
    assert rows["axial_tilt"]["max"] == 180.0
    assert "turned over" in rows["axial_tilt"]["why"]


def test_saved_forcing_and_readers_accept_a_turned_over_tilt():
    from world.desert_ground import season_declinations
    from world.ground_forcing import saved_ground_forcing
    from world.uv_exposure import uv_index_arrays
    assert season_declinations(45.0, 97.0) == (83.0, -83.0)
    forcing = saved_ground_forcing(PlanetConfig(axial_tilt_deg=97.0), {
        "orbital_obliquity_deg": np.array([97.0], dtype=np.float32)})
    assert forcing.orbit.obliquity_deg == pytest.approx(97.0)
    land = np.ones((18, 36), dtype=bool)
    kwargs = dict(land=land, elevation=np.zeros(land.shape),
                  precip_annual=np.full(land.shape, 600.0))
    turned = uv_index_arrays(obliquity_deg=97.0, **kwargs)
    upright = uv_index_arrays(obliquity_deg=83.0, **kwargs)
    np.testing.assert_allclose(turned["uv_index_open"], upright["uv_index_open"])


# --- the gazetteer and the manuscript ----------------------------------------

def _world(tilt):
    planet = {"axial_tilt_deg": tilt, "day_length_hours": 24.0,
              "year_length_local_days": 365.0}
    return SimpleNamespace(summary={"planet": planet},
                           config={"axial_tilt_deg": tilt,
                                   "rotation_direction": "prograde"},
                           calendar={})


def test_daylight_at_45_north_in_midsummer_is_long_not_nil():
    """97 degrees used to give tan(97) < 0: no daylight at midsummer."""
    tilt = gz.season_tilt(_world(97.0).summary["planet"], _world(97.0).config)
    assert tilt == pytest.approx(83.0)
    summer = gz._daylight_hours(45.0, gz.SEASON_DECLINATION["midsummer"] * tilt, 24.0)
    winter = gz._daylight_hours(45.0, gz.SEASON_DECLINATION["midwinter"] * tilt, 24.0)
    assert summer == 24.0 and winter == 0.0
    # A tilt of 0 is no seasons, not Earth's 23.4.
    assert gz.season_tilt({"axial_tilt_deg": 0.0}, {}) == 0.0


def test_the_sky_says_midnight_sun_only_where_it_happens():
    def facts(tilt, lat):
        section = gz._sky(_world(tilt), lat, None)
        return {row["label"]: row["value"] for row in section["facts"]}
    near_equator = facts(97.0, 3.0)
    assert "Midnight sun" not in near_equator
    # At the solstice the sun stands over 83°N: 10° up at noon from 3°N.
    assert near_equator["Sun at noon"].startswith("10° high")
    assert "Midnight sun" in facts(97.0, 10.0)
    assert facts(97.0, 3.0)["Sunrise"].startswith("in the west")
    # An upright world is read as it always was.
    upright = facts(23.4, 50.0)
    assert "Sunrise" not in upright and "Midnight sun" not in upright


def test_the_planet_dossier_names_a_turned_over_tilt():
    assert gz._tilt_words({"axial_tilt_deg": 24.5}) == "24.5° — earthlike seasons"
    words = gz._tilt_words({"axial_tilt_deg": 97.0})
    assert "turned over" in words and "83" in words and "strong" in words


def test_scene_daylight_folds_the_tilt_too():
    from world.manuscript.scene_context import daylight_hours
    calendar = {"seasons": [{"id": "spring", "starts_on_day": 0}]}
    midsummer = 1 + 365 / 4
    turned = daylight_hours(calendar, 365.0, 97.0, 24.0, 45.0, midsummer)
    assert turned == daylight_hours(calendar, 365.0, 83.0, 24.0, 45.0, midsummer)
    assert turned > 20.0


# --- the brief ----------------------------------------------------------------

def test_seasons_steps_the_tilt_the_seasons_see_and_keeps_the_side():
    extreme = B.GRADED_STEPS["climate.seasonality"]["extreme"]["axial_tilt_deg"][1]
    gentle = B.GRADED_STEPS["climate.seasonality"]["gentle"]["axial_tilt_deg"][1]
    upright = SimpleNamespace(axial_tilt_deg=24.5)
    turned = SimpleNamespace(axial_tilt_deg=97.0)
    # Upright: exactly as before.
    assert B._stepped(upright, "axial_tilt_deg", "add", extreme) == 38.0
    assert B._stepped(upright, "axial_tilt_deg", "add", gentle) == 14.0
    # Turned over: Extreme makes the seasons harsher, not gentler.
    harsher = B._stepped(turned, "axial_tilt_deg", "add", extreme)
    gentler = B._stepped(turned, "axial_tilt_deg", "add", gentle)
    assert effective_obliquity(harsher) > 83.0 > effective_obliquity(gentler)
    assert is_turned_over(harsher) and is_turned_over(gentler)
    # And never across 90, which would quietly reverse the spin.
    assert is_turned_over(B._stepped(SimpleNamespace(axial_tilt_deg=95.0),
                                     "axial_tilt_deg", "add", extreme))


def test_compile_choices_steps_a_turned_over_baseline():
    brief = B.normalize_brief({"climate": {"seasonality": "extreme"}})
    baseline = PlanetConfig(axial_tilt_deg=97.0)
    overrides, origin = B.compile_choices(brief, baseline)
    assert origin["axial_tilt_deg"] == "climate.seasonality"
    assert overrides["axial_tilt_deg"] == pytest.approx(180.0 - 89.5)


@pytest.mark.parametrize("thesis, tilt", [
    ("A world with an axial tilt of 97 degrees.", 97.0),
    ("The planet is tilted 97° toward its star.", 97.0),
    ("a 97-degree tilt and long winters", 97.0),
    ("Like Uranus, it rolls on its side round the sun.", 98.0),
    ("a planet tilted on its side", 98.0),
    ("obliquity of 23.5°", 23.5),
])
def test_the_reading_proposes_the_tilt_it_was_given(thesis, tilt):
    reading = B.read_thesis(thesis)
    cues = [cue for cue in reading["cues"]
            if cue["field"] == "settings.axial_tilt_deg"]
    assert len(cues) == 1, reading["cues"]
    assert cues[0]["value"] == {"axial_tilt_deg": tilt}
    assert cues[0]["control"] == "settings-body"
    if tilt > 90:
        assert "turned over" in cues[0]["label"]
        # The number is the tilt, not the Tilted world's 62.
        assert not any(cue["kind"] == "planet" for cue in reading["cues"])


def test_words_that_are_not_a_tilt_are_not_read_as_one():
    for thesis in ("the tower tilted three times in the storm",
                   "a castle on its side of the river"):
        assert not any(cue["field"] == "settings.axial_tilt_deg"
                       for cue in B.read_thesis(thesis)["cues"]), thesis
    # The phrase alone still names the Tilted world.
    reading = B.read_thesis("axial tilt and inverted seasons")
    assert any(cue["value"] == "high_obliquity" for cue in reading["cues"])


def test_the_reading_says_what_retrograde_does_to_a_turned_over_planet():
    notes = " ".join(B.read_thesis(
        "tilted 97° and it spins backwards")["unsupported"])
    assert "turns it back" in notes


def test_the_reading_says_an_exact_tilt_replaces_the_seasons_step():
    reading = B.read_thesis("an axial tilt of 97 degrees",
                            {"climate": {"seasonality": "extreme"}})
    assert any("replaces that step" in note for note in reading["unsupported"])


def test_the_vocabulary_publishes_how_a_tilt_is_read():
    notes = " ".join(B.vocabulary()["notes"])
    assert "Uranus" in notes and "turned over" in notes
    for phrase in B.TILT_PHRASES:
        if "97" in phrase or "Uranus" in phrase or "side" in phrase:
            assert B.tilt_reading(phrase.lower()), phrase


# --- what the author reads -------------------------------------------------------

def test_the_celestial_panel_says_which_way_a_turned_over_planet_turns():
    from world.celestial import describe
    rotation = describe({"axial_tilt_deg": 97.0,
                         "rotation_direction": "prograde"})["rotation"]
    assert rotation["direction"] == "retrograde"
    assert rotation["chosen_direction"] == "prograde"
    assert rotation["turned_over"] is True
    assert "turned over" in rotation["effect"] and "83°" in rotation["effect"]
    upright = describe({"axial_tilt_deg": 24.5})["rotation"]
    assert upright["direction"] == "prograde" and upright["turned_over"] is False


def test_the_tilt_help_says_what_past_90_means():
    from world import setting_help as sh
    help_ = sh.help_for("axial_tilt_deg")
    assert "turned over" in help_["definition"]
    assert "Uranus" in help_["definition"]
    assert help_["range"] == [0.0, 180.0]
    assert "90" in sh.help_for("rotation_direction")["definition"]
