#!/usr/bin/env python3
"""Measure how varied a ringworld's land is, from the saved generator.

For each ring landform and each size Create's ring presets offer, build the
candidate-sized terrain (Sketch: the search's own grid) for a set of seeds and
report, per build:

* landmasses > 1 % of the land (the count the owner's target speaks of),
* the largest landmass's share of the land,
* the land fraction of the mapped floor,
* coastline kilometres per 1,000 km of belt,
* inland seas and lakes: enclosed water bodies at least 0.1 % of the floor,
  the largest water body (the surrounding sea) left out,
* islands (40,000 km² to 2 million km²) and continents (2 million km² up),
* largest/median resolved island area, area-weighted perimeter²/area, and
  absolute and mean-normalized variance in nearest-island spacing.

Run it on a branch and on origin/main to compare before and after::

    git worktree add /tmp/cvx-baseline origin/main
    PYTHONPATH=/tmp/cvx-baseline python tools/ring_land_variety.py \
        --json /tmp/before.jsonl --workers 1
    python tools/ring_land_variety.py --json /tmp/after.jsonl --workers 1

The summary prints the medians across seeds, per landform, and the medians
on belts 20,000 km long and longer (the target's belts).
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import multiprocessing
import statistics
import sys
from pathlib import Path

# Keep an explicitly selected baseline on PYTHONPATH ahead of this checkout.
sys.path.append(str(Path(__file__).resolve().parents[1]))

#: The sizes Create's ring presets offer (web/ringworld-create.js
#: SYSTEM_PRESETS, lengths 10,000-40,000 km and widths 1,000-3,000 km).
PRESET_SIZES = (
    (12000, 1500), (22000, 2400), (36000, 3000),
    (16000, 1000), (21000, 1000), (26500, 1000), (32075, 1000), (38000, 1000),
    (10000, 1400), (18000, 2200), (27000, 2600), (38000, 3000),
)
#: The layouts a generated ring chooses from (world/config.py SETTING_CHOICES).
LANDFORMS = ("continental", "archipelago", "spine", "strait", "braided", "engineered",
             "many", "isles", "belt", "inland")
TARGET_LENGTH_KM = 20000


def coastline_geometry(grid, floor, components):
    """Island areas and nearest-centre spacing, and the outlines of visible land.

    Four cells resolve an islet. Continents enter only the outline statistic,
    which weights P²/A by area so specks cannot dominate the coast an author sees.
    """
    import numpy as np
    from world.analysis import CONTINENT_MIN_AREA_KM2

    padded = np.pad(floor, ((1, 1), (0, 0)))
    edges = ((~padded[:-2]).astype(int) + ~padded[2:] +
             ~np.roll(floor, 1, axis=1) + ~np.roll(floor, -1, axis=1))
    areas, centres = [], []
    perimeter_sq = outlined_cells = island_perimeter_sq = outlined_island_cells = 0
    for row in components:
        y, x = row["cells"].T
        if len(x) < 4:
            continue
        if len(x) >= 16:
            p2 = int(edges[y, x].sum()) ** 2
            perimeter_sq += p2
            outlined_cells += len(x)
            if row["area_km2"] < CONTINENT_MIN_AREA_KM2:
                island_perimeter_sq += p2
                outlined_island_cells += len(x)
        if row["area_km2"] < CONTINENT_MIN_AREA_KM2:
            areas.append(row["area_km2"])
            angle = np.angle(np.mean(np.exp(2j * np.pi * x / grid.w)))
            centres.append((angle * grid.width_km / (2 * np.pi), y.mean() * grid.cell_km))
    spacing_variance = relative_variance = None
    if len(centres) >= 3:
        x, y = np.asarray(centres).T
        dx = np.abs(x[:, None] - x)
        distances = np.hypot(np.minimum(dx, grid.width_km - dx), y[:, None] - y)
        np.fill_diagonal(distances, np.inf)
        nearest = distances.min(axis=1)
        variance = float(nearest.var())
        spacing_variance = round(variance, 2)
        if nearest.mean() > 0:
            relative_variance = round(variance / float(nearest.mean()) ** 2, 4)
    return {"island_area_ratio": round(max(areas) / statistics.median(areas), 3) if len(areas) >= 2 else None,
            "outline_p2_area": round(perimeter_sq / outlined_cells, 3) if outlined_cells else None,
            "island_outline_p2_area": (round(island_perimeter_sq / outlined_island_cells, 3)
                                       if outlined_island_cells else None),
            "spacing_variance_km2": spacing_variance, "spacing_cv2": relative_variance}


def measure(task):
    """One build's numbers (see the module docstring for their definitions)."""
    import numpy as np

    from world.analysis import ISLAND_MIN_AREA_KM2, CONTINENT_MIN_AREA_KM2, label_components
    from world.composition import compose
    from world.flat_tectonics import build
    from world.flat_workshop import _coast_km
    from world.generation_quality import enforce_studio_quality
    from world.planar_grid import planar_grid_for
    from world.ringworld import settings

    landform, length_km, width_km, seed, resolution = task
    raw = {"flat_width_km": float(length_km), "flat_height_km": float(width_km),
           "ring_landform": landform, "target_land_fraction": 0.35,
           "ring_pattern_strength": 0.75}
    cfg = compose(None, None, dict(settings(raw)), preset="balanced")["config"]
    cfg, _adjustments = enforce_studio_quality(
        dataclasses.replace(cfg, seed=int(seed)), tier="sketch")
    if resolution:
        cfg = dataclasses.replace(cfg, width=resolution, height=max(2, resolution // 2))
    grid = planar_grid_for(cfg)
    terrain = build(grid, cfg, np.random.default_rng(cfg.seed))
    land = terrain.land & grid.inside
    # Match the saved world even when this tool runs against an older checkout.
    from world.ringworld import rim_height, wall_profile
    floor = land
    if cfg.ring_rim_sea_percent > 0 and rim_height(cfg) > 0:
        floor = land & (wall_profile(grid, cfg.ring_air_holder) == 0)
    _labels, components = label_components(grid, floor, 0.0, describe=False)
    areas = [float(row["area_km2"]) for row in components]
    land_area = sum(areas) or 1.0
    large = [area for area in areas if area > 0.01 * land_area]
    islands = sum(ISLAND_MIN_AREA_KM2 <= area < CONTINENT_MIN_AREA_KM2 for area in areas)
    continents = sum(area >= CONTINENT_MIN_AREA_KM2 for area in areas)
    _water_labels, water = label_components(grid, ~floor, 0.0, describe=False)
    water_rows = [sorted({int(y) for y, _x in row["cells"]}) for row in water]
    # The largest water body is the surrounding sea; the rest, held off the
    # rims, are the inland seas and lakes.
    order = sorted(range(len(water)), key=lambda index: -water[index]["area_km2"])
    ocean = order[0] if order else None
    inland = sum(1 for index in order[1:]
                 if water_rows[index] and water_rows[index][0] > 0
                 and water_rows[index][-1] < grid.h - 1
                 and water[index]["area_km2"] >= 0.001 * grid.world_area_km2)
    coast = _coast_km(grid, land)
    return {
        "landform": landform, "length": length_km, "width": width_km, "seed": seed,
        "landmasses_1pct": len(large),
        "largest_share": round(max(areas) / land_area, 4) if areas else 0.0,
        "land_fraction": round(float(land[grid.inside].mean()), 4),
        "coast_per_1000km": round(coast / (length_km / 1000.0), 1),
        "inland_seas": inland,
        "islands": islands, "continents": continents,
        **coastline_geometry(grid, floor, components),
        "grid_w": grid.w, "grid_h": grid.h,
        "world_area_km2": round(grid.world_area_km2),
        "ocean_share": round(water[ocean]["area_km2"] / grid.world_area_km2, 4)
        if ocean is not None else 1.0,
    }


def summarise(rows):
    """Medians per landform, and over every build on belts 20,000 km up."""
    def medians(selected):
        def median(key):
            values = [row[key] for row in selected if row.get(key) is not None]
            return round(statistics.median(values), 3) if values else None
        return {
            "builds": len(selected),
            "landmasses_1pct": median("landmasses_1pct"),
            "largest_share": median("largest_share"),
            "land_fraction": median("land_fraction"),
            "coast_per_1000km": median("coast_per_1000km"),
            "inland_seas": median("inland_seas"),
            "islands": median("islands"),
            "continents": median("continents"),
            "island_area_ratio": median("island_area_ratio"),
            "outline_p2_area": median("outline_p2_area"),
            "island_outline_p2_area": median("island_outline_p2_area"),
            "spacing_variance_km2": median("spacing_variance_km2"),
            "spacing_cv2": median("spacing_cv2"),
        }

    landforms = {}
    for landform in sorted({row["landform"] for row in rows}):
        landforms[landform] = medians([row for row in rows if row["landform"] == landform])
    long_belts = [row for row in rows if row["length"] >= TARGET_LENGTH_KM]
    return {"landforms": landforms, "target_belts": medians(long_belts) if long_belts else None}


def contact_sheets(folder, vary_land):
    """Draw seeds 1–6 using the same unrolled PNG as Create's default card."""
    import base64
    import io
    from PIL import Image, ImageDraw
    from studio_routes.flat_worlds import post_ringworld_candidate
    from world.ring_system import preset_definitions

    # The five Habitat recipes from ringworld-create.js. The preview's relief
    # depends on their terrain and land share. System member presets live in Python.
    presets = {name: {"ring_landform": form, "target_land_fraction": share}
               for name, form, share in (
                   ("Garden", "continental", .35), ("Ocean", "archipelago", .18),
                   ("Highland", "spine", .64), ("Twilight", "strait", .45),
                   ("Braided", "braided", .42))}
    for name, system in preset_definitions().items():
        for ring in system["rings"]:
            presets[f"{name}-{ring['id']}"] = ring["settings"]
    folder.mkdir(parents=True, exist_ok=True)
    for name, preset in presets.items():
        settings = {"craton_warp": .115, "max_orogeny_m": 6100,
                    "ring_pattern_strength": .75, **preset}
        sheet = Image.new("RGB", (840, 290), "#18222a")
        draw = ImageDraw.Draw(sheet)
        for index in range(6):
            seed = index + 1
            row = post_ringworld_candidate({"settings": settings, "seed": seed,
                                            "vary_land": vary_land}).body
            x, y = 10 + 420 * (index % 2), 96 * (index // 2)
            caption = f"{name} | seed {seed} | {preset['ring_landform']}"
            if "land" in row:
                land = row["land"]
                unit = "continent" if land["continents"] == 1 else "continents"
                caption = (f"{name} | seed {seed} | {land['label']} | "
                           f"{land['continents']} {unit} | {row['land_fraction']:.0%} land")
            draw.text((x, y + 3), caption, fill="white")
            with Image.open(io.BytesIO(base64.b64decode(row["image"].split(",", 1)[1]))) as preview:
                preview.thumbnail((405, 68))
                sheet.paste(preview, (x, y + 21))
        sheet.save(folder / f"{name}.png")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--landforms", default=",".join(LANDFORMS),
                        help="comma-separated layouts (default: %(default)s)")
    parser.add_argument("--seeds", type=int, default=20,
                        help="seeds per layout and size (default: %(default)s)")
    parser.add_argument("--workers", type=int, default=1,
                        help="parallel builds (default: %(default)s)")
    parser.add_argument("--json", help="write one measured build per line here")
    parser.add_argument("--resume", action="store_true",
                        help="skip builds already named in --json and append")
    parser.add_argument("--resolution", type=int, default=0,
                        help="override Sketch with a smaller globe-equivalent width")
    parser.add_argument("--sizes", help="comma-separated LENGTHxWIDTH overrides")
    parser.add_argument("--contact-sheets", type=Path, metavar="DIR",
                        help="render six actual Sketch candidate cards for every preset")
    parser.add_argument("--vary-land", action="store_true", help="vary terrain in --contact-sheets")
    args = parser.parse_args(argv)
    if args.contact_sheets:
        contact_sheets(args.contact_sheets, args.vary_land)
        return 0
    if args.vary_land:
        parser.error("--vary-land requires --contact-sheets")

    sizes = PRESET_SIZES
    if args.sizes:
        sizes = tuple(tuple(int(part) for part in pair.split("x"))
                      for pair in args.sizes.split(","))
    landforms = tuple(item.strip() for item in args.landforms.split(",") if item.strip())
    rows = []
    done = set()
    if args.resume and args.json and Path(args.json).is_file():
        for line in Path(args.json).read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                rows.append(row)
                done.add((row["landform"], row["length"], row["width"], row["seed"]))
            except (ValueError, KeyError):
                continue
    tasks = [(landform, length, width, seed, args.resolution)
             for landform in landforms
             for (length, width) in sizes
             for seed in range(1, args.seeds + 1)
             if (landform, length, width, seed) not in done]
    stream = (open(args.json, "a" if args.resume else "w", encoding="utf-8")
              if args.json else None)
    try:
        with multiprocessing.Pool(args.workers) as pool:
            for row in pool.imap_unordered(measure, tasks, chunksize=4):
                rows.append(row)
                if stream is not None:
                    stream.write(json.dumps(row) + "\n")
                    stream.flush()
    finally:
        if stream is not None:
            stream.close()
    print(json.dumps(summarise(rows), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
