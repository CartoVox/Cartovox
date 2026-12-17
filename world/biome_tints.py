"""Strength of six biome families on a closer map's Biomes view.

A strength of 100 leaves that family's colour as the view already draws it.
Anything lower blends the colour toward untinted land. The saved world is
never written. No strengths, or every strength at 100, is the same picture
as the view with no tint at all.
"""

from __future__ import annotations

import numpy as np

#: The families a slider names, and the generated biomes each one covers.
#: An author's own biome is not in a family, so a slider never recolors it.
GROUPS = (
    ("deserts", ("hot_desert", "cold_desert", "sand_dunes", "salt_pan")),
    ("scrub", ("semi_arid", "cold_steppe", "savanna", "mediterranean")),
    ("forests", ("taiga", "temperate_forest", "temperate_rain",
                 "monsoon_forest", "tropical_rain")),
    ("wetlands", ("marsh", "mangrove", "swamp", "bog", "salt_marsh",
                  "flooded_grassland")),
    ("grasslands", ("temperate_grass", "tall_grass_prairie",
                    "short_grass_prairie", "montane_grassland")),
    ("tundra", ("tundra", "alpine", "ice_cap", "polar_desert")),
)

#: Untinted land, the same paper the class views use where they have no class.
LAND = np.array((226.0, 220.0, 204.0), dtype=np.float32)


def parse(text) -> tuple | None:
    """Six strengths from 0 to 100, or None when the picture should not change."""
    if text is None:
        return None
    parts = str(text).split(",")
    if len(parts) != len(GROUPS):
        return None
    values = []
    for part in parts:
        try:
            number = int(part)
        except ValueError:
            return None
        if number < 0 or number > 100:
            return None
        values.append(number)
    if all(number == 100 for number in values):
        return None
    return tuple(values)


def apply(table: np.ndarray, strengths: tuple) -> np.ndarray:
    """A copy of a biome colour table with each family's strength applied."""
    from .biomes import BIOME_INDEX
    out = np.array(table, dtype=np.float32, copy=True)
    for strength, (_name, keys) in zip(strengths, GROUPS):
        mix = strength / 100.0
        if mix == 1.0:
            continue
        for key in keys:
            index = BIOME_INDEX.get(key)
            if index is None or index >= len(out):
                continue
            out[index] = out[index] * mix + LAND * (1.0 - mix)
    return out
