"""Release regressions for culture identity and Codex page uniqueness."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from world.codex import build_codex_vault
from world.lore_override import apply_lore_overrides
from world.naming import apply_name_choices, build_name_registry
from world.names import (FAMILY_ORDER, Language, collision_signature,
                         resolve_unique_demonyms)


FIXTURE_ROOT = Path(__file__).parent / "fixtures" / "product_finishing"


def test_gundi_collision_uses_a_deterministic_full_stem_fallback():
    spec = json.loads((FIXTURE_ROOT / "demonym-collision-gundi.json").read_text(
        encoding="utf-8"))
    language = Language(spec["language_family"], spec["language_seed"])
    records = [
        {"id": "C1", "language": language, "city": "Gundazoth",
         "realm_stem": "Skellzad"},
        {"id": "C2", "language": language, "city": "Gundobrokk",
         "realm_stem": "Tholbar"},
    ]

    first = resolve_unique_demonyms(records)
    second = resolve_unique_demonyms(records)

    assert first == second
    assert list(first.values()) == spec["resolved_demonyms"]
    signatures = [collision_signature(value) for value in first.values()]
    assert len({signature[0] for signature in signatures}) == 2
    assert len({signature[1] for signature in signatures}) == 2
    assert len({signature[2] for signature in signatures}) == 2


def test_multi_seed_demonyms_are_unique_under_all_three_reader_checks():
    for seed in range(24):
        records = []
        for index in range(12):
            family = FAMILY_ORDER[index % len(FAMILY_ORDER)]
            language = Language(family, seed * 1009 + index)
            rng = np.random.default_rng(seed * 7919 + index)
            city = language.city(rng)
            realm_stem = language.compose(rng, "realm")["stem"]
            records.append({
                "id": f"C{index + 1}", "language": language,
                "city": city, "realm_stem": realm_stem,
            })

        resolved = resolve_unique_demonyms(records)
        signatures = [collision_signature(value) for value in resolved.values()]
        for position in range(3):
            assert len({signature[position] for signature in signatures}) == len(records)
        assert all(not any(char.isdigit() for char in value)
                   for value in resolved.values())


def test_non_colliding_demonyms_remain_bit_identical():
    source = [
        ("vahlen", "Hawold"),
        ("aeloria", "Selavan"),
        ("qadir", "Nkaibar"),
        ("khorash", "Zothazoth"),
        ("motu", "Maunguta"),
        ("shen", "Miyamachi"),
    ]
    records = []
    expected = {}
    for index, (family, city) in enumerate(source, 1):
        language = Language(family, index)
        records.append({
            "id": f"C{index}", "language": language, "city": city,
            "realm_stem": f"Realmstem{chr(64 + index)}",
        })
        expected[f"C{index}"] = language.demonym(city)

    assert resolve_unique_demonyms(records) == expected


def test_culture_display_names_have_stable_registry_ids_and_locks():
    named = {
        "cultures": {"C1": "The Gundi", "C2": "The Ashen"},
        "demonyms": {"C1": "Gundi", "C2": "Ashen"},
        "peoples": {"C1": "the Gundi", "C2": "the Ashen"},
        "languages": {"C1": "khorash", "C2": "vahlen"},
        "etymology": {},
    }
    choices = {"entities": {
        "cultures:C1": {"selected": "The Stone Gundi", "locked": True},
    }, "banned": []}

    registry = build_name_registry(named, 17, choices)
    records = {record["id"]: record for record in registry["records"]}
    assert records["cultures:C1"]["canonical"] == "The Stone Gundi"
    assert records["cultures:C1"]["status"] == "locked"

    applied = apply_name_choices(named, choices)
    assert applied["cultures"]["C1"] == "The Stone Gundi"
    assert applied["cultures"]["C2"] == "The Ashen"
    assert applied["demonyms"]["C1"] == "Stone Gundi"
    assert applied["peoples"]["C1"] == "the Stone Gundi"


def _culture(culture_id, name, hearth):
    return {
        "id": culture_id, "name": name, "demonym": name.removeprefix("The "),
        "archetype": "river-valley", "environment": "temperate",
        "primary_hearth": hearth, "philosophy": "Measured facts first.",
        "architecture": "—", "attire": "—", "diet": "—", "taboos": "—",
        "military": "—", "burial": "—",
    }


def _realm(index, culture_id, culture_name, capital):
    return {
        "id": f"realm_{index}", "name": f"Realm {index}", "capital": capital,
        "culture_id": culture_id, "culture_name": culture_name,
        "government_type": "Council", "government_desc": "A council.",
        "motto": "Hold fast", "ruler": {
            "name": "Aru", "personality": "patient", "secret_motive": "peace",
        },
        "strategic_strength": "Roads", "strategic_vulnerability": "Floods",
        "allies": [], "rivals": [], "disputes": [],
    }


def test_two_locked_culture_names_are_preserved_and_reported():
    lore = {
        "cultures": [
            _culture("culture_1", "The Ashen", "Gundazoth"),
            _culture("culture_2", "The Brine", "Gundobrokk"),
        ],
        "realms": [], "religions": [], "timeline": [], "story_hooks": [],
    }
    overrides = {"cultures": {
        "culture_1": {"name": "The Gundi"},
        "culture_2": {"name": "The Gundi"},
    }}

    updated = apply_lore_overrides(lore, overrides)

    assert [culture["name"] for culture in updated["cultures"]] == [
        "The Gundi", "The Gundi"]
    conflict = updated["culture_name_conflicts"][0]
    assert conflict["locked_conflict"] is True
    assert conflict["resolution"] == "author_action_required"
    assert set(conflict["types"]) == {"exact", "skeleton", "opening"}


def test_locked_culture_name_moves_only_the_generated_collision():
    lore = {
        "cultures": [
            _culture("culture_1", "The Ashen", "Gundazoth"),
            _culture("culture_2", "The Gundi", "Gundobrokk"),
        ],
        "realms": [
            _realm(1, "culture_1", "The Ashen", "Gundazoth"),
            _realm(2, "culture_2", "The Gundi", "Gundobrokk"),
        ],
        "religions": [], "timeline": [], "story_hooks": [],
    }

    names = {
        "cultures": {"C1": "The Ashen", "C2": "The Gundi"},
        "demonyms": {"C1": "Ashen", "C2": "Gundi"},
        "peoples": {"C1": "the Ashen", "C2": "the Gundi"},
    }
    updated = apply_lore_overrides(
        lore, {"renames": {"cultures": {"C1": "The Gundi"}}}, names)

    assert updated["cultures"][0]["name"] == "The Gundi"
    assert updated["cultures"][1]["name"] == "The Gundobrokk Gundi"
    assert [realm["culture_name"] for realm in updated["realms"]] == [
        "The Gundi", "The Gundobrokk Gundi"]
    assert "culture_name_conflicts" not in updated
    assert updated["culture_name_adjustments"][0]["culture_id"] == "culture_2"
    assert names["cultures"]["C1"] == "The Gundi"
    assert names["demonyms"]["C1"] == "Gundi"
    assert names["peoples"]["C1"] == "the Gundi"
    assert updated["cultures"][0]["demonym"] == "Gundi"


def test_legacy_duplicate_culture_names_get_distinct_codex_targets(tmp_path):
    duplicate = "The Gundi"
    lore = {
        "world_name": "Legacy World", "timeline": [], "religions": [],
        "trade": {}, "story_hooks": [], "places_of_power": [],
        "cultures": [
            _culture("culture_1", duplicate, "Gundazoth"),
            _culture("culture_2", duplicate, "Gundobrokk"),
        ],
        "realms": [
            _realm(1, "culture_1", duplicate, "Gundazoth"),
            _realm(2, "culture_2", duplicate, "Gundobrokk"),
        ],
    }
    stats = {"planet": {}, "landmasses": [], "cradles": [],
             "secondary_centres": [], "names": {}}

    build_codex_vault(str(tmp_path), lore, stats)

    generated = tmp_path / "codex" / "_generated"
    pages = sorted(path.name for path in (generated / "cultures").glob("*.md"))
    assert pages == ["The Gundi of Gundazoth.md", "The Gundi of Gundobrokk.md"]
    overview = (generated / "Overview.md").read_text(encoding="utf-8")
    assert "[[The Gundi of Gundazoth|The Gundi]]" in overview
    assert "[[The Gundi of Gundobrokk|The Gundi]]" in overview
    realm_one = (generated / "realms" / "Realm 1.md").read_text(encoding="utf-8")
    realm_two = (generated / "realms" / "Realm 2.md").read_text(encoding="utf-8")
    assert "[[The Gundi of Gundazoth|The Gundi]]" in realm_one
    assert "[[The Gundi of Gundobrokk|The Gundi]]" in realm_two


def test_locked_culture_conflicts_are_visible_on_the_world_dashboard():
    web = Path(__file__).parents[1] / "web"
    script = "\n".join((
        (web / "app.js").read_text(encoding="utf-8"),
        (web / "codex-content.js").read_text(encoding="utf-8"),
        (web / "world-dashboard.js").read_text(encoding="utf-8"),
    ))

    assert "lore.culture_name_conflicts" in script
    assert "Locked culture names conflict" in script
    assert "audit.locked_conflicts" in script


def test_a_demonym_suffix_takes_the_place_of_final_vowels():
    """Culture names read The Tonokuese and The Umisatoese: -ese was glued
    after the place's last vowel. It now takes that vowel's place, keeps a
    y (Umimiyese) and leaves short words whole."""
    shen, vahlen = Language("shen", 3), Language("vahlen", 3)
    assert [shen.demonym(word) for word in ("Tonokuma", "Umisato", "Umimiya", "Satori", "Kyo")] == [
        "Tonokese", "Umisatese", "Umimiyese", "Satori", "Kyoese"]
    assert [vahlen.demonym(word) for word in ("Wicei", "Frea", "Jarny")] == ["Wicish", "Freish", "Jarnish"]
