"""Natural regions can be renamed, and the rename survives like any other."""
from __future__ import annotations

from app_composition_probe import run_app_section


import json
from pathlib import Path

from tests.professionalization_world import build_professionalization_world
from world.lore_override import (apply_region_renames, get_lore_overrides,
                                 reapply_to_world, rename_regions,
                                 save_lore_overrides)

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def _regions():
    return [
        {"id": "phys_0000", "name": "Gwaeleryn", "landform": "hills"},
        {"id": "phys_0001", "name": "Sunyama", "landform": "mountains"},
    ]


def test_regions_rename_by_id_or_name_and_keep_the_generated_name():
    regions = _regions()
    subs = rename_regions(regions, {"phys_0000": "The Ash Barrens",
                                    "Sunyama": "  Cloud Teeth "})
    assert regions[0]["name"] == "The Ash Barrens"
    assert regions[0]["generated_name"] == "Gwaeleryn"
    assert regions[1]["name"] == "Cloud Teeth"
    assert subs == {"Gwaeleryn": "The Ash Barrens", "Sunyama": "Cloud Teeth"}
    # A second rename maps both the generated and the current name.
    subs = rename_regions(regions, {"phys_0000": "Ashfall", "phys_0001": "Cloud Teeth"})
    assert regions[0]["name"] == "Ashfall"
    assert regions[0]["generated_name"] == "Gwaeleryn"
    # Both the forge name (what regenerated exports say) and the previous
    # author name (what the current exports say) map to the new one.
    assert subs == {"Gwaeleryn": "Ashfall", "The Ash Barrens": "Ashfall",
                    "Sunyama": "Cloud Teeth"}


def test_lifting_a_region_rename_restores_the_forge_name_exactly():
    regions = _regions()
    rename_regions(regions, {"phys_0000": "The Ash Barrens"})
    subs = rename_regions(regions, {})
    assert regions[0] == {"id": "phys_0000", "name": "Gwaeleryn", "landform": "hills"}
    assert subs == {"The Ash Barrens": "Gwaeleryn"}
    assert rename_regions(regions, {"phys_9999": "Nowhere", "phys_0001": ""}) == {}
    assert regions == _regions()


def test_the_saved_report_is_only_rewritten_when_a_name_changes(tmp_path):
    world = build_professionalization_world(tmp_path)
    path = world / "physiography.json"
    pristine = path.read_bytes()
    assert apply_region_renames(str(world), None) == {}
    assert apply_region_renames(str(world), {"land_9": "Nowhere"}) == {}
    assert path.read_bytes() == pristine, "an untouched report stays byte-identical"
    assert apply_region_renames(str(world), {"land_0": "The Ash Barrens"}) == {
        "Western Lowlands": "The Ash Barrens"}
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["regions"][0]["name"] == "The Ash Barrens"
    assert saved["regions"][0]["generated_name"] == "Western Lowlands"
    assert "generated_name" not in saved["regions"][1]


def test_reapply_carries_region_renames_into_the_report_and_codex(tmp_path):
    world = build_professionalization_world(tmp_path)
    overrides = get_lore_overrides(str(world))
    overrides["renames"]["regions"] = {"land_1": "The Sable Uplands"}
    save_lore_overrides(str(world), overrides)
    reapply_to_world(str(world))
    saved = json.loads((world / "physiography.json").read_text(encoding="utf-8"))
    by_id = {row["id"]: row for row in saved["regions"]}
    assert by_id["land_1"]["name"] == "The Sable Uplands"
    assert by_id["land_1"]["generated_name"] == "Eastern Uplands"
    assert by_id["land_0"] == {"id": "land_0", "name": "Western Lowlands",
                               "area_km2": 1_800_000}
    codex_text = "\n".join(
        page.read_text(encoding="utf-8")
        for page in world.rglob("*.md") if "codex" in page.as_posix())
    assert "The Sable Uplands" in codex_text
    assert "Eastern Uplands" not in codex_text
    # Lifting the rename through the same path restores the generated name.
    overrides["renames"]["regions"] = {}
    save_lore_overrides(str(world), overrides)
    reapply_to_world(str(world))
    saved = json.loads((world / "physiography.json").read_text(encoding="utf-8"))
    assert [row["name"] for row in saved["regions"]] == [
        "Western Lowlands", "Eastern Uplands"]
    assert all("generated_name" not in row for row in saved["regions"])


def test_regeneration_paths_reapply_region_renames():
    for relative in ("world/override.py",):  # the one pipeline
        source = (ROOT / relative).read_text(encoding="utf-8")
        assert "rename_regions(" in source, relative
        assert source.index("name_regions(forge") < source.index("rename_regions(")


def test_the_editor_and_lands_pages_reach_every_named_thing():
    index = (WEB / 'index.html').read_text(encoding='utf-8')
    kinds = index.split('id="le-rename-kind"', 1)[1].split('</select>', 1)[0]
    for kind in ('realm', 'city', 'town', 'power', 'culture', 'religion', 'continent',
                 'ocean', 'range', 'river', 'lake', 'water', 'desert', 'region'):
        assert f'<option value="{kind}">' in kinds, kind
    editor = (WEB / 'lore-editor.js').read_text(encoding='utf-8')
    assert "town: 'cities'" in editor and "region: 'regions'" in editor
    lands = (WEB / 'lands-browser.js').read_text(encoding='utf-8')
    assert 'data-land-rename' in lands and 'renameRegion(regionId, name)' in lands
    result = run_app_section('compendium-content', """
      let config;const calls=[];window.AtlasLandsBrowser={create:options=>{config=options;return {};}};
      services.loreEditorDomain={rename:(...args)=>{calls.push(args);return 'saved';}};
      section.composeLandsBrowserDomain();return {calls,value:await config.renameRegion('phys_1','Copper Coast')};
    """)
    assert result == {'calls': [['regions', 'phys_1', 'Copper Coast']], 'value': 'saved'}


def test_every_clickable_chip_gets_the_hand_cursor_and_a_hover_lift():
    survey = (WEB / "survey-sheet.css").read_text(encoding="utf-8")
    block = survey.split("clickable chips: one cursor, one lift", 1)[1].split("/* ---", 1)[0]
    assert "#app button:not(:disabled):not([aria-disabled=\"true\"])" in block
    assert '#app [role="tab"]:not([aria-disabled="true"])' in block
    assert "cursor: pointer;" in block
    assert "#app .app-settings-tab:not(.is-current):hover" in block
