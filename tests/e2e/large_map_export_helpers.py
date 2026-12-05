"""Export › Large map from the continent viewer (docs/region-worlds.md, R6).

On a Sketch world whose smallest continent is generated, the viewer's
Export menu opens the Large map panel; its plan gives the picture's size
and the export's time and disk before anything starts; Export runs as a job
and the finished 4K PNG downloads under a name ending in ``.png``, 4,096
pixels on its long side. Esc closes the panel, then the continent.
"""
import shutil
from pathlib import Path

import pytest
from tests.e2e.map_shell import press, EXPORT

pytestmark = pytest.mark.e2e

WORLD_ID = "world_large_map_journey"
WORLD_NAME = "Large Map Journey"


def _build_world():
    import dataclasses
    from e2e.prebuilt import build_world
    from world.continent_generation import generate
    from world.continents import list_continents
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root
    from world.presets import get_preset_config

    world_dir = Path(worlds_root()) / WORLD_ID
    if not (world_dir / "world_data.npz").exists():
        cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
        cfg = dataclasses.replace(cfg, seed=11, out_dir=str(world_dir))
        build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
        ensure_manifest(str(world_dir), world_id=WORLD_ID, seed=11,
                        name=WORLD_NAME, project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    listing = list_continents(str(world_dir))["continents"]
    smallest = min(listing, key=lambda row: (row["levels"]["standard"]["tile_count"], row["area_km2"]))
    generate(str(world_dir), smallest["number"])
    rebuild_index()
    return world_dir, smallest


