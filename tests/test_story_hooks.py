"""Phase 2.3 regressions for world-facing, evidence-backed story hooks."""

from __future__ import annotations

import json
from pathlib import Path
import re
from types import SimpleNamespace

from world.codex import _write_story_hooks
from world.lore import LoreForge


FORBIDDEN_IMPLEMENTATION_WORDS = re.compile(
    r"\b(?:simulation|generator|model|algorithm)\b", re.I)


def _realm(index: int, *, lat: float, lon: float) -> dict:
    return {
        "id": f"realm_{index}",
        "name": f"Realm {index}",
        "capital": f"Capital {index}",
        "presentation_tier": "promoted",
        "pressures": {
            "settlement_pattern": "river-valley irrigation",
            "annual_rainfall_mm": 720 + index * 10,
        },
        "provenance": {"seat": {"lat": lat, "lon": lon}},
        "rivals": [],
        "disputes": [],
    }


def _hooks() -> list[dict]:
    left = _realm(1, lat=10.0, lon=20.0)
    right = _realm(2, lat=12.0, lon=28.0)
    left["rivals"] = [right["name"]]
    right["rivals"] = [left["name"]]
    left["disputes"] = [
        "Realm 2: contest over the course of [[River Sable]]"]
    right["disputes"] = [
        "Realm 1: contest over the course of [[River Sable]]"]
    fantasy = SimpleNamespace(regions=[
        {
            "kind": "firelands", "theme": "volcanic",
            "lat": 9.5, "lon": 20.0,
            "why": "open lava on the arc itself",
        },
        {
            "kind": "ashland", "theme": "volcanic",
            "lat": 10.5, "lon": 21.0,
            "why": "ash fall carried downwind off the burning chain",
        },
        {
            "kind": "feywood", "theme": "fey",
            "lat": 14.0, "lon": 29.0,
            "why": "deep old forest, remote from any hearth",
        },
    ])
    forge = LoreForge(
        7,
        {"powers": {"P1": "Cinder Crown", "P2": "The Ember Reach",
                     "P3": "Verdant Veil"}},
        SimpleNamespace(cradles=[]), None, fantasy, None, {})
    return forge._generate_story_hooks("Testworld", [left, right])


def test_generated_hooks_name_causes_consequences_and_open_decisions():
    hooks = _hooks()

    assert len(hooks) == 4
    assert all(hook.get("causal_chain") for hook in hooks)
    assert all(hook.get("author_question", "").endswith("?") for hook in hooks)
    assert all(hook.get("canon_status") == "generated_suggestion"
               for hook in hooks)

    hazard = next(hook for hook in hooks
                  if hook["key_location"] == "The Ember Reach")
    chain_text = json.dumps(hazard["causal_chain"])
    assert "Cinder Crown" in chain_text
    assert "ash fall carried downwind off the burning chain" in chain_text
    assert "Capital 1" in chain_text
    assert "nearest promoted capital" in chain_text

    border = next(hook for hook in hooks
                  if hook["key_location"] == "River Sable")
    border_text = json.dumps(border)
    assert all(name in border_text
               for name in ("River Sable", "Realm 1", "Realm 2"))
    assert "crossing" not in border["synopsis"].lower()


def test_generated_hook_copy_contains_no_implementation_vocabulary():
    for hook in _hooks():
        visible = json.dumps(hook, ensure_ascii=False)
        assert not FORBIDDEN_IMPLEMENTATION_WORDS.search(visible), visible


def test_named_range_passes_can_anchor_a_frontier_hook_without_invented_weather():
    left = _realm(1, lat=10.0, lon=20.0)
    right = _realm(2, lat=12.0, lon=28.0)
    left["disputes"] = [
        "Realm 2: contest over the passes of [[The Iron Spine]]"]
    right["disputes"] = [
        "Realm 1: contest over the passes of [[The Iron Spine]]"]
    forge = LoreForge(
        8, {}, SimpleNamespace(cradles=[]), None, None, None, {})

    hook = next(row for row in forge._generate_story_hooks(
        "Testworld", [left, right]) if row["key_location"] == "The Iron Spine")

    assert hook["title"] == "The Iron Spine passes"
    assert "fortify a pass" in hook["author_question"]
    assert "mountain_ranges" in json.dumps(hook["causal_chain"])
    assert "range's passes" in json.dumps(hook["causal_chain"])
    assert "rain shadow" not in json.dumps(hook).lower()


def test_codex_and_dashboard_expose_chain_and_author_question(tmp_path: Path):
    hooks = _hooks()
    _write_story_hooks(str(tmp_path), "Testworld", hooks)

    document = (tmp_path / "Story_Hooks.md").read_text(encoding="utf-8")
    codex_content = Path("web/codex-content.js").read_text(encoding="utf-8")
    assert "**Measured causal chain**" in document
    assert "**Author question:**" in document
    assert "ash fall carried downwind off the burning chain" in document
    assert "h.causal_chain" in codex_content
    assert "h.author_question" in codex_content
    assert "Measured causal chain" in codex_content
