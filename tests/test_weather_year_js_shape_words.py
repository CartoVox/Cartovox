"""A disc has a hub; a flat sheet has a middle. The weather-year log says so."""

from __future__ import annotations

import pytest

from test_weather_year_module import FAKE_DOM, NODE, _run

pytestmark = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")

YEAR_EVENTS = """
      events.extremes = {
        summary: { heatwaves: 0, cold_snaps: 0, weakenings: 1 },
        events: [],
        weakenings: [{ id: 'vortex-1', hemisphere: 'north', major: true, start_day: 1, days: 30,
          date: 'Day 1', steps: [1] }],
        vortex: Array.from({ length: 12 }, (_, i) => ({ index: i,
          north: { strength_ms: 38, state: 'strong' },
          south: { strength_ms: 0, state: 'none' } })),
      };
      events.ice = { extent: Array.from({ length: 12 }, (_, i) => (
        { step: i, north_km2: 4.2e6, south_km2: 1.1e6 })) };
      const openLog = () => {
        const domain = weatherYear.create({ document: doc, state, fetch: fetchImpl, createImage,
          escapeHtml: value => String(value ?? ''), window: {} });
        domain.init();
        fire('btn-weather-year', 'click');
        return new Promise(resolve => setTimeout(() => {
          domain.setStep(1);
          resolve({ log: nodes.get('weather-year-log').innerHTML });
        }, 20));
      };
"""


def test_a_globe_weather_year_log_still_names_the_polar_vortex():
    result = _run(FAKE_DOM + YEAR_EVENTS + "return openLog();")
    said = result["log"].lower()
    assert "polar vortex" in said
    assert "mid-latitude" in said
    assert "in the north" in said and "in the south" in said


def test_a_disc_weather_year_log_names_the_hub_not_a_pole():
    result = _run(FAKE_DOM + YEAR_EVENTS + """
      state.activeWorldData = { region_world: { disc: { diameter_km: 2000, rim_km: 1000,
        globe_radius_km: 871.723, rim_deg: 70 } } };
      return openLog();
    """)
    said = result["log"].lower()
    assert "polar" not in said
    assert "mid-latitude" not in said
    assert "hemisphere" not in said
    assert "in the north" not in said and "in the south" not in said
    assert "hub" in said


def test_a_flat_weather_year_log_names_the_sheet_not_a_pole():
    result = _run(FAKE_DOM + YEAR_EVENTS + """
      index.sheet_km = [6000, 3000];
      state.activeWorldData = { flat_world: { sheet_km: [6000, 3000] } };
      return openLog();
    """)
    said = result["log"].lower()
    assert "polar" not in said
    assert "mid-latitude" not in said
    assert "hemisphere" not in said
    assert "sheet" in said or "middle" in said
