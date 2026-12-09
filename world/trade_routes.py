"""World-scale trade routes drawn by the author and kept in trade canon."""
import re

from . import annotations
from .ui_text import Text

MAX_ROUTES = 200
_ID = re.compile(r"trade_[a-z0-9-]{1,64}")


def clean_routes(rows):
    if not isinstance(rows, list) or len(rows) > MAX_ROUTES:
        raise ValueError(Text("A world can hold up to {count} drawn trade routes.", count=MAX_ROUTES))
    routes = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or not _ID.fullmatch(str(row.get("id") or "")) or row["id"] in seen:
            raise ValueError(Text("Each trade route needs a unique identifier."))
        title = annotations.text(row.get("title"), 120)
        if not title:
            raise ValueError(Text("Name the trade route."))
        raw = row.get("coordinates")
        if not isinstance(raw, list) or not 2 <= len(raw) <= annotations.MAX_VERTICES:
            raise ValueError(Text("A trade route needs between 2 and {count} points.", count=annotations.MAX_VERTICES))
        points = [annotations.vertex(point) for point in raw]
        if any(point is None for point in points) or all(point == points[0] for point in points):
            raise ValueError(Text("Choose at least two distinct map points for the route."))
        seen.add(row["id"])
        routes.append({"id": row["id"], "title": title, "coordinates": points,
                       "notes": annotations.text(row.get("notes"), 1200)})
    return routes
