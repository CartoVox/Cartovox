"""A region world's region as a campaign table (docs/region-worlds.md, R5).

A campaign on a region world can take the region map as its table: the
region's sheet (world/region_sheet.py), its roads, places and divisions
drawn on it, laid out as a scene the tabletop opens (world/tabletop.py),
with a hex or square grid of about 1, 3, 6 or 12 miles a cell and the ruler
in miles or kilometres at the region's true scale:

* the sheet is the region's width in whole cells, each as near the size
  asked as whole cells allow and saying its true size, the region drawn from
  its north-west corner, so the grid starts at the region's corner and no
  paper shows past its east edge;
* the campaign's party, regiments and fleets that stand inside the region
  go on the table where they stand. A token moved on the table stays where
  it was put: opening the table again moves it only when the campaign has
  moved it since (stationed elsewhere, a journey). The campaign remembers
  where each stood when it was last seated (``seated``) to tell. This is
  how the planet's tabletop treats a campaign token too: the table holds
  its own copy and nothing on the table is written back to the campaign;
* the campaign remembers its table (``region_table``), and opens the same
  scene again while the table's settings are the same.

The world is not changed; the table is a scene in the scene library, linked
to the world.
"""

from __future__ import annotations

import base64
import io
import math
import re
from fractions import Fraction
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .ui_text import Text

GRIDS = ("hex", "square")
CELL_MILES = (1, 3, 6, 12)
UNITS = ("mi", "km")
MILE_KM = 1.609344
#: The tabletop's limits on a sheet's columns (world/map_scene.py).
MIN_COLUMNS = 2
#: The sheet's picture: the region at this size, the paper beyond it.
SHEET_PIXELS = 2048
PAPER = (232, 224, 204)
#: Campaign token kinds as the tabletop knows them.
TOKEN_KIND = {"party": "party", "army": "npc", "fleet": "npc", "unit": "npc", "marker": "marker"}


def clean_settings(value: Mapping[str, Any]) -> Dict[str, Any]:
    """A table's view, grid, cell size in miles and ruler unit."""
    from .region_sheet import PLAYER_VIEWS
    view = str(value.get("view") or "natural_colour")
    grid = str(value.get("grid") or "hex")
    unit = str(value.get("unit") or "mi")
    try:
        cell = int(value.get("cell_miles") or 3)
    except (TypeError, ValueError):
        cell = 0
    if view not in PLAYER_VIEWS:
        raise ValueError(Text("Choose natural colour, relief, biomes or vegetation for the table"))
    if grid not in GRIDS:
        raise ValueError(Text("Choose a hex or square grid"))
    if cell not in CELL_MILES:
        raise ValueError(Text("Choose a grid of 1, 3, 6 or 12 miles"))
    if unit not in UNITS:
        raise ValueError(Text("Measure in miles or kilometres"))
    return {"view": view, "grid": grid, "cell_miles": cell, "unit": unit}


def _canvas(width_units: float, height_units: float) -> Tuple[int, int]:
    """The sheet's proportions ``(a, b)``: whole parts up to 99, between 1:2
    and 2:1 (world/map_scene.py), as wide as the region's width in cells and
    at least as tall as the region."""
    target = width_units / max(height_units, 1e-9)
    best = None
    for b in range(1, 100):
        a = int(math.floor(target * b + 1e-9))
        if not 1 <= a <= 99 or not 0.5 <= a / b <= 2.0:
            continue
        if best is None or a / b > best[0] / best[1]:
            best = (a, b)
    if best is None:
        best = (1, 2) if target < 0.5 else (2, 1)
    ratio = Fraction(*best)
    return ratio.numerator, ratio.denominator


def plan(size: Mapping[str, Any], settings: Mapping[str, Any]) -> Dict[str, Any]:
    """The sheet's grid for a region of ``size`` (its ``width_km`` and
    ``height_km``): its columns, cell size in the ruler's unit, proportions
    and the share of it the region covers."""
    settings = clean_settings(settings)
    per = 1.0 if settings["unit"] == "km" else 1.0 / MILE_KM
    region_w = float(size["width_km"]) * per
    region_h = float(size["height_km"]) * per
    asked = settings["cell_miles"] * (MILE_KM if settings["unit"] == "km" else 1.0)
    # Whole cells across the region, each as near the size asked as that
    # allows: the region fills the sheet's width, with no paper strip past
    # its east edge (a 3-mile grid on a 50-mile region is 17 cells of 2.94).
    columns = max(1, int(round(region_w / asked)))
    # The tabletop's cells are at least one unit across.
    columns = min(columns, max(1, int(math.floor(region_w + 1e-9))))
    from .map_scene import MAX_COLUMNS
    if columns > MAX_COLUMNS:
        raise ValueError(Text("A {miles}-mile grid is too fine for a region this wide: it would need "
                              "{columns} columns, and a table holds {limit}",
                              miles=settings["cell_miles"], columns=columns, limit=MAX_COLUMNS))
    columns = max(MIN_COLUMNS, columns)
    cell = round(region_w / columns, 2)
    sheet_w = columns * cell
    # The region's own shape: its whole cells may round its width a little.
    a, b = _canvas(region_w, region_h)
    sheet_h = sheet_w * b / a
    return {**settings, "columns": columns, "cell_size": cell, "canvas": f"{a}:{b}",
            "parts": [a, b], "sheet_units": [round(sheet_w, 4), round(sheet_h, 4)],
            "region_units": [round(region_w, 4), round(region_h, 4)],
            "region_share": [round(region_w / sheet_w, 6), round(min(1.0, region_h / sheet_h), 6)]}


def offered(size: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Each grid size, and why one is not offered for this region."""
    out = []
    for cell in CELL_MILES:
        try:
            row = plan(size, {"cell_miles": cell})
            out.append({"cell_miles": cell, "columns": row["columns"], "available": True})
        except ValueError as exc:
            out.append({"cell_miles": cell, "available": False, "reason": str(exc)})
    return out


def sheet_picture(world_dir: str, table: Mapping[str, Any], name: str) -> Dict[str, Any]:
    """The table's picture: the region's sheet from the north-west corner,
    paper to the sheet's edge, as a tabletop reference filling the sheet."""
    from PIL import Image
    from .map_reference import DEFAULT, clean
    from .region_sheet import render
    body = render(world_dir, table["view"], SHEET_PIXELS, marks=True)
    with Image.open(io.BytesIO(body)) as source:
        region = source.convert("RGB")
    a, b = table["parts"]
    share_w, share_h = table["region_share"]
    # The sheet in pixels, exactly a:b; the region's picture drawn to its
    # share of the width (the whole of it) and of the height, so no paper
    # shows past its east edge however the pixels round.
    width = max(a, int(math.ceil(region.width / max(share_w, 1e-9) / a)) * a)
    height = width // a * b
    across = min(width, max(1, int(round(width * share_w))))
    down = min(height, max(1, int(round(height * share_h))))
    if (across, down) != region.size:
        region = region.resize((across, down), Image.LANCZOS)
    sheet = Image.new("RGB", (width, height), PAPER)
    sheet.paste(region, (0, 0))
    # A palette keeps a large sheet inside the scene's 8 MiB picture.
    sheet = sheet.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    buffer = io.BytesIO()
    sheet.save(buffer, format="PNG", optimize=True)
    data = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
    return clean({**DEFAULT, "name": name[:120], "data": data, "width": width, "height": height,
                  "source_format": "png", "opacity": 1, "export": True, "locked": True,
                  "width_percent": 100})


def token_positions(world_dir: str, campaign: Mapping[str, Any], table: Mapping[str, Any]
                    ) -> List[Dict[str, Any]]:
    """The campaign's tokens that stand inside the region, as tabletop
    tokens at their places on the sheet (x and y in percent)."""
    import numpy as np
    from .region_views import _plan
    from .region_worlds import home
    record = home(world_dir)
    plan_, _built = _plan(world_dir, str(record["region"]), str(record["level"]))
    frame = plan_["steps"][-1].frame
    share_w, share_h_full = table["region_share"]
    a, b = table["parts"]
    sheet_w, sheet_h = table["sheet_units"]
    region_w, region_h = table["region_units"]
    out = []
    for token in campaign.get("tokens") or []:
        x, y = frame.forward_km(np.array([float(token["lat"])]), np.array([float(token["lon"])]))
        x, y = float(x[0]), float(y[0])
        if not (math.isfinite(x) and math.isfinite(y)):
            continue
        fx = (x - frame.x_min_km) / (frame.w * frame.cell_km)
        fy = (frame.y_max_km - y) / (frame.h * frame.cell_km)
        if not (0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0):
            continue
        ident = re.sub(r"[^A-Za-z0-9_-]", "", "cv" + str(token["id"]))[:80]
        out.append({
            "id": ident, "name": str(token["name"])[:80], "label": str(token["name"])[:80],
            "kind": TOKEN_KIND.get(token.get("kind"), "npc"),
            "color": token.get("colour") if re.fullmatch(r"#[0-9a-fA-F]{6}", str(token.get("colour")))
            else "#ae7857",
            "x": round(100.0 * fx * region_w / sheet_w, 4),
            "y": round(100.0 * fy * region_h / sheet_h, 4),
            "size": 1, "visible": bool(token.get("player_visible", True)), "vision": 0,
            "source": f"campaign:{token['id']}"[:240],
            # Where the campaign has it, to tell a campaign move from a
            # table move (:func:`_seat_tokens`); not saved on the table.
            "campaign_at": seated_at(token),
        })
    return out


def seated_at(token: Mapping[str, Any]) -> List[float]:
    """A campaign token's place as the table remembers seating it."""
    return [round(float(token["lat"]), 6), round(float(token["lon"]), 6)]


def _scene_exists(scene_id: Optional[str]) -> bool:
    from . import scene_projects as scenes
    if not scene_id:
        return False
    try:
        scenes.metadata(scenes.resolve(scene_id))
    except (OSError, ValueError, KeyError):
        return False
    return True


def _seat_tokens(scene_id: str, tokens: List[Dict[str, Any]],
                 seated: Mapping[str, Any]) -> Dict[str, List[float]]:
    """Put the campaign's tokens on the table where the campaign has them,
    except those it has not moved since they were last seated (``seated``,
    by table token id): a move made on the table, or a token taken off it,
    is the table's own and is kept. Returns where each was seated."""
    from . import tabletop
    kept: Dict[str, List[float]] = {}
    for row in tokens:
        at = row.pop("campaign_at")
        kept[row["id"]] = at
        if seated.get(row["id"]) == at:
            continue
        view = tabletop.read(scene_id)
        existing = next((t for t in view["state"]["tokens"] if t["id"] == row["id"]), None)
        if existing is None and len(view["state"]["tokens"]) >= tabletop.MAX_TOKENS:
            kept.pop(row["id"])
            continue
        token = {**existing, **row} if existing else row
        tabletop.save(scene_id, {"revision": view["revision"], "map_revision": view["map_revision"],
                                 "document": view["document"], "floor": view["floor"],
                                 "action": "token", "token": token})
    return kept


def open_table(world_dir: str, world_id: str, campaign_id: str,
               settings: Mapping[str, Any]) -> Dict[str, Any]:
    """The campaign's region table: the scene it opens on the tabletop,
    made when there is none with these settings."""
    from . import scene_projects as scenes
    from .campaign import _find, load_campaigns, update_campaigns
    from .region_maps import read_spec
    from .region_sheet import describe
    info = describe(world_dir)
    table = plan(info, settings)
    data = load_campaigns(world_dir)
    campaign = _find(data, campaign_id or data.get("active_id") or "")
    held = campaign.get("region_table") or {}
    keys = ("view", "grid", "cell_miles", "unit")
    same = (held.get("region") == info["region"] and held.get("level") == info["level"]
            and all(held.get(k) == table[k] for k in keys))
    scene_id = held.get("scene") if same and _scene_exists(held.get("scene")) else None
    created = False
    if scene_id is None:
        region_name = str(info.get("name") or read_spec(world_dir, info["region"]).get("name")
                          or "Region")
        name = f"{region_name} · {campaign['name']}"[:80]
        reference = sheet_picture(world_dir, table, name)
        item = scenes.create(name, table["canvas"], link={"world_id": world_id},
                             table={"reference": reference,
                                    "scene": {"grid": table["grid"], "columns": table["columns"],
                                              "cell_size": table["cell_size"],
                                              "unit": table["unit"], "opacity": 0.35,
                                              "color": "#3b3026"}})
        scene_id = item["id"]
        created = True
    # A new table seats every token; the same table keeps its own moves.
    before = {} if created else (held.get("seated") or {})
    seated = _seat_tokens(scene_id, token_positions(world_dir, campaign, table), before)
    saved = {"scene": scene_id, "region": info["region"], "level": info["level"],
             **{k: table[k] for k in keys}, "seated": seated}
    update_campaigns(world_dir, {"action": "update", "campaign_id": campaign["id"],
                                 "updates": {"region_table": saved}})
    return {"scene": scene_id, "created": created, "table": table, "region_table": saved}
