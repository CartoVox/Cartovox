"""Reader-facing hearth names and legacy tongue metadata compatibility."""

from __future__ import annotations

import re

from world.codex import build_codex_vault
from world.diff import diff_stats
from world.names import resolve_hearth_display_names
from world.naming import apply_name_choices
from worldbook import _hearth_display_name, _lexicon_section


def _registry(*pairs):
    return {
        "records": [
            {
                "id": f"cities:{feature_id}",
                "type": "cities",
                "feature_id": feature_id,
                "canonical": canonical,
            }
            for feature_id, canonical in pairs
        ]
    }


def _lore():
    return {
        "world_name": "Legacy World",
        "realms": [],
        "cultures": [],
        "religions": [],
        "places_of_power": [],
        "timeline": [],
        "story_hooks": [],
        "trade": {},
    }


def _etymology():
    return {
        "cities": {
            "C1": {
                "name": "Old Generated Port",
                "lang": "khorash",
                "roots": [],
                "gloss": "old port",
                "say": "old port",
            }
        }
    }


def _visible(markdown: str) -> str:
    return re.sub(r"[*_`]", "", markdown)


def test_resolver_uses_canonical_registry_names_for_legacy_ids():
    names = {"cities": {"C1": "Old Generated Port", "C2": "Second City"}}
    legacy = {"hearths": ["C1", "C2", "C9"]}

    resolved = resolve_hearth_display_names(
        names, legacy, _registry(("C1", "Author-Locked Port")))

    assert resolved == ["Author-Locked Port", "Second City", "Hearth 9"]
    assert not any(re.fullmatch(r"C\d+", value) for value in resolved)


def test_resolver_names_secondary_centre_and_town_hearths():
    # A shore of its own seats its tongue at a secondary centre or a town
    # (cdb8f0da); their ids are as internal as a cradle's.
    names = {"cities": {"C1": "Capital", "s4": "Nimabrith", "t2": "Harrowmere"}}
    current = {"hearth_ids": ["C1", "s4", "t2", "s9"],
               "hearth_names": ["Capital", "s4", "t2", "s9"]}

    assert resolve_hearth_display_names(names, current) == [
        "Capital", "Nimabrith", "Harrowmere", "Hearth 9"]


def test_resolver_prefers_current_canonical_names_over_stored_display_snapshot():
    names = {"cities": {"C1": "Renamed Capital", "C2": "Lakehold"}}
    current = {
        "hearth_ids": ["C1", "C2"],
        "hearth_names": ["Stale Capital", "Lakehold"],
    }

    assert resolve_hearth_display_names(names, current) == [
        "Renamed Capital", "Lakehold"]


def test_author_city_choice_refreshes_the_parallel_tongue_display_snapshot():
    named = {
        "cities": {"C1": "Generated Capital"},
        "tongues": {
            "vahlen": {
                "hearth_ids": ["C1"],
                "hearth_names": ["Generated Capital"],
            }
        },
    }
    choices = {
        "entities": {
            "cities:C1": {"selected": "Author Capital", "locked": True}
        }
    }

    updated = apply_name_choices(named, choices)

    assert updated["cities"]["C1"] == "Author Capital"
    assert updated["tongues"]["vahlen"]["hearth_ids"] == ["C1"]
    assert updated["tongues"]["vahlen"]["hearth_names"] == ["Author Capital"]


def test_legacy_codex_rebuild_resolves_spoken_at_through_saved_registry(tmp_path):
    stats = {
        "names": {
            "cities": {"C1": "Old Generated Port"},
            "tongues": {
                "khorash": {
                    "blurb": "The old shore tongue.",
                    "stress": "penultimate",
                    "hearths": ["C1"],
                    "loans": [],
                }
            },
            "etymology": _etymology(),
        },
        "name_registry": _registry(("C1", "Author-Locked Port")),
    }

    build_codex_vault(str(tmp_path), _lore(), stats)

    text = (tmp_path / "codex" / "_generated" / "Tongues.md").read_text(
        encoding="utf-8")
    assert "**Spoken at**: Author-Locked Port" in text
    assert not re.search(r"\bSpoken at:\s*C\d+\b", _visible(text))


def test_worldbook_lexicon_and_hearth_tables_use_display_names():
    names = {
        "cities": {"C1": "Renamed Capital"},
        "tongues": {
            "khorash": {
                "blurb": "The old shore tongue.",
                "stress": "penultimate",
                "hearths": ["C1"],
                "loans": [],
            }
        },
        "etymology": _etymology(),
    }

    text = "\n".join(_lexicon_section(names))

    assert "**Spoken at**: Renamed Capital" in text
    assert not re.search(r"\bSpoken at:\s*C\d+\b", _visible(text))
    assert _hearth_display_name(names, 1) == "Renamed Capital"
    assert _hearth_display_name({}, 7) == "Hearth 7"


def test_continuity_report_names_a_moved_hearth_without_its_internal_id():
    old = {
        "cradles": [{"lat": 0, "lon": 0, "kind": "river valley"}],
        "names": {"cities": {"C1": "Old Capital", "t387": "Ormawold"},
                  "powers": {"P1": "The Old Wood"}},
    }
    new = {
        "cradles": [{"lat": 0, "lon": 2, "kind": "river valley"}],
        "names": {"cities": {"C1": "New Capital", "t387": "Ulhukaz"},
                  "powers": {"P1": "Tanglewood"}},
    }

    lines = diff_stats(old, new)
    text = "\n".join(lines)

    assert "New Capital: moved" in text
    assert "renamed city: Old Capital → New Capital" in text
    assert "C1" not in text
    # A town and a place of power are named, never keyed (t387, P1).
    assert "renamed city: Ormawold → Ulhukaz" in text
    assert "renamed place of power: The Old Wood → Tanglewood" in text
    assert "t387" not in text and "P1" not in text
