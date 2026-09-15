"""Frames of a world while it is still being built.

A finished world is worth the wait; a blank progress bar for a minute and a
half is not, and it is the same wait either way. Nothing about the pipeline
changes here -- the simulation runs exactly as it did, in the same order, to
the same numbers. What changes is that two of its intermediate results are
also drawn, cheaply, and handed to whoever is watching.

The frames are deliberately few and deliberately early:

* **relief**, as soon as tectonics has settled the seam -- measured at about
  six seconds into a Quick build, which is the first moment there is a world
  to look at at all.
* **biomes**, once the climate and the rivers have decided what grows where.
  It is the same map wearing the answer, and it is the stage where a world
  stops looking like terrain and starts looking like somewhere.

Both are drawn by `world.preview`'s fast ramp, the same renderer the seed
previews already use, so this adds a fraction of a second rather than a stage.
A frame that cannot be drawn is skipped in silence: a decorative picture must
never be able to fail a build.
"""

from __future__ import annotations

import os
from typing import Any, Callable, Dict, Optional

import numpy as np


#: Where frames are written inside the world folder. The directory is already
#: used for seed thumbnails, and is not part of the saved scientific record.
PREVIEW_DIRNAME = "previews"

#: Stage -> the file it writes and what to call it while it is on screen.
FRAMES: Dict[str, Dict[str, str]] = {
    "relief": {
        "file": "live-relief.png",
        "label": "Land and relief",
        "note": "The plates have settled. Climate, rivers and life come next.",
    },
    "biomes": {
        "file": "live-biomes.png",
        "label": "Climate and biomes",
        "note": "Rainfall and temperature have decided what grows where.",
    },
}


def _write(world_dir: str, name: str, image) -> Optional[str]:
    directory = os.path.join(world_dir, PREVIEW_DIRNAME)
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, name)
    # Written through a temporary name so a poller that arrives mid-write
    # never reads a half-drawn PNG and decides the build produced a broken
    # image.
    temporary = f"{path}.tmp"
    image.save(temporary, format="PNG", optimize=False)
    os.replace(temporary, path)
    return f"{PREVIEW_DIRNAME}/{name}"


def relief_frame(world_dir: str, grid, elevation, land) -> Optional[str]:
    """Draw the world as tectonics left it."""
    from .preview import render_fast_relief
    return _write(world_dir, FRAMES["relief"]["file"],
                  render_fast_relief(grid, elevation, land))


def biome_frame(world_dir: str, biome_id, land) -> Optional[str]:
    """Draw the classified world, sea kept flat so the land reads."""
    from PIL import Image
    from .biomes import BIOME_COLORS

    ids = np.asarray(biome_id)
    rgb = BIOME_COLORS[np.clip(ids, 0, len(BIOME_COLORS) - 1)]
    rgb = np.asarray(rgb, dtype=np.uint8).copy()
    # One flat ocean rather than whatever the classifier assigned to water:
    # this frame exists to show the land's answer, not to be scientific.
    sea = ~np.asarray(land, dtype=bool)
    rgb[sea] = (24, 44, 66)
    return _write(world_dir, FRAMES["biomes"]["file"], Image.fromarray(rgb))


def emitter(world_dir: str,
            callback: Optional[Callable[[Dict[str, Any]], None]],
            ) -> Callable[..., None]:
    """Return ``emit(stage, **fields)``, or a no-op when nobody is watching.

    The command line passes no callback, so a scripted build pays nothing at
    all. Every failure here is swallowed on purpose: a world must not be lost
    because a preview could not be drawn.
    """
    if callback is None:
        return lambda *_args, **_kwargs: None

    def emit(stage: str, **fields: Any) -> None:
        frame = FRAMES.get(stage)
        if frame is None:
            return
        try:
            if stage == "relief":
                path = relief_frame(world_dir, fields["grid"],
                                    fields["elevation"], fields["land"])
            else:
                path = biome_frame(world_dir, fields["biome_id"],
                                   fields["land"])
            if not path:
                return
            callback({"stage": stage, "file": path,
                      "label": frame["label"], "note": frame["note"]})
        except Exception:
            # Including MemoryError: a machine too tight to draw a thumbnail
            # still has a world to finish.
            return

    return emit
