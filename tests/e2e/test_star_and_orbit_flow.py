"""Browser journey: an author types in their own star system.

A tester: "the simulation wouldn't really take actual numbers for my solar
system. plus I've got a precessing gyroscopic orbit, which isn't really an
option." Create's Star & orbit group now takes the system's numbers with
units, shows what they make (Kepler's year, the sunlight against Earth's,
the star's type, the closest approach's season, the precession cycle) and
warns rather than refuses. The axis's wobble has its own group and an
animated gyroscope diagram; Essentials keeps the closest approach and the
orbit's own turn back as specialist controls. One-click orbit presets fill
those same controls, say what they set, and are one step of Undo.
"""
from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

from e2e.clipped_text import format_rows, scan
from tests.e2e.test_v082_flow import open_create

pytestmark = pytest.mark.e2e


def _enter(page, name, value):
    control = page.locator(f'[data-celestial-setting="{name}"]')
    control.scroll_into_view_if_needed()
    control.fill(str(value))
    control.dispatch_event('change')


def _open_designer(page):
    page.locator('#brief-tab-planet').click()
    designer = page.locator('#celestial-designer')
    if not designer.evaluate('el => el.open'):
        designer.locator(':scope > summary').click()
    return designer


@pytest.mark.viewports('desktop', reason='the panel and its derivations; layout is covered elsewhere')
def test_an_author_enters_their_own_star_system(atlas_page):
    page = open_create(atlas_page)
    _open_designer(page)

    # An orange dwarf's world: 0.8 Suns, 0.35 Suns bright, 0.6 AU out on a
    # 0.3 orbit, the closest approach at northern midsummer, precessing.
    _enter(page, 'star_mass_solar', 0.8)
    _enter(page, 'star_luminosity_solar', 0.35)
    _enter(page, 'orbital_distance_au', 0.6)
    _enter(page, 'orbital_eccentricity', 0.3)
    elements = page.locator('.celestial-orbital-elements')
    elements.locator('summary').click()
    expect(elements).to_contain_text('ϖ = (Ω + ω) mod 360°')
    longitude = page.locator('[data-celestial-setting="longitude_of_periapsis_deg"]')
    previous = longitude.input_value()
    elements.locator('[data-perihelion-angle="node"]').fill('45')
    elements.locator('[data-perihelion-angle="argument"]').fill('57.9')
    apply_longitude = elements.locator('[data-use-perihelion-elements]')
    apply_longitude.click()
    expect(longitude).to_have_value(previous)
    equinox = elements.locator('[data-perihelion-angle="equinox"]')
    equinox.fill('180')
    apply_longitude.click()
    expect(longitude).to_have_value('102.9')
    elements.locator('[data-perihelion-angle="argument"]').fill('225')
    equinox.fill('0')
    apply_longitude.click()
    expect(longitude).to_have_value('90')
    equinox.fill('180')
    apply_longitude.click()
    expect(longitude).to_have_value('270')
    _enter(page, 'precession_period_years', 5000)

    values = page.evaluate('state.settingsValues')
    assert values['star_mass_solar'] == 0.8
    assert values['star_luminosity_solar'] == 0.35
    assert values['orbital_eccentricity'] == 0.3
    assert values['longitude_of_periapsis_deg'] == 270
    assert values['precession_period_years'] == 5000
    # Kepler's year followed the orbit, in local days (the link is on).
    kepler_days = 365.2568983 * (0.6 ** 3 / 0.8) ** 0.5 * 24 / values['day_length_hours']
    assert values['year_length_days'] == pytest.approx(kepler_days, abs=0.1)

    star = page.locator('[data-celestial-star]')
    expect(star).to_contain_text('K-type orange dwarf', timeout=20_000)
    heating = page.locator('[data-celestial-heating]')
    expect(heating).to_contain_text("× Earth's")
    approach = page.locator('[data-celestial-periapsis]')
    expect(approach).to_contain_text('northern summer')
    # Figures group their thousands with a thin space (fd378f613).
    expect(page.locator('[data-celestial-precession]')).to_contain_text(
        re.compile(r'once every 5\s?000 years'))
    expect(page.locator('[data-celestial-warnings]')).to_contain_text(
        'the sunlight of the farthest point')

    # A very hot system warns and is kept.
    _enter(page, 'star_luminosity_solar', 2.0)
    expect(page.locator('[data-celestial-warnings]')).to_contain_text('Very hot')
    assert page.evaluate('state.settingsValues.star_luminosity_solar') == 2.0
    # ... and the main-sequence luminosity is one click away.
    page.locator('[data-use-main-sequence]').click()
    assert page.evaluate('state.settingsValues.star_luminosity_solar') == pytest.approx(0.4096)

    # The numbers go into the build's recipe as entered.
    overrides = page.evaluate('collectWorldRecipe().overrides')
    assert overrides['orbital_eccentricity'] == 0.3
    assert overrides['precession_period_years'] == 5000

    # The axis as a gyroscope: the diagram draws the orbit with its closest
    # approach and seasons, and the axis turning round its cone.
    axis = page.locator('[data-celestial-axis]')
    expect(axis).to_contain_text(re.compile(r'Wobbles once every 5\s?000 years'))
    diagram = axis.locator('[data-axis-diagram]')
    expect(diagram).to_be_visible()
    expect(diagram.locator('.axis-diagram-mark')).to_have_count(4)
    start = diagram.locator('[data-axis-line]').get_attribute('x2')
    page.wait_for_function(
        "start => document.querySelector('[data-celestial-axis] [data-axis-line]')"
        "?.getAttribute('x2') !== start", arg=start, timeout=10_000)
    # The year of the wobble turns the axis and walks the closest approach.
    _enter(page, 'precession_year', 1250)
    expect(axis).to_contain_text('90° round its cone')
    expect(approach).to_contain_text('northern autumn')
    # A planet like this one's own wobble is one click away.
    page.locator('[data-use-physical-wobble]').click()
    estimate = page.evaluate('state.settingsValues.precession_period_years')
    assert 1000 < estimate < 1_000_000 and estimate != 5000
    # Still under reduced motion: the axis stays where the year built has it.
    page.emulate_media(reduced_motion='reduce')
    _enter(page, 'precession_year', 0)
    expect(axis).to_contain_text('· 0° round its cone')
    line, now = axis.locator('[data-axis-line]'), axis.locator('[data-axis-now]')
    assert line.get_attribute('x2') == now.get_attribute('cx')
    page.emulate_media(reduced_motion='no-preference')

    clipped = [row for row in scan(page) if 'celestial' in row['selector']]
    assert not clipped, format_rows(clipped)

    # Essentials keeps the closest approach and the orbit's turn back; the
    # axis's wobble is a main control.
    page.evaluate("atlasAppSettings.set({workspace:{surface:'essentials'}})")
    expect(page.locator('[data-celestial-setting="apsidal_precession_period_years"]')).to_be_hidden()
    expect(page.locator('[data-celestial-setting="longitude_of_periapsis_deg"]')).to_be_hidden()
    expect(page.locator('[data-celestial-setting="precession_period_years"]')).to_be_visible()
    expect(page.locator('[data-celestial-setting="orbital_distance_au"]')).to_be_visible()
    page.evaluate("atlasAppSettings.set({workspace:{surface:'everything'}})")


@pytest.mark.viewports('desktop', reason='the presets fill the same controls; layout is covered elsewhere')
def test_an_author_picks_an_orbit_preset_and_takes_it_back(atlas_page):
    page = open_create(atlas_page)
    _open_designer(page)
    presets = page.locator('[data-celestial-presets]')
    expect(presets.locator('[data-orbit-preset]')).to_have_count(7)
    before = page.evaluate('({...state.settingsValues})')

    # One click fills the orbit's own settings and says what it set.
    presets.locator('[data-orbit-preset="uranus"]').click()
    values = page.evaluate('state.settingsValues')
    assert values['axial_tilt_deg'] == 97.77
    assert values['orbital_eccentricity'] == 0.046
    # The star, the distance and the moon stay the author's.
    for name in ('star_mass_solar', 'orbital_distance_au', 'moon_mass_lunar'):
        assert values[name] == before[name]
    expect(presets.locator('[data-orbit-preset-status]')).to_contain_text('Uranus-like set Axial tilt: 97.77°')
    expect(page.locator('[data-celestial-setting="axial_tilt_deg"]')).to_have_value('97.77')
    # The panel reads the turned-over world it made.
    expect(page.locator('[data-celestial-axis]')).to_contain_text('No wobble set', timeout=20_000)
    # It is an edit like any other: the recipe carries it, and Undo takes it back.
    assert page.evaluate('collectWorldRecipe().overrides')['axial_tilt_deg'] == 97.77
    assert page.evaluate('advancedSettingsDomain.historyState().undo.at(-1)') == 'choosing the Uranus-like orbit'
    page.evaluate('advancedSettingsDomain.undo()')
    assert page.evaluate('state.settingsValues.axial_tilt_deg') == before['axial_tilt_deg']

    # Earth's wobble on Earth's orbit: each hemisphere's summers over the
    # cycle, the year built marked (no chart without a cycle, as Uranus-like).
    assert page.locator('[data-seasons-cycle]').count() == 0
    presets.locator('[data-orbit-preset="earth"]').click()
    chart = page.locator('[data-seasons-cycle]')
    expect(chart).to_be_visible(timeout=20_000)
    expect(chart).to_contain_text('Northern summers')
    expect(chart.locator('.seasons-chart-hit')).to_have_count(49)
    expect(chart.locator('[data-seasons-built]')).to_have_count(1)
    expect(chart.locator('[data-seasons-cycle-note]')).to_contain_text('northern summers get -3.2%')

    # A lock fills the lock: Mercury's three spins every two orbits.
    presets.locator('[data-orbit-preset="mercury"]').click()
    expect(page.locator('[data-celestial-resonance]')).to_contain_text('Three spins every two orbits',
                                                                       timeout=20_000)
    clipped = [row for row in scan(page) if 'celestial' in row['selector']]
    assert not clipped, format_rows(clipped)


def test_climate_inputs_explain_sun_and_earth_reference_values(atlas_page):
    page = open_create(atlas_page)
    designer = _open_designer(page)
    star = designer.locator('[data-celestial-group="star"]')
    expect(star.get_by_text('1.0 = the Sun’s mass.', exact=True)).to_be_visible()
    expect(star.get_by_text('1.0 = the Sun’s brightness.', exact=True)).to_be_visible()
    expect(star.get_by_text('1 AU = Earth’s distance from the Sun.', exact=True)).to_be_visible()
    expect(star.locator('.orbit-climate-hint')).to_contain_text('makes the world colder')
    _enter(page, 'star_luminosity_solar', 0.35)
    assert page.evaluate('state.settingsValues.star_luminosity_solar') == 0.35

    atlas_page.open_workspace('create', 'history')
    climate = page.locator('#history-climate-settings')
    climate.locator(':scope > summary').click()
    expect(climate.get_by_label('Star luminosity', exact=True)).to_have_accessible_description(
        '1.0 = the Sun’s brightness.')
    expect(climate.get_by_label('Orbital distance', exact=True)).to_have_accessible_description(
        '1 AU = Earth’s distance from the Sun.')
    expect(climate.locator('#history-star-luminosity-hint')).to_be_visible()
    expect(climate.locator('#history-orbital-distance-hint')).to_be_visible()
    expect(climate.locator('.orbit-climate-hint')).to_be_visible()
    expect(climate.get_by_text('pushes the ground down', exact=False)).to_be_visible()
    expect(climate.get_by_text('help pace ice ages', exact=False)).to_be_visible()

    page.evaluate("atlasAppSettings.set({appearance:{language:'fr'}})")
    expect(climate.locator('#history-star-luminosity-hint')).to_have_text('1,0 = la luminosité du Soleil.')
    expect(climate.locator('#history-orbital-distance-hint')).to_have_text('1 UA = la distance de la Terre au Soleil.')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')


def test_year_keeps_full_precision_across_create_controls(atlas_page):
    page = open_create(atlas_page)
    _open_designer(page)
    _enter(page, 'orbital_distance_au', 1.123)
    expected = page.evaluate('AtlasCelestialSettings.keplerLocalDays(state.settingsValues)')
    year = page.locator('[data-celestial-setting="year_length_days"]')
    assert expected != round(expected, 3)
    assert float(year.input_value()) == pytest.approx(expected, abs=1e-12)
    assert page.evaluate('state.settingsValues.year_length_days') == expected

    page.locator('#brief-tab-advanced').click()
    page.locator('#settings-search').fill('Year length')
    advanced = page.locator('#settings-body [data-setting="year_length_days"]')
    expect(advanced).to_be_visible()
    assert float(advanced.input_value()) == pytest.approx(expected, abs=1e-12)
    advanced.fill('499.123')
    advanced.dispatch_event('change')
    assert advanced.evaluate('field => field.validity.valid')
    assert page.evaluate('collectWorldRecipe().overrides.year_length_days') == 499.123

    _open_designer(page)
    expect(year).to_have_value('499.123')
    assert year.evaluate('field => field.validity.valid')
    _enter(page, 'year_length_days', 501.257)
    assert page.evaluate('collectWorldRecipe().overrides.year_length_days') == 501.257
