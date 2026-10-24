"""One settlement's distance to the sea and its harbour, as every view says it.

A settlement carries two coast numbers in the saved summary
(world/civilization.py). ``coast_distance_km`` runs between cell centres,
the town's to the nearest sea cell's: the ports, the sea lanes and the
harbour field read it, and on a coarse grid it is a whole cell even for a
town whose cell touches the sea. ``shore_distance_km`` runs from the town's
centre to the sea's edge, and is 0 on a cell that touches the sea: that is
how far the town is from the sea, as far as the world map can tell.

Find places, the dossier, Travel and Settlement Studio used to say these
differently, so one town was "106.5 km from the sea" in one view and "on
the coast" in the next. This is the one reading they all state, with its
basis: the world map's cells. A town plan reads the coastline more finely
than the cells and may place the shore a few dozen kilometres off; that is
the same coast seen closer, not another one.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Mapping, Optional


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def cell_km(height: Any, radius_km: Any) -> Optional[float]:
    """How far apart the world map's cells are, north to south."""
    rows, radius = _number(height), _number(radius_km)
    if not rows or not radius or rows <= 0 or radius <= 0:
        return None
    return math.pi * radius / rows


def coast_reading(site: Mapping[str, Any], cell: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """The settlement's distance to the sea and whether it is a port.

    ``None`` when the summary never measured the shore. ``text`` is the
    short reading ("on the coast"), ``summary`` it with the harbour, ``basis``
    what it was read on.
    """
    if not isinstance(site, Mapping):
        return None
    shore = _number(site.get("shore_distance_km"))
    if shore is None:
        return None
    shore = max(0.0, shore)
    on_coast = shore <= 0.0
    port = bool(site.get("port"))
    across = round(cell) if cell else None
    text = "on the coast" if on_coast else f"{shore:,.0f} km"
    basis = (f"read on the world map, whose cells are about {across:,} km across"
             if across else "read on the world map's cells")
    if on_coast:
        basis += "; the sea touches the town's cell, and the map places the shore no more finely"
    return {
        "distance_km": round(shore, 1),
        "on_coast": on_coast,
        "port": port,
        "cell_km": across,
        "text": text,
        "summary": (f"{text if on_coast else text + ' from the sea'}, "
                    f"{'a port' if port else 'not a port'}"),
        "basis": basis,
    }
