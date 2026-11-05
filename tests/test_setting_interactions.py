"""Which settings work together, and why (tester round 2026-09-23).

"Showing what settings affect each other would help with chasing down
issues." The sheet now lists, for each setting, the others it pulls with or
against and the reason in words. A coupling that names a setting that does
not exist would send an author looking for nothing, so every name is checked
against the configuration, and each pair reads in both directions.
"""
from __future__ import annotations

import dataclasses
from pathlib import Path

from world.config import CONFIG
from world.setting_help import GATES, INTERACTIONS, help_for, related_for

ROOT = Path(__file__).resolve().parents[1]
FIELDS = {field.name for field in dataclasses.fields(CONFIG)}


def test_every_interaction_names_real_settings_and_says_why():
    for names, reason in INTERACTIONS:
        assert len(names) >= 2
        assert set(names) <= FIELDS, sorted(set(names) - FIELDS)
        assert len(reason) > 40, "a reason is a sentence, not a label"


def test_couplings_read_both_ways_and_include_gates():
    for names, _reason in INTERACTIONS:
        for name in names:
            listed = {item["field"] for item in related_for(name)}
            assert set(names) - {name} <= listed
    for gate, dependents in GATES.items():
        assert set(dependents) <= {item["field"] for item in related_for(gate)}
        for dependent in dependents:
            assert gate in {item["field"] for item in related_for(dependent)}


def test_the_orbit_names_the_year_it_sets():
    related = {item["field"]: item for item in related_for("orbital_distance_au")}
    assert "year_length_days" in related
    assert "Kepler" in related["year_length_days"]["reason"]
    assert help_for("orbital_distance_au")["related"]


def test_the_sheet_searches_explains_and_keeps_the_year_in_step():
    script = (ROOT / "web" / "advanced-settings.js").read_text(encoding="utf-8")
    page = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert 'id="settings-search"' in page
    assert 'id="settings-link-year" checked' in page
    assert "function applySettingsSearch()" in script
    # The hover line is the catalogue's short hint, not an essay on the name.
    assert "help?.hint" in script
    assert "function settingTooltip(" not in script
    assert "Works with" in script
    # Kepler in local days, the same constant world/celestial.py uses, in
    # the one formula every Star and orbit panel shares.
    celestial = (ROOT / "web" / "celestial-settings.js").read_text(encoding="utf-8")
    assert "Celestial.keplerLocalDays(values)" in script
    assert "365.2568983" in celestial
    assert "Math.sqrt(distance ** 3 / mass) * 24 / day" in celestial
    # Typing a year yourself hands it back to you.
    assert "Year length is yours now" in script
