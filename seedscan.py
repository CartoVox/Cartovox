#!/usr/bin/env python3
"""
Shop for a world before committing to a full run.

    python3 seedscan.py                      # scan the default seed list
    python3 seedscan.py 1 2 3 4 5            # scan specific seeds
    python3 seedscan.py --max-lat 55 1 2 3   # with a craton latitude limit

Runs tectonics only (~6s per seed at half resolution), so it reports geography,
not climate. Pick a seed, then run:  python3 generate.py --seed N
"""

import argparse
import dataclasses
import sys

import numpy as np

from world.config import CONFIG
from world.sphere import Grid
from world.tectonics import Tectonics
from world.analysis import label_components


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("seeds", nargs="*", type=int)
    ap.add_argument("--max-lat", type=float, default=None,
                    help="craton_max_latitude_deg to test with")
    ap.add_argument("--full", action="store_true", help="full resolution (slower)")
    args = ap.parse_args()

    seeds = args.seeds or [60613, 9001, 771, 4242, 13337, 2718, 31415, 20260817]
    base = CONFIG
    if not args.full:
        base = dataclasses.replace(base, width=base.width // 2, height=base.height // 2)
    if args.max_lat is not None:
        base = dataclasses.replace(base, craton_max_latitude_deg=args.max_lat)

    grid = Grid(base.width, base.height, base.radius_km)
    area = grid.cell_area_km2
    lat = np.abs(grid.lat2d_deg)

    print(f"{'seed':>9} {'conts':>5} {'largest':>9} {'top 3 (M km²)':>18} "
          f"{'isles':>5} {'polar':>6} {'usable':>6} {'NH':>5} {'peak':>6}  "
          f"silhouette")
    print("-" * 110)
    for seed in seeds:
        cfg = dataclasses.replace(base, seed=seed)
        tec = Tectonics(grid, cfg, np.random.default_rng(seed))
        elev = tec.run()
        land = tec.land
        _, comps = label_components(grid, land, min_area_km2=5.0e4)
        sizes = np.array([c["area_km2"] for c in comps])
        conts = sizes[sizes > 2.0e6]
        tot = area[land].sum()
        # An ocean world has no landmass above the 50,000 km2 floor, and had
        # nothing to divide by or index into either.
        if not sizes.size or tot <= 0:
            print(f"{seed:>9} {0:>5} {0.0:>8.1f}M {'':>18} "
                  f"{0:>5} {'—':>5} {'—':>5} {'—':>4} {elev.max():>5.0f}m  "
                  f"no landmass above 50,000 km²")
            continue
        polar = area[land & (lat > 66)].sum() / tot          # inside the polar circles
        usable = area[land & (lat >= 8) & (lat <= 58)].sum() / tot
        nh = area[land & (grid.lat2d_deg > 0)].sum() / tot
        top3 = ", ".join(f"{s/1e6:.0f}" for s in conts[:3])
        print(f"{seed:>9} {len(conts):>5} {sizes[0]/1e6:>8.1f}M {top3:>18} "
              f"{len(sizes)-len(conts):>5} {polar:>5.0%} {usable:>5.0%} "
              f"{nh:>4.0%} {elev.max():>5.0f}m  {silhouette(grid, land, comps)}")

    print("\npolar  = share of land poleward of 66 deg  (lower is better if you "
          "want no polar continents)")
    print("usable = share of land between 8 and 58 deg")
    print("NH     = share of land in the northern hemisphere (0.5 is balanced)")
    print("silhouette = shapes a reader could sketch from memory; a world with "
          "none of them\n             is five round blobs, however good its "
          "climate turns out to be")


def silhouette(grid, land, comps):
    """
    The features that give a world a shape somebody could draw from memory.

    Area and latitude tell you whether a world is *habitable*. They say nothing
    about whether it is *memorable*, which is the thing a novelist actually
    needs from a map: Westeros is a long north-south landmass with a wall,
    Middle-earth is a west-facing coast with a great inland gulf. This counts
    the shapes that do that job, all of them measured:

      sea N   inland seas -- water the world ocean cannot reach
      gulf N  deep embayments, where the coast wraps most of the way round
      long N  landmasses more than twice as long as they are wide
      arm N   peninsulas and isthmuses: land whose area is small against the
              square of its own extent, so it reads as a limb rather than a mass
    """
    from worldbook import measure_water_bodies
    bodies = measure_water_bodies(grid, land)
    seas = sum(1 for b in bodies if b["kind"] == "sea")
    gulfs = sum(1 for b in bodies if b["kind"] in ("gulf", "strait"))

    longish, arms = 0, 0
    for c in comps:
        if c["area_km2"] < 1.0e6:
            continue
        cells = c["cells"]
        # Measure the shape on the sphere, not on the sheet.
        #
        # This used to take the covariance of raw (row, column) indices, which
        # is the one measurement an equirectangular grid is guaranteed to get
        # wrong: a cell near the pole is a third the width of one at the
        # equator, so a perfectly round polar landmass reads as three times
        # longer than it is wide. Index space also has no seam, so a continent
        # spanning the antimeridian had a centroid in the wrong ocean. Both are
        # the exact distortion `tectonics.break_narrow_land` documents at
        # length. Working in 3D unit vectors has neither problem.
        xyz = grid.xyz[cells[:, 0], cells[:, 1]]
        centre = xyz.mean(axis=0)
        norm = np.linalg.norm(centre)
        if norm < 1e-9:
            continue                       # a shell around the whole planet
        centre /= norm
        # A local tangent frame at the centroid; distances come out in km.
        north = np.array([0.0, 0.0, 1.0]) - centre * centre[2]
        if np.linalg.norm(north) < 1e-9:   # centroid sits on the axis
            north = np.cross(centre, np.array([1.0, 0.0, 0.0]))
        north /= np.linalg.norm(north)
        east = np.cross(north, centre)
        offset = xyz - centre
        plane = np.stack([offset @ east, offset @ north], axis=1) * grid.radius_km
        ev = np.linalg.eigvalsh(plane.T @ plane / max(len(plane), 1))
        if ev[0] > 1e-9 and np.sqrt(ev[1] / ev[0]) > 2.0:
            longish += 1
        # A compact blob fills a good share of the disc its own extent implies;
        # a hooked peninsula or a split continent does not.
        disc = np.pi * (c["extent_km"] / 2.0) ** 2
        if disc > 0 and c["area_km2"] / disc < 0.34:
            arms += 1

    parts = []
    if seas:
        parts.append(f"sea {seas}")
    if gulfs:
        parts.append(f"gulf {gulfs}")
    if longish:
        parts.append(f"long {longish}")
    if arms:
        parts.append(f"arm {arms}")
    return ", ".join(parts) if parts else "-- (round blobs)"


if __name__ == "__main__":
    main()
