"""Planetary rotation, orbit, star and dominant-moon authoring contracts."""

from __future__ import annotations

from app_composition_probe import run_app_section


import json
import math
import re
from pathlib import Path
import shutil
import subprocess

import pytest

from studio_routes import create
from studio_routes.parsers import JsonResponse
from world.celestial import describe
from world.config import CONFIG


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def test_earth_reference_reports_rotation_kepler_flux_and_tides():
    summary = describe({
        "radius_km": 6371.0,
        "gravity": 9.80665,
        "day_length_hours": 24.0,
        "year_length_days": 365.2568983,
        "stellar_irradiance_wm2": 1361.0,
        "star_luminosity_solar": 1.0,
        "star_mass_solar": 1.0,
        "orbital_distance_au": 1.0,
        "orbital_eccentricity": 0.0,
        "tides_enabled": True,
        "moon_mass_lunar": 1.0,
        "moon_distance_km": 384400.0,
        "moon_orbital_period_days": 27.3217,
        "moon_inclination_deg": 5.1,
    })

    assert summary["schema_version"] == 1
    assert summary["rotation"]["equatorial_speed_m_s"] == pytest.approx(
        463.31, abs=0.02)
    assert summary["rotation"]["regime"] == "earthlike"
    assert summary["orbit"]["kepler_year_earth_days"] == pytest.approx(
        365.2569, abs=0.001)
    assert summary["orbit"]["consistency"] == "aligned"
    assert summary["star"]["flux_ratio_to_atlas_reference"] == 1.0
    assert summary["satellite"]["lunar_tide_ratio_to_earth"] == pytest.approx(
        1.0, abs=0.001)
    assert summary["satellite"]["semidiurnal_period_hours"] == pytest.approx(
        12.42, abs=0.05)


def test_authored_day_and_year_remain_independent_but_mismatch_is_visible():
    summary = describe({
        "day_length_hours": 48.0,
        "year_length_days": 100.0,
        "star_mass_solar": 1.0,
        "orbital_distance_au": 1.0,
    })
    assert summary["rotation"]["regime"] == "slow"
    assert summary["orbit"]["authored_year_earth_days"] == 200.0
    assert summary["orbit"]["consistency"] == "review"
    assert summary["orbit"]["physical_year_local_days"] == pytest.approx(
        182.6284, abs=0.001)
    assert "preserves it" in summary["orbit"]["consistency_note"]


def test_star_distance_and_moon_distance_have_the_expected_physical_scaling():
    near_star = describe({
        "star_mass_solar": 1.0,
        "star_luminosity_solar": 1.0,
        "orbital_distance_au": 1.0,
    })
    far_star = describe({
        "star_mass_solar": 1.0,
        "star_luminosity_solar": 1.0,
        "orbital_distance_au": 2.0,
    })
    assert far_star["star"]["annual_mean_flux_w_m2"] == pytest.approx(
        near_star["star"]["annual_mean_flux_w_m2"] / 4.0, abs=0.01)
    assert far_star["orbit"]["kepler_year_earth_days"] == pytest.approx(
        near_star["orbit"]["kepler_year_earth_days"] * math.sqrt(8.0),
        abs=0.01)

    near_moon = describe({"moon_mass_lunar": 1.0, "moon_distance_km": 200000.0})
    far_moon = describe({"moon_mass_lunar": 1.0, "moon_distance_km": 400000.0})
    assert near_moon["satellite"]["lunar_equilibrium_range_m"] == pytest.approx(
        far_moon["satellite"]["lunar_equilibrium_range_m"] * 8.0,
        rel=1e-5)


def test_disabling_tides_keeps_moon_facts_but_removes_tidal_output():
    summary = describe({
        "tides_enabled": False,
        "moon_mass_lunar": 4.0,
        "moon_distance_km": 250000.0,
    })
    assert summary["satellite"]["enabled"] is False
    assert summary["satellite"]["mass_lunar"] == 4.0
    assert summary["satellite"]["combined_equilibrium_range_m"] == 0.0
    assert "disabled" in summary["satellite"]["effect"].lower()
    assert any("one dominant moon" in limit.lower()
               for limit in summary["model_limits"])


def test_a_moonless_world_has_a_solar_tide_twice_a_local_day():
    from world.tides import semidiurnal_period_hours
    values = {"day_length_hours": 30.0, "moon_orbital_period_days": 27.3217,
              "moon_distance_km": 384400.0}
    moonless = describe({**values, "moon_mass_lunar": 0.0})["satellite"]
    assert moonless["semidiurnal_period_hours"] == 15.0
    assert moonless["lunar_equilibrium_range_m"] == 0.0
    assert moonless["stellar_equilibrium_range_m"] > 0.0
    assert "no spring or neap tides" in moonless["effect"]
    # The settings panel quotes the tide model's own period, moon or not.
    with_moon = describe({**values, "moon_mass_lunar": 1.0})["satellite"]
    assert with_moon["semidiurnal_period_hours"] == round(
        semidiurnal_period_hours(30.0, 27.3217, 1.0), 4)
    assert "spring or neap" not in with_moon["effect"]


def test_route_adapter_validates_values_and_uses_the_config_contract(monkeypatch):
    calls = []
    resolved = object()
    monkeypatch.setattr(
        create, "apply_dict_overrides",
        lambda base, values: calls.append((base, values)) or resolved)
    monkeypatch.setattr(
        create, "describe_celestial",
        lambda config: calls.append(("describe", config)) or {"rotation": {}})

    response = create.post_celestial_summary({
        "values": {"day_length_hours": 30},
    })
    assert response == JsonResponse({"rotation": {}})
    assert calls == [
        (CONFIG, {"day_length_hours": 30}), ("describe", resolved),
    ]
    assert create.post_celestial_summary({
        "values": ["wrong"],
    }) == JsonResponse({
        "error": "Celestial settings values must be an object",
    }, 400)


def test_studio_dispatcher_only_delegates_the_celestial_summary():
    from studio_routes.registry import EXACT_ROUTES
    routes = {(route.method, route.path): route for route in EXACT_ROUTES}
    assert routes[("POST", "/api/celestial-summary")].adapter is \
        create.post_celestial_summary


def _run_module(script):
    module = (WEB / "celestial-settings.js").as_posix()
    source = f"""
      const celestial = require({json.dumps(module)});
      const result = (() => {{ {script} }})();
      Promise.resolve(result).then(value =>
        process.stdout.write(JSON.stringify(value)));
    """
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_scene_perihelion_is_measured_from_the_planets_own_spring_equinox():
    angles = _run_module("""
        const convert = celestial.seasonalPerihelionLongitude;
        return [convert(45, 57.9, 180), convert(45, 225, 0),
                convert(45, 225, 180), convert(135, 116, 0), convert(0, 0, -180)];
    """)
    assert angles == pytest.approx([102.9, 90, 270, 71, 0])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_browser_controller_owns_lifecycle_and_updates_shared_settings():
    result = _run_module("""
      // The reader's language, marked so the test sees what went through it.
      globalThis.AtlasInterfaceLanguage = {t: (key, values = {}) =>
        '«' + key.replace(/\\{(\\w+)\\}/g, (m, name) => String(values[name])) + '»'};
      function target() {
        return {
          innerHTML: '', adds: [], removes: [],
          addEventListener(type) { this.adds.push(type); },
          removeEventListener(type) { this.removes.push(type); },
          querySelectorAll() { return []; },
          querySelector() { return null; },
          contains() { return true; },
        };
      }
      const host = target();
      const consequences = target();
      const actions = target();
      const chip = {textContent: ''};
      const nodes = {
        'celestial-controls': host,
        'celestial-consequences': consequences,
        'celestial-summary-chip': chip,
        'celestial-actions': actions,
      };
      const fields = celestial.GROUPS.flatMap(group => group.fields).map(field => ({
        name: field.name,
        type: field.name === 'tides_enabled' ? 'bool'
          : field.name === 'rotation_direction' ? 'str' : 'float',
        value: field.name === 'tides_enabled' ? true
          : field.name === 'rotation_direction' ? 'prograde' : 1,
        min: 0,
        max: 2000,
        choices: field.name === 'rotation_direction'
          ? [{value: 'prograde', label: 'Prograde'}, {value: 'retrograde', label: 'Retrograde'}]
          : [],
      }));
      const values = Object.fromEntries(fields.map(field => [field.name, field.value]));
      const state = {
        settingsSchema: [{id: 'planet', fields}],
        settingsValues: {...values},
        settingsBaseline: {...values},
      };
      const calls = [];
      const controller = celestial.create({
        document: {getElementById: id => nodes[id] || null, activeElement: null},
        state,
        fetch: async () => ({ok: true, json: async () => ({})}),
        setTimeout: callback => { calls.push('scheduled'); return calls.length; },
        clearTimeout: () => {},
        renderAdvanced: () => calls.push('advanced'),
        updateOverrideCount: () => calls.push('count'),
      });
      const first = controller.init();
      const second = controller.init();
      const changed = controller.applyControl({
        dataset: {celestialSetting: 'day_length_hours', type: 'float'},
        value: '30', min: '1', max: '2000',
      });
      const spun = controller.applyControl({
        dataset: {celestialSetting: 'rotation_direction', type: 'str'},
        value: 'retrograde',
      });
      controller.dispose();
      return {
        same: first === controller && second === controller,
        changed,
        spun,
        value: state.settingsValues.day_length_hours,
        spin: state.settingsValues.rotation_direction,
        spinSelect: host.innerHTML.includes('<select data-celestial-setting="rotation_direction"')
          && host.innerHTML.includes('<option value="retrograde"'),
        // A choice and a unit are the reader's words (they were English
        // in every interface), and keep their key for a language switch.
        spinWords: host.innerHTML.includes('data-i18n="Retrograde">«Retrograde»</option>'),
        unitWords: host.innerHTML.includes('<em data-i18n="local days">«local days»</em>'),
        listeners: host.adds.concat(consequences.adds, actions.adds),
        removed: host.removes.concat(consequences.removes, actions.removes),
        calls,
        hasControls: host.innerHTML.includes('day_length_hours')
          && host.innerHTML.includes('moon_distance_km'),
      };
    """)
    assert result["same"] is True
    assert result["changed"] is True
    assert result["value"] == 30
    assert result["spun"] is True
    assert result["spin"] == "retrograde"
    assert result["spinSelect"] is True
    assert result["spinWords"] is True
    assert result["unitWords"] is True
    # The host listens for its presets' clicks as well as its controls.
    assert result["listeners"] == ["change", "click", "click", "click"]
    assert result["removed"] == ["change", "click", "click", "click"]
    assert result["calls"].count("advanced") == 2
    assert result["calls"].count("count") == 2
    assert result["hasControls"] is True


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_orbit_preset_is_one_edit_of_existing_settings():
    result = _run_module("""
      const status = {textContent: '', hidden: true};
      const host = {innerHTML: '', addEventListener() {}, removeEventListener() {},
        querySelectorAll() { return []; },
        querySelector(selector) { return selector === '[data-orbit-preset-status]' ? status : null; },
        contains() { return true; }};
      const names = celestial.GROUPS.flatMap(group => group.fields).map(field => field.name);
      const values = Object.fromEntries(names.map(name => [name, 0]));
      const state = {settingsSchema: [{id: 'planet', fields: names.map(name => ({name, type: 'float', value: 0}))}],
        settingsValues: {...values}, settingsBaseline: {...values}};
      const applied = [];
      const controller = celestial.create({
        document: {getElementById: id => (id === 'celestial-controls' ? host : null), activeElement: null},
        state, setTimeout: () => 1, clearTimeout: () => {},
        applyPreset: (set, label) => {
          applied.push(label);
          Object.assign(state.settingsValues, set);
          return Object.keys(set);
        },
      });
      controller.init();
      const known = celestial.ORBIT_PRESETS.every(preset =>
        Object.keys(preset.values).every(name => names.includes(name)));
      const ok = controller.applyPreset('uranus');
      return {known, ok, applied, tilt: state.settingsValues.axial_tilt_deg,
        lock: state.settingsValues.spin_orbit_resonance, status: status.textContent,
        shown: !status.hidden, buttons: (host.innerHTML.match(/data-orbit-preset="/g) || []).length,
        ids: celestial.ORBIT_PRESETS.map(preset => preset.id)};
    """)
    # Every preset is only values for settings the panel already has.
    assert result["known"] is True
    assert result["ok"] is True
    assert result["applied"] == ["choosing the Uranus-like orbit"]
    assert result["tilt"] == 97.77 and result["lock"] == "none"
    assert result["shown"] and result["status"].startswith("Uranus-like set Axial tilt: 97.77°")
    assert result["buttons"] == len(result["ids"]) == 7
    assert result["ids"] == ["earth", "mars", "mercury", "locked", "uranus", "eccentric", "fast-wobble"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_highly_eccentric_preset_keeps_the_years_sunlight():
    """An orbit of eccentricity 0.6 gets 1.25 times a round one's year of
    sunlight at the same distance: the preset promised a long, cold winter
    and built a 36 °C world with none. It widens the orbit so the year's mean
    stays the author's, and lets the year follow Kepler's law."""
    result = _run_module("""
      const host = {innerHTML: '', addEventListener() {}, removeEventListener() {},
        querySelectorAll() { return []; }, querySelector() { return null; },
        contains() { return true; }};
      const names = celestial.GROUPS.flatMap(group => group.fields).map(field => field.name);
      const values = {...Object.fromEntries(names.map(name => [name, 0])),
        orbital_distance_au: 1.5, orbital_eccentricity: 0};
      const state = {settingsSchema: [{id: 'planet', fields: names.map(name => ({name, type: 'float', value: 0}))}],
        settingsValues: {...values}, settingsBaseline: {...values}};
      const followed = [];
      const controller = celestial.create({
        document: {getElementById: id => (id === 'celestial-controls' ? host : null), activeElement: null},
        state, setTimeout: () => 1, clearTimeout: () => {},
        applyPreset: (set) => { Object.assign(state.settingsValues, set); return Object.keys(set); },
        keepYearInStep: name => followed.push(name),
      });
      controller.init();
      controller.applyPreset('eccentric');
      const once = state.settingsValues.orbital_distance_au;
      controller.applyPreset('eccentric');
      controller.applyPreset('earth');
      return {once, twice: state.settingsValues.orbital_distance_au, followed,
        e: state.settingsValues.orbital_eccentricity};
    """)
    # The year's mean goes as 1 / (a^2 sqrt(1 - e^2)).
    assert result["once"] == pytest.approx(1.5 / 0.64 ** 0.25, abs=1e-4)
    assert (1.5 ** 2) / (result["once"] ** 2 * 0.8) == pytest.approx(1.0, abs=1e-3)
    # Applied again it is already that orbit; another preset leaves the
    # distance be, and only the eccentric one asks the year to follow.
    assert result["twice"] == result["once"]
    assert result["followed"] == ["orbital_distance_au", "orbital_distance_au"]
    assert result["e"] == 0.0167


def test_every_orbit_preset_is_within_the_settings_limits():
    from world.config import LIMITS
    found = 0
    text = (WEB / "celestial-settings.js").read_text(encoding="utf-8")
    block = text[text.index("const ORBIT_PRESETS"):text.index("/* What the host decides")]
    for name, value in re.findall(r"(\w+): (-?[0-9.]+)[,}]", block):
        if name in LIMITS:
            low, high = LIMITS[name]
            assert low <= float(value) <= high, name
            found += 1
    assert found == 7 * 8


def test_create_and_advanced_surfaces_share_one_state_and_explain_limits():
    index = (WEB / 'index.html').read_text(encoding='utf-8')
    module = (WEB / 'celestial-settings.js').read_text(encoding='utf-8')
    advanced = (WEB / 'advanced-settings.js').read_text(encoding='utf-8')
    assert index.index('src="advanced-settings.js"') < index.index('src="celestial-settings.js"') < index.index('src="app.js"')
    assert 'state.settingsValues[name] = value' in advanced and 'state.settingsValues[name] = value' in module
    assert 'context.onSettingChange?.(name, value)' in advanced
    result = run_app_section('create-settings', """
      let config;const calls=[];global.localStorage={};window.AtlasAdvancedSettings={create:options=>{config=options;return {};}};
      services.celestialSettingsDomain={syncFromState:()=>calls.push(['celestial',state.settingsValues.moon])};
      services.advancedSettingsDomain={loadSettingsSchema:async options=>{calls.push(['schema',options]);return 'loaded';},
        renderSettings:()=>{calls.push(['advanced']);return 'rendered';}};
      state.settingsValues={moon:2};section.composeAdvancedSettingsDomain();config.onSettingChange();
      const loaded=await section.loadSettingsSchema({reset:true}),rendered=section.renderSettings();return {calls,loaded,rendered};
    """)
    assert result == {'calls': [['celestial', 2], ['schema', {'reset': True}], ['celestial', 2],
                              ['advanced'], ['celestial', 2]], 'loaded': 'loaded', 'rendered': 'rendered'}
    assert "'/api/celestial-summary'" in module
    for limit in ('stellar colour', 'N-body', 'one dominant moon', 'tide tables'):
        assert limit.lower() in (ROOT / 'world' / 'celestial.py').read_text(encoding='utf-8').lower()


def test_the_moon_period_is_in_local_days_for_the_tide_too():
    # A 48-hour day and a moon of 27.32 local days: the moon's orbit is
    # 54.64 Earth days, the same moon the calendar counts.
    import pytest
    from world.tides import semidiurnal_period_hours
    period = semidiurnal_period_hours(48.0, 27.32, 1.0)
    assert period == pytest.approx(24.0 / (2.0 * abs(1.0 / 2.0 - 1.0 / 54.64)), rel=1e-6)
    assert semidiurnal_period_hours(24.0, 27.32, 1.0) == pytest.approx(12.456, abs=0.001)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_summary_chip_follows_a_language_change():
    said = _run_module("""
      let language = 'en';
      globalThis.AtlasInterfaceLanguage = {t: (key, values = {}) =>
        (language === 'de' ? 'DE:' : '') + key.replace(/\\{(\\w+)\\}/g, (m, name) => String(values[name]))};
      const view = new EventTarget();
      const chip = {textContent: ''};
      let pending = null;
      const summary = {satellite: {enabled: false}, rotation: {day_length_hours: 24, direction: 'prograde'},
        orbit: {authored_year_local_days: 365}, star: {flux_ratio_to_atlas_reference: 1}};
      const controller = celestial.create({
        document: {defaultView: view, getElementById: id => id === 'celestial-summary-chip' ? chip : null},
        state: {settingsSchema: [], settingsValues: {}, settingsBaseline: {}},
        fetch: async () => ({ok: true, json: async () => summary}),
        setTimeout: callback => { pending = callback; return 1; },
        clearTimeout: () => {},
      });
      const settle = async () => { const run = pending; pending = null; run?.();
        for (let i = 0; i < 5; i += 1) await Promise.resolve(); };
      return (async () => {
        controller.init();
        await settle();
        const before = chip.textContent;
        language = 'de';
        view.dispatchEvent(new Event('atlas:interface-language-changed'));
        await settle();
        const after = chip.textContent;
        controller.dispose();
        return [before, after];
      })();
    """)
    before, after = said
    assert before.startswith("24 h day") and "DE:" not in before
    assert after.startswith("DE:24 h day") and "DE:tides off" in after
