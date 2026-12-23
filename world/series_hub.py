"""Series hub: worlds that share a setting (cross-world collections, transit diagrams,
cross-world [[World::Place]] links, and shared calendar anchors).

Stored in ``<data_root>/series/series.json`` (never inside any single world) so a
series links 2+ worlds the author owns and any world may belong to several series.
"""
from __future__ import annotations

import html
import io
import math
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .glyph_fallback import ScriptDraw
from .manifest import atomic_write_json, read_json
from .paths import data_root
from .ui_text import Text

DIRNAME = "series"
FILENAME = "series.json"
SCHEMA_VERSION = 1

MAX_SERIES = 80
MAX_WORLDS_PER_SERIES = 48
MAX_ROUTES = 160
MAX_ANCHORS = 80
MAX_NAME = 100
MAX_DESCRIPTION = 1000

DIAGRAM_STYLES: Tuple[Tuple[str, str], ...] = (
    ("star_sector", "Star sector"),
    ("planar_transit", "Planar transit"),
    ("sea_routes", "Sea routes"),
)
STYLE_IDS = frozenset(k for k, _ in DIAGRAM_STYLES)
SERIES_ID_RE = re.compile(r"^ser_[0-9a-f]{12}$")
_LOCK = threading.RLock()


def _root(base: Optional[str] = None) -> Path:
    return Path(os.path.realpath(str(base or data_root()))) / DIRNAME


def _store_path(base: Optional[str] = None) -> Path:
    return _root(base) / FILENAME


def _worlds_root(base: Optional[str] = None, worlds_dir: Optional[str] = None) -> Path:
    if worlds_dir:
        return Path(os.path.realpath(str(worlds_dir)))
    if base:
        cand = Path(os.path.realpath(str(base))) / "worlds"
        if cand.is_dir():
            return cand
    from .manager import worlds_dir as default_worlds_dir
    return Path(os.path.realpath(str(default_worlds_dir())))


def _clean(value: Any, limit: int = MAX_NAME, fallback: str = "") -> str:
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return (text or fallback)[:limit]


def _world_meta(wdir: Path) -> Dict[str, Any]:
    wid = wdir.name
    manifest = read_json(str(wdir / "world.json"), {}) or {}
    cfg = read_json(str(wdir / "world_config.json"), {}) or {}
    name = _clean(manifest.get("name") or cfg.get("name") or wid, MAX_NAME, wid)
    pclass = _clean(cfg.get("planet_class") or manifest.get("planet_class") or "", 60)
    # In the days its calendar counts (world/calendar.py ``counted_calendar``).
    from .calendar import counted_per_turn
    day_hours = float(cfg.get("day_length_hours") or 24.0)
    per_turn = counted_per_turn(day_hours)
    year_days = float(cfg.get("year_length_days") or 365.0) * per_turn
    day_hours /= per_turn
    if year_days <= 0:
        year_days = 365.0
    if day_hours <= 0:
        day_hours = 24.0
    return {
        "id": wid,
        "name": name,
        "planet_class": pclass,
        "year_days": year_days,
        "day_hours": day_hours,
        "exists": wdir.is_dir(),
        "path": str(wdir),
    }


def _available_worlds(base: Optional[str] = None, worlds_dir: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    root = _worlds_root(base, worlds_dir)
    out: Dict[str, Dict[str, Any]] = {}
    if not root.is_dir():
        return out
    for entry in sorted(root.iterdir(), key=lambda p: p.name.casefold()):
        if entry.name.startswith((".", "_")) or not entry.is_dir():
            continue
        if not ((entry / "world.json").is_file() or (entry / "world_config.json").is_file()):
            continue
        out[entry.name] = _world_meta(entry)
    return out


def _default_positions(world_ids: Sequence[str]) -> Dict[str, List[float]]:
    n = len(world_ids)
    if n == 0:
        return {}
    if n == 1:
        return {world_ids[0]: [500.0, 300.0]}
    cx, cy = 500.0, 300.0
    rx, ry = 310.0, 185.0
    pos: Dict[str, List[float]] = {}
    for idx, wid in enumerate(world_ids):
        angle = -math.pi / 2.0 + (2.0 * math.pi * idx) / n
        pos[wid] = [round(cx + rx * math.cos(angle), 1), round(cy + ry * math.sin(angle), 1)]
    return pos


def _load_store(base: Optional[str] = None) -> Dict[str, Any]:
    raw = read_json(str(_store_path(base)), None)
    if not isinstance(raw, Mapping) or not isinstance(raw.get("series"), list):
        return {"schema_version": SCHEMA_VERSION, "series": []}
    rows: List[Dict[str, Any]] = []
    seen = set()
    for item in raw["series"][:MAX_SERIES]:
        if not isinstance(item, Mapping):
            continue
        sid = str(item.get("id") or "").strip()
        if not SERIES_ID_RE.match(sid) or sid in seen:
            continue
        seen.add(sid)
        world_ids = []
        for w in item.get("worlds") or ():
            ws = str(w or "").strip()
            if ws and ws not in world_ids and "/" not in ws and "\\" not in ws and ws not in (".", ".."):
                world_ids.append(ws)
        world_ids = world_ids[:MAX_WORLDS_PER_SERIES]
        style = str(item.get("style") or "star_sector").strip().lower()
        if style not in STYLE_IDS:
            style = "star_sector"
        positions = _default_positions(world_ids)
        raw_pos = item.get("positions")
        if isinstance(raw_pos, Mapping):
            for wid in world_ids:
                pt = raw_pos.get(wid)
                if isinstance(pt, (list, tuple)) and len(pt) == 2:
                    try:
                        x, y = float(pt[0]), float(pt[1])
                        if math.isfinite(x) and math.isfinite(y):
                            positions[wid] = [round(max(60.0, min(940.0, x)), 1), round(max(60.0, min(540.0, y)), 1)]
                    except (TypeError, ValueError):
                        pass
        routes: List[Dict[str, Any]] = []
        for r_idx, rt in enumerate((item.get("routes") or ())[:MAX_ROUTES], 1):
            if not isinstance(rt, Mapping):
                continue
            a = str(rt.get("from_world") or "").strip()
            b = str(rt.get("to_world") or "").strip()
            if a and b and a != b:
                routes.append({
                    "id": _clean(rt.get("id"), 48, f"rt_{r_idx}"),
                    "from_world": a,
                    "to_world": b,
                    "name": _clean(rt.get("name"), 80, "Transit"),
                    "travel_time": _clean(rt.get("travel_time"), 60, ""),
                })
        anchors: List[Dict[str, Any]] = []
        for a_idx, anc in enumerate((item.get("anchors") or ())[:MAX_ANCHORS], 1):
            if not isinstance(anc, Mapping):
                continue
            wa = str(anc.get("world_a") or "").strip()
            wb = str(anc.get("world_b") or "").strip()
            if not wa or not wb or wa == wb:
                continue
            try:
                ya, da = int(anc.get("year_a", 1)), int(anc.get("day_a", 1))
                yb, db = int(anc.get("year_b", 1)), int(anc.get("day_b", 1))
            except (TypeError, ValueError):
                continue
            anchors.append({
                "id": _clean(anc.get("id"), 48, f"anc_{a_idx}"),
                "label": _clean(anc.get("label"), 80, "Shared epoch"),
                "world_a": wa, "year_a": ya, "day_a": max(1, da),
                "world_b": wb, "year_b": yb, "day_b": max(1, db),
            })
        rows.append({
            "id": sid,
            "name": _clean(item.get("name"), MAX_NAME, "Untitled series"),
            "description": _clean(item.get("description"), MAX_DESCRIPTION),
            "style": style,
            "worlds": world_ids,
            "positions": positions,
            "routes": routes,
            "anchors": anchors,
            "updated_at": int(item.get("updated_at") or 0),
        })
    return {"schema_version": SCHEMA_VERSION, "series": rows}


def _save_store(store: Dict[str, Any], base: Optional[str] = None) -> None:
    root = _root(base)
    root.mkdir(parents=True, exist_ok=True)
    atomic_write_json(str(_store_path(base)), store)


def _find(store: Dict[str, Any], series_id: Any) -> Dict[str, Any]:
    sid = str(series_id or "").strip()
    for row in store["series"]:
        if row["id"] == sid:
            return row
    raise FileNotFoundError(Text("Series not found."))


def _hydrate(row: Mapping[str, Any], worlds_map: Mapping[str, Mapping[str, Any]]) -> Dict[str, Any]:
    cards = []
    for wid in row["worlds"]:
        info = worlds_map.get(wid)
        if info:
            cards.append({
                "id": info["id"],
                "name": info["name"],
                "planet_class": info["planet_class"],
                "exists": True,
                "thumbnail_url": f"/api/worlds/{info['id']}/thumbnail",
            })
        else:
            cards.append({"id": wid, "name": wid, "planet_class": "", "exists": False, "thumbnail_url": ""})
    return {**row, "world_cards": cards}


def listing(*, base: Optional[str] = None, worlds_dir: Optional[str] = None) -> Dict[str, Any]:
    """Return every series hydrated with world cards, plus available library worlds."""
    with _LOCK:
        store = _load_store(base)
    worlds_map = _available_worlds(base, worlds_dir)
    return {
        "schema_version": SCHEMA_VERSION,
        "styles": [{"id": k, "label": lbl} for k, lbl in DIAGRAM_STYLES],
        "series": [_hydrate(row, worlds_map) for row in store["series"]],
        "available_worlds": [
            {"id": w["id"], "name": w["name"], "planet_class": w["planet_class"]}
            for w in worlds_map.values()
        ],
    }


def create_series(name: Any, *, description: Any = "", style: Any = "star_sector",
                  worlds: Sequence[Any] = (), base: Optional[str] = None,
                  worlds_dir: Optional[str] = None) -> Dict[str, Any]:
    title = _clean(name, MAX_NAME)
    if not title:
        raise ValueError(Text("Give the series a name."))
    style_key = str(style or "star_sector").strip().lower()
    if style_key not in STYLE_IDS:
        style_key = "star_sector"
    wids: List[str] = []
    for w in worlds or ():
        ws = str(w or "").strip()
        if ws and ws not in wids and "/" not in ws and "\\" not in ws:
            wids.append(ws)
    with _LOCK:
        store = _load_store(base)
        if len(store["series"]) >= MAX_SERIES:
            raise ValueError(Text("At most {limit} series can be saved.", limit=MAX_SERIES))
        sid = "ser_" + secrets.token_hex(6)
        row = {
            "id": sid,
            "name": title,
            "description": _clean(description, MAX_DESCRIPTION),
            "style": style_key,
            "worlds": wids[:MAX_WORLDS_PER_SERIES],
            "positions": _default_positions(wids[:MAX_WORLDS_PER_SERIES]),
            "routes": [],
            "anchors": [],
            "updated_at": int(time.time()),
        }
        store["series"].append(row)
        _save_store(store, base)
    out = listing(base=base, worlds_dir=worlds_dir)
    out["active_id"] = sid
    return out


def rename_series(series_id: Any, name: Any, *, description: Any = None,
                  style: Any = None, base: Optional[str] = None,
                  worlds_dir: Optional[str] = None) -> Dict[str, Any]:
    title = _clean(name, MAX_NAME)
    if not title:
        raise ValueError(Text("Give the series a name."))
    with _LOCK:
        store = _load_store(base)
        row = _find(store, series_id)
        row["name"] = title
        if description is not None:
            row["description"] = _clean(description, MAX_DESCRIPTION)
        if style is not None:
            st = str(style or "").strip().lower()
            if st in STYLE_IDS:
                row["style"] = st
        row["updated_at"] = int(time.time())
        _save_store(store, base)
    return listing(base=base, worlds_dir=worlds_dir)


def add_world(series_id: Any, world_id: Any, *, base: Optional[str] = None,
              worlds_dir: Optional[str] = None) -> Dict[str, Any]:
    wid = str(world_id or "").strip()
    if not wid or "/" in wid or "\\" in wid or wid in (".", ".."):
        raise ValueError(Text("Choose a valid world."))
    with _LOCK:
        store = _load_store(base)
        row = _find(store, series_id)
        if wid not in row["worlds"]:
            if len(row["worlds"]) >= MAX_WORLDS_PER_SERIES:
                raise ValueError(Text("A series can hold at most {limit} worlds.", limit=MAX_WORLDS_PER_SERIES))
            row["worlds"].append(wid)
            defaults = _default_positions(row["worlds"])
            row["positions"].setdefault(wid, defaults[wid])
            row["updated_at"] = int(time.time())
            _save_store(store, base)
    return listing(base=base, worlds_dir=worlds_dir)


def remove_world(series_id: Any, world_id: Any, *, base: Optional[str] = None,
                 worlds_dir: Optional[str] = None) -> Dict[str, Any]:
    wid = str(world_id or "").strip()
    with _LOCK:
        store = _load_store(base)
        row = _find(store, series_id)
        row["worlds"] = [w for w in row["worlds"] if w != wid]
        row["positions"].pop(wid, None)
        row["routes"] = [r for r in row["routes"] if r["from_world"] != wid and r["to_world"] != wid]
        row["anchors"] = [a for a in row["anchors"] if a["world_a"] != wid and a["world_b"] != wid]
        row["updated_at"] = int(time.time())
        _save_store(store, base)
    return listing(base=base, worlds_dir=worlds_dir)


def delete_series(series_id: Any, *, base: Optional[str] = None,
                  worlds_dir: Optional[str] = None) -> Dict[str, Any]:
    with _LOCK:
        store = _load_store(base)
        _find(store, series_id)
        store["series"] = [r for r in store["series"] if r["id"] != str(series_id)]
        _save_store(store, base)
    return listing(base=base, worlds_dir=worlds_dir)


def save_diagram(series_id: Any, *, style: Any = None, positions: Any = None,
                 routes: Any = None, base: Optional[str] = None,
                 worlds_dir: Optional[str] = None) -> Dict[str, Any]:
    with _LOCK:
        store = _load_store(base)
        row = _find(store, series_id)
        if style is not None:
            st = str(style or "").strip().lower()
            if st not in STYLE_IDS:
                raise ValueError(Text("Choose Star sector, Planar transit or Sea routes."))
            row["style"] = st
        if isinstance(positions, Mapping):
            for wid, pt in positions.items():
                if wid in row["worlds"] and isinstance(pt, (list, tuple)) and len(pt) == 2:
                    x, y = float(pt[0]), float(pt[1])
                    if math.isfinite(x) and math.isfinite(y):
                        row["positions"][wid] = [round(max(60.0, min(940.0, x)), 1), round(max(60.0, min(540.0, y)), 1)]
        if isinstance(routes, list):
            clean_routes = []
            for idx, rt in enumerate(routes[:MAX_ROUTES], 1):
                if not isinstance(rt, Mapping):
                    continue
                a = str(rt.get("from_world") or "").strip()
                b = str(rt.get("to_world") or "").strip()
                if a in row["worlds"] and b in row["worlds"] and a != b:
                    clean_routes.append({
                        "id": _clean(rt.get("id"), 48, f"rt_{idx}"),
                        "from_world": a,
                        "to_world": b,
                        "name": _clean(rt.get("name"), 80, "Transit"),
                        "travel_time": _clean(rt.get("travel_time"), 60, ""),
                    })
            row["routes"] = clean_routes
        row["updated_at"] = int(time.time())
        _save_store(store, base)
    return listing(base=base, worlds_dir=worlds_dir)


def save_anchor(series_id: Any, payload: Mapping[str, Any], *,
                base: Optional[str] = None, worlds_dir: Optional[str] = None) -> Dict[str, Any]:
    wa = str(payload.get("world_a") or "").strip()
    wb = str(payload.get("world_b") or "").strip()
    if not wa or not wb or wa == wb:
        raise ValueError(Text("Choose two different worlds for a calendar anchor."))
    try:
        ya = int(payload.get("year_a", 1))
        da = max(1, int(payload.get("day_a", 1)))
        yb = int(payload.get("year_b", 1))
        db = max(1, int(payload.get("day_b", 1)))
    except (TypeError, ValueError) as exc:
        raise ValueError(Text("Calendar anchor years and days must be whole numbers.")) from exc
    with _LOCK:
        store = _load_store(base)
        row = _find(store, series_id)
        if wa not in row["worlds"] or wb not in row["worlds"]:
            raise ValueError(Text("Both anchored worlds must belong to this series."))
        aid = _clean(payload.get("id"), 48) or ("anc_" + secrets.token_hex(4))
        entry = {
            "id": aid,
            "label": _clean(payload.get("label"), 80, "Shared epoch"),
            "world_a": wa, "year_a": ya, "day_a": da,
            "world_b": wb, "year_b": yb, "day_b": db,
        }
        row["anchors"] = [a for a in row["anchors"] if a["id"] != aid][:MAX_ANCHORS - 1]
        row["anchors"].append(entry)
        row["updated_at"] = int(time.time())
        _save_store(store, base)
    return listing(base=base, worlds_dir=worlds_dir)


def remove_anchor(series_id: Any, anchor_id: Any, *,
                  base: Optional[str] = None, worlds_dir: Optional[str] = None) -> Dict[str, Any]:
    aid = str(anchor_id or "").strip()
    with _LOCK:
        store = _load_store(base)
        row = _find(store, series_id)
        row["anchors"] = [a for a in row["anchors"] if a["id"] != aid]
        row["updated_at"] = int(time.time())
        _save_store(store, base)
    return listing(base=base, worlds_dir=worlds_dir)


# ==========================================================================
# Node-and-route transit diagram (SVG & PDF)
# ==========================================================================

_STYLE_PALETTES: Dict[str, Dict[str, str]] = {
    "star_sector": {
        "bg": "#0b1020", "grid": "#1e2948", "ink": "#e8eefc", "muted": "#92a4c8",
        "node_fill": "#192646", "node_stroke": "#7cc6ff", "route": "#f5c26b", "dash": "6 4",
    },
    "planar_transit": {
        "bg": "#181124", "grid": "#34244d", "ink": "#f3eaff", "muted": "#b8a3d8",
        "node_fill": "#2c1d45", "node_stroke": "#d89cff", "route": "#8fe3cf", "dash": "3 5",
    },
    "sea_routes": {
        "bg": "#f3ead6", "grid": "#d6c6a5", "ink": "#2d2418", "muted": "#6e5c45",
        "node_fill": "#e6d4b3", "node_stroke": "#4b6b84", "route": "#9c3e2b", "dash": "8 4",
    },
}


def diagram_svg(series_id: Any, *, base: Optional[str] = None, worlds_dir: Optional[str] = None) -> str:
    """Render the series node-and-route transit diagram as a standalone SVG."""
    with _LOCK:
        store = _load_store(base)
        row = _find(store, series_id)
    worlds_map = _available_worlds(base, worlds_dir)
    pal = _STYLE_PALETTES.get(row["style"], _STYLE_PALETTES["star_sector"])
    style_label = dict(DIAGRAM_STYLES).get(row["style"], "Star sector")
    pos = row["positions"]

    W, H = 1000, 600
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">',
        f'<rect x="0" y="0" width="{W}" height="{H}" fill="{pal["bg"]}"/>',
    ]

    # Style-specific decorative background geometry
    if row["style"] == "star_sector":
        for gx in range(100, W, 100):
            parts.append(f'<line x1="{gx}" y1="0" x2="{gx}" y2="{H}" stroke="{pal["grid"]}" stroke-width="0.7" opacity="0.6"/>')
        for gy in range(100, H, 100):
            parts.append(f'<line x1="0" y1="{gy}" x2="{W}" y2="{gy}" stroke="{pal["grid"]}" stroke-width="0.7" opacity="0.6"/>')
    elif row["style"] == "planar_transit":
        for rad in (120, 220, 320):
            parts.append(f'<circle cx="500" cy="300" r="{rad}" fill="none" stroke="{pal["grid"]}" stroke-width="1.2" stroke-dasharray="4 6"/>')
    else:
        # Sea routes rhumb lines radiating from compass center
        for deg in range(0, 360, 30):
            a = math.radians(deg)
            parts.append(f'<line x1="500" y1="300" x2="{500 + 600 * math.cos(a):.1f}" y2="{300 + 600 * math.sin(a):.1f}" stroke="{pal["grid"]}" stroke-width="0.8"/>')

    # Title banner
    parts.append(f'<text x="36" y="42" fill="{pal["ink"]}" font-family="Georgia, serif" font-size="24" font-weight="700">{html.escape(row["name"])}</text>')
    parts.append(f'<text x="36" y="64" fill="{pal["muted"]}" font-family="sans-serif" font-size="13">{html.escape(style_label)}</text>')

    # Routes
    for rt in row["routes"]:
        pa = pos.get(rt["from_world"])
        pb = pos.get(rt["to_world"])
        if not pa or not pb:
            continue
        mx, my = (pa[0] + pb[0]) / 2.0, (pa[1] + pb[1]) / 2.0
        dx, dy = pb[0] - pa[0], pb[1] - pa[1]
        dist = max(1.0, math.hypot(dx, dy))
        cx, cy = mx - (dy / dist) * 24.0, my + (dx / dist) * 24.0
        parts.append(
            f'<path d="M{pa[0]:.1f},{pa[1]:.1f} Q{cx:.1f},{cy:.1f} {pb[0]:.1f},{pb[1]:.1f}" '
            f'fill="none" stroke="{pal["route"]}" stroke-width="2.4" stroke-dasharray="{pal["dash"]}"/>'
        )
        label = rt["name"] + (f" ({rt['travel_time']})" if rt.get("travel_time") else "")
        parts.append(
            f'<text x="{cx:.1f}" y="{cy - 6:.1f}" fill="{pal["ink"]}" font-family="sans-serif" '
            f'font-size="12" text-anchor="middle">{html.escape(label)}</text>'
        )

    # World nodes
    for wid in row["worlds"]:
        p = pos.get(wid) or [500.0, 300.0]
        wname = worlds_map.get(wid, {}).get("name") or wid
        parts.append(f'<circle cx="{p[0]:.1f}" cy="{p[1]:.1f}" r="34" fill="{pal["node_fill"]}" stroke="{pal["node_stroke"]}" stroke-width="2.6"/>')
        parts.append(f'<circle cx="{p[0]:.1f}" cy="{p[1]:.1f}" r="42" fill="none" stroke="{pal["node_stroke"]}" stroke-width="0.9" opacity="0.45"/>')
        parts.append(
            f'<text x="{p[0]:.1f}" y="{p[1] + 58:.1f}" fill="{pal["ink"]}" font-family="Georgia, serif" '
            f'font-size="14" font-weight="600" text-anchor="middle">{html.escape(wname)}</text>'
        )

    parts.append("</svg>")
    return "\n".join(parts)


def diagram_pdf(series_id: Any, *, base: Optional[str] = None, worlds_dir: Optional[str] = None) -> bytes:
    """Render the series node-and-route transit diagram as a print-ready PDF."""
    from PIL import Image, ImageDraw, ImageFont

    with _LOCK:
        store = _load_store(base)
        row = _find(store, series_id)
    worlds_map = _available_worlds(base, worlds_dir)
    pal = _STYLE_PALETTES.get(row["style"], _STYLE_PALETTES["star_sector"])

    def rgb(hx: str) -> Tuple[int, int, int]:
        h = hx.lstrip("#")
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))

    scale = 2
    W, H = 1000 * scale, 600 * scale
    img = Image.new("RGB", (W, H), rgb(pal["bg"]))
    draw = ScriptDraw(ImageDraw.Draw(img))
    font_title = ImageFont.load_default()

    # Background grid/rings
    if row["style"] == "planar_transit":
        for rad in (120, 220, 320):
            r = rad * scale
            draw.ellipse([500 * scale - r, 300 * scale - r, 500 * scale + r, 300 * scale + r], outline=rgb(pal["grid"]), width=2)
    else:
        for gx in range(100 * scale, W, 100 * scale):
            draw.line([(gx, 0), (gx, H)], fill=rgb(pal["grid"]), width=1)
        for gy in range(100 * scale, H, 100 * scale):
            draw.line([(0, gy), (W, gy)], fill=rgb(pal["grid"]), width=1)

    draw.text((36 * scale, 28 * scale), row["name"], fill=rgb(pal["ink"]), font=font_title)

    pos = row["positions"]
    for rt in row["routes"]:
        pa = pos.get(rt["from_world"])
        pb = pos.get(rt["to_world"])
        if not pa or not pb:
            continue
        x1, y1 = int(pa[0] * scale), int(pa[1] * scale)
        x2, y2 = int(pb[0] * scale), int(pb[1] * scale)
        draw.line([(x1, y1), (x2, y2)], fill=rgb(pal["route"]), width=4)
        label = rt["name"] + (f" ({rt['travel_time']})" if rt.get("travel_time") else "")
        draw.text(((x1 + x2) // 2, (y1 + y2) // 2 - 14), label, fill=rgb(pal["ink"]), font=font_title, anchor="mm")

    for wid in row["worlds"]:
        p = pos.get(wid) or [500.0, 300.0]
        cx, cy = int(p[0] * scale), int(p[1] * scale)
        r = 34 * scale
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=rgb(pal["node_fill"]), outline=rgb(pal["node_stroke"]), width=5)
        wname = worlds_map.get(wid, {}).get("name") or wid
        draw.text((cx, cy + r + 24), wname, fill=rgb(pal["ink"]), font=font_title, anchor="mm")

    buf = io.BytesIO()
    img.save(buf, format="PDF", resolution=200.0, title=f"{row['name']} — Series Transit Diagram")
    return buf.getvalue()


# ==========================================================================
# Cross-world [[World name::Place]] link resolution
# ==========================================================================

def parse_cross_link(raw_target: Any) -> Optional[Tuple[str, str]]:
    """Split ``World name::Place`` into ``(world_ref, page_ref)``, or None if local."""
    text = str(raw_target or "").strip()
    if "::" not in text:
        return None
    left, right = text.split("::", 1)
    world_ref = left.strip()
    page_ref = right.split("#", 1)[0].strip()
    if not world_ref or not page_ref:
        return None
    return world_ref, page_ref


def series_for_world(world_id: str, *, base: Optional[str] = None) -> List[Dict[str, Any]]:
    wid = str(world_id or "").strip()
    with _LOCK:
        store = _load_store(base)
    return [row for row in store["series"] if wid in row["worlds"]]


def resolve_cross_link(source_world_dir: str, raw_target: str, *,
                       base: Optional[str] = None, worlds_dir: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Resolve ``[[World name::Place]]`` across worlds sharing a Series with ``source_world_dir``.

    Returns None when ``raw_target`` is not a cross-world link. Otherwise returns
    ``{"resolved": True, ...}`` with read-only dossier content, or
    ``{"resolved": False, "reason": ...}`` when broken.
    """
    parsed = parse_cross_link(raw_target)
    if parsed is None:
        return None
    world_ref, page_ref = parsed
    src_id = os.path.basename(os.path.realpath(source_world_dir))
    shared = series_for_world(src_id, base=base)
    if not shared:
        return {
            "resolved": False,
            "world_ref": world_ref,
            "page_ref": page_ref,
            "reason": f"This world does not belong to a series containing {world_ref}.",
        }

    # Collect peer worlds from every series containing the source world.
    worlds_map = _available_worlds(base, worlds_dir)
    wanted_fold = world_ref.casefold()
    matched_peer: Optional[Tuple[Dict[str, Any], Dict[str, Any]]] = None
    for ser in shared:
        for wid in ser["worlds"]:
            if wid == src_id:
                continue
            info = worlds_map.get(wid)
            if not info:
                continue
            if wid.casefold() == wanted_fold or info["name"].casefold() == wanted_fold:
                matched_peer = (ser, info)
                break
        if matched_peer:
            break

    if matched_peer is None:
        return {
            "resolved": False,
            "world_ref": world_ref,
            "page_ref": page_ref,
            "reason": f"No world named “{world_ref}” is linked in this world’s series.",
        }

    ser, peer = matched_peer
    peer_dir = peer["path"]
    want_page = page_ref.removesuffix(".md").casefold()

    # 1. Check codex Markdown pages (characters, lore, chapters) via list_link_targets
    from .manuscript.links import list_link_targets
    targets = list_link_targets(peer_dir).get("targets") or []
    for row in targets:
        title = str(row.get("title") or "")
        path = str(row.get("path") or "")
        if title.casefold() == want_page or path.removesuffix(".md").casefold().endswith(want_page):
            full = os.path.join(peer_dir, path)
            markdown = ""
            if os.path.isfile(full) and path.lower().endswith(".md"):
                try:
                    with open(full, "r", encoding="utf-8", errors="replace") as fh:
                        markdown = fh.read(16_000)
                except OSError:
                    markdown = ""
            return {
                "resolved": True,
                "series_id": ser["id"],
                "series_name": ser["name"],
                "world_id": peer["id"],
                "world_name": peer["name"],
                "title": title,
                "kind": row.get("label") or row.get("kind") or "Page",
                "summary": "",
                "markdown": markdown,
                "path": path,
            }

    # 2. Check gazetteer entries (places, realms, settlements, faiths, cultures, etc.)
    try:
        from . import gazetteer as gz
        entries = gz.build_gazetteer_index(peer_dir, write_cache=False).get("entries") or []
    except Exception:  # noqa: BLE001
        entries = []
    for entry in entries:
        ename = str(entry.get("name") or "")
        eid = str(entry.get("id") or "")
        if ename.casefold() == want_page or eid.casefold() == want_page:
            summary = str(entry.get("summary") or entry.get("subtitle") or "")
            return {
                "resolved": True,
                "series_id": ser["id"],
                "series_name": ser["name"],
                "world_id": peer["id"],
                "world_name": peer["name"],
                "title": ename or eid,
                "kind": str(entry.get("kind") or "Place"),
                "summary": summary,
                "markdown": summary,
                "entry_id": eid,
            }

    # 3. Fallback: world_lore.json settlements/realms/religions directly
    lore = read_json(os.path.join(peer_dir, "world_lore.json"), {}) or {}
    for bucket, label in (("settlements", "Settlement"), ("realms", "Realm"), ("civilizations", "Realm"), ("religions", "Faith")):
        for row in lore.get(bucket) or ():
            if isinstance(row, Mapping) and str(row.get("name") or "").casefold() == want_page:
                summary = str(row.get("summary") or row.get("description") or "")
                return {
                    "resolved": True,
                    "series_id": ser["id"],
                    "series_name": ser["name"],
                    "world_id": peer["id"],
                    "world_name": peer["name"],
                    "title": str(row["name"]),
                    "kind": label,
                    "summary": summary,
                    "markdown": summary,
                }

    return {
        "resolved": False,
        "series_id": ser["id"],
        "series_name": ser["name"],
        "world_id": peer["id"],
        "world_name": peer["name"],
        "world_ref": world_ref,
        "page_ref": page_ref,
        "reason": f"“{page_ref}” was not found in {peer['name']}.",
    }


# ==========================================================================
# Shared calendar anchors -> same moment in series peer worlds
# ==========================================================================

def _abs_from_yd(year: int, day: int, year_days: float) -> float:
    return (int(year) - 1) * float(year_days) + (int(day) - 1)


def _yd_from_abs(absolute_day: float, year_days: float) -> Tuple[int, int]:
    yd = max(1.0, float(year_days))
    whole = math.floor(float(absolute_day))
    year = int(math.floor(whole / yd)) + 1
    day = int(math.floor(whole - (year - 1) * yd)) + 1
    day = max(1, min(int(math.ceil(yd)), day))
    return year, day


def convert_series_moment(world_dir: str, absolute_day: float, *,
                          base: Optional[str] = None, worlds_dir: Optional[str] = None) -> List[Dict[str, Any]]:
    """Convert ``world_dir``'s absolute day into the equivalent moment in every
    anchored peer world across its Series."""
    src_id = os.path.basename(os.path.realpath(world_dir))
    shared = series_for_world(src_id, base=base)
    if not shared:
        return []
    worlds_map = _available_worlds(base, worlds_dir)
    src_meta = worlds_map.get(src_id) or _world_meta(Path(os.path.realpath(world_dir)))

    results: List[Dict[str, Any]] = []
    seen_pairs: set[Tuple[str, str]] = set()

    for ser in shared:
        anchors = ser.get("anchors") or []
        if not anchors:
            continue
        # BFS over anchors in this series starting from src_id
        known_abs: Dict[str, Tuple[float, str]] = {src_id: (float(absolute_day), "")}
        queue: List[str] = [src_id]
        while queue:
            cur = queue.pop(0)
            cur_abs, _ = known_abs[cur]
            cur_meta = worlds_map.get(cur) or (src_meta if cur == src_id else {"year_days": 365.0, "day_hours": 24.0})
            for anc in anchors:
                if anc["world_a"] == cur and anc["world_b"] not in known_abs:
                    other = anc["world_b"]
                    other_meta = worlds_map.get(other) or {"year_days": 365.0, "day_hours": 24.0}
                    anc_cur_abs = _abs_from_yd(anc["year_a"], anc["day_a"], cur_meta["year_days"])
                    anc_other_abs = _abs_from_yd(anc["year_b"], anc["day_b"], other_meta["year_days"])
                    delta_hours = (cur_abs - anc_cur_abs) * float(cur_meta["day_hours"])
                    other_abs = anc_other_abs + delta_hours / max(1.0, float(other_meta["day_hours"]))
                    known_abs[other] = (other_abs, anc.get("label") or "")
                    queue.append(other)
                elif anc["world_b"] == cur and anc["world_a"] not in known_abs:
                    other = anc["world_a"]
                    other_meta = worlds_map.get(other) or {"year_days": 365.0, "day_hours": 24.0}
                    anc_cur_abs = _abs_from_yd(anc["year_b"], anc["day_b"], cur_meta["year_days"])
                    anc_other_abs = _abs_from_yd(anc["year_a"], anc["day_a"], other_meta["year_days"])
                    delta_hours = (cur_abs - anc_cur_abs) * float(cur_meta["day_hours"])
                    other_abs = anc_other_abs + delta_hours / max(1.0, float(other_meta["day_hours"]))
                    known_abs[other] = (other_abs, anc.get("label") or "")
                    queue.append(other)

        for peer_id, (peer_abs, anchor_label) in known_abs.items():
            if peer_id == src_id or (ser["id"], peer_id) in seen_pairs:
                continue
            seen_pairs.add((ser["id"], peer_id))
            meta = worlds_map.get(peer_id)
            if not meta:
                continue
            py, pd = _yd_from_abs(peer_abs, meta["year_days"])
            results.append({
                "series_id": ser["id"],
                "series_name": ser["name"],
                "world_id": peer_id,
                "world_name": meta["name"],
                "year": py,
                "day": pd,
                "text": f"Year {py}, day {pd}",
                "anchor_label": anchor_label,
            })
    return results
