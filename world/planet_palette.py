"""Per-world drawing colours. The simulation never reads this presentation choice."""
from __future__ import annotations

import numpy as np
from PIL import ImageColor

EARTH = "earth"
LABELS = {
    EARTH: "Earth",
    "red_leaf": "Red leaf",
    "violet": "Violet",
    "blue_grey": "Blue-grey",
    "ochre": "Ochre",
}
MATERIALS = ("vegetation", "soil", "rock", "ocean", "sky")
COLOURS = {
    "red_leaf": ("#c63b58", "#bd8662", "#887884", "#33636a", "#f2ae84"),
    "violet": ("#9b5cce", "#b091a5", "#6e709e", "#28678a", "#b48aee"),
    "blue_grey": ("#518eab", "#9ba9b8", "#605d79", "#466295", "#a5c8bf"),
    "ochre": ("#bc942c", "#b47044", "#8a5457", "#386e58", "#f2c878"),
}
_RGB = {key: dict(zip(MATERIALS, map(ImageColor.getrgb, colours)))
        for key, colours in COLOURS.items()}
_LUMA = np.array([0.2126, 0.7152, 0.0722])


def normalise(value) -> str:
    return value if isinstance(value, str) and value in LABELS else EARTH


def options() -> list[dict]:
    return [{"id": key, "label": label} for key, label in LABELS.items()]


def sky_colour(palette: str) -> str | None:
    return COLOURS[palette][-1] if palette in COLOURS else None


def tint(rgb, palette: str, material: str):
    """Move toward a material's hue while retaining the drawing's tone.

    Near black and white there is less room for chroma. Scale it down
    uniformly instead of clipping channels and flattening shading.
    """
    if palette == EARTH:
        return rgb
    rgb = np.clip(np.asarray(rgb), 0.0, 255.0)
    tone = rgb @ _LUMA
    target = np.asarray(_RGB[palette][material])
    chroma = (rgb - tone[..., None]) * .46 + (target - target @ _LUMA) * .76
    lower = np.maximum(1e-6, -chroma.min(axis=-1))
    upper = np.maximum(1e-6, chroma.max(axis=-1))
    room = np.minimum(1.0, np.minimum(tone / lower, (255.0 - tone) / upper))
    return tone[..., None] + room[..., None] * chroma


def water_ink(rgb, palette: str) -> tuple[int, int, int]:
    return tuple(np.rint(tint(rgb, palette, "ocean")).astype(int))


def _biome_materials() -> np.ndarray:
    from .biomes import BIOME_HOSTS, BIOME_INDEX
    materials = np.zeros(len(BIOME_INDEX), dtype=np.uint8)
    for material, keys in (
        (1, ("hot_desert", "cold_desert", "sand_dunes", "semi_arid", "salt_pan",
             "ocean", "shelf", "reef", "lake")),
        (2, ("alpine", "polar_desert", "built_ground")),
        (3, ("ice_cap",)),
    ):
        materials[[BIOME_INDEX[key] for key in keys]] = material
    return materials[np.asarray(BIOME_HOSTS)]


def paint_ground(rgb, palette: str, elevation, land, *, biome_id=None, water=None):
    """Recolour bare ground and water before placing linework and lettering."""
    if palette == EARTH:
        return rgb
    materials = _biome_materials() if biome_id is not None else None
    for top in range(0, len(land), 96):
        rows = slice(top, top + 96)
        band = rgb[rows]
        wet = ~land[rows] if water is None else ~land[rows] | water[rows]
        if materials is None:
            # A height-tint map already draws lowland, middle ground and upland.
            z = elevation[rows]
            material = (z >= 550).astype(np.uint8) + (z >= 2400)
        else:
            material = materials[np.clip(biome_id[rows], 0, len(materials) - 1)]
        for index, name in enumerate(MATERIALS[:3]):
            cells = (material == index) & ~wet
            band[cells] = tint(band[cells], palette, name)
        band[wet] = tint(band[wet], palette, "ocean")
    return rgb
