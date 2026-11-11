"""Reading presets for the common styles of map an author brings.

Each preset is a set of the coastline page's own reading options -- how the
map is read, whether pen ink is lifted out first, what happens to drawn
rivers and how small an island the clean-up clears -- chosen for one style
of picture. Picking one only sets those options; every one can still be
changed afterwards, and a map read without a preset is read as before.

The values were tuned on synthetic samples of each style made with PIL
(a parchment map inked with rivers, carets and tree dots; an Azgaar-style
biome map with state borders and blue rivers; a shaded satellite-style
render; a black-and-white mask): every preset reads its own sample's land
at an IoU of 0.98 or better against the land it was drawn from.

`suggest` names the preset a picture looks like, from what the reader
already measured, so the review can offer it.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

import numpy as np

#: The options each preset sets, in the coastline page's own vocabulary
#: (web/import-workshop.js `cleanup`): ``kind`` is the reading, ``remove_ink``
#: lifts neutral dark ink before the coastline is read, ``import_rivers`` is
#: the river choice and ``speck_cells`` the island size the clean-up clears.
PRESETS: Dict[str, Dict[str, Any]] = {
    "parchment": {
        "label": "Parchment ink map",
        "hint": "Pen lines on one paper colour: inked rivers, drawn peaks and trees.",
        # Its rivers, peaks and trees are ink: lifting the ink would erase
        # them. The reading itself is detected: a pen map's coast reads as
        # well as a colour map or as a mask, and the ink is read either way.
        "options": {"kind": "auto", "remove_ink": False, "import_rivers": "author",
                    "despeckle": True, "speck_cells": 8},
    },
    "azgaar": {
        "label": "Azgaar-style coloured map",
        "hint": "Biome colours, blue rivers, borders and labels.",
        # Labels and borders are neutral ink over the colours; the rivers are
        # their own blue and are kept.
        "options": {"kind": "colour-map", "remove_ink": True, "import_rivers": "author",
                    "despeckle": True, "speck_cells": 8},
    },
    "satellite": {
        "label": "Satellite-like render",
        "hint": "Shaded relief coloured by height, from a terrain tool or a render.",
        # The colours are heights; a render has no drawn rivers, and its
        # shading leaves specks along the coast.
        "options": {"kind": "hypsometric-map", "remove_ink": False, "import_rivers": "generated",
                    "despeckle": True, "speck_cells": 64},
    },
    "mask": {
        "label": "Black-and-white mask",
        "hint": "Land one tone, sea the other, nothing else.",
        # A mask's narrow water is fjords and straits as drawn.
        "options": {"kind": "land-water", "remove_ink": False, "import_rivers": "water",
                    "despeckle": True, "speck_cells": 8},
    },
}


def public() -> List[Dict[str, Any]]:
    """The presets for the review, in menu order."""
    return [{"id": key, "label": row["label"], "hint": row["hint"],
             "options": dict(row["options"])} for key, row in PRESETS.items()]


def options(preset: Any) -> Optional[Dict[str, Any]]:
    """The reading options one preset sets, or None for an unknown id."""
    row = PRESETS.get(str(preset or ""))
    return dict(row["options"]) if row else None


def suggest(detected: Mapping[str, Any], rgb: Optional[np.ndarray],
            land: Optional[np.ndarray]) -> Optional[str]:
    """The preset this picture looks like, or None when nothing is clear.

    A two-tone sheet is a mask; a single paper tone carrying ink is a
    parchment map; a relief-coloured picture is a render; a coloured map
    with several covers is an Azgaar-style map.
    """
    kind = str(detected.get("kind") or "")
    if rgb is None or land is None:
        return None
    land = np.asarray(land, dtype=bool)
    if not land.any() or land.all():
        return None
    from .map_ink import ink_mask, plain_land
    pixels = np.asarray(rgb, dtype=np.float32)[..., :3]
    if pixels.shape[:2] != land.shape:
        return None
    if pixels.size and float(pixels.max()) <= 1.0:
        pixels = pixels * 255.0
    spread = float(np.percentile(pixels.max(axis=2) - pixels.min(axis=2), 95))
    tones = len(np.unique((pixels[::4, ::4] // 32).astype(np.int16).reshape(-1, 3), axis=0))
    if tones <= 3 and spread < 24:
        return "mask"
    plain, _share = plain_land(pixels, land)
    if plain:
        ink = ink_mask(pixels, land, max(2, int(min(land.shape) * 0.012)))
        if float(ink[land].mean()) >= 0.004:
            return "parchment"
        return None
    if kind == "hypsometric-map":
        return "satellite"
    # A flat biome map with a blue sea can read as land and water; its several
    # land colours still say it is a coloured map.
    if kind == "colour-map" or (kind == "land-water"
                                and int(detected.get("significant_colours") or 0) >= 4):
        return "azgaar"
    return None
