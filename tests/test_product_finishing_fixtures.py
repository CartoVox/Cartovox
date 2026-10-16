"""Release-level fixtures that keep product-finishing work reproducible.

These are deliberately compact.  They pin the review seed, the existing golden
anchor, the reported Gundi collision, and the future named/no-label atlas
contract without making every focused test render publication plates.
"""

from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
import re
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

from generate import build_world
from verify import DEFAULT_SEEDS
from world import atlas
from world.config import CONFIG
from world.deferred_atlas import (render_deferred_atlas,
                                  render_unlabelled_world_plate,
                                  write_atlas_source)
from world.names import Language
from world.sheet_files import save_sheet
from world.map_catalog import build_map_catalog
from world.styles import render_saved_derived_style


FIXTURE_ROOT = Path(__file__).parent / "fixtures" / "product_finishing"
PROJECT_ROOT = Path(__file__).parents[1]


def _fixture(name: str) -> dict:
    return json.loads((FIXTURE_ROOT / name).read_text(encoding="utf-8"))


def test_updated_review_seed_runs_the_compact_current_pipeline(tmp_path):
    spec = _fixture("release-smoke.json")["current_review_world"]
    cfg = replace(
        CONFIG,
        seed=int(spec["seed"]),
        width=int(spec["width"]),
        height=int(spec["height"]),
        out_dir=str(tmp_path),
        **spec["overrides"],
    )

    build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=True)

    for relative in spec["required_files"]:
        assert (tmp_path / relative).is_file(), relative
    deferred = spec["deferred_styles"]
    catalog = {view['id']: view for view in build_map_catalog(spec['id'], str(tmp_path))['views']}
    for key in deferred:
        assert not (tmp_path / 'styles' / f'style_{key}.png').exists()
        assert catalog[f'style_{key}']['available']
        assert catalog[f'style_{key}']['render_state'] == 'deferred'
    fields_before = (tmp_path / 'world_data.npz').read_bytes()
    output = render_saved_derived_style(str(tmp_path), 'realms', 256)
    assert Path(output).is_file()
    assert (tmp_path / 'world_data.npz').read_bytes() == fields_before
    rendered = {view['id']: view for view in build_map_catalog(spec['id'], str(tmp_path))['views']}
    assert rendered['style_realms']['render_state'] == 'ready'
    assert all(rendered[f'style_{key}']['render_state'] == 'deferred'
               for key in deferred if key != 'realms')
    saved_config = json.loads(
        (tmp_path / "world_config.json").read_text(encoding="utf-8"))
    summary = json.loads(
        (tmp_path / "world_summary.json").read_text(encoding="utf-8"))
    health = json.loads(
        (tmp_path / "simulation_health.json").read_text(encoding="utf-8"))
    lore = json.loads(
        (tmp_path / "world_lore.json").read_text(encoding="utf-8"))
    with np.load(tmp_path / "world_data.npz", allow_pickle=False) as saved:
        assert saved["elevation"].shape == (spec["height"], spec["width"])
        assert np.isfinite(saved["elevation"]).all()
        assert np.isfinite(saved["temp_annual"]).all()
        political_owner_ids = {
            int(value) for value in np.unique(saved["realm"])
            if int(value) >= 0
        }

    assert saved_config["seed"] == 20260826
    assert summary["names"]["world"]
    for tongue in summary["names"]["tongues"].values():
        assert "hearths" not in tongue
        assert len(tongue["hearth_ids"]) == len(tongue["hearth_names"])
        # A hearth is a cradle (C), or a secondary centre (s) or town (t)
        # whose own shore grows its own tongue (cdb8f0da).
        assert all(re.fullmatch(r"[Cst]\d+", value)
                   for value in tongue["hearth_ids"])
        assert not any(re.fullmatch(r"[Cst]\d+", value)
                       for value in tongue["hearth_names"])
    assert health["score"] >= 0
    assert not (tmp_path / "plates").exists()
    assert (tmp_path / "atlas_source.json").is_file()
    assert summary["atlas_render"]["requested"] is False
    assert summary["atlas_render"]["available_later"] is True
    assert summary["atlas_render"]["deferred"]
    assert summary["atlas_render"]["deferred"][0]["kind"] == "world"
    assert lore["schema_version"] >= 3
    assert lore["field_status_schema_version"] == 1
    assert lore["cultures"][0]["field_status"]["architecture"] == "unset"
    assert lore["realms"][0]["ruler"]["field_status"]["personality"] == "unset"
    assert lore["trade"]["field_status"]["currency_system"] == "unset"
    forbidden_hook_words = re.compile(
        r"\b(?:simulation|generator|model|algorithm)\b", re.I)
    for hook in lore["story_hooks"]:
        assert hook.get("causal_chain"), hook
        assert hook.get("author_question", "").endswith("?"), hook
        assert not forbidden_hook_words.search(
            json.dumps(hook, ensure_ascii=False)), hook
    religions = lore["religions"]
    assert religions
    assert len(religions) <= 3
    for religion in religions:
        assert religion["name"].startswith("Faith question for ")
        assert not religion["name"].endswith(" Rite")
        assert religion["canon_status"] == "generated_suggestion"
        assert religion["author_question"].endswith("?")
        assert religion["focus_suggestion"]
        assert len(religion["symbol_suggestions"]) == 2
        assert religion["measured_basis"]
        assert religion["magic_frame"]["source"] == saved_config["magic_source"]
        assert religion["magic_frame"]["cost"] == saved_config["magic_cost"]
        assert all(religion[field] is None for field in (
            "domain", "holy_symbol", "clergy_title", "primary_doctrine",
            "commandment"))
    early_events = lore["timeline"][1]["events"]
    assert 1 <= len(early_events) <= 2
    assert all(event["canon_status"] == "generated_proposal"
               for event in early_events)
    assert all(event["event"].startswith("Proposal:")
               for event in early_events)
    assert all(event["author_question"].endswith("?")
               for event in early_events)
    assert all(len(event["measured_evidence"]) >= 2
               for event in early_events)
    allowed_event_statuses = {
        "measured_foundation", "generated_proposal",
        "generated_suggestion", "author_canon",
    }
    assert all(event.get("canon_status") in allowed_event_statuses
               for era in lore["timeline"] for event in era["events"])
    promoted_ids = {
        realm["id"] for realm in lore["realms"]
        if realm.get("presentation_tier") == "promoted"
    }
    secondary_realms = [
        realm for realm in lore["realms"]
        if realm.get("presentation_tier") == "secondary"
    ]
    lore_owner_ids = {
        int(realm["provenance"]["realm_owner_id"])
        for realm in lore["realms"]
    }
    assert political_owner_ids == lore_owner_ids
    assert len(promoted_ids) == len(summary["cradles"])
    assert secondary_realms
    assert summary["lore_presentation"]["mode"] == "promoted_only"
    assert set(summary["lore_presentation"]["detailed_realm_ids"]) == promoted_ids
    assert set(summary["lore_presentation"]["compact_realm_ids"]) == {
        realm["id"] for realm in secondary_realms
    }
    assert len(list((tmp_path / "codex" / "_generated" / "realms")
                    .glob("*.md"))) == len(promoted_ids)
    assert len([
        path for path in (tmp_path / "handbooks").glob("*.md")
        if path.stem not in {"README", "Other_Polities"}
    ]) == len(promoted_ids)
    other_polities = (tmp_path / "codex" / "_generated" /
                      "Other_Polities.md").read_text(encoding="utf-8")
    assert all(realm["name"] in other_polities for realm in secondary_realms)
    required_dimensions = {
        "coastline", "river_control", "frontier_geometry",
        "trade_connectivity", "resource_dependence",
    }
    for realm in lore["realms"]:
        assert required_dimensions <= set(
            realm["government_alternative_dimensions"])
        assert len(realm["government_alternatives"]) >= 3
        assert all(len(option["evidence"]) >= 2
                   for option in realm["government_alternatives"])
    questions_by_realm = {
        realm_id: [question for question in lore["author_questions"]
                   if question.get("realm_id") == realm_id]
        for realm_id in promoted_ids
    }
    assert promoted_ids
    assert all(3 <= len(questions) <= 5
               for questions in questions_by_realm.values())
    for questions in questions_by_realm.values():
        dimensions = {
            dimension for question in questions
            for dimension in question.get("dimensions", [])
        }
        assert {"climate", "water", "borders", "resources", "travel"} <= dimensions
        assert all(question.get("measured_evidence") for question in questions)
        assert all(question.get("map_focus") for question in questions)
        assert all(question.get("override_target", {}).get("note_slug")
                   for question in questions)
    author_questions = tmp_path / "codex" / "_generated" / "Author_Questions.md"
    assert author_questions.is_file()
    assert "[[Author_Questions]]" in (
        tmp_path / "codex" / "_generated" / "Overview.md").read_text(
            encoding="utf-8")

    generated_codex = tmp_path / "codex" / "_generated"
    codex_markdown = "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted(generated_codex.rglob("*.md")))
    assert "Generated by CartoVox" in codex_markdown
    assert "chronicles of the realm" not in codex_markdown.lower()
    assert not re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]",
                         codex_markdown)
    religions_doc = (generated_codex / "Religions.md").read_text(
        encoding="utf-8")
    timeline_doc = (generated_codex / "Timeline.md").read_text(
        encoding="utf-8")
    assert "Faith Questions and Constrained Suggestions" in religions_doc
    assert "awaiting acceptance" in religions_doc
    assert "Symbol suggestions — not canon" in religions_doc
    assert "Holy Symbol**: —" not in religions_doc
    assert "Proposal · awaiting author acceptance" in timeline_doc
    assert "Author decision:" in timeline_doc

    # Scan every Markdown artifact produced by the real pipeline, rather than
    # checking only the two currently known renderers. That keeps a future
    # dashboard, handbook, or vault page from reintroducing the internal IDs.
    for path in tmp_path.rglob("*.md"):
        visible = re.sub(r"[*_`]", "", path.read_text(encoding="utf-8"))
        assert not re.search(r"\bSpoken at:\s*C\d+\b", visible), path
        assert "Not generated — write this in the override layer." not in visible, path
        assert not re.search(r"\bunspecified\b", visible, flags=re.I), path


def test_60613_remains_the_deterministic_golden_anchor():
    spec = _fixture("release-smoke.json")["golden_anchor"]
    golden_path = PROJECT_ROOT / spec["golden_path"]
    golden = json.loads(golden_path.read_text(encoding="utf-8"))

    assert DEFAULT_SEEDS[0] == spec["seed"] == 60613
    assert golden["seed"] == 60613
    assert spec["required_plate"] in golden["plates"]
    assert len(golden["plates"][spec["required_plate"]]["sha256"]) == 64


def test_gundi_fixture_reproduces_the_reported_demonym_collision():
    spec = _fixture("demonym-collision-gundi.json")
    language = Language(spec["language_family"], spec["language_seed"])
    demonyms = [language.demonym(city) for city in spec["cities"]]

    assert demonyms == spec["current_demonyms"] == ["Gundi", "Gundi"]
    assert len(set(demonyms)) == 1
    assert spec["phase_1_target"]


def _write_compact_atlas_world(world_dir: Path, spec: dict) -> None:
    grid = spec["grid"]
    shape = (grid["height"], grid["width"])
    land = np.zeros(shape, dtype=bool)
    land[1:3, 1:6] = True
    realm = np.full(shape, -1, dtype=np.int16)
    realm[land] = 0
    is_river = np.zeros(shape, dtype=bool)
    is_river[1:3, 3] = True
    lake = np.zeros(shape, dtype=bool)
    lake[2, 2] = True
    np.savez_compressed(
        world_dir / "world_data.npz",
        land=land,
        elevation=np.where(land, 280.0, -1800.0).astype(np.float32),
        biome_id=np.where(land, 4, 0).astype(np.int16),
        canopy=np.where(land, 0.45, 0.0).astype(np.float32),
        is_river=is_river,
        drainage_km2=np.where(is_river, 8000.0, 10.0).astype(np.float32),
        lake=lake,
        salt_pan=np.zeros(shape, dtype=bool),
        realm=realm,
        fantasy_id=np.zeros(shape, dtype=np.int16),
        fantasy_intensity=np.zeros(shape, dtype=np.float32),
        boundary_type=np.zeros(shape, dtype=np.int8),
    )
    (world_dir / "world_config.json").write_text(json.dumps({
        "seed": spec["seed"],
        "width": grid["width"],
        "height": grid["height"],
        "radius_km": grid["radius_km"],
        "atlas_supersample": 1,
    }), encoding="utf-8")
    (world_dir / "world_summary.json").write_text(json.dumps({
        "names": spec["names"],
        "atlas_plates": [],
        "atlas_render": {
            "quality": "fixture",
            "completed_count": 0,
            "deferred": spec["deferred_plates"],
            "complete": False,
        },
    }), encoding="utf-8")
    empty = SimpleNamespace(
        river_reaches=[], deltas=[], cradles=[], secondary=[], towns=[],
        roads=[], road_class=[], sea_lanes=[], sea_lane_ends=[], forts=[],
        regions=[], leylines=[],
    )
    write_atlas_source(str(world_dir), empty, empty, empty, empty)


def test_compact_atlas_fixture_exercises_named_world_continent_and_deferred_paths(
        tmp_path):
    spec = _fixture("compact-atlas.json")
    _write_compact_atlas_world(tmp_path, spec)
    calls = []

    def fake_render(_grid, _cfg, _elevation, _land, _hydrology, _biome,
                    _canopy, output_path, **kwargs):
        calls.append({
            "filename": Path(output_path).name,
            "mode": kwargs["mode"],
            "title": kwargs["title"],
            "world_name": kwargs["names"]["world"],
        })
        width = int(kwargs["width_px"])
        save_sheet(Image.new("RGB", (width, max(1, width // 2)), (30, 60, 90)),
                   output_path)
        atlas.PLATE_AUDITS[str(output_path)] = {
            "schema_version": 1,
            "profile": "balanced",
            "mode": kwargs["mode"],
            "offered": 3,
            "placed": 2,
            "dropped_count": 1,
            "by_class": {"water": {"offered": 3, "placed": 2,
                                      "dropped": 1}},
            "clipped": 0,
            "overlaps": 0,
            "misplaced": [],
        }
        companion_path = kwargs.get("companion_path")
        if companion_path:
            save_sheet(Image.new("RGB", (width, max(1, width // 2)), (30, 60, 90)),
                       companion_path)
            atlas.PLATE_AUDITS[str(companion_path)] = {
                "schema_version": 1,
                "profile": "balanced",
                "mode": kwargs["mode"],
                "label_mode": "none",
                "offered": 0,
                "placed": 0,
                "dropped_count": 0,
                "by_class": {},
                "clipped": 0,
                "overlaps": 0,
                "misplaced": [],
            }

    with patch("world.deferred_atlas.atlas.render_atlas", fake_render):
        result = render_deferred_atlas(str(tmp_path))

    assert [call["mode"] for call in calls] == ["world", "continent"]
    assert [call["filename"] for call in calls] == [
        "00-world.webp", "01-gundland.webp"]
    assert all(call["world_name"] == "Fixture Atlas" for call in calls)
    assert len(result["completed"]) == 3
    assert result["completed_plate_count"] == 2
    assert result["deferred"] == []
    assert result["atlas_render"]["complete"] is True
    assert result["atlas_render"]["label_profile"] == "balanced"
    assert all(row["label_audit"]["profile"] == "balanced"
               for row in result["completed"])
    saved = json.loads(
        (tmp_path / "world_summary.json").read_text(encoding="utf-8"))
    assert [(row["variant"], row["label_mode"], row["path"])
            for row in saved["atlas_plates"]] == [
        ("named", "full", "plates/00-world.webp"),
        ("unlabelled", "none", "plates/00-world-unlabelled.webp"),
        ("named", "full", "plates/01-gundland.webp"),
    ]
    assert saved["atlas_render"]["completed_count"] == 2
    assert saved["atlas_render"]["output_count"] == 3
    for row in saved["atlas_plates"]:
        with Image.open(tmp_path / row["path"]) as image:
            assert image.getpixel((0, 0)) == (30, 60, 90)
    assert not list(tmp_path.glob(".atlas-draw-*"))


def test_later_atlas_lettering_choice_overrides_the_saved_deferred_plan(tmp_path):
    spec = _fixture("compact-atlas.json")
    _write_compact_atlas_world(tmp_path, spec)
    calls = []

    def fake_render(_grid, _cfg, _elevation, _land, _hydrology, _biome,
                    _canopy, output_path, **kwargs):
        calls.append({
            "filename": Path(output_path).name,
            "label_mode": kwargs["label_mode"],
            "companion_path": kwargs["companion_path"],
        })
        Image.new("RGB", (16, 8), (30, 60, 90)).save(output_path)
        atlas.PLATE_AUDITS[str(output_path)] = {
            "schema_version": 1, "profile": "balanced",
            "mode": kwargs["mode"], "label_mode": kwargs["label_mode"],
            "offered": 0, "placed": 0, "dropped_count": 0,
            "by_class": {}, "dropped": [], "clipped": 0,
            "overlaps": 0, "misplaced": [],
        }

    with patch("world.deferred_atlas.atlas.render_atlas", fake_render):
        result = render_deferred_atlas(
            str(tmp_path), label_output="unlabelled")

    assert calls == [
        {"filename": "00-world-unlabelled.webp", "label_mode": "none",
         "companion_path": None},
        {"filename": "01-gundland-unlabelled.webp", "label_mode": "none",
         "companion_path": None},
    ]
    assert {row["variant"] for row in result["completed"]} == {"unlabelled"}
    saved = json.loads(
        (tmp_path / "world_summary.json").read_text(encoding="utf-8"))
    assert saved["atlas_render"]["selection"]["label_output"] == "unlabelled"
    assert all(row["label_output"] == "unlabelled"
               for row in saved["atlas_plates"])
    assert all((tmp_path / row["path"]).is_file()
               for row in saved["atlas_plates"])
    assert not list(tmp_path.glob(".atlas-draw-*"))


def test_compact_atlas_fixture_pins_named_and_unlabelled_world_contract():
    variants = _fixture("compact-atlas.json")["world_variants"]

    assert [(row["variant"], row["label_mode"], row["path"])
            for row in variants] == [
        ("named", "full", "plates/00-world.webp"),
        ("unlabelled", "none", "plates/00-world-unlabelled.webp"),
    ]


def test_saved_world_can_create_only_the_unlabelled_variant(tmp_path):
    spec = _fixture("compact-atlas.json")
    _write_compact_atlas_world(tmp_path, spec)
    named_path = tmp_path / "plates" / "00-world.png"
    named_path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (32, 16), (20, 40, 60)).save(named_path)
    calls = []

    def fake_render(*args, **kwargs):
        output_path = Path(args[7])
        calls.append({
            "filename": output_path.name,
            "label_mode": kwargs.get("label_mode"),
            "companion_path": kwargs.get("companion_path"),
        })
        Image.new("RGB", (32, 16), (20, 40, 60)).save(output_path)
        atlas.PLATE_AUDITS[str(output_path)] = {
            "schema_version": 1, "profile": "balanced", "mode": "world",
            "label_mode": "none", "offered": 0, "placed": 0,
            "dropped_count": 0, "by_class": {}, "dropped": [],
            "clipped": 0, "overlaps": 0, "misplaced": [],
        }

    with patch("world.deferred_atlas.atlas.render_atlas", fake_render):
        result = render_unlabelled_world_plate(str(tmp_path))

    assert calls == [{
        "filename": "00-world-unlabelled.webp",
        "label_mode": "none",
        "companion_path": None,
    }]
    assert result["record"]["variant"] == "unlabelled"
    assert result["record"]["label_mode"] == "none"
    saved = json.loads(
        (tmp_path / "world_summary.json").read_text(encoding="utf-8"))
    assert saved["atlas_render"]["completed_count"] == 1
    assert saved["atlas_render"]["output_count"] == 2
    assert [row["variant"] for row in saved["atlas_plates"]] == [
        "named", "unlabelled"]
    assert (tmp_path / "plates" / "00-world-unlabelled.webp").is_file()
    assert not list(tmp_path.glob(".atlas-draw-*"))
