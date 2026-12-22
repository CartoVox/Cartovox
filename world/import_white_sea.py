"""Heightmaps whose sea is white.

Most terrain tools write water as black, and the reader looks for that: one
flat dark tone with the land spread above it. A map saved light side down, or
one whose sea was filled in white, carries the same evidence at the other end
of the scale. Read as height it is a planet of flat white highland, with every
continent the author drew at the bottom of the sea.

This finds that sheet and turns it into the one the reader knows, as an
ordinary cleanup step (``{"op": "white_sea"}``) the review shows and the
recipe keeps, so the same file is read the same way when the world is built.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np

OP = "white_sea"
#: A tone this light or lighter is the flat white, wide enough for the
#: wobble a JPEG leaves on it; the same width at the dark end is a black sea.
FLAT_TONE = 0.03
#: The white must hold this much of the sheet and of its edge. A snowfield or
#: a clipped plateau does neither.
SEA_SHARE = 0.12
EDGE_SHARE = 0.30
#: A dark end holding this much is a sea of its own, and white is high ground.
BLACK_SHARE = 0.04
#: The tone water takes, and the lowest tone land may keep above it.
LOWEST_LAND = 0.03

NOTE = ("The sea on this map is white, so white was read as water and not as "
        "the highest ground. If the white is land, turn on Invert.")


def evidence(source: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """What says the sheet's white is its sea, or None when nothing does."""
    if source.get("kind") != "image" or source.get("mosaic"):
        return None
    alpha, rgb = source.get("alpha"), source.get("rgb")
    if rgb is None or (alpha is not None and float(np.min(alpha)) < 0.5):
        return None
    field = np.asarray(source["field"], dtype=np.float32)
    white = field >= 1.0 - FLAT_TONE
    share = float(white.mean())
    if not SEA_SHARE <= share <= 0.98 or float((field <= FLAT_TONE).mean()) >= BLACK_SHARE:
        return None
    edge = np.concatenate([white[0], white[-1], white[:, 0], white[:, -1]])
    if float(edge.mean()) < EDGE_SHARE or float(np.ptp(rgb, axis=2).mean()) > 0.03:
        return None
    from .import_workshop import detect_kind
    if detect_kind(source)["kind"] != "heightfield":
        return None
    return {"white_share": round(share, 4), "edge_share": round(float(edge.mean()), 4)}


def with_white_sea(source: Mapping[str, Any], operations: Sequence[Mapping[str, Any]],
                   kind: str, sea_level: Optional[float]) -> List[Mapping[str, Any]]:
    """The cleanup steps, with this one first when the sheet asks for it.

    An author who has set the water line or inverted the picture has already
    said how to read it, and is not second-guessed. Invert turned on over this
    step takes it back: the review says to do that when the white is land, and
    the file is then read as it stands, not with its heights upside down.
    """
    steps = list(operations or [])
    named = {str((step or {}).get("op") or "") for step in steps}
    if {OP, "invert"} <= named:
        return [step for step in steps if (step or {}).get("op") not in (OP, "invert")]
    if kind not in ("", "auto", "heightfield") or sea_level is not None \
            or named & {OP, "invert", "threshold"} or evidence(source) is None:
        return steps
    return [{"op": OP}, *steps]


def apply(field: np.ndarray) -> np.ndarray:
    """The sheet with its white sea at the bottom of the scale.

    Two maps look alike here. In one the whole scale is upside down, so the
    land beside the water is the lightest land. In the other the heights are
    the usual way up and only the water is white, so the land beside it is the
    darkest. The tone along the shore tells them apart.
    """
    field = np.clip(np.asarray(field, dtype=float), 0.0, 1.0)
    white = field >= 1.0 - FLAT_TONE
    if not white.any() or white.all():
        return 1.0 - field
    from PIL import Image, ImageFilter

    def grown(mask: np.ndarray, size: int) -> np.ndarray:
        picture = Image.fromarray(mask.astype(np.uint8) * 255)
        return np.asarray(picture.filter(ImageFilter.MaxFilter(size))) > 0

    # The first cells of land may be blended with the white beside them.
    blended = grown(white, 5) & ~white
    shore = grown(white, 13) & ~white & ~blended
    inland = ~white & ~blended & ~shore
    if not shore.any() or not inland.any() \
            or float(np.median(field[shore])) >= float(np.median(field[inland])):
        return 1.0 - field
    # The usual way up: only the water moves. A blended shore cell takes the
    # lowest land tone near it, or the white would leave a rim of cliffs.
    picture = Image.fromarray(np.where(white, 1.0, field).astype(np.float32))
    nearby = np.asarray(_minimum(np.asarray(picture), 3))
    land = np.where(blended, nearby, field)
    lowest = float(land[~white].min())
    if lowest < LOWEST_LAND:
        land = LOWEST_LAND + land * (1.0 - LOWEST_LAND)
    return np.where(white, 0.0, land)


def _minimum(values: np.ndarray, reach: int) -> np.ndarray:
    """The lowest value within ``reach`` cells, edges held."""
    out = values
    for axis in (0, 1):
        padded = np.pad(out, [(reach, reach) if a == axis else (0, 0) for a in (0, 1)], mode="edge")
        windows = np.lib.stride_tricks.sliding_window_view(padded, 2 * reach + 1, axis=axis)
        out = windows.min(axis=-1)
    return out
