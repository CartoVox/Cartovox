"""Recipe-aware names for newly created projects; saved names stay put."""
from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path

from .manifest import load_manifest, update_manifest


def recipe_key(config, *, brief=None, nation_brief=None, tectonic_intent=None,
               terrain_bytes=None, foundation_path="") -> str:
    # Presentation, output paths and machine budgets cannot name a planet.
    fields = dataclasses.asdict(config)
    output = False
    physical = {}
    for name, value in fields.items():
        if name == "out_dir":
            output = True
        # These simulation switches live beside rendering settings in config.
        simulation_switch = name in {
            "biome_vocabulary", "extensions_enabled", "use_domestication_hearths"}
        if ((not output or simulation_switch)
                and not name.endswith("_path")):
            physical[name] = value
    brief = dict(brief or {})
    if not brief.get("mountain_guide"):
        # A brief that marks no mountains names its world as it did before
        # briefs could mark them.
        brief.pop("mountain_guide", None)
    source = {"config": physical, "brief": brief,
              "peoples": nation_brief or {}, "tectonics": tectonic_intent or {}}
    if terrain_bytes:
        source["terrain"] = hashlib.sha256(terrain_bytes).hexdigest()
    if foundation_path:
        source["foundation"] = hashlib.sha256(Path(foundation_path).read_bytes()).hexdigest()
    return hashlib.sha256(json.dumps(source, sort_keys=True, separators=(",", ":"),
                                    ensure_ascii=False).encode()).hexdigest()[:24]


def reserve_generated_name(world_dir: str, suggested: str) -> str:
    """Disambiguate automatic Library names before maps and lore are written.

    Studio generation jobs run exclusively. Reserve on the manifest so the
    next queued build sees this name, including an unfinished project.
    Author-supplied names do not pass through this function.
    """
    directory = Path(world_dir)
    occupied = set()
    for path in directory.parent.glob("*/world.json"):
        if path.parent == directory:
            continue
        manifest = load_manifest(str(path.parent)) or {}
        occupied.add(str(manifest.get("name") or "").strip().casefold())
    name, number = suggested, 2
    while name.casefold() in occupied:
        name = f"{suggested} {number}"
        number += 1
    update_manifest(world_dir, {"name": name})
    return name
