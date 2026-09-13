"""Retained showcase reviews become one bounded, actionable cohort."""

import json
import os
from pathlib import Path

import pytest

from studio_routes import read
from world import showcase_cohort


WORLD = "world_showcase"
SCENE = "scene_11111111111111111111111111111111"
OTHER_SCENE = "scene_22222222222222222222222222222222"


def _write(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def _owner(root: Path, *, scene: str | None = None, linked: bool = True) -> Path:
    if scene is None:
        folder = root / "worlds" / WORLD
        _write(folder / "world.json", {"id": WORLD, "name": "Rook Coast"})
        return folder
    folder = root / "scenes" / scene
    metadata = {"format": "atlas-scene-project", "version": 1,
                "id": scene, "name": "Lantern Quarter" if linked else "Free Camp"}
    if linked:
        metadata["link"] = {"world_id": WORLD}
    _write(folder / "scene.json", metadata)
    return folder


def _review(brief: str, *, verdict: str = "needs-work",
            focus: str = "artwork", version: int = 2) -> dict:
    value = {
        "version": version, "brief": brief, "direction": "adventure",
        "verdict": verdict,
        "ratings": {"readability": 2, "coherence": 3, "usefulness": 4},
        "notes": f"Improve {brief} before the next retained pass.",
    }
    if version == 2:
        value["correction_area"] = focus
    return value


def _render(owner: Path, name: str, review: dict, modified: int) -> None:
    path = owner / "renders" / name / "render_manifest.json"
    _write(path, {"appearance": {"showcase_review": review}})
    os.utime(path, (modified, modified))


def test_linked_world_cohort_tracks_six_briefs_and_ranks_open_evidence(tmp_path):
    world = _owner(tmp_path)
    scene = _owner(tmp_path, scene=SCENE)
    independent = _owner(tmp_path, scene=OTHER_SCENE, linked=False)
    _render(world, "continent-ready", _review("continent", verdict="ready"), 10)
    _render(world, "continent-later-draft", _review("continent", focus="painting"), 20)
    _render(world, "coast", _review("coastal-region", focus="artwork"), 30)
    _render(scene, "camp", _review("wilderness-camp", focus="artwork"), 40)
    _render(scene, "tavern", _review("tavern", verdict="ready", focus="table"), 50)
    _render(independent, "excluded", _review("ruin", verdict="ready"), 60)

    result = showcase_cohort.summary(root=tmp_path, world_id=WORLD)

    assert result["scope"] == {"kind": "world", "id": WORLD, "name": "Rook Coast"}
    assert result["progress"] == {"ready": 2, "needs_work": 2, "missing": 2, "total": 6}
    assert result["next"]["id"] == "port-city"
    assert result["ranked_corrections"][0] == {
        "id": "artwork", "label": "Artwork and map assets", "count": 2}
    assert result["weakest_criterion"] == {
        "id": "readability", "average": 2.0, "reviews": 2}
    continent = result["briefs"][0]
    assert continent["state"] == "ready"
    assert continent["attempts"] == 2
    assert continent["evidence"]["render_name"] == "continent-ready"
    assert result["briefs"][3]["evidence"]["owner_name"] == "Lantern Quarter"


def test_scene_scope_uses_linked_world_or_independent_scene_library(tmp_path):
    _owner(tmp_path)
    linked = _owner(tmp_path, scene=SCENE)
    independent = _owner(tmp_path, scene=OTHER_SCENE, linked=False)
    _render(linked, "camp", _review("wilderness-camp"), 10)
    _render(independent, "legacy-ruin", _review("ruin", version=1), 20)

    linked_result = showcase_cohort.summary(root=tmp_path, scene_id=SCENE)
    assert linked_result["scope"]["name"] == "Rook Coast"
    assert linked_result["briefs"][3]["state"] == "needs-work"
    assert linked_result["briefs"][5]["state"] == "missing"

    independent_result = showcase_cohort.summary(root=tmp_path, scene_id=OTHER_SCENE)
    assert independent_result["scope"]["kind"] == "independent-scenes"
    assert independent_result["briefs"][5]["state"] == "needs-work"
    assert independent_result["briefs"][5]["evidence"]["correction_area"] == "unspecified"
    assert independent_result["ranked_corrections"] == []


def test_cohort_rejects_missing_ambiguous_and_unsafe_scopes(tmp_path):
    with pytest.raises(ValueError, match="choose one"):
        showcase_cohort.summary(root=tmp_path)
    with pytest.raises(ValueError, match="choose one"):
        showcase_cohort.summary(root=tmp_path, world_id=WORLD, scene_id=SCENE)
    with pytest.raises(ValueError, match="invalid showcase project"):
        showcase_cohort.summary(root=tmp_path, world_id="../outside")
    with pytest.raises(FileNotFoundError, match="not found"):
        showcase_cohort.summary(root=tmp_path, world_id=WORLD)


def test_showcase_route_maps_queries_and_failures(monkeypatch):
    monkeypatch.setattr(read, "showcase_cohort_summary", lambda **kwargs: kwargs)
    response = read.get_showcase_cohort({"world_id": [WORLD]})
    assert response.status == 200
    assert response.body == {"world_id": WORLD, "scene_id": ""}
    assert read.get_showcase_cohort({}).status == 400
    assert read.get_showcase_cohort({"scene_id": [SCENE, OTHER_SCENE]}).status == 400
