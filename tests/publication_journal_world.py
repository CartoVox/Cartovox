"""A tiny sealed world for the publication journal tests, and its sample publication."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from world import publication
from world.historical_maps import save_historical_map
from world.manifest import atomic_write_json, ensure_manifest, record_revision

NEW_OVERRIDES = {"version": 1, "operations": [{"layer": "civilization", "op": "add", "id": "trade-town-1"}]}
NEW_SUMMARY = {"settlements": [{"id": "t1", "name": "Alder"}, {"id": "trade-town-1", "name": "Ferrywick"}]}
RUN = {"run_id": "run-0001", "schema_version": 1, "span": 100, "towns": ["trade-town-1"]}


def build(root: Path) -> Path:
    root.mkdir(parents=True)
    atomic_write_json(str(root / "world_config.json"), {"seed": 7, "name": "Tiny"})
    atomic_write_json(str(root / "world_summary.json"), {"settlements": [{"id": "t1", "name": "Alder"}]})
    atomic_write_json(str(root / "overrides.json"), {"version": 1, "operations": []})
    ensure_manifest(str(root))
    publication.begin(root)
    publication.writing(root)
    publication.finish(root, numerical=False, summary=True)
    save_historical_map(str(root), {"eras": [{"id": "era_one", "title": "The first age", "events": []}]})
    record_revision(str(root), kind="generation", label="Built")
    return root


def chronicle(copy: Path) -> None:
    save_historical_map(str(copy), {"eras": [
        {"id": "era_one", "title": "The first age", "events": []},
        {"id": "era_trade_1", "title": "The ferry years", "events": []}]})


def publish(world: Path, **options):
    from world import publication_journal as pj
    staged = {"overrides.json": (json.dumps(NEW_OVERRIDES) + "\n").encode(),
              "world_summary.json": (json.dumps(NEW_SUMMARY) + "\n").encode()}
    return pj.publish(world, staged, RUN, chronicle, label="accepting the ferry run", **options)


def state(world: Path) -> dict:
    """Every file's SHA-256 but the journal's own and content-addressed objects."""
    out = {}
    for parent, dirs, files in os.walk(world):
        here = Path(parent)
        relative_dir = here.relative_to(world).as_posix()
        dirs[:] = sorted(name for name in dirs if name != ".publication-journal"
                         and not (relative_dir == "revisions" and name == "objects"))
        for name in sorted(files):
            path = here / name
            out[path.relative_to(world).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


def published(world: Path) -> bool:
    """The sample publication is wholly in place."""
    from world.manifest import load_manifest
    if json.loads((world / "overrides.json").read_text()) != NEW_OVERRIDES:
        return False
    if json.loads((world / "world_summary.json").read_text()) != NEW_SUMMARY:
        return False
    if not (world / "history" / "trade" / "run-0001.json").is_file():
        return False
    history = json.loads((world / "historical_map.json").read_text())
    if [era["id"] for era in history["eras"]] != ["era_one", "era_trade_1"]:
        return False
    manifest = load_manifest(str(world))
    active = next(row for row in manifest["revisions"] if row["id"] == manifest["active_revision"])
    undo = json.loads((world / "historical_map.undo.json").read_text())
    return (((active.get("metadata") or {}).get("trade_run") == "run-0001"
             or active.get("kind") == "publication_redo")
            and publication.verify(world)["verified"]
            and isinstance(undo["undo"][-1].get("linked"), dict))
