"""Build a fixed-seed Observed Earth for independent measurements on a saved world."""
from __future__ import annotations

import argparse
from pathlib import Path


def build(out: Path, tier: str, seed: int):
    from generate import build_world
    from world.generation_quality import enforce_studio_quality
    from world.job_runners import GenerationSpec, compose_config, write_terrain_files
    from world.real_earth import foundation, planet_settings

    # The destination belongs to this run. Never overwrite a saved world.
    out.mkdir(parents=True, exist_ok=False)
    terrain = foundation(True, "observed")
    spec = GenerationSpec(
        world_id=out.name, out_dir=str(out), seed=seed, preset="balanced",
        atlas=False, atlas_options={"projection": "equirectangular"}, tier=tier,
        world_name="Earth", user_overrides=planet_settings("observed"), world_brief=None,
        foundation_history_id="", foundation_path="", terrain_bytes=terrain["bytes"],
        terrain_filename=terrain["filename"], terrain_source_bytes=terrain["source_bytes"],
        terrain_source_filename=terrain["source_filename"], terrain_preparation=terrain["preparation"],
        nation_brief=None, tectonic_intent=None)
    config, *_ = compose_config(spec, str(out))
    config, _ = enforce_studio_quality(config, tier=tier)
    write_terrain_files(str(out), spec)
    return build_world(config)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="new directory for the published world")
    parser.add_argument("--tier", choices=("quick", "full"), required=True)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    build(args.out.resolve(), args.tier, args.seed)
