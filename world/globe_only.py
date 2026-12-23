"""What an export that needs a globe says of a world that is not one.

A projection, paper globe gores and the polyhedral sheet all unroll a globe.
A disc is simulated on one that nobody sees (world/disc_worlds.py), so drawing
it would show another world, not the disc; a flat world, a ringworld and a
torus have none at all.
"""
from __future__ import annotations

from typing import Optional

from .ui_text import Text

#: The routes that unroll a globe, as the flat worlds' table names them.
ROUTES = frozenset({"export/mercator", "export/projection", "export/polyhedral",
                    "export/globe-gores", "export/globe-gores/plan"})


def disc_refusal() -> Text:
    return Text("A disc is flat, so it has no globe to unroll. Its Large map holds the whole disc and its Edge.")


def sheet_refusal() -> Text:
    return Text("This world is a flat surface, so it has no globe to unroll. "
                "Its Large map and its heightmap hold the whole surface.")


def refusal(world_dir: str) -> Optional[Text]:
    """Why this world cannot be unrolled as a globe, or None for a globe."""
    from .disc_worlds import disc_of
    from .grid_for import world_config
    if disc_of(world_dir) is not None:
        return disc_refusal()
    if (world_config(world_dir) or {}).get("world_shape") == "flat":
        return sheet_refusal()
    return None
