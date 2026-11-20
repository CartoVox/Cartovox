"""Phase 2.1 regressions for lore provenance and sparse presentation."""

from __future__ import annotations

import json
from pathlib import Path

from world.codex import build_codex_vault
from world.handbook import build_handbooks
from world.lore_override import (apply_lore_overrides, reapply_to_world,
                                 save_generated_lore, save_lore_overrides)
from world.lore_status import ensure_lore_field_status, field_status


LEGACY_UNSET = "Not generated — write this in the override layer."


def _legacy_lore() -> dict:
    return {
        "schema_version": 2,
        "world_name": "Sparseworld",
        "realms": [{
            "id": "realm_1", "name": "Northwatch", "capital": "Gatehold",
            "culture_id": "culture_1", "culture_name": "Gatefolk",
            "government_type": "Council", "government_desc": "A council.",
            "motto": "—", "territory_share_pct": 12.5,
            "ruler": {"name": "First Warden Aru", "title": "First Warden",
                      "personality": "unspecified", "secret_motive": LEGACY_UNSET},
            "strategic_strength": "Controls the river gate.",
            "strategic_vulnerability": "One road crosses the marsh.",
            "allies": [], "rivals": [], "disputes": [],
        }],
        "cultures": [{
            "id": "culture_1", "name": "Gatefolk", "demonym": "Gatefolk",
            "environment": "river valley", "archetype": "floodplain farmers",
            "philosophy": "Their hearth follows the measured river.",
            "architecture": LEGACY_UNSET, "attire": LEGACY_UNSET,
            "diet": LEGACY_UNSET, "taboos": LEGACY_UNSET,
            "military": LEGACY_UNSET,
            # Deliberately absent: migration must distinguish missing from unset.
            "primary_hearth": "Gatehold",
        }],
        "religions": [{
            "id": "religion_1", "name": "The Gatehold Rite",
            "domain": "river crossings", "holy_symbol": "—",
            "clergy_title": "Keepers", "primary_doctrine": "Keep the ford.",
            "commandment": "—", "sacred_site": "Gatehold",
        }],
        "trade": {"resources": [], "routes": [],
                  "currency_system": "Unspecified — coinage is the author's."},
        "timeline": [{"era": "Present", "summary": "The gate is held.",
                      "events": []}],
        "story_hooks": [],
        "places_of_power": [{
            "id": "poi_1", "name": "The River Door", "kind": "rift",
            "location": "1.0°N, 2.0°E", "extent_km2": 12,
            "origin_legend": "The measured fault reaches the river.",
            "supernatural_phenomenon": "Water runs uphill at dusk.",
            "rumored_relic": "—",
        }],
    }


def _stats() -> dict:
    return {
        "names": {"world": "Sparseworld", "cities": {"C1": "Gatehold"}},
        "planet": {"map_scale_km_per_px_equator": 20.0},
        "cradles": [{
            "lat": 1.0, "lon": 2.0, "kind": "river-valley irrigation",
            "biome": "grassland", "temp_annual_c": 18.0,
            "precip_mm": 800.0, "drainage_km2": 6000.0,
            "coast_distance_km": 300.0,
        }],
        "secondary_centres": [], "landmasses": [],
        "realm_geography": {"C1": {"biomes": [], "rivers": [],
                                     "ranges": [], "deserts": [],
                                     "lakes": 0, "powers": []}},
    }


def test_legacy_migration_distinguishes_unset_missing_and_existing_values():
    lore = ensure_lore_field_status(_legacy_lore())

    assert lore["schema_version"] == 3
    assert lore["field_status_schema_version"] == 1
    culture = lore["cultures"][0]
    assert field_status(culture, "architecture") == "unset"
    assert field_status(culture, "burial") == "missing"
    assert field_status(culture, "archetype") == "legacy"
    assert field_status(lore["realms"][0]["ruler"], "personality") == "unset"


def test_sparse_codex_and_handbook_omit_placeholders_and_use_one_topic_prompt(
        tmp_path: Path):
    lore = _legacy_lore()
    stats = _stats()
    build_codex_vault(str(tmp_path), lore, stats)
    build_handbooks(str(tmp_path), lore, stats)

    generated = tmp_path / "codex" / "_generated"
    culture = (generated / "cultures" / "Gatefolk.md").read_text(encoding="utf-8")
    realm = (generated / "realms" / "Northwatch.md").read_text(encoding="utf-8")
    religion = (generated / "Religions.md").read_text(encoding="utf-8")
    trade = (generated / "Trade_and_Economy.md").read_text(encoding="utf-8")
    place = (generated / "places_of_power" / "The River Door.md").read_text(
        encoding="utf-8")
    handbook = (tmp_path / "handbooks" / "Northwatch.md").read_text(
        encoding="utf-8")
    combined = "\n".join([culture, realm, religion, trade, place, handbook])

    assert LEGACY_UNSET not in combined
    assert "unspecified" not in combined.lower()
    for leaked_fact in (
        "**House Motto**", "**Demeanor**", "**Secret Motive**",
        "**Holy Symbol**", "**Sacred Law**", "**Currency**", "**Artifact**",
    ):
        assert leaked_fact not in combined
    assert culture.count("**Author prompt:**") == 1
    assert realm.count("**Author prompt:**") == 1
    assert religion.count("**Author prompt:**") == 1
    assert trade.count("**Author prompt:**") == 1
    assert place.count("**Author prompt:**") == 1
    assert handbook.count("**Author prompt:**") == 1


def test_overrides_restore_values_and_mark_them_as_author_canon(tmp_path: Path):
    base = ensure_lore_field_status(_legacy_lore(), generated=True)
    overrides = {
        "realms": {"realm_1": {
            "motto": "Hold fast at the ford",
            "ruler": {"personality": "patient", "secret_motive": "open the gate"},
        }},
        "cultures": {"culture_1": {"architecture": "reed-brick courts"}},
        "religions": {"religion_1": {
            "holy_symbol": "a split bronze key", "commandment": "Keep one gate open",
        }},
        "trade": {"currency_system": "stamped river bronze"},
        "places_of_power": {"poi_1": {"rumored_relic": "the upstream key"}},
    }
    updated = apply_lore_overrides(base, overrides)

    realm = updated["realms"][0]
    culture = updated["cultures"][0]
    religion = updated["religions"][0]
    trade = updated["trade"]
    place = updated["places_of_power"][0]
    assert field_status(realm, "motto") == "author"
    assert field_status(realm["ruler"], "personality") == "author"
    assert field_status(realm["ruler"], "secret_motive") == "author"
    assert field_status(culture, "architecture") == "author"
    assert field_status(religion, "holy_symbol") == "author"
    assert field_status(religion, "commandment") == "author"
    assert field_status(trade, "currency_system") == "author"
    assert field_status(place, "rumored_relic") == "author"

    build_codex_vault(str(tmp_path), updated, _stats())
    build_handbooks(str(tmp_path), updated, _stats())
    text = "\n".join(
        path.read_text(encoding="utf-8")
        for path in list((tmp_path / "codex").rglob("*.md"))
        + list((tmp_path / "handbooks").rglob("*.md"))
    )
    for value in (
        "Hold fast at the ford", "patient", "open the gate",
        "reed-brick courts", "a split bronze key", "Keep one gate open",
        "stamped river bronze", "the upstream key",
    ):
        assert value in text


def test_reapply_preserves_author_status_and_is_idempotent(tmp_path: Path):
    base = ensure_lore_field_status(_legacy_lore(), generated=True)
    save_generated_lore(str(tmp_path), base)
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "names": _stats()["names"], "lore": base, **_stats(),
    }), encoding="utf-8")
    save_lore_overrides(str(tmp_path), {
        "realms": {"realm_1": {"motto": "The gate remembers"}},
        "cultures": {"culture_1": {"burial": "river-stone cairns"}},
        "trade": {"currency_system": "stamped river bronze"},
        "places_of_power": {"poi_1": {"rumored_relic": "the upstream key"}},
    })

    once = reapply_to_world(str(tmp_path))
    twice = reapply_to_world(str(tmp_path))

    assert once == twice
    assert twice["realms"][0]["motto"] == "The gate remembers"
    assert twice["cultures"][0]["burial"] == "river-stone cairns"
    assert twice["trade"]["currency_system"] == "stamped river bronze"
    assert twice["places_of_power"][0]["rumored_relic"] == "the upstream key"
    assert field_status(twice["realms"][0], "motto") == "author"
    assert field_status(twice["cultures"][0], "burial") == "author"
    assert field_status(twice["trade"], "currency_system") == "author"
    assert field_status(twice["places_of_power"][0], "rumored_relic") == "author"
    saved = json.loads((tmp_path / "world_lore.json").read_text(encoding="utf-8"))
    assert saved["field_status_schema_version"] == 1
    assert field_status(saved["cultures"][0], "burial") == "author"
    assert field_status(saved["trade"], "currency_system") == "author"
    assert field_status(saved["places_of_power"][0], "rumored_relic") == "author"


def test_dashboard_uses_status_aware_sparse_lore_helpers():
    content = Path("web/codex-content.js").read_text(encoding="utf-8")
    assert "function loreFieldValue" in content
    assert "function authorPrompt" in content
    for old_direct_render in (
        "['Architecture', c.architecture]",
        "['Symbol', r.holy_symbol]",
        "['Rumoured relic', p.rumored_relic]",
        "['Factions', h.factions_involved || '—']",
    ):
        assert old_direct_render not in content


def test_lore_reapply_refreshes_the_map_header_revision_badge():
    editor = Path("web/lore-editor.js").read_text(encoding="utf-8")
    refresh = editor[
        editor.index("async function refreshWorldData("):
        editor.index("async function saveLoreOverrides(")
    ]

    assert "elements.activeWorldTitle.textContent = world.name;" in refresh
    assert "updateActiveWorldBadge(world);" in refresh


def test_generated_lore_reuses_only_unchanged_hearths_and_landmarks(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from world.lore import LoreForge

    stats = _stats()
    stats["cradles"].append(dict(stats["cradles"][0], lat=-5.0, lon=25.0))
    stats["names"]["cities"]["C2"] = "Southwatch"
    places = [
        {"lat": 4.0, "lon": -6.0, "why": "Ancient rock.", "name": "Quiet Reach",
         "kind": "rift", "area_km2": 10},
        {"lat": -1.0, "lon": 9.0, "custom_lore": "The author remembers it.",
         "name": "Old Gate", "magical": False, "kind": "gate", "area_set": False},
    ]
    calls = []
    original_culture, original_place = LoreForge._culture_row, LoreForge._place_row

    def culture(self, index, *args):
        calls.append(("culture", index))
        return original_culture(self, index, *args)

    def place(self, index, *args):
        calls.append(("place", index))
        return original_place(self, index, *args)

    monkeypatch.setattr(LoreForge, "_culture_row", culture)
    monkeypatch.setattr(LoreForge, "_place_row", place)

    def generate(directory=tmp_path):
        return LoreForge(
            7, stats["names"], SimpleNamespace(cradles=stats["cradles"]),
            None, SimpleNamespace(regions=places), None, stats,
            publication_dir=directory,
        ).generate_all_lore()

    before = generate()
    assert calls == [("culture", 0), ("culture", 1), ("place", 0), ("place", 1)]
    calls.clear()
    assert json.dumps(generate()) == json.dumps(before)
    assert calls == []

    stats["cradles"][1]["precip_mm"] = 1700
    places[1]["custom_lore"] = "The author has returned."
    edited = generate()
    assert calls == [("culture", 1), ("place", 1)]
    assert edited["cultures"][0] == before["cultures"][0]
    assert edited["places_of_power"][0] == before["places_of_power"][0]
    assert edited["places_of_power"][1] != before["places_of_power"][1]
    assert json.dumps(edited) == json.dumps(generate(None))

    calls.clear()
    stats["generation_intent"] = {"magic_source": "biological"}
    updated = generate()
    assert calls == [("place", 0)]
    assert updated["places_of_power"][1] == edited["places_of_power"][1]
    assert updated["places_of_power"][0] != edited["places_of_power"][0]
    assert json.dumps(updated) == json.dumps(generate(None))
