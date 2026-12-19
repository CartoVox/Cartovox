#!/usr/bin/env python3
"""
Build the world, render the atlas, and write the dossier.

    python3 generate.py                 # full run at the configured resolution
    python3 generate.py --quick         # half resolution, for fast iteration
    python3 generate.py --seed 1234     # try a different world

Everything downstream of tectonics is derived, so changing one number in
world/config.py and re-running propagates through geology, climate, rivers,
biomes and settlement in one pass.
"""

import argparse
import dataclasses
import os

from world.config import CONFIG, clamp_field
from world.allocator import allocation_scope


def apply_overrides(cfg, assignments):
    """Apply `--set key=value` pairs, coercing to each field's declared type."""
    fields = {f.name: f for f in dataclasses.fields(cfg)}
    for item in assignments:
        if "=" not in item:
            raise SystemExit(f"--set expects KEY=VALUE, got {item!r}")
        key, raw = item.split("=", 1)
        key = key.strip()
        if key not in fields:
            close = [k for k in fields if key.lower() in k.lower()]
            hint = f"  Did you mean: {', '.join(sorted(close)[:6])}" if close else ""
            raise SystemExit(f"unknown config field {key!r}.{hint}\n"
                             f"  Run --list-config to see all {len(fields)} fields.")
        cur = getattr(cfg, key)
        try:
            # bool before int: bool is a subclass of int, so the int branch
            # would otherwise swallow it and turn "false" into an error.
            if isinstance(cur, bool):
                val = raw.strip().lower() in ("1", "true", "yes", "on")
            elif isinstance(cur, int):
                val = int(raw)
            elif isinstance(cur, float):
                val = float(raw)
            elif isinstance(cur, tuple):
                val = tuple(x.strip() for x in raw.split(","))
            else:
                val = raw
        except ValueError:
            raise SystemExit(f"cannot read {raw!r} as {type(cur).__name__} for {key}")
        # Same bounds the studio and the API apply. Without this the command
        # line was the one way to put a non-finite value into the simulation,
        # and `target_land_fraction=nan` silently produced a planet of nothing
        # but land rather than an error.
        try:
            val, clamped = clamp_field(key, val)
        except ValueError as exc:
            raise SystemExit(str(exc))
        if clamped:
            print(f"    note: {key} was outside its allowed range and has been "
                  f"clamped to {val}.", flush=True)
        cfg = dataclasses.replace(cfg, **{key: val})
        if key == "terrain_sea_level_fraction":
            # Naming the water line is choosing it. Without this the reader
            # would go on preferring the sheet's own histogram and the flag
            # the author typed would change nothing.
            cfg = dataclasses.replace(cfg, terrain_sea_level_auto=False)
    return cfg


def list_config(cfg):
    config_path = os.path.join(os.path.dirname(__file__), "world", "config.py")
    with open(config_path, "r", encoding="utf-8") as handle:
        src = handle.read()
    print(f"{'field':<34} {'type':<7} {'value'}")
    print("-" * 78)
    for f in dataclasses.fields(cfg):
        val = getattr(cfg, f.name)
        # Surface the trailing comment from config.py as the description.
        note = ""
        for line in src.splitlines():
            if line.strip().startswith(f.name + ":") and "#" in line:
                note = "  # " + line.split("#", 1)[1].strip()
                break
        print(f"{f.name:<34} {type(val).__name__:<7} {val}{note}")
    print(f"\n{len(dataclasses.fields(cfg))} fields. Override any of them:")
    print("  python3 generate.py --set n_cratons=16 --set axial_tilt_deg=32")


@allocation_scope()
def build_world(cfg, atlas_enabled=False, atlas_region=None, log_callback=None,
                progress_callback=None, cancel_callback=None,
                atlas_plan=None, atlas_stop_callback=None,
                prepare_deferred_atlas=False, preview_callback=None):
    """
    Run full world generation pipeline for a given configuration.
    Returns the stats dictionary.

    A new world is built by the same pipeline that rebuilds one
    (``world.override.generate_world``): the first rebuild of an empty
    folder. There used to be a second copy of it here, and whatever was
    added to one and not the other drifted.

    `progress_callback(fraction, label)` is called as each phase starts and,
    inside the two long phases (climate and atlas plates), as each of their
    sub-steps lands. Without it the run is silent but identical.

    The author's tongues (custom language families from the World Brief
    saved beside the world) are installed for the whole build, so naming,
    lore and the Compendium all speak them.
    """
    from world.flat_world import is_flat
    if is_flat(cfg):
        # A flat world (experimental) is simulated on its own plane, with
        # no globe behind it (docs/design/flat-worlds.md).
        from world.flat_world import build
        return build(cfg, log_callback=log_callback, progress_callback=progress_callback,
                     preview_callback=preview_callback)
    from world.names import installed_tongues
    from world.override import generate_world
    from world.progress import cancel_scope
    from world.tongues import specs_from_world_dir
    # The cancel probe also reaches the long loops that report nothing
    # (`world.progress.checkpoint`).
    with installed_tongues(specs_from_world_dir(cfg.out_dir)), \
            cancel_scope(cancel_callback):
        return generate_world(cfg, atlas_enabled=atlas_enabled, atlas_region=atlas_region,
                              log_callback=log_callback, progress_callback=progress_callback,
                              cancel_callback=cancel_callback, atlas_plan=atlas_plan,
                              atlas_stop_callback=atlas_stop_callback,
                              prepare_deferred_atlas=prepare_deferred_atlas,
                              preview_callback=preview_callback)


def main():
    ap = argparse.ArgumentParser(
        description="Generate a physically-derived fantasy world.")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--quick", action="store_true", help="half resolution")
    ap.add_argument("--out", default=None, help="output directory")
    ap.add_argument("--heightmap", default=None,
                    help="PNG/JPEG/TIFF luminance heightfield or .npy elevations in metres")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                    dest="overrides",
                    help="override any config field; repeatable")
    ap.add_argument("--list-config", action="store_true",
                    help="print every config field and exit")
    ap.add_argument("--atlas", action="store_true",
                    help="render the full illustrated atlas: world, continent "
                         "and regional plates, framed automatically")
    ap.add_argument("--prepare-atlas-source", action="store_true",
                    help="save the deferred-atlas source alongside the world so "
                         "illustrated plates can be drawn later without "
                         "re-simulating. Studio does this for you; it is opt-in "
                         "here because it adds roughly a quarter to the size of "
                         "a world you may only be sketching. Implied by --atlas")
    ap.add_argument("--atlas-region", default=None,
                    metavar="LAT0,LAT1,LON0,LON1",
                    help="render an illustrated regional map of this window")
    ap.add_argument("--mercator", action="store_true",
                    help="also export clean relief and biome maps in Web Mercator")
    ap.add_argument("--climate-workers", type=int, default=None, metavar="N",
                    help="solve at most N climate seasons at once (1-4). By "
                         "default as many as this machine's spare memory "
                         "allows; the world comes out the same either way")
    args = ap.parse_args()

    from world.allocator import install as install_allocator
    allocator = install_allocator()
    if allocator.get("active"):
        print(f"numpy buffer cache: {allocator['reason']}", flush=True)

    cfg = CONFIG
    if args.seed is not None:
        cfg = dataclasses.replace(cfg, seed=args.seed)
    if args.quick:
        cfg = dataclasses.replace(cfg, width=cfg.width // 2, height=cfg.height // 2,
                                  moisture_iterations=140, current_iterations=500)
    if args.out:
        cfg = dataclasses.replace(cfg, out_dir=args.out)
    if args.heightmap:
        cfg = dataclasses.replace(
            cfg, terrain_heightmap_path=os.path.abspath(args.heightmap))
    cfg = apply_overrides(cfg, args.overrides)

    if args.list_config:
        list_config(cfg)
        return

    from contextlib import nullcontext
    from world.generation_performance import install_budget, worker_limit
    install_budget()
    with (worker_limit(args.climate_workers) if args.climate_workers
          else nullcontext()):
        build_world(cfg, atlas_enabled=args.atlas, atlas_region=args.atlas_region,
                    prepare_deferred_atlas=args.prepare_atlas_source)
    if args.mercator:
        from world.projection import export_mercator_bundle
        manifest = export_mercator_bundle(cfg.out_dir)
        print(f"mercator: wrote {len(manifest['products'])} map(s) to "
              f"{os.path.join(cfg.out_dir, 'projections', 'mercator')}/")


if __name__ == "__main__":
    main()
