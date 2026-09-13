"""Bounded progress evidence for the six-map visual showcase cohort."""

from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import re
from typing import Any

from . import cartography
from .paths import data_root


MAX_MANIFEST_BYTES = 2 * 1024 * 1024
MAX_OWNERS = 128
MAX_RENDERS_PER_OWNER = 256
_WORLD_ID = re.compile(r"[A-Za-z0-9_-]{1,120}")
_SCENE_ID = re.compile(r"scene_[0-9a-f]{32}")


def _read_json(path: Path) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_MANIFEST_BYTES:
        raise ValueError("unsupported showcase evidence file")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("invalid showcase evidence file")
    return value


def _inside(parent: Path, identifier: str, pattern: re.Pattern[str]) -> Path:
    if not isinstance(identifier, str) or not pattern.fullmatch(identifier):
        raise ValueError("invalid showcase project")
    if parent.is_symlink():
        raise ValueError("showcase libraries must not be symbolic links")
    parent = parent.resolve()
    child = parent / identifier
    if child.is_symlink() or child.resolve().parent != parent or not child.is_dir():
        raise FileNotFoundError("showcase project not found")
    return child


def _name(value: Any, fallback: str = "") -> str:
    if not isinstance(value, str) or not value.strip():
        return fallback
    clean = value.strip()
    if len(clean) > 80 or any(ord(character) < 32 for character in clean):
        raise ValueError("invalid showcase project name")
    return clean


def _world_owner(root: Path, identifier: str) -> dict[str, Any]:
    folder = _inside(root / "worlds", identifier, _WORLD_ID)
    metadata = _read_json(folder / "world.json")
    return {"kind": "world", "id": identifier,
            "name": _name(metadata.get("name"), identifier),
            "folder": folder}


def _scene_owner(folder: Path) -> dict[str, Any]:
    metadata = _read_json(folder / "scene.json")
    identifier = folder.name
    if metadata.get("id") not in (None, identifier) or not _SCENE_ID.fullmatch(identifier):
        raise ValueError("invalid showcase scene")
    name = _name(metadata.get("name"))
    if not name:
        raise ValueError("invalid showcase scene")
    link = metadata.get("link") if isinstance(metadata.get("link"), dict) else {}
    return {"kind": "scene", "id": identifier, "name": name.strip(),
            "world_id": link.get("world_id") if isinstance(link.get("world_id"), str) else "",
            "folder": folder}


def _scenes(root: Path) -> tuple[list[dict[str, Any]], bool]:
    parent = root / "scenes"
    if parent.is_symlink() or not parent.is_dir():
        return [], False
    folders = sorted(parent.glob("scene_*"))
    owners = []
    for folder in folders[:MAX_OWNERS]:
        try:
            if folder.is_symlink() or not folder.is_dir():
                continue
            owners.append(_scene_owner(folder))
        except (OSError, TypeError, ValueError):
            continue
    return owners, len(folders) > MAX_OWNERS


def _reviews(owner: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
    render_root = owner["folder"] / "renders"
    if render_root.is_symlink() or not render_root.is_dir():
        return [], False
    manifests = []
    for folder in render_root.iterdir():
        if folder.is_symlink() or not folder.is_dir():
            continue
        manifest = folder / "render_manifest.json"
        try:
            if manifest.is_file() and not manifest.is_symlink():
                manifests.append((manifest.stat().st_mtime, folder.name, manifest))
        except OSError:
            continue
    manifests.sort(reverse=True)
    truncated = len(manifests) > MAX_RENDERS_PER_OWNER
    rows = []
    expected_context = "world" if owner["kind"] == "world" else "local"
    briefs = {item["id"]: item for item in cartography.SHOWCASE_BRIEFS}
    for modified, render_name, path in manifests[:MAX_RENDERS_PER_OWNER]:
        try:
            manifest = _read_json(path)
            review = cartography.clean_showcase_review(
                (manifest.get("appearance") or {}).get("showcase_review"))
            brief = briefs.get(review["brief"] if review else "")
            if not review or not brief or brief["context"] != expected_context:
                continue
            rows.append({
                "brief": review["brief"], "direction": review["direction"],
                "verdict": review["verdict"], "ratings": review["ratings"],
                "notes": review["notes"],
                "correction_area": review.get("correction_area", "unspecified"),
                "review_version": review["version"], "modified": modified,
                "render_name": render_name, "owner_kind": owner["kind"],
                "owner_id": owner["id"], "owner_name": owner["name"],
            })
        except (KeyError, OSError, TypeError, ValueError):
            continue
    return rows, truncated


def _brief_rows(reviews: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result = []
    for brief in cartography.SHOWCASE_BRIEFS:
        matches = sorted(
            (row for row in reviews if row["brief"] == brief["id"]),
            key=lambda row: row["modified"], reverse=True)
        ready = [row for row in matches if row["verdict"] == "ready"]
        chosen = ready[0] if ready else (matches[0] if matches else None)
        state = "ready" if ready else ("needs-work" if matches else "missing")
        result.append({
            "id": brief["id"], "label": brief["label"],
            "context": brief["context"], "state": state,
            "attempts": len(matches), "ready_outputs": len(ready),
            "evidence": chosen,
        })
    return result


def _priority(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    missing = [row for row in rows if row["state"] == "missing"]
    if missing:
        return missing[0]
    unfinished = [row for row in rows if row["state"] == "needs-work"]
    if not unfinished:
        return None
    return min(unfinished, key=lambda row: (
        sum(row["evidence"]["ratings"].values()) / 3, row["id"]))


def _ranked_corrections(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    labels = {item["id"]: item["label"]
              for item in cartography.SHOWCASE_CORRECTION_AREAS}
    counts = Counter(
        row["evidence"]["correction_area"]
        for row in rows
        if row["state"] == "needs-work" and row.get("evidence")
        and row["evidence"]["correction_area"] in labels)
    return [{"id": identifier, "label": labels[identifier], "count": count}
            for identifier, count in sorted(
                counts.items(), key=lambda item: (-item[1], labels[item[0]]))]


def _weakest_criterion(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    active = [row["evidence"] for row in rows
              if row["state"] == "needs-work" and row.get("evidence")]
    if not active:
        return None
    averages = {criterion: sum(row["ratings"][criterion] for row in active) / len(active)
                for criterion in cartography.SHOWCASE_REVIEW_CRITERIA}
    identifier = min(averages, key=lambda key: (averages[key], key))
    return {"id": identifier, "average": round(averages[identifier], 2),
            "reviews": len(active)}


def summary(*, root: str | Path | None = None, world_id: str = "",
            scene_id: str = "") -> dict[str, Any]:
    """Summarise retained reviews for one world cohort or independent scenes."""
    if bool(world_id) == bool(scene_id):
        raise ValueError("choose one world or scene for the showcase cohort")
    base = Path(root) if root is not None else data_root()
    scene_owners, scene_truncated = _scenes(base)
    scope: dict[str, Any]
    owners: list[dict[str, Any]]
    if world_id:
        world = _world_owner(base, world_id)
        owners = [world, *(row for row in scene_owners if row["world_id"] == world_id)]
        scope = {"kind": "world", "id": world_id, "name": world["name"]}
    else:
        current = next((row for row in scene_owners if row["id"] == scene_id), None)
        if current is None:
            _inside(base / "scenes", scene_id, _SCENE_ID)
            raise ValueError("invalid showcase scene")
        linked_world = current["world_id"]
        if linked_world:
            try:
                world = _world_owner(base, linked_world)
            except (FileNotFoundError, OSError, TypeError, ValueError):
                owners = [current]
                scope = {"kind": "scene", "id": current["id"], "name": current["name"]}
            else:
                owners = [world, *(row for row in scene_owners if row["world_id"] == linked_world)]
                scope = {"kind": "world", "id": linked_world, "name": world["name"]}
        else:
            owners = [row for row in scene_owners if not row["world_id"]]
            scope = {"kind": "independent-scenes", "id": "", "name": "Independent scenes"}
    reviews = []
    truncated = scene_truncated or len(owners) > MAX_OWNERS
    for owner in owners[:MAX_OWNERS]:
        rows, owner_truncated = _reviews(owner)
        reviews.extend(rows)
        truncated = truncated or owner_truncated
    briefs = _brief_rows(reviews)
    counts = Counter(row["state"] for row in briefs)
    return {
        "version": 1, "scope": scope, "briefs": briefs,
        "progress": {"ready": counts["ready"], "needs_work": counts["needs-work"],
                     "missing": counts["missing"], "total": len(briefs)},
        "next": _priority(briefs),
        "ranked_corrections": _ranked_corrections(briefs),
        "weakest_criterion": _weakest_criterion(briefs),
        "truncated": truncated,
    }
