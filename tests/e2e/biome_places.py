"""Find where a biome is in a built world, instead of hard-coding a spot.

Journeys that read a wetland or a desert back from the inspector used to name
the middle of each patch as measured on seed 991. Every science change that
moves land (the 2026-09-28 continent placement did) broke them without
touching the feature they test. These read the built world instead.
"""
from __future__ import annotations

import numpy as np


def _biome(world_dir) -> np.ndarray:
    with np.load(world_dir / "world_data.npz") as saved:
        return np.asarray(saved["biome_id"])


def _window(mask: np.ndarray, reach: int) -> np.ndarray:
    """How many cells of `mask` lie in the (2·reach+1)² window round each cell
    (wrapping east-west, clamped at the poles)."""
    rows = np.pad(mask.astype(np.int32), ((reach, reach), (0, 0)), mode="edge")
    padded = np.pad(rows, ((0, 0), (reach, reach)), mode="wrap")
    total = np.zeros(mask.shape, dtype=np.int32)
    for dy in range(2 * reach + 1):
        for dx in range(2 * reach + 1):
            total += padded[dy:dy + mask.shape[0], dx:dx + mask.shape[1]]
    return total


def centre(row: int, col: int, shape) -> dict:
    height, width = shape
    return {"lat": round(90.0 - (row + 0.5) * 180.0 / height, 3),
            "lon": round(-180.0 + (col + 0.5) * 360.0 / width, 3)}


def heart_of(world_dir, key: str, reach: int = 2, avoid: str | None = None,
             avoid_reach: int = 6) -> dict:
    """The middle of the most solid patch of biome `key`, optionally with no
    `avoid` cell within `avoid_reach` cells."""
    from world.biomes import BIOME_INDEX
    biome = _biome(world_dir)
    mask = biome == BIOME_INDEX[key]
    score = np.where(mask, _window(mask, reach), -1)
    if avoid:
        score = np.where(_window(biome == BIOME_INDEX[avoid], avoid_reach) > 0, -1, score)
    row, col = np.unravel_index(int(np.argmax(score)), score.shape)
    assert score[row, col] > 0, f"no {key} in this world"
    return centre(int(row), int(col), biome.shape)


def two_deserts(world_dir, key: str = "hot_desert", reach: int = 3,
                min_lon_apart: float = 30.0, max_lat_apart: float = 12.0):
    """Two open deserts at about the same latitude, well apart."""
    from world.biomes import BIOME_INDEX
    biome = _biome(world_dir)
    mask = biome == BIOME_INDEX[key]
    score = np.where(mask, _window(mask, reach), -1)
    picks = []
    for flat in np.argsort(score, axis=None)[::-1][:6000]:
        row, col = np.unravel_index(int(flat), score.shape)
        if score[row, col] <= 0:
            break
        here = centre(int(row), int(col), biome.shape)
        if not picks:
            picks.append(here)
            continue
        dlon = abs((here["lon"] - picks[0]["lon"] + 180) % 360 - 180)
        if dlon >= min_lon_apart and abs(here["lat"] - picks[0]["lat"]) <= max_lat_apart:
            picks.append(here)
            break
    assert len(picks) == 2, "this world has no two open deserts at one latitude"
    return picks[0], picks[1]
