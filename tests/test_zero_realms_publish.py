"""A world with towns and roads but no realm publishes cleanly.

"Only the realms I draw" (``realm_source="authored"``) steps every founding
hearth the model chose down to a secondary centre, so a world with no author
realm yet has settlements, roads, sea lanes and tongues but not one realm or
culture -- a state no world was in before. Every published output and every
reader of the saved world has to cope: no crash, no "None", no placeholder
realm, and pages that say plainly the realms are the author's to draw instead
of printing an empty heading.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import shutil
from pathlib import Path

import numpy as np
import pytest

from world.config import CONFIG
from world.political_presentation import NO_REALMS_YET


@pytest.fixture(scope="module")
def zero(tmp_path_factory):
    """One small world, atlas included, whose realms are left to the author.

    The plates are drawn at supersample 1: the lettering and legends are what
    is under test, not the ink, and it keeps the whole build near 40 s.
    """
    root = tmp_path_factory.mktemp("zero-realms")
    previous = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    try:
        from generate import build_world
        from world import atlas
        built = root / "built"
        build_world(dataclasses.replace(
            CONFIG, seed=7, width=96, height=48, out_dir=str(built), moisture_iterations=20,
            current_iterations=40, erosion_passes=1, n_cradles=4, n_secondary=6, n_towns=40,
            realm_source="authored", atlas_supersample=1),
            atlas_enabled=True)
        from world.publication import verify
        assert verify(built)["verified"], verify(built)
        audits = {path: dict(audit) for path, audit in atlas.PLATE_AUDITS.items()
                  if path.startswith(str(built))}
        yield {"root": root, "world": built, "audits": audits}
    finally:
        if previous is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous


@pytest.fixture
def copy(zero, tmp_path):
    """A copy for readers that write beside the world (campaigns, caches)."""
    target = tmp_path / "world"
    shutil.copytree(zero["world"], target)
    return target


def _json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# The world itself
# ---------------------------------------------------------------------------

def test_the_world_has_towns_roads_and_tongues_but_no_realm(zero):
    world = zero["world"]
    summary = _json(world / "world_summary.json")
    assert summary["cradles"] == []
    assert summary.get("secondary_centres") and summary.get("towns")

    with np.load(world / "world_data.npz") as data:
        land = data["land"].astype(bool)
        assert land.any()
        assert (data["realm"][land] < 0).all()

    names = summary["names"]
    assert str(names.get("world") or "").strip()
    assert not names.get("realms")
    assert names.get("tongues"), "the towns are still named in a tongue"

    lore = _json(world / "world_lore.json")
    assert lore["world_name"] == names["world"]
    assert lore["realms"] == [] and lore["cultures"] == []


def test_published_measurements_and_dossiers_match_the_saved_spherical_fields(zero):
    from world.analysis import label_components
    from world.calibration_world import collect_world_metrics
    from world.gazetteer import build_gazetteer_entry
    from world.sphere import Grid

    world = zero["world"]
    summary = _json(world / "world_summary.json")
    config = _json(world / "world_config.json")
    grid = Grid(config["width"], config["height"], config["radius_km"])
    book = (world / "WORLDBOOK.md").read_text()
    with np.load(world / "world_data.npz") as fields:
        land = fields["land"]
        _, components = label_components(grid, land, min_area_km2=8000)
        for saved, component in zip(summary["landmasses"], components, strict=True):
            ys, xs = component["cells"].T
            # Independently derive the area weights from latitude, not the
            # helper used by the publisher. Float32 archive rounding is allowed.
            weights = np.cos(np.radians(grid.lat2d_deg[ys, xs]))
            for name, field in (("mean_temp_c", "temp_annual"),
                                ("mean_precip_mm", "precip_annual"),
                                ("mean_elev_m", "elevation")):
                expected = np.average(fields[field][ys, xs].astype(float), weights=weights)
                assert saved[name] == pytest.approx(expected, abs=0.001)
            fid = f"L{saved['rank']}"
            # The numerical island inventory also includes unnamed islands;
            # the Compendium deliberately exposes named features only.
            if fid in summary["names"].get("continents", {}):
                entry = build_gazetteer_entry(str(world), f"continents:{fid}")
                climate = next(f["value"] for s in entry["sections"] for f in s["facts"]
                               if f["label"] == "Mean climate")
                assert f"{saved['mean_temp_c']:.1f} °C" in climate
                assert f"{saved['mean_precip_mm']:,.0f} mm" in climate
            row = next(line for line in book.splitlines() if line.startswith(f"| L{saved['rank']} "))
            assert f"{saved['mean_temp_c']:.1f} °C" in row
            assert f"{saved['mean_precip_mm']:,.0f} mm" in row
        metrics = collect_world_metrics(world)["metrics"]
        weights = np.cos(np.radians(grid.lat2d_deg[land]))
        for key, field in (("land_temperature_mean_c", "temp_annual"),
                           ("land_precipitation_mean_mm", "precip_annual")):
            assert metrics[key] == pytest.approx(np.average(fields[field][land], weights=weights))
    assert summary["measurements"]["regional_weighting"] == "spherical cell area"


def test_no_generated_text_says_none_or_names_a_placeholder_realm(zero):
    offenders = []
    for path in zero["world"].rglob("*"):
        if path.suffix not in (".md", ".json", ".geojson", ".svg") or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for pattern in (r"\bNone\b", r"the first realm"):
            if re.search(pattern, text):
                offenders.append(f"{path.relative_to(zero['world'])}: {pattern}")
    assert offenders == []


# ---------------------------------------------------------------------------
# The pages say there are no realms rather than print empty headings
# ---------------------------------------------------------------------------

def test_codex_pages_say_the_world_has_no_realms(zero):
    pages = zero["world"] / "codex" / "_generated"
    overview = (pages / "Overview.md").read_text(encoding="utf-8")
    assert f"- **Realms & Empires**: {NO_REALMS_YET}" in overview
    assert "- **Cultures**: none yet" in overview
    for line in overview.splitlines():
        assert not re.fullmatch(r"- \*\*[^*]+\*\*:\s*", line), line
    assert "0 capitals" not in overview

    timeline = (pages / "Timeline.md").read_text(encoding="utf-8")
    assert "No realm holds any of" in timeline
    assert "Proposal · early settlement" not in timeline
    # Real transport between independent towns can still inspire a proposal.
    lore = _json(zero["world"] / "world_lore.json")
    assert lore["trade"]["routes"]
    assert "Proposal · early exchange" in timeline

    diplomacy = (pages / "Diplomacy.md").read_text(encoding="utf-8")
    assert NO_REALMS_YET in diplomacy
    assert "[[Other_Polities]]" not in diplomacy  # no such page in this vault
    assert not (pages / "Other_Polities.md").exists()

    for page in ("Author_Questions.md", "Religions.md", "Story_Hooks.md",
                 os.path.join("novels", "Novel_Series_Bible.md")):
        path = pages / page
        if not path.exists():
            path = pages / os.path.basename(page)
        text = path.read_text(encoding="utf-8")
        assert NO_REALMS_YET in text, page
        assert "legacy world" not in text and "generated yet" not in text, page
    assert list((pages / "realms").glob("*.md")) == []
    assert list((pages / "cultures").glob("*.md")) == []


def test_worldbook_and_handbooks_account_for_the_missing_realms(zero):
    book = (zero["world"] / "WORLDBOOK.md").read_text(encoding="utf-8")
    section = book.split("## 8. Where civilisation begins", 1)[1].split("## 9.", 1)[0]
    assert NO_REALMS_YET in section
    # No header row left standing over an empty founding-hearth table.
    assert "| # | position | character | biome | mean temp |" not in section
    assert "### Realms and roads" in section and "roads link the centres" in section

    readme = (zero["world"] / "handbooks" / "README.md").read_text(encoding="utf-8")
    assert NO_REALMS_YET in readme


def test_exports_carry_the_regional_centres_when_there_is_no_capital(zero):
    summary = _json(zero["world"] / "world_summary.json")
    geojson = _json(zero["world"] / "world_features.geojson")
    centres = [f for f in geojson["features"]
               if f["properties"].get("type") == "Regional Centre"]
    assert len(centres) == len(summary["secondary_centres"])
    assert all(f["properties"]["name"] for f in centres)
    svg = (zero["world"] / "vectors" / "world_map.svg").read_text(encoding="utf-8")
    settlements = svg.split('<g id="layer-settlements">', 1)[1].split("</g>", 1)[0]
    assert settlements.count('class="city-label"') == len(centres)


def test_the_atlas_plates_are_drawn_and_lettered(zero):
    plates = sorted((zero["world"] / "plates").glob("*.webp"))
    assert any(p.name == "00-world.webp" for p in plates)
    assert all(p.stat().st_size > 0 for p in plates)
    assert zero["audits"], "the plates were drawn in this process"
    lettered = [a for a in zero["audits"].values() if a.get("label_mode") == "full"]
    assert lettered and all(a.get("placed", 0) > 0 for a in lettered)
    assert not re.search(r"\bNone\b", json.dumps(zero["audits"], default=str))


# ---------------------------------------------------------------------------
# The readers that open a saved world
# ---------------------------------------------------------------------------

def _clean(value) -> str:
    text = json.dumps(value, default=str)
    assert not re.search(r"\bNone\b|the first realm", text), text[:400]
    return text


def test_gazetteer_and_dossiers_open_every_settlement(copy):
    from world import gazetteer as gz
    index = gz.build_gazetteer_index(str(copy))
    kinds = {}
    for entry in index["entries"]:
        kinds.setdefault(entry["kind"], []).append(entry["id"])
    assert kinds.get("cities") and "realms" not in kinds and "cultures" not in kinds
    world = gz._World(str(copy))
    for entry_id in kinds["cities"] + kinds["world"] + kinds.get("continents", []):
        _clean(gz.build_gazetteer_entry(str(copy), entry_id, world=world))
    dossier = gz.build_gazetteer_entry(str(copy), "world:world", world=world)
    realms = next(fact for section in dossier["sections"] for fact in section["facts"]
                  if fact["label"] == "Realms")
    assert realms["value"] == "0" and realms["note"] == NO_REALMS_YET


def test_cell_inspector_lore_overlay_and_kml_open_the_world(copy):
    from world import kml_export
    from world.cell_inspector import inspect_world_cell
    from world.lore_map import build_lore_overlay
    summary = _json(copy / "world_summary.json")
    for row in summary["secondary_centres"][:2] + summary["towns"][:2]:
        _clean(inspect_world_cell(str(copy), row["lat"], row["lon"], pick_km=300))
    overlay = build_lore_overlay(str(copy))
    _clean(overlay)
    assert overlay["features"]
    _clean(kml_export.places_kml(str(copy)))


def test_vector_map_draws_settlements_without_realm_layers(copy):
    from world import vector_map as vm
    svg = vm.to_svg(vm.build_vector_map(str(copy), layers=list(vm.LAYER_IDS)))
    groups = set(re.findall(r'<g id="([^"]+)"', svg))
    assert "Settlements" in groups
    assert not groups & {"Realm-fills", "Realm-borders", "Realm-names"}
    assert not re.search(r"\bNone\b|\bnan\b", svg)


def test_a_campaign_and_its_player_pages_open_on_the_world(copy):
    from world import campaign, player_handout, player_vault
    assert campaign.world_realms(str(copy)) == []
    data = campaign.update_campaigns(str(copy), {"action": "create", "name": "Probe"})
    assert data["campaigns"]
    _clean(campaign.load_campaigns(str(copy)))
    handout = player_handout.build(str(copy))
    assert handout
    _clean(player_vault.build(str(copy)))


def test_saved_health_reads_the_world(copy):
    from world.health import build_saved_simulation_health
    _clean(build_saved_simulation_health(str(copy)))
