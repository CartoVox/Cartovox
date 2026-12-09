"""Phase 2.5 regressions for focused political presentation."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
import zipfile

import numpy as np
import pytest

from world.codex import build_codex_vault
from world.handbook import build_handbooks
from world.lore import LoreForge
from world.lore_override import apply_lore_overrides
from world.nation_brief import save_roster
from world.override import _carry_nation_brief_presentation
from world.political_presentation import resolve_political_presentation


def _realm(index: int, tier: str) -> dict:
    return {
        "id": f"realm_{index}",
        "name": f"Realm {index}",
        "capital": f"Capital {index}",
        "culture_id": f"culture_{index}",
        "culture_name": f"Culture {index}",
        "government_type": "Council",
        "government_desc": "A measured suggestion.",
        "government_alternatives": [],
        "presentation_tier": tier,
        "promotion_sources": (["primary_cradle"] if tier == "promoted" else []),
        "pressures": {
            "coast_distance_km": 150 + index * 40,
            "nearby_features": [],
        },
        "provenance": {"realm_owner_id": index - 1},
        "ruler": {"name": f"Speaker {index}", "title": "Speaker",
                  "personality": None, "secret_motive": None},
        "motto": None,
        "territory_share_pct": float(index),
        "strategic_strength": "Holds measured ground.",
        "strategic_vulnerability": "Its open frontier has no single barrier.",
        "allies": [], "rivals": [], "disputes": [],
    }


def _lore() -> dict:
    realms = [_realm(1, "promoted"), _realm(2, "promoted"),
              _realm(3, "secondary"), _realm(4, "secondary")]
    cultures = [{
        "id": f"culture_{index}", "name": f"Culture {index}",
        "demonym": f"Culture {index}", "environment": "open country",
        "archetype": "measured settlers", "philosophy": "The land matters.",
        "architecture": None, "attire": None, "diet": None,
        "taboos": None, "military": None, "burial": None,
        "primary_hearth": f"Capital {index}",
    } for index in range(1, 5)]
    return {
        "schema_version": 3,
        "world_name": "Narrowworld",
        "realms": realms,
        "cultures": cultures,
        "religions": [], "places_of_power": [],
        "timeline": [{"era": "Present", "summary": "Now.", "events": []}],
        "story_hooks": [], "author_questions": [],
        "interpretation_alternatives": [],
        "trade": {"resources": [], "routes": [], "currency_system": None},
    }


def _stats() -> dict:
    return {
        "names": {
            "world": "Narrowworld",
            "cities": {f"C{index}": f"Capital {index}"
                       for index in range(1, 5)},
        },
        "planet": {"map_scale_km_per_px_equator": 20.0},
        "cradles": [{"lat": 0, "lon": index, "kind": "open country",
                     "biome": "grassland", "temp_annual_c": 18,
                     "precip_mm": 700, "drainage_km2": 5000,
                     "coast_distance_km": 200}
                    for index in range(4)],
        "secondary_centres": [], "landmasses": [],
        "realm_geography": {
            f"C{index}": {"biomes": [], "rivers": [], "ranges": [],
                          "deserts": [], "lakes": 0, "powers": []}
            for index in range(1, 5)
        },
    }


def _realm_pages(root: Path) -> set[str]:
    return {path.stem for path in (root / "codex" / "_generated" / "realms")
            .glob("*.md")}


def _handbook_pages(root: Path) -> set[str]:
    return {path.stem for path in (root / "handbooks").glob("*.md")
            if path.stem not in {"README", "Other_Polities"}}


def test_handbook_lake_area_never_uses_equatorial_pixel_area(tmp_path):
    stats = _stats()
    stats["realm_geography"]["C1"].update(lakes=12, lake_area_km2=1234.0)
    stats["realm_geography"]["C2"]["lakes"] = 12
    build_handbooks(str(tmp_path), _lore(), stats)
    current = (tmp_path / "handbooks" / "Realm 1.md").read_text()
    legacy = (tmp_path / "handbooks" / "Realm 2.md").read_text()
    assert "1,234 km² of standing water" in current
    assert "12 mapped cells of standing water (area not recorded)" in legacy
    assert "4,800 km²" not in current + legacy


def test_fresh_world_keeps_all_realms_but_only_expands_promoted_realms(
        tmp_path: Path):
    lore = _lore()
    stats = _stats()

    build_codex_vault(str(tmp_path), lore, stats)
    zip_path = Path(build_handbooks(str(tmp_path), lore, stats))

    assert len(lore["realms"]) == 4
    assert stats["lore_presentation"]["mode"] == "promoted_only"
    assert stats["lore_presentation"]["source"] == "default"
    assert _realm_pages(tmp_path) == {"Realm 1", "Realm 2"}
    assert _handbook_pages(tmp_path) == {"Realm 1", "Realm 2"}

    codex_other = (tmp_path / "codex" / "_generated" /
                   "Other_Polities.md").read_text(encoding="utf-8")
    handbook_other = (tmp_path / "handbooks" /
                      "Other_Polities.md").read_text(encoding="utf-8")
    for name in ("Realm 3", "Realm 4"):
        assert name in codex_other
        assert name in handbook_other
    with zipfile.ZipFile(zip_path) as archive:
        files = set(archive.namelist())
    assert "handbooks/Other_Polities.md" in files
    assert "handbooks/Realm 3.md" not in files


def test_author_can_promote_one_polity_or_restore_all_detail(tmp_path: Path):
    promoted = apply_lore_overrides(_lore(), {
        "realms": {"realm_3": {"presentation_tier": "promoted"}},
    })
    stats = _stats()
    build_codex_vault(str(tmp_path), promoted, stats)
    build_handbooks(str(tmp_path), promoted, stats)

    assert _realm_pages(tmp_path) == {"Realm 1", "Realm 2", "Realm 3"}
    assert "Realm 4" in (tmp_path / "handbooks" /
                          "Other_Polities.md").read_text(encoding="utf-8")

    all_detail = apply_lore_overrides(promoted, {
        "presentation": {"political_detail": "all_realms"},
    })
    build_codex_vault(str(tmp_path), all_detail, stats)
    build_handbooks(str(tmp_path), all_detail, stats)

    assert stats["lore_presentation"]["mode"] == "all_realms"
    assert stats["lore_presentation"]["source"] == "author"
    assert _realm_pages(tmp_path) == {
        "Realm 1", "Realm 2", "Realm 3", "Realm 4"}
    assert not (tmp_path / "codex" / "_generated" /
                "Other_Polities.md").exists()


def test_existing_minor_polity_page_enables_compatibility_mode(tmp_path: Path):
    old_realms = tmp_path / "codex" / "_generated" / "realms"
    old_realms.mkdir(parents=True)
    (old_realms / "Realm 3.md").write_text(
        "# Existing full minor-polity page", encoding="utf-8")
    stats = _stats()

    build_codex_vault(str(tmp_path), _lore(), stats)

    assert stats["lore_presentation"]["mode"] == "all_realms"
    assert stats["lore_presentation"]["source"] == "compatibility"
    assert _realm_pages(tmp_path) == {
        "Realm 1", "Realm 2", "Realm 3", "Realm 4"}


def test_legacy_realms_without_tiers_keep_their_full_pages(tmp_path: Path):
    lore = _lore()
    for realm in lore["realms"]:
        realm.pop("presentation_tier")
    stats = _stats()

    policy = resolve_political_presentation(str(tmp_path), lore, stats)

    assert policy["mode"] == "all_realms"
    assert policy["source"] == "legacy"
    assert len(policy["detailed_realms"]) == len(lore["realms"])


def test_nation_brief_promotes_described_realms_beyond_cradle_count():
    forge = LoreForge(
        7, {}, SimpleNamespace(), SimpleNamespace(), None, SimpleNamespace(),
        {"nation_brief": {"realms_described": 3}})

    assert forge._realm_presentation(1, 2) == (
        "promoted", ["primary_cradle", "nation_brief"])
    assert forge._realm_presentation(2, 2) == (
        "promoted", ["nation_brief"])
    assert forge._realm_presentation(3, 2) == ("secondary", [])


def test_resimulation_carries_saved_nation_brief_promotion_count(
        tmp_path: Path):
    save_roster(str(tmp_path), {
        "realms": [{"id": "north", "name": "North"},
                   {"id": "south", "name": "South"},
                   {"id": "isles", "name": "The Isles"}],
    })
    stats = {}

    _carry_nation_brief_presentation(
        str(tmp_path), stats,
        {"nation_brief": {"counts": {"satisfied": 2}, "settled": True}})

    assert stats["nation_brief"] == {
        "counts": {"satisfied": 2},
        "settled": True,
        "realms_described": 3,
    }


def test_government_alternatives_cite_all_five_measured_dimensions():
    forge = LoreForge(9, {}, SimpleNamespace(), SimpleNamespace(), None,
                      SimpleNamespace(), {})
    realm = _realm(1, "promoted")
    realm["capital"] = "Fordhaven"
    realm["pressures"] = {
        # Between cell centres (the Harbour Compact's reach) and, what the
        # evidence quotes, from the capital to the sea's edge.
        "coast_distance_km": 180,
        "shore_distance_km": 166,
        "nearby_features": [
            {"id": "R1", "name": "Aster River", "distance_km": 60},
            {"id": "M1", "name": "Gate Range", "distance_km": 240},
        ],
    }
    realm["strategic_vulnerability"] = (
        "Movement toward Gate Range depends on a small number of passes.")
    trade = {
        "resources": [{
            "realm_id": "realm_1", "name": "ore and highland wool",
            "category": "Materials",
        }],
        "routes": [{"origin": "Fordhaven", "destination": "Elsewhere"}],
    }

    forge._enrich_government_alternatives([realm], trade)

    alternatives = realm["government_alternatives"]
    dimensions = {
        evidence["dimension"]
        for option in alternatives
        for evidence in option["evidence"]
    }
    assert len(alternatives) >= 3
    assert all(len(option["evidence"]) >= 2 for option in alternatives)
    assert {
        "coastline", "river_control", "frontier_geometry",
        "trade_connectivity", "resource_dependence",
    } <= dimensions
    rendered = json.dumps(alternatives)
    # 166 km said to two significant figures (0ee88f472).
    for fact in ("the coast is about 170 km from the capital", "Aster River", "Gate Range",
                 "1 recorded route touches Fordhaven",
                 "ore and highland wool"):
        assert fact in rendered
    assert "account for the mapped proximity of Gate Range; usable passes are not recorded" \
        in rendered
    # Measured to its course, a river can run through the capital itself.
    realm["pressures"]["nearby_features"][0]["distance_km"] = 0
    forge._enrich_government_alternatives([realm], trade)
    rendered = json.dumps(realm["government_alternatives"])
    assert "Fordhaven stands on Aster River" in rendered and "about 0 km" not in rendered


@pytest.mark.parametrize("harbours", [0, 2])
def test_a_harbour_compact_needs_a_harbour_on_the_realms_ground(harbours):
    """A capital 150 km from the sea was offered harbour districts in a realm
    with no port anywhere on its ground."""
    realm = _realm(1, "promoted")
    realm["capital"] = "Fordhaven"
    realm["pressures"] = {"coast_distance_km": 150, "harbours": harbours, "nearby_features": []}
    LoreForge._enrich_government_alternatives([realm], {"routes": [], "resources": []})
    kinds = [option["type"] for option in realm["government_alternatives"]]
    assert ("Harbour Compact" in kinds) == bool(harbours)
    assert harbours or "Watershed Assembly" in kinds


def test_a_realm_counts_the_ports_on_its_own_ground():
    realm = np.array([[0, 0, 1], [0, 1, 1]])
    civ = SimpleNamespace(cradles=[{"row": 0, "col": 0, "port": False}],
                          secondary=[{"row": 1, "col": 0, "port": True}],
                          towns=[{"row": 0, "col": 2, "port": True}, {"row": 1, "col": 2, "port": True},
                                 {"row": 1, "col": 1, "port": False}])
    forge = LoreForge(9, {}, civ, SimpleNamespace(), None, SimpleNamespace(realm=realm), {})
    assert forge._harbours() == {0: 1, 1: 2}


def test_dashboard_and_lore_editor_share_the_presentation_contract():
    content = Path("web/codex-content.js").read_text(encoding="utf-8")
    html = Path("web/index.html").read_text(encoding="utf-8")

    assert "function politicalPresentation(lore)" in content
    # The full realm page owns the alternatives (covered by test_gazetteer).
    assert 'data-dossier-edit=""' in html
    assert "Other polities" in content
    assert "le-realm-presentation" in html
    assert "le-political-detail" in html


def test_handbooks_keep_untouched_pages_and_repair_damaged_outputs(tmp_path):
    lore = _lore()
    lore["realms"][0]["name"] = "Aux"
    stats = _stats()
    world = str(tmp_path)
    zip_path = Path(build_handbooks(world, lore, stats))
    folder = tmp_path / "handbooks"
    aux = folder / "Aux (realm).md"
    other = folder / "Realm 2.md"
    readme = folder / "README.md"
    assert "[[Aux (realm)|Aux]]" in aux.read_text(encoding="utf-8")

    def stamp(path):
        info = path.stat()
        return info.st_ino, info.st_mtime_ns, info.st_ctime_ns

    def archived():
        with zipfile.ZipFile(zip_path) as archive:
            return [(entry.filename, entry.date_time, archive.read(entry))
                    for entry in archive.infolist()]

    old_archive = archived()
    old_zip, old_bytes = stamp(zip_path), zip_path.read_bytes()
    old_aux, old_other, old_readme = map(stamp, (aux, other, readme))
    build_handbooks(world, lore, stats)
    assert (stamp(zip_path), zip_path.read_bytes()) == (old_zip, old_bytes)
    assert list(map(stamp, (aux, other, readme))) == [old_aux, old_other, old_readme]

    # Only Aux's text changes. The archive keeps its historical member order
    # and the timestamp and data of every untouched member.
    stats["realm_geography"]["C1"].update(lakes=2, lake_area_km2=310)
    build_handbooks(world, lore, stats)
    assert "310 km² of standing water" in aux.read_text(encoding="utf-8")
    assert stamp(aux) != old_aux
    assert list(map(stamp, (other, readme))) == [old_other, old_readme]
    saved = archived()
    assert [row[0] for row in saved] == [row[0] for row in old_archive]
    assert [row for row in saved if row[0] != "handbooks/Aux (realm).md"] == [
        row for row in old_archive if row[0] != "handbooks/Aux (realm).md"]

    other.write_text("damaged page", encoding="utf-8")
    build_handbooks(world, lore, stats)
    assert other.read_bytes() == next(row[2] for row in saved if row[0] == "handbooks/Realm 2.md")
    assert stamp(readme) == old_readme

    zip_path.write_bytes(b"not an archive")
    build_handbooks(world, lore, stats)
    assert [(name, body) for name, _stamp, body in archived()] == [
        (name, body) for name, _stamp, body in saved]

    # Retirement follows the ordinary fresh roster path.
    lore["realms"].pop(1)
    build_handbooks(world, lore, stats)
    assert not other.exists()
    assert "handbooks/Realm 2.md" not in {row[0] for row in archived()}
    assert "[[Aux (realm)|Aux]]" in readme.read_text(encoding="utf-8")
