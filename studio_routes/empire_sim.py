"""Regional data and Compendium pages for the Empire Builder.

Exposes two lightweight world_read routes:
- ``GET /api/worlds/{world_id}/empire-overview``: downsampled world minimap
  (elevation, land, resource richness) so the user can pick any region.
- ``GET /api/worlds/{world_id}/empire-region``: 256x256 cropped regional grids
  (elevation, slope, water/rivers, wind, food, timber, metal, energy/salt)
  encoded as compact base64 typed arrays plus discrete peak resource nodes.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import io
import json
import math
import os
import re
import shutil
import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
from PIL import Image

from studio_routes.parsers import JsonResponse

Query = Mapping[str, Sequence[str]]


def _qfloat(query: Query, key: str, default: float, lo: float, hi: float) -> float:
    raw = (query.get(key) or [""])[0]
    try:
        val = float(raw)
        if not math.isfinite(val):
            return default
        return max(lo, min(hi, val))
    except (ValueError, TypeError):
        return default


def _qint(query: Query, key: str, default: int, lo: int, hi: int) -> int:
    raw = (query.get(key) or [""])[0]
    try:
        return max(lo, min(hi, int(raw)))
    except (ValueError, TypeError):
        return default


def _b64(arr: np.ndarray) -> str:
    return base64.b64encode(np.ascontiguousarray(arr).tobytes()).decode("ascii")


def _load_meta(world_dir: str, world_id: str) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "id": world_id,
        "name": world_id,
        "radius_km": 6371.0,
        "is_flat": False,
        "world_shape": "globe",
        "flat_width_km": 0.0,
        "flat_height_km": 0.0,
        "flat_edge": "",
    }
    for fname in ("world_summary.json", "world_config.json"):
        p = os.path.join(world_dir, fname)
        if os.path.isfile(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    if data.get("world_name"):
                        meta["name"] = str(data["world_name"])
                    planet = data.get("planet")
                    radius = data.get("radius_km") or (planet.get("radius_km") if isinstance(planet, dict) else None)
                    if radius:
                        meta["radius_km"] = float(radius)
                    if data.get("world_shape") in ("flat", "ringworld", "torus"):
                        meta["is_flat"] = True
                        meta["world_shape"] = str(data["world_shape"])
                    if data.get("flat_width_km"):
                        meta["flat_width_km"] = float(data["flat_width_km"])
                    if data.get("flat_height_km"):
                        meta["flat_height_km"] = float(data["flat_height_km"])
                    if data.get("flat_edge"):
                        meta["flat_edge"] = str(data["flat_edge"])
            except (OSError, ValueError, TypeError):
                pass
    from world.manifest import read_json
    manifest = read_json(os.path.join(world_dir, "world.json"), {})
    if isinstance(manifest, dict) and manifest.get("name"):
        meta["name"] = str(manifest["name"])
    if meta["world_shape"] == "ringworld":
        if meta["flat_width_km"] <= 0:
            meta["flat_width_km"] = 12000.0
        if meta["flat_height_km"] <= 0:
            meta["flat_height_km"] = 2000.0
    elif meta["is_flat"]:
        if meta["flat_width_km"] <= 0:
            meta["flat_width_km"] = 12000.0
        if meta["flat_height_km"] <= 0:
            meta["flat_height_km"] = 6000.0
    meta["wrap_x"] = meta["world_shape"] in ("globe", "ringworld", "torus")
    meta["wrap_y"] = meta["world_shape"] == "torus"
    return meta


_WORLD_NPZ_CACHE: dict[str, tuple[float, dict[str, np.ndarray]]] = {}
_WORLD_NPZ_CACHE_KEYS = (
    "elevation", "lake", "is_river", "discharge_mean_m3s", "stream_order",
    "farming_potential", "soil_fertility", "precip_annual", "aridity",
    "resource_phosphate", "canopy", "salt_pan", "resource_evaporites",
    "resource_iron", "resource_banded_iron", "resource_copper",
    "resource_coal", "resource_hydrocarbons", "resource_offshore_hydrocarbons",
    "resource_precious", "resource_diamonds", "wind_u", "wind_v",
)


def _load_world_npz_cached(npz_path: str) -> dict[str, np.ndarray]:
    """1-entry (npz_path, mtime) in-memory cache so span/pan reloads hit RAM."""
    mtime = os.path.getmtime(npz_path)
    cached = _WORLD_NPZ_CACHE.get(npz_path)
    if cached is not None and cached[0] == mtime:
        return cached[1]
    data: dict[str, np.ndarray] = {}
    with np.load(npz_path) as npz:
        for k in _WORLD_NPZ_CACHE_KEYS:
            if k in npz.files:
                data[k] = np.asarray(npz[k])
    # One world at a time: a large world's fields are hundreds of MB, and a
    # second entry would hold them for the life of the server on an 8 GB Mac.
    _WORLD_NPZ_CACHE.clear()
    _WORLD_NPZ_CACHE[npz_path] = (mtime, data)
    return data


def _safe_dict_field(fields: Mapping[str, np.ndarray], key: str, shape: tuple[int, int], dtype: Any = np.float32) -> np.ndarray:
    arr = fields.get(key)
    if arr is not None and arr.shape == shape:
        return np.asarray(arr, dtype=dtype)
    return np.zeros(shape, dtype=dtype)


def _wrap_lon(lon: float) -> float:
    return ((((lon + 180.0) % 360.0) + 360.0) % 360.0) - 180.0


def frame_to_fraction(frame: Mapping[str, Any], lat: float, lon: float) -> tuple[float, float] | None:
    """Exact Python mirror of web/map-projection-laea.js toFraction (linear sheet or LAEA)."""
    lat0 = float(frame["lat0"])
    lon0 = float(frame["lon0"])
    cell_km = float(frame["cell_km"])
    width = float(frame["width"])
    height = float(frame["height"])
    x_min_km = float(frame["x_min_km"])
    y_max_km = float(frame["y_max_km"])
    sheet = frame.get("sheet")
    if sheet:
        w_km = float(sheet["width_km"])
        h_km = float(sheet["height_km"])
        x = (lon - lon0) / 360.0 * w_km
        y = (lat - lat0) / 180.0 * h_km
        if sheet.get("wraps"):
            x -= w_km * round(x / w_km)
            if sheet.get("edge") != "ring" and sheet.get("wraps_y", True) is not False:
                y -= h_km * round(y / h_km)
    else:
        r_km = float(frame["radius_km"])
        rad = math.pi / 180.0
        phi, phi0, dl = lat * rad, lat0 * rad, (lon - lon0) * rad
        sin_phi, cos_phi = math.sin(phi), math.cos(phi)
        sin0, cos0 = math.sin(phi0), math.cos(phi0)
        denom = 1.0 + sin0 * sin_phi + cos0 * cos_phi * math.cos(dl)
        if not (denom > 1e-12):
            return None
        k = math.sqrt(2.0 / denom)
        x = r_km * k * cos_phi * math.sin(dl)
        y = r_km * k * (cos0 * sin_phi - sin0 * cos_phi * math.cos(dl))
    return (
        (x - x_min_km) / (width * cell_km),
        (y_max_km - y) / (height * cell_km),
    )


def frame_from_fraction(frame: Mapping[str, Any], fx: float, fy: float) -> tuple[float, float] | None:
    """Exact Python mirror of web/map-projection-laea.js fromFraction (linear sheet or LAEA)."""
    lat0 = float(frame["lat0"])
    lon0 = float(frame["lon0"])
    cell_km = float(frame["cell_km"])
    width = float(frame["width"])
    height = float(frame["height"])
    x = float(frame["x_min_km"]) + fx * width * cell_km
    y = float(frame["y_max_km"]) - fy * height * cell_km
    sheet = frame.get("sheet")
    if sheet:
        w_km = float(sheet["width_km"])
        h_km = float(sheet["height_km"])
        lat = lat0 + y / h_km * 180.0
        lon = lon0 + x / w_km * 360.0
        if sheet.get("wraps"):
            if sheet.get("edge") == "ring" or sheet.get("wraps_y", True) is False:
                lat = max(-90.0, min(90.0, lat))
            else:
                lat = ((((lat + 90.0) % 180.0) + 180.0) % 180.0) - 90.0
            lon = _wrap_lon(lon)
        else:
            lat = max(-90.0, min(90.0, lat))
            lon = max(-180.0, min(180.0, lon))
        return (lat, lon)
    r_km = float(frame["radius_km"])
    rho = math.hypot(x, y)
    if rho > 2.0 * r_km:
        return None
    if rho == 0.0:
        return (lat0, _wrap_lon(lon0))
    rad = math.pi / 180.0
    c = 2.0 * math.asin(min(1.0, rho / (2.0 * r_km)))
    phi0 = lat0 * rad
    sin_c, cos_c = math.sin(c), math.cos(c)
    lat = math.asin(max(-1.0, min(1.0, cos_c * math.sin(phi0) + y * sin_c * math.cos(phi0) / rho)))
    lon = lon0 * rad + math.atan2(x * sin_c, rho * math.cos(phi0) * cos_c - y * math.sin(phi0) * sin_c)
    return (lat / rad, _wrap_lon(lon / rad))


def _safe_field(npz: Any, key: str, shape: tuple[int, int], dtype: Any = np.float32) -> np.ndarray:
    if key in npz.files:
        arr = npz[key]
        if arr.shape == shape:
            return np.asarray(arr, dtype=dtype)
    return np.zeros(shape, dtype=dtype)


def _resample_crop(arr: np.ndarray, r_idx: np.ndarray, c_idx: np.ndarray) -> np.ndarray:
    return arr[np.ix_(r_idx, c_idx)]


def _bicubic_crop_f32(arr: np.ndarray, r0: float, r1: float, c0: float, c1: float, out_h: int, out_w: int, *, wrap_x: bool = False) -> np.ndarray:
    """Fast C-accelerated PIL bicubic float32 crop (safe even when extending past map edges)."""
    h, w = arr.shape
    src = np.asarray(arr, dtype=np.float32)
    ir0 = int(math.floor(r0)) - 2
    ir1 = int(math.ceil(r1)) + 3
    ic0 = int(math.floor(c0)) - 2
    ic1 = int(math.ceil(c1)) + 3

    rows = np.clip(np.arange(ir0, ir1), 0, h - 1)
    if wrap_x:
        cols = np.mod(np.arange(ic0, ic1), w)
    else:
        cols = np.clip(np.arange(ic0, ic1), 0, w - 1)
    sub = src[np.ix_(rows, cols)]

    im = Image.fromarray(np.ascontiguousarray(sub), mode="F")
    box = (c0 - ic0, r0 - ir0, c1 - ic0, r1 - ir0)
    out_im = im.resize((out_w, out_h), Image.Resampling.BICUBIC, box=box)
    return np.asarray(out_im, dtype=np.float32)


def _upscale_terrain_with_cv_detail(
    elev_src: np.ndarray,
    r0: float,
    r1: float,
    c0: float,
    c1: float,
    out_h: int,
    out_w: int,
    cell_km: float,
    *,
    wrap_x: bool = False,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Steal CartoVox's native relief_detail (bicubic + envelope-bounded ridged fractals)
    to synthesize crisp 1 km ridges, spurs, smooth coastlines, and true upscaled slope.
    Engineered Ringworld rim walls (> 9000 m) are excluded from the fractal envelope so
    tall 50 km retaining walls never bleed synthetic mountains onto the rim sea or floor."""
    from world import relief_detail

    h, w = elev_src.shape
    rim_mask_src = elev_src > 9000.0
    has_rim = bool(np.any(rim_mask_src))
    if has_rim:
        # Fill rim cells with nearest valid floor row so bicubic/envelope stays clean.
        floor_src = elev_src.copy()
        valid_rows = np.where(~np.all(rim_mask_src, axis=1))[0]
        if valid_rows.size > 0:
            for r in range(h):
                if np.all(rim_mask_src[r]):
                    nr = int(valid_rows[np.argmin(np.abs(valid_rows - r))])
                    floor_src[r] = elev_src[nr]
            bad = rim_mask_src
            if np.any(bad):
                floor_src[bad] = np.clip(floor_src[bad], -12000.0, 4500.0)
                med = float(np.median(elev_src[~bad])) if np.any(~bad) else 0.0
                floor_src[bad] = np.minimum(floor_src[bad], med)
    else:
        floor_src = elev_src

    # 1. Bicubic upscaling of elevation + 3x3 local relief envelope (floor only)
    elev_up = _bicubic_crop_f32(floor_src, r0, r1, c0, c1, out_h, out_w, wrap_x=wrap_x)
    low_src, high_src = relief_detail.envelope(floor_src, wrap=wrap_x)
    low_up = _bicubic_crop_f32(low_src, r0, r1, c0, c1, out_h, out_w, wrap_x=wrap_x)
    high_up = _bicubic_crop_f32(high_src, r0, r1, c0, c1, out_h, out_w, wrap_x=wrap_x)

    # 2. Apply CartoVox's exact multi-octave ridged fractal detail where zoomed past native cells
    cell_px = max(out_w / max(1e-3, abs(c1 - c0)), out_h / max(1e-3, abs(r1 - r0)))
    if relief_detail.shows(cell_px):
        rf = np.linspace(r0, r1, out_h, dtype=np.float64)[:, None]
        cf = np.linspace(c0, c1, out_w, dtype=np.float64)[None, :]
        gx = np.broadcast_to(cf, (out_h, out_w))
        gy = np.broadcast_to(rf, (out_h, out_w))
        noise = relief_detail.detail(gx, gy, columns=w, cell_px=cell_px)
        if noise is not None:
            # Keep sea floor smooth; apply ridged detail across land and coastal shelf
            land_blend = np.clip((elev_up + 120.0) / 180.0, 0.0, 1.0)
            elev_up = relief_detail.add(elev_up, noise * land_blend, low_up, high_up, relief_detail.LAND_SHARE)

    if has_rim:
        rim_mask_up = _bicubic_crop_f32(rim_mask_src.astype(np.float32), r0, r1, c0, c1, out_h, out_w, wrap_x=wrap_x)
        rim_elev_up = _bicubic_crop_f32(elev_src, r0, r1, c0, c1, out_h, out_w, wrap_x=wrap_x)
        elev_up = np.where(rim_mask_up >= 0.5, rim_elev_up, elev_up)

    # 3. Derive smooth coastlines & true upscaled slope directly from synthesized terrain
    land_up = elev_up > 0.0
    cell_m = max(100.0, cell_km * 1000.0)
    gy_e, gx_e = np.gradient(elev_up, cell_m)
    slope_up = np.clip(np.hypot(gx_e, gy_e), 0.0, 0.5).astype(np.float32)
    return elev_up, land_up, slope_up


def _bilinear_crop(arr: np.ndarray, rf: np.ndarray, cf: np.ndarray) -> np.ndarray:
    """Smooth bilinear interpolation on float row/col grids (wrap-safe on cols)."""
    h, w = arr.shape
    r0 = np.clip(np.floor(rf).astype(np.int32), 0, h - 1)
    r1 = np.clip(r0 + 1, 0, h - 1)
    dr = (rf - r0).astype(np.float32)[:, None]

    c0 = np.mod(np.floor(cf).astype(np.int32), w)
    c1 = np.mod(c0 + 1, w)
    dc = (cf - np.floor(cf)).astype(np.float32)[None, :]

    v00 = arr[np.ix_(r0, c0)].astype(np.float32)
    v01 = arr[np.ix_(r0, c1)].astype(np.float32)
    v10 = arr[np.ix_(r1, c0)].astype(np.float32)
    v11 = arr[np.ix_(r1, c1)].astype(np.float32)
    return (
        v00 * (1.0 - dr) * (1.0 - dc)
        + v01 * (1.0 - dr) * dc
        + v10 * dr * (1.0 - dc)
        + v11 * dr * dc
    )


def _crop_world_map_png(
    world_dir: str,
    map_style: str,
    r0_frac: float,
    r1_frac: float,
    c0_frac: float,
    c1_frac: float,
    out_w: int = 768,
    out_h: int = 768,
) -> str | None:
    """Crop CartoVox's rendered world map PNG aligned 1:1 with world_data.npz."""
    style_files = {
        "relief": ("01_relief.png", "02_biomes.png"),
        "biomes": ("02_biomes.png", "01_relief.png"),
        "resources": ("19_resources.png", "01_relief.png"),
    }
    candidates = style_files.get(map_style, style_files["relief"])
    img_path = None
    for fname in candidates:
        p = os.path.join(world_dir, fname)
        if os.path.isfile(p):
            img_path = p
            break
    if img_path is None:
        return None
    try:
        with Image.open(img_path) as im:
            im = im.convert("RGB")
            iw, ih = im.size
            y0 = max(0, min(ih - 2, int(round(r0_frac * ih))))
            y1 = max(y0 + 1, min(ih, int(round(r1_frac * ih))))
            x0 = int(round(c0_frac * iw))
            x1 = int(round(c1_frac * iw))
            span_x = max(1, x1 - x0)

            if x0 >= 0 and x1 <= iw:
                crop = im.crop((x0, y0, x1, y1))
            else:
                # Handle dateline wrap seamlessly
                crop = Image.new("RGB", (span_x, y1 - y0))
                lx0 = x0 % iw
                part1_w = min(span_x, iw - lx0)
                crop.paste(im.crop((lx0, y0, lx0 + part1_w, y1)), (0, 0))
                rem = span_x - part1_w
                if rem > 0:
                    crop.paste(im.crop((0, y0, min(iw, rem), y1)), (part1_w, 0))

            crop = crop.resize((out_w, out_h), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            crop.save(buf, format="JPEG", quality=92, optimize=True)
            return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    except (OSError, ValueError):
        return None


def _extract_resource_nodes(
    land: np.ndarray,
    lake: np.ndarray,
    fields: dict[str, np.ndarray],
    slope: np.ndarray,
    max_per_kind: int = 9,
) -> list[dict[str, Any]]:
    """Non-maximum suppression peak picker for 8 distinct regional resource types."""
    h, w = land.shape
    min_dist = max(12, min(h, w) // 16)
    min_dist2 = min_dist * min_dist
    dry_land = land & ~lake

    # Coastal shelf mask for fisheries: sea cells within 3 pixels of land
    coast_band = np.zeros_like(land, dtype=bool)
    for dy in (-3, -2, -1, 0, 1, 2, 3):
        for dx in (-3, -2, -1, 0, 1, 2, 3):
            if dx == 0 and dy == 0:
                continue
            shifted = np.roll(np.roll(dry_land, dy, axis=0), dx, axis=1)
            coast_band |= shifted
    coast_sea = (~land) & coast_band

    specs = [
        ("food", fields["food"], dry_land, 0.52, True, "Grain Breadbasket", True, min(5, max_per_kind)),
        ("fish", fields["fish"], coast_sea, 0.62, True, "Rich Fishery", False, min(5, max_per_kind)),
        ("salt", fields["salt"], dry_land, 0.20, False, "Salt / Evaporite Basin", False, max_per_kind),
        ("metal", fields["metal"], dry_land, 0.22, False, "Iron / Copper Vein", False, max_per_kind),
        ("coal", fields["coal"], dry_land, 0.22, False, "Coal Seam", False, max_per_kind),
        ("oil", fields["oil"], dry_land | coast_sea, 0.24, False, "Oil & Gas Field", False, max_per_kind),
        ("precious", fields["precious"], dry_land, 0.24, False, "Gold / Gem Deposit", False, max_per_kind),
    ]
    nodes: list[dict[str, Any]] = []
    nid = 1
    stride = max(2, min(h, w) // 64)
    margin = 8

    for kind, field, valid_mask, thresh, renewable, label, penalize_slope, cap in specs:
        sub = np.where(valid_mask, field, 0.0)
        if penalize_slope:
            sub = sub * np.clip(1.0 - slope * 4.0, 0.15, 1.0)

        ys = np.arange(margin, h - margin, stride)
        xs = np.arange(margin, w - margin, stride)
        grid = sub[np.ix_(ys, xs)]
        flat_idx = np.argsort(grid.ravel())[::-1]

        picked: list[tuple[int, int]] = []
        for idx in flat_idx:
            val = float(grid.ravel()[idx])
            if val < thresh:
                break
            gy, gx = divmod(int(idx), len(xs))
            y = int(ys[gy])
            x = int(xs[gx])
            if any((x - px) ** 2 + (y - py) ** 2 < min_dist2 for px, py in picked):
                continue
            y0, y1 = max(margin, y - 2), min(h - margin, y + 3)
            x0, x1 = max(margin, x - 2), min(w - margin, x + 3)
            patch = sub[y0:y1, x0:x1]
            py_rel, px_rel = np.unravel_index(int(np.argmax(patch)), patch.shape)
            rx, ry = x0 + int(px_rel), y0 + int(py_rel)
            peak_val = float(sub[ry, rx])
            if peak_val < thresh:
                continue
            picked.append((rx, ry))
            if renewable:
                reserve = 0.0
            elif kind == "salt":
                reserve = round(900.0 + peak_val * 1800.0, 1)
            elif kind == "precious":
                reserve = round(260.0 + peak_val * 700.0, 1)
            else:
                reserve = round(450.0 + peak_val * 1300.0, 1)
            nodes.append({
                "id": f"res-{nid}",
                "x": rx,
                "y": ry,
                "kind": kind,
                "richness": round(min(1.0, peak_val), 3),
                "reserve": reserve,
                "max_reserve": reserve,
                "renewable": renewable,
                "label": label,
            })
            nid += 1
            if len(picked) >= cap:
                break

    return nodes


def _list_generated_regions(world_dir: str) -> list[dict[str, Any]]:
    """List generated high-res continent/region maps under continents/<N>/standard."""
    croot = os.path.join(world_dir, "continents")
    if not os.path.isdir(croot):
        return []
    regions: list[dict[str, Any]] = []
    try:
        from world.continent_views import describe
    except Exception:
        describe = None
    for entry in sorted(os.listdir(croot), key=lambda s: int(s) if s.isdigit() else 999999):
        if not entry.isdigit():
            continue
        std_dir = os.path.join(croot, entry, "standard")
        if not os.path.isdir(std_dir):
            continue
        num = int(entry)
        info: dict[str, Any] = {"number": num, "name": f"Region {num}", "width": 0, "height": 0, "cell_km": 8.0}
        if describe is not None:
            try:
                d = describe(world_dir, num)
                fr = d.get("frame") or {}
                info["name"] = str(d.get("name") or f"Region {num}")
                info["width"] = int(fr.get("width") or 0)
                info["height"] = int(fr.get("height") or 0)
                info["cell_km"] = float(fr.get("cell_km") or 8.0)
                info["lat0"] = float(fr.get("lat0") or 0.0)
                info["lon0"] = float(fr.get("lon0") or 0.0)
                info["frame"] = fr
            except Exception:
                pass
        if info["width"] > 0 and info["height"] > 0:
            regions.append(info)
    return regions


def _stitch_continent(world_dir: str, region_num: int) -> tuple[dict[str, Any], dict[str, np.ndarray]] | None:
    """Read whole-frame continent arrays via upstream's LRU-cached continent_views.arrays()."""
    from world.continent_views import arrays, describe
    d = describe(world_dir, region_num)
    fr = d.get("frame") or {}
    h, w = int(fr["height"]), int(fr["width"])
    std_dir = os.path.join(world_dir, "continents", str(region_num), "standard")
    if not os.path.isdir(std_dir):
        return None

    specs: dict[str, Any] = {
        "elevation": np.float32,
        "land": bool,
        "terrain_slope_m_m": np.float32,
        "aridity": np.float32,
        "precip_annual": np.float32,
        "canopy": np.float32,
        "farming_potential": np.float32,
        "soil_fertility": np.float32,
        "resource_iron": np.float32,
        "resource_banded_iron": np.float32,
        "resource_copper": np.float32,
        "resource_coal": np.float32,
        "resource_hydrocarbons": np.float32,
        "resource_offshore_hydrocarbons": np.float32,
        "resource_evaporites": np.float32,
        "resource_phosphate": np.float32,
        "resource_precious": np.float32,
        "resource_diamonds": np.float32,
        "lake": bool,
        "is_river": bool,
        "discharge_mean_m3s": np.float32,
        "stream_order": np.int16,
    }
    loaded = arrays(world_dir, region_num, list(specs.keys()))
    fields = {
        k: (loaded[k].astype(dt, copy=False) if k in loaded else np.zeros((h, w), dtype=dt))
        for k, dt in specs.items()
    }
    return {"name": str(d.get("name") or f"Region {region_num}"), "frame": fr, "height": h, "width": w}, fields


def _extract_region_vector_rivers(
    world_dir: str,
    region_num: int,
    frame: dict[str, Any],
    r0: float,
    r1: float,
    c0: float,
    c1: float,
    out_h: int,
    out_w: int,
) -> list[dict[str, Any]]:
    """Extract CartoVox's native vector river reaches (reaches.npz) cropped to sim pixel coords."""
    reaches_path = os.path.join(world_dir, "continents", str(region_num), "standard", "reaches.npz")
    if not os.path.isfile(reaches_path):
        return []
    x_min = float(frame["x_min_km"])
    y_max = float(frame["y_max_km"])
    cell_km = float(frame["cell_km"])
    span_c = max(1e-6, c1 - c0)
    span_r = max(1e-6, r1 - r0)

    rivers: list[dict[str, Any]] = []
    with np.load(reaches_path) as z:
        pts_km = z["points_km"]
        starts = z["reach_start"]
        counts = z["reach_count"]
        disch = z["reach_discharge_m3s"]
        orders = z["reach_order"]

        # Convert all vertices to cropped sim pixel space in one vectorized pass
        cols = (pts_km[:, 0] - x_min) / cell_km
        rows = (y_max - pts_km[:, 1]) / cell_km
        px = (cols - c0) / span_c * (out_w - 1)
        py = (rows - r0) / span_r * (out_h - 1)

        margin = 12.0
        for i in range(len(starts)):
            q = float(disch[i])
            ord_i = int(orders[i])
            if q < 8.0 and ord_i < 2:
                continue
            s = int(starts[i])
            cnt = int(counts[i])
            if cnt < 2:
                continue
            rx = px[s : s + cnt]
            ry = py[s : s + cnt]
            if rx.max() < -margin or rx.min() > out_w + margin or ry.max() < -margin or ry.min() > out_h + margin:
                continue
            rivers.append({
                "pts": [[round(float(rx[k]), 2), round(float(ry[k]), 2)] for k in range(cnt)],
                "q": round(q, 1),
                "o": ord_i,
            })
    return rivers


def _render_region_relief_jpeg(
    elev: np.ndarray,
    land: np.ndarray,
    water_u8: np.ndarray,
    food: np.ndarray,
    timber: np.ndarray,
    aridity: np.ndarray,
    out_w: int = 1024,
    out_h: int = 1024,
) -> str:
    """Render a crisp multi-azimuth shaded-relief + biome + smooth river JPEG."""
    gy, gx = np.gradient(elev.astype(np.float32))
    # Dual-azimuth CartoVox-style hillshade (NW primary + NNE fill) for crisp ridges
    s1 = 1.0 - (gx * 0.0032 + gy * 0.0032)
    s2 = 1.0 - (-gx * 0.0012 + gy * 0.0020)
    shade = np.clip(0.72 * s1 + 0.28 * s2, 0.45, 1.42)

    e_norm = np.clip(elev / 3200.0, 0.0, 1.0)
    arid = np.clip(aridity, 0.0, 1.0)

    # Rich CartoVox-style hypsometric + biome palette
    r = (92.0 + arid * 95.0 - timber * 38.0 + e_norm * 105.0) * shade
    g = (116.0 + food * 28.0 + arid * 52.0 - timber * 12.0 + e_norm * 65.0) * shade
    b = (74.0 + arid * 18.0 - timber * 18.0 + e_norm * 85.0) * shade

    snow = elev > 2800.0
    r = np.where(snow, 225.0 * shade, r)
    g = np.where(snow, 228.0 * shade, g)
    b = np.where(snow, 236.0 * shade, b)

    # Ocean bathymetry, lakes & out-of-bounds void (past ringworld rim walls)
    sea = water_u8 == 4
    depth = np.clip(-elev / 4000.0, 0.0, 1.0)
    r = np.where(sea, 20.0 + (1.0 - depth) * 28.0, r)
    g = np.where(sea, 48.0 + (1.0 - depth) * 46.0, g)
    b = np.where(sea, 78.0 + (1.0 - depth) * 58.0, b)

    lake = water_u8 == 3
    r = np.where(lake, 34.0, r)
    g = np.where(lake, 82.0, g)
    b = np.where(lake, 120.0, b)

    void = water_u8 == 5
    r = np.where(void, 7.0, r)
    g = np.where(void, 9.0, g)
    b = np.where(void, 13.0, b)

    rgb = np.stack([
        np.clip(r, 0, 255).astype(np.uint8),
        np.clip(g, 0, 255).astype(np.uint8),
        np.clip(b, 0, 255).astype(np.uint8),
    ], axis=-1)
    im = Image.fromarray(rgb, mode="RGB")
    if im.size != (out_w, out_h):
        im = im.resize((out_w, out_h), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=92, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _dilate_mask(mask: np.ndarray, radius: int, *, wrap_x: bool = False) -> np.ndarray:
    """Morphological disk dilation over a 2D boolean grid."""
    if not np.any(mask) or radius <= 0:
        return mask.copy()
    h, w = mask.shape
    out = np.zeros_like(mask, dtype=bool)
    r2 = radius * radius
    for dy in range(-radius, radius + 1):
        rs = slice(max(0, -dy), h - max(0, dy))
        rd = slice(max(0, dy), h - max(0, -dy))
        for dx in range(-radius, radius + 1):
            if dx * dx + dy * dy > r2:
                continue
            if wrap_x:
                out[rd, :] |= np.roll(mask[rs, :], dx, axis=1)
            else:
                cs = slice(max(0, -dx), w - max(0, dx))
                cd = slice(max(0, dx), w - max(0, -dx))
                out[rd, cd] |= mask[rs, cs]
    return out


def _derive_food_and_fish_fields(
    land_c: np.ndarray,
    lake_c: np.ndarray,
    river_c: np.ndarray,
    disch_c: np.ndarray,
    elev_c: np.ndarray,
    slope_c: np.ndarray,
    farm_c: np.ndarray,
    fert_c: np.ndarray,
    phos_c: np.ndarray,
    precip_c: np.ndarray | None = None,
    *,
    wrap_x: bool = False,
) -> tuple[np.ndarray, np.ndarray]:
    """Derive lush alluvial floodplain agriculture, pastoral foothills, and estuarine fisheries."""
    dry_land = land_c & ~lake_c
    riv_src = dry_land & (river_c | (disch_c >= 12.0))
    river_core = _dilate_mask(riv_src, 1, wrap_x=wrap_x)
    river_near = _dilate_mask(riv_src, 3, wrap_x=wrap_x)
    alluvial_boost = np.where(river_core, 0.30, np.where(river_near, 0.20, 0.0)).astype(np.float32)

    # Allow terraced hillsides and pastoral grazing on gentle-to-moderate green slopes.
    flat_f = np.clip(1.0 - slope_c * 6.5, 0.25, 1.0)
    if float(farm_c.max()) < 0.05:
        moist_f = np.clip((precip_c - 240.0) / 650.0, 0.0, 1.0) if precip_c is not None else np.float32(0.75)
        low_f = np.clip((1900.0 - elev_c) / 1100.0, 0.0, 1.0)
        raw_food = (fert_c * 1.45 + 0.14 + alluvial_boost) * (0.45 + 0.55 * moist_f) * flat_f * low_f
    else:
        base_farm = np.where(fert_c > 0.01, farm_c * (0.45 + 0.55 * fert_c), farm_c)
        raw_food = base_farm + 0.18 * alluvial_boost * flat_f
    food_c = np.where(dry_land, np.clip(raw_food, 0.0, 1.0), 0.0).astype(np.float32)

    base_fish = 0.58 if float(phos_c.max()) < 0.01 else (0.48 + 0.52 * phos_c)
    river_mouths = _dilate_mask(dry_land & (disch_c >= 12.0), 6, wrap_x=wrap_x)
    estuary_bonus = np.where((~land_c) & river_mouths, 0.35, 0.0).astype(np.float32)
    fish_c = np.clip(base_fish + estuary_bonus, 0.0, 1.0).astype(np.float32)
    return food_c, fish_c


def _derive_wilderness_field(
    land_c: np.ndarray,
    lake_c: np.ndarray,
    elev_c: np.ndarray,
    slope_c: np.ndarray,
    timber_c: np.ndarray,
    arid_c: np.ndarray,
) -> np.ndarray:
    """Compute hazardous wilderness intensity [0, 1] from alpine peaks, dense canopy, and aridity."""
    dry_land = land_c & ~lake_c
    alpine = np.clip((elev_c - 1800.0) / 1400.0, 0.0, 1.0) * 0.55 + np.clip((slope_c - 0.05) * 9.0, 0.0, 1.0) * 0.50
    deep_forest = np.clip((timber_c - 0.55) / 0.45, 0.0, 1.0) * 0.55
    harsh_arid = np.clip((arid_c - 1.0) / 1.2, 0.0, 1.0) * 0.65
    wild = np.where(dry_land, np.clip(alpine + deep_forest + harsh_arid, 0.0, 1.0), 0.0)
    return wild.astype(np.float32)


def get_empire_overview(
    world_id: str,
    world_dir: str,
    query: Query,
    _params: Mapping[str, str],
) -> JsonResponse:
    """Return a compact 240x120 overview of the world (or a generated high-res region)."""
    npz_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(npz_path):
        return JsonResponse({"error": "world_data.npz not found"}, 404)

    meta = _load_meta(world_dir, world_id)
    regions = _list_generated_regions(world_dir)
    ow = _qint(query, "width", 240, 80, 360)
    oh = _qint(query, "height", 120, 40, 180)
    req_region = str((query.get("region") or [""])[0]).strip()

    # Auto-pick Region 1 on ringworlds/flat worlds when no explicit "world" mode was requested
    active_region: int | None = None
    if req_region.isdigit():
        active_region = int(req_region)
    elif req_region != "world" and meta.get("is_flat") and regions:
        active_region = regions[0]["number"]

    if active_region is not None:
        stitched = _stitch_continent(world_dir, active_region)
        if stitched is not None:
            rinfo, rfields = stitched
            elev = rfields["elevation"]
            land = rfields["land"]
            h, w = elev.shape
            r_idx = np.linspace(0, h - 1, oh).astype(np.int32)
            c_idx = np.linspace(0, w - 1, ow).astype(np.int32)
            elev_s = np.clip(_resample_crop(elev, r_idx, c_idx), -12000, 12000).astype(np.int16)
            land_s = _resample_crop(land, r_idx, c_idx).astype(np.uint8)
            farm = rfields["farming_potential"]
            score_s = _resample_crop(np.where(land, 0.3 + farm, 0.0), r_idx, c_idx)
            by, bx = divmod(int(np.argmax(score_s)), ow)
            return JsonResponse({
                "world": meta,
                "regions": [{k: v for k, v in r.items() if k != "frame"} for r in regions],
                "active_region": active_region,
                "active_region_info": {k: v for k, v in rinfo.items() if k != "frame"},
                "cell_km": float(rinfo["frame"].get("cell_km") or 8.0),
                "source_shape": [h, w],
                "width": ow,
                "height": oh,
                "default_center": {
                    "lat": round(90.0 - (by + 0.5) / oh * 180.0, 2),
                    "lon": round((bx + 0.5) / ow * 360.0 - 180.0, 2),
                    "rx": round((bx + 0.5) / ow, 4),
                    "ry": round((by + 0.5) / oh, 4),
                },
                "elevation_i16_b64": _b64(elev_s),
                "land_u8_b64": _b64(land_s),
            })

    with np.load(npz_path) as npz:
        elev = np.asarray(npz["elevation"], dtype=np.float32)
        h, w = elev.shape
        land = _safe_field(npz, "land", (h, w), bool) if "land" in npz.files else (elev > 0)
        r_idx = np.linspace(0, h - 1, oh).astype(np.int32)
        c_idx = np.linspace(0, w - 1, ow).astype(np.int32)

        elev_s = np.clip(_resample_crop(elev, r_idx, c_idx), -12000, 12000).astype(np.int16)
        land_s = _resample_crop(land, r_idx, c_idx).astype(np.uint8)

        # Pick a high-suitability default center on land so the user lands somewhere interesting
        suit = _safe_field(npz, "suitability", (h, w), np.float32)
        farm = _safe_field(npz, "farming_potential", (h, w), np.float32)
        score = np.where(land, suit * 0.6 + farm * 0.4, 0.0)
        score_s = _resample_crop(score, r_idx, c_idx)
        # Avoid extreme poles
        score_s[: oh // 8, :] = 0.0
        score_s[oh - oh // 8 :, :] = 0.0
        best_idx = int(np.argmax(score_s))
        by, bx = divmod(best_idx, ow)
        default_lat = round(90.0 - (by + 0.5) / oh * 180.0, 2)
        default_lon = round((bx + 0.5) / ow * 360.0 - 180.0, 2)

    return JsonResponse({
        "world": meta,
        "regions": [{k: v for k, v in r.items() if k != "frame"} for r in regions],
        "active_region": None,
        "source_shape": [h, w],
        "width": ow,
        "height": oh,
        "default_center": {"lat": default_lat, "lon": default_lon, "rx": round((bx + 0.5) / ow, 4), "ry": round((by + 0.5) / oh, 4)},
        "elevation_i16_b64": _b64(elev_s),
        "land_u8_b64": _b64(land_s),
    })


def get_empire_region(
    world_id: str,
    world_dir: str,
    query: Query,
    _params: Mapping[str, str],
) -> JsonResponse:
    """Crop a square regional window from world_data.npz for the slime mold simulation."""
    npz_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(npz_path):
        return JsonResponse({"error": "world_data.npz not found"}, 404)

    meta = _load_meta(world_dir, world_id)
    lat = _qfloat(query, "lat", 45.0, -82.0, 82.0)
    lon = _qfloat(query, "lon", 10.0, -180.0, 180.0)
    span_km = _qfloat(query, "span_km", 800.0, 200.0, 14000.0)
    size = _qint(query, "size", 768, 128, 1024)
    map_px = _qint(query, "map_px", 2048, 512, 3072)
    max_per_kind = _qint(query, "max_per_kind", 10, 6, 24)
    map_style = str((query.get("map_style") or ["relief"])[0]).strip().lower()
    req_region = str((query.get("region") or [""])[0]).strip()
    whole_map = str((query.get("whole_map") or ["0"])[0]).strip() in ("1", "true", "yes")

    if req_region.isdigit():
        stitched = _stitch_continent(world_dir, int(req_region))
        if stitched is not None:
            rinfo, rflds = stitched
            h, w = rinfo["height"], rinfo["width"]
            fr = rinfo["frame"]
            cell_km = float(fr.get("cell_km") or 8.0)
            has_rx = bool((query.get("rx") or [""])[0].strip())
            has_ry = bool((query.get("ry") or [""])[0].strip())
            if has_rx and has_ry:
                rx = _qfloat(query, "rx", 0.5, 0.0, 1.0)
                ry = _qfloat(query, "ry", 0.5, 0.0, 1.0)
            else:
                frac = frame_to_fraction(fr, lat, lon) if ("lat0" in fr and "x_min_km" in fr) else None
                if frac is not None:
                    rx = max(0.0, min(1.0, float(frac[0])))
                    ry = max(0.0, min(1.0, float(frac[1])))
                else:
                    rx = _qfloat(query, "rx", 0.5, 0.0, 1.0)
                    ry = _qfloat(query, "ry", 0.5, 0.0, 1.0)

            if whole_map:
                out_w = 1024 if w >= h else max(256, int(round(1024 * w / max(1, h))))
                out_h = 1024 if h > w else max(256, int(round(1024 * h / max(1, w))))
                actual_span_km = round(w * cell_km, 1)
                rf = np.linspace(0.0, h - 1.0, out_h, dtype=np.float32)
                cf = np.linspace(0.0, w - 1.0, out_w, dtype=np.float32)
                map_w = map_px if w >= h else max(512, int(round(map_px * w / max(1, h))))
                map_h = map_px if h > w else max(512, int(round(map_px * h / max(1, w))))
                vis_r0, vis_r1, vis_c0, vis_c1 = 0, h, 0, w
            else:
                out_w, out_h = size, size
                # Allow bounds to extend past map edges (e.g. past ringworld rim walls)
                half_px = max(12.0, (span_km / cell_km) * 0.5)
                actual_span_km = round(half_px * 2.0 * cell_km, 1)
                rc = ry * (h - 1)
                cc = rx * (w - 1)
                rf = np.linspace(rc - half_px, rc + half_px, out_h, dtype=np.float32)
                cf = np.linspace(cc - half_px, cc + half_px, out_w, dtype=np.float32)
                map_w, map_h = map_px, map_px
            oob_r = (rf < 0.0) | (rf > (h - 1.0))
            oob_c = (cf < 0.0) | (cf > (w - 1.0))
            oob_mask = oob_r[:, None] | oob_c[None, :]
            rf_clamped = np.clip(rf, 0.0, h - 1.0)
            cf_clamped = np.clip(cf, 0.0, w - 1.0)
            r_idx = np.clip(np.round(rf_clamped).astype(np.int32), 0, h - 1)
            c_idx = np.clip(np.round(cf_clamped).astype(np.int32), 0, w - 1)

            r0_q = float(rf[0])
            r1_q = float(rf[-1])
            c0_q = float(cf[0])
            c1_q = float(cf[-1])
            sim_cell_km = actual_span_km / max(1, out_w)

            # Upscale terrain using CartoVox's native bicubic + relief_detail fractal synthesizer
            elev_c, land_c, slope_c = _upscale_terrain_with_cv_detail(
                rflds["elevation"], r0_q, r1_q, c0_q, c1_q, out_h, out_w, sim_cell_km, wrap_x=False
            )
            if np.any(oob_mask):
                elev_c = np.where(oob_mask, -9999.0, elev_c)
                land_c = land_c & ~oob_mask
                slope_c = np.where(oob_mask, 0.5, slope_c)
            lake_f = _bilinear_crop(rflds["lake"].astype(np.float32), rf_clamped, cf_clamped)
            lake_c = (lake_f >= 0.45) & land_c
            disch_c = np.where(oob_mask, 0.0, _bilinear_crop(rflds["discharge_mean_m3s"], rf_clamped, cf_clamped))
            sord_c = np.where(oob_mask, 0, _resample_crop(rflds["stream_order"], r_idx, c_idx))
            river_f = _bilinear_crop(rflds["is_river"].astype(np.float32), rf_clamped, cf_clamped)
            river_c = (river_f >= 0.42) & land_c & ~lake_c
            arid_c = _bilinear_crop(rflds["aridity"], rf_clamped, cf_clamped)
            precip_c = _bilinear_crop(rflds["precip_annual"], rf_clamped, cf_clamped)

            farm_c = _bilinear_crop(rflds["farming_potential"], rf_clamped, cf_clamped)
            fert_c = _bilinear_crop(rflds["soil_fertility"], rf_clamped, cf_clamped)
            phos_c = _bilinear_crop(rflds["resource_phosphate"], rf_clamped, cf_clamped)
            food_c, fish_c = _derive_food_and_fish_fields(
                land_c, lake_c, river_c, disch_c, elev_c, slope_c,
                farm_c, fert_c, phos_c, precip_c, wrap_x=False,
            )
            food_c = np.where(oob_mask, 0.0, food_c)
            fish_c = np.where(oob_mask, 0.0, fish_c)

            canopy_c = _bilinear_crop(rflds["canopy"], rf_clamped, cf_clamped)
            if float(canopy_c.max()) < 0.05:
                # Derive physical forest cover from real precipitation, aridity, treeline & slope
                f_moist = np.clip((precip_c - 320.0) / 950.0, 0.0, 1.0) * np.clip(1.25 - arid_c * 0.72, 0.0, 1.0)
                f_tree = np.clip((2600.0 - elev_c) / 950.0, 0.0, 1.0)
                f_slope = np.clip(1.0 - slope_c * 2.5, 0.2, 1.0)
                timber_c = np.where(oob_mask | ~land_c, 0.0, np.clip(f_moist * f_tree * f_slope, 0.0, 1.0))
            else:
                timber_c = np.where(oob_mask | ~land_c, 0.0, np.clip(canopy_c, 0.0, 1.0))
            salt_c = np.where(oob_mask, 0.0, np.clip(_bilinear_crop(rflds["resource_evaporites"], rf_clamped, cf_clamped), 0.0, 1.0))
            metal_c = np.where(oob_mask, 0.0, np.clip(np.maximum.reduce([
                _bilinear_crop(rflds["resource_iron"], rf_clamped, cf_clamped),
                _bilinear_crop(rflds["resource_banded_iron"], rf_clamped, cf_clamped),
                _bilinear_crop(rflds["resource_copper"], rf_clamped, cf_clamped),
            ]), 0.0, 1.0))
            coal_c = np.where(oob_mask, 0.0, np.clip(_bilinear_crop(rflds["resource_coal"], rf_clamped, cf_clamped), 0.0, 1.0))
            oil_c = np.where(oob_mask, 0.0, np.clip(np.maximum(
                _bilinear_crop(rflds["resource_hydrocarbons"], rf_clamped, cf_clamped),
                _bilinear_crop(rflds["resource_offshore_hydrocarbons"], rf_clamped, cf_clamped),
            ), 0.0, 1.0))
            precious_c = np.where(oob_mask, 0.0, np.clip(np.maximum(
                _bilinear_crop(rflds["resource_precious"], rf_clamped, cf_clamped),
                _bilinear_crop(rflds["resource_diamonds"], rf_clamped, cf_clamped),
            ), 0.0, 1.0))
            energy_c = np.maximum.reduce([coal_c, oil_c, salt_c, precious_c])

            water_u8 = np.zeros((out_h, out_w), dtype=np.uint8)
            water_u8[~land_c] = 4
            water_u8[lake_c] = 3
            major_riv = land_c & ~lake_c & ((disch_c >= 80.0) | (sord_c >= 4))
            minor_riv = land_c & ~lake_c & (river_c | (disch_c >= 12.0)) & ~major_riv
            water_u8[minor_riv] = 1
            water_u8[major_riv] = 2
            water_u8[oob_mask] = 5  # 5 = out-of-bounds void (past ringworld rim wall)

            disch_u8 = np.clip(np.round(np.log1p(np.maximum(0.0, disch_c)) / 9.5 * 255.0), 0, 255).astype(np.uint8)
            slope_u8 = np.clip(np.round(slope_c * 1000.0), 0, 255).astype(np.uint8)
            elev_i16 = np.clip(np.round(elev_c), -12000, 12000).astype(np.int16)
            wild_c = np.where(oob_mask, 0.0, _derive_wilderness_field(land_c, lake_c, elev_c, slope_c, timber_c, arid_c))
            arid_u8 = np.clip(np.round(np.clip(arid_c, 0.0, 2.5) / 2.5 * 255.0), 0, 255).astype(np.uint8)
            wild_u8 = np.clip(np.round(wild_c * 255.0), 0, 255).astype(np.uint8)
            wu_i8 = np.full((out_h, out_w), 90, dtype=np.int8)
            wv_i8 = np.zeros((out_h, out_w), dtype=np.int8)

            # Coastal shelf fishery mask (~6 px band off dry land, excluding void)
            dry_m = land_c & ~lake_c
            coast_b = np.zeros_like(dry_m, dtype=bool)
            for dy in (-6, -3, 0, 3, 6):
                for dx in (-6, -3, 0, 3, 6):
                    if dx == 0 and dy == 0:
                        continue
                    coast_b |= np.roll(np.roll(dry_m, dy, axis=0), dx, axis=1)
            fish_area = np.where((water_u8 == 4) & coast_b, fish_c, 0.0)

            nodes = _extract_resource_nodes(
                land_c, lake_c,
                {"food": food_c, "fish": fish_c, "timber": timber_c, "salt": salt_c,
                 "metal": metal_c, "coal": coal_c, "oil": oil_c, "precious": precious_c},
                slope_c, max_per_kind=max_per_kind,
            )
            if map_style == "none":
                map_url = None
                backdrop_url = None
            else:
                # Render visual relief directly from the upscaled CV relief_detail terrain so
                # visual coastlines, ridges, and rivers match the upscaled simulation 1:1!
                map_url = _render_region_relief_jpeg(
                    elev_c, land_c, water_u8, food_c, timber_c, arid_c,
                    out_w=map_w, out_h=map_h,
                )
                if whole_map:
                    backdrop_url = None
                else:
                    # Full-continent seamless backdrop so the canvas extends beyond the active sim box
                    bw = 1920 if w >= h else max(480, int(round(1920 * w / max(1, h))))
                    bh = 1920 if h > w else max(480, int(round(1920 * h / max(1, w))))
                    bw_u8 = np.zeros((h, w), dtype=np.uint8)
                    bw_u8[~rflds["land"]] = 4
                    bw_u8[rflds["lake"]] = 3
                    backdrop_url = _render_region_relief_jpeg(
                        rflds["elevation"], rflds["land"], bw_u8,
                        rflds["farming_potential"], rflds["canopy"], rflds["aridity"],
                        out_w=bw, out_h=bh,
                    )
            sim_rect_norm = {
                "x0": round(c0_q / max(1, w - 1), 5),
                "y0": round(r0_q / max(1, h - 1), 5),
                "x1": round(c1_q / max(1, w - 1), 5),
                "y1": round(r1_q / max(1, h - 1), 5),
            }
            rivers = _extract_region_vector_rivers(
                world_dir, int(req_region), rinfo["frame"], r0_q, r1_q, c0_q, c1_q, out_h, out_w
            )
            lat0 = float(fr.get("lat0") or 0.0)
            lon0 = float(fr.get("lon0") or 0.0)
            u0 = c0_q / max(1, w - 1)
            u1 = c1_q / max(1, w - 1)
            v0 = r0_q / max(1, h - 1)
            v1 = r1_q / max(1, h - 1)
            if "lat0" in fr and "x_min_km" in fr:
                nw = frame_from_fraction(fr, u0, v0)
                se = frame_from_fraction(fr, u1, v1)
                ne = frame_from_fraction(fr, u1, v0)
                sw = frame_from_fraction(fr, u0, v1)
                ctr = frame_from_fraction(fr, (u0 + u1) * 0.5, (v0 + v1) * 0.5)
                pts = [p for p in (nw, se, ne, sw) if p is not None]
                b_lat_n = max(p[0] for p in pts) if pts else lat0 + 5.0
                b_lat_s = min(p[0] for p in pts) if pts else lat0 - 5.0
                b_lon_w = min(p[1] for p in pts) if pts else lon0 - 5.0
                b_lon_e = max(p[1] for p in pts) if pts else lon0 + 5.0
                c_lat, c_lon = (ctr[0], ctr[1]) if ctr is not None else (lat0, lon0)
                proj_meta = {"mode": "frame", "frame": fr, "u0": round(u0, 6), "u1": round(u1, 6), "v0": round(v0, 6), "v1": round(v1, 6)}
            else:
                b_lat_n, b_lat_s, b_lon_w, b_lon_e = lat0 + 5.0, lat0 - 5.0, lon0 - 5.0, lon0 + 5.0
                c_lat, c_lon = lat0, lon0
                proj_meta = None
            return JsonResponse({
                "world": meta,
                "region": int(req_region),
                "region_name": rinfo["name"],
                "width": out_w,
                "height": out_h,
                "span_km": actual_span_km,
                "cell_km": round(actual_span_km / out_w, 3),
                "wrap_x": False,
                "wrap_y": False,
                "projection": proj_meta,
                "center": {"lat": round(c_lat, 4), "lon": round(c_lon, 4), "rx": round(rx, 4), "ry": round(ry, 4)},
                "bounds": {"lat_n": round(b_lat_n, 4), "lat_s": round(b_lat_s, 4), "lon_w": round(b_lon_w, 4), "lon_e": round(b_lon_e, 4)},
                "elevation_i16_b64": _b64(elev_i16),
                "slope_u8_b64": _b64(slope_u8),
                "water_u8_b64": _b64(water_u8),
                "discharge_u8_b64": _b64(disch_u8),
                "food_u8_b64": _b64(np.clip(np.round(food_c * 255.0), 0, 255).astype(np.uint8)),
                "fish_u8_b64": _b64(np.clip(np.round(fish_area * 255.0), 0, 255).astype(np.uint8)),
                "timber_u8_b64": _b64(np.clip(np.round(timber_c * 255.0), 0, 255).astype(np.uint8)),
                "metal_u8_b64": _b64(np.clip(np.round(metal_c * 255.0), 0, 255).astype(np.uint8)),
                "energy_u8_b64": _b64(np.clip(np.round(energy_c * 255.0), 0, 255).astype(np.uint8)),
                "wilderness_u8_b64": _b64(wild_u8),
                "aridity_u8_b64": _b64(arid_u8),
                "wind_u_i8_b64": _b64(wu_i8),
                "wind_v_i8_b64": _b64(wv_i8),
                "map_image_data_url": map_url,
                "backdrop_image_data_url": backdrop_url,
                "sim_rect_norm": sim_rect_norm,
                "rivers": rivers,
                "nodes": nodes,
            })

    npz_fields = _load_world_npz_cached(npz_path)
    if "elevation" not in npz_fields:
        return JsonResponse({"error": "elevation field missing in world_data.npz"}, 404)
    elev = np.asarray(npz_fields["elevation"], dtype=np.float32)
    h, w = elev.shape

    radius_km = float(meta.get("radius_km") or 6371.0)
    is_flat = bool(meta.get("is_flat"))
    if not is_flat:
        span_km = min(span_km, math.pi * radius_km)     # a small planet: half way round
    wrap_x_world = bool(meta.get("wrap_x", True))
    wrap_y_world = bool(meta.get("wrap_y", False))
    if whole_map and is_flat:
        w_km = float(meta.get("flat_width_km") or 12000.0)
        h_km = float(meta.get("flat_height_km") or 2000.0)
        aspect = max(1.0, min(12.0, w_km / max(1.0, h_km)))
        # Keep out_w * out_h <= 1,000,000 (e.g. 2400x400 for 6:1 12000x2000 km ringworld)
        out_w = max(256, min(2400, int(round(math.sqrt(960000.0 * aspect)))))
        out_h = max(160, min(1024, int(round(out_w / aspect))))
        lat_n, lat_s = 90.0, -90.0
        lon, dlon = 0.0, 180.0
        r0_f, r1_f = 0.0, float(h - 1)
        c0_f, c1_f = 0.0, float(w - 1)
        span_km = round(w_km, 1)
        map_w = min(2400, map_px)
        map_h = max(256, min(map_px, int(round(map_w * out_h / max(1, out_w)))))
    elif whole_map:
        out_w = 1024
        out_h = max(256, min(1024, int(round(1024 * h / max(1, w)))))
        lat_n, lat_s = 82.0, -82.0
        lon, dlon = 0.0, 180.0
        r0_f = max(0.0, (90.0 - lat_n) / 180.0 * (h - 1))
        r1_f = min(h - 1.0, (90.0 - lat_s) / 180.0 * (h - 1))
        c0_f, c1_f = 0.0, float(w - 1)
        span_km = round(2.0 * math.pi * radius_km, 1)
        map_w = map_px
        map_h = max(384, min(map_px, int(round(map_px * out_h / out_w))))
    elif is_flat or (w / max(1, h) > 2.6):
        out_w, out_h = size, size
        map_w, map_h = map_px, map_px
        h_km = float(meta.get("flat_height_km") or 2800.0)
        half_px = max(3.5, min(h * 0.49, (span_km / max(200.0, h_km)) * (h * 0.49)))
        rc = (90.0 - lat) / 180.0 * (h - 1)
        rc = max(half_px, min(h - 1.0 - half_px, rc))
        r0_f, r1_f = rc - half_px, rc + half_px
        c_center = ((lon + 180.0) / 360.0) * w
        c0_f, c1_f = c_center - half_px, c_center + half_px
        lat_n = 90.0 - (r0_f / max(1, h - 1)) * 180.0
        lat_s = 90.0 - (r1_f / max(1, h - 1)) * 180.0
        dlon = (half_px / max(1, w)) * 360.0
    else:
        out_w, out_h = size, size
        map_w, map_h = map_px, map_px
        km_per_deg_lat = (math.pi * radius_km) / 180.0
        dlat = (span_km / km_per_deg_lat) * 0.5
        cos_lat = max(0.2, math.cos(math.radians(lat)))
        dlon = (span_km / (km_per_deg_lat * cos_lat)) * 0.5

        lat_n = min(89.5, lat + dlat)
        lat_s = max(-89.5, lat - dlat)
        r0_f = max(0.0, min(h - 2.0, (90.0 - lat_n) / 180.0 * (h - 1)))
        r1_f = max(r0_f + 1.0, min(h - 1.0, (90.0 - lat_s) / 180.0 * (h - 1)))

        c_center = ((lon + 180.0) / 360.0) * w
        c_half = (dlon / 360.0) * w
        c0_f, c1_f = c_center - c_half, c_center + c_half

    rf = np.linspace(r0_f, r1_f, out_h, dtype=np.float32)
    cf = np.linspace(c0_f, c1_f, out_w, dtype=np.float32)
    oob_r = (rf < 0.0) | (rf > (h - 1.0)) if not wrap_y_world else np.zeros(out_h, dtype=bool)
    oob_c = (cf < 0.0) | (cf > (w - 1.0)) if not wrap_x_world else np.zeros(out_w, dtype=bool)
    oob_w_mask = oob_r[:, None] | oob_c[None, :]
    rf_clamped = np.clip(rf, 0.0, h - 1.0)
    cf_clamped = np.mod(cf, w) if wrap_x_world else np.clip(cf, 0.0, w - 1.0)
    r_idx = np.clip(np.round(rf_clamped).astype(np.int32), 0, h - 1)
    c_idx = np.mod(np.round(cf_clamped).astype(np.int32), w) if wrap_x_world else np.clip(np.round(cf_clamped).astype(np.int32), 0, w - 1)

    sim_cell_km = span_km / max(1, out_w)
    elev_c, land_c, slope_c = _upscale_terrain_with_cv_detail(
        elev, r0_f, r1_f, c0_f, c1_f, out_h, out_w, sim_cell_km, wrap_x=wrap_x_world
    )
    if np.any(oob_w_mask):
        elev_c = np.where(oob_w_mask, -9999.0, elev_c)
        land_c = land_c & ~oob_w_mask
        slope_c = np.where(oob_w_mask, 0.5, slope_c)
    lake_f = _bilinear_crop(_safe_dict_field(npz_fields, "lake", (h, w), bool).astype(np.float32), rf_clamped, cf_clamped)
    lake_c = (lake_f >= 0.45) & land_c
    river_f = _bilinear_crop(_safe_dict_field(npz_fields, "is_river", (h, w), bool).astype(np.float32), rf_clamped, cf_clamped)
    river_c = (river_f >= 0.42) & land_c & ~lake_c
    disch_c = _bilinear_crop(_safe_dict_field(npz_fields, "discharge_mean_m3s", (h, w), np.float32), rf_clamped, cf_clamped)
    sord_c = _resample_crop(_safe_dict_field(npz_fields, "stream_order", (h, w), np.int16), r_idx, c_idx)

    farm_c = _bilinear_crop(_safe_dict_field(npz_fields, "farming_potential", (h, w), np.float32), rf_clamped, cf_clamped)
    fert_c = _bilinear_crop(_safe_dict_field(npz_fields, "soil_fertility", (h, w), np.float32), rf_clamped, cf_clamped)
    precip_c = _bilinear_crop(_safe_dict_field(npz_fields, "precip_annual", (h, w), np.float32), rf_clamped, cf_clamped)
    arid_c = _bilinear_crop(_safe_dict_field(npz_fields, "aridity", (h, w), np.float32), rf_clamped, cf_clamped)
    phos_c = _bilinear_crop(_safe_dict_field(npz_fields, "resource_phosphate", (h, w), np.float32), rf_clamped, cf_clamped)
    food_c, fish_c = _derive_food_and_fish_fields(
        land_c, lake_c, river_c, disch_c, elev_c, slope_c,
        farm_c, fert_c, phos_c, precip_c, wrap_x=wrap_x_world,
    )
    timber_c = np.clip(_bilinear_crop(_safe_dict_field(npz_fields, "canopy", (h, w), np.float32), rf_clamped, cf_clamped), 0.0, 1.0)

    salt_pan_c = _resample_crop(_safe_dict_field(npz_fields, "salt_pan", (h, w), bool), r_idx, c_idx).astype(np.float32)
    evap_c = _bilinear_crop(_safe_dict_field(npz_fields, "resource_evaporites", (h, w), np.float32), rf_clamped, cf_clamped)
    salt_c = np.clip(np.maximum(evap_c, salt_pan_c * 0.85), 0.0, 1.0)

    metal_c = np.clip(
        np.maximum.reduce([
            _bilinear_crop(_safe_dict_field(npz_fields, "resource_iron", (h, w), np.float32), rf_clamped, cf_clamped),
            _bilinear_crop(_safe_dict_field(npz_fields, "resource_banded_iron", (h, w), np.float32), rf_clamped, cf_clamped),
            _bilinear_crop(_safe_dict_field(npz_fields, "resource_copper", (h, w), np.float32), rf_clamped, cf_clamped),
        ]),
        0.0, 1.0,
    )
    coal_c = np.clip(_bilinear_crop(_safe_dict_field(npz_fields, "resource_coal", (h, w), np.float32), rf_clamped, cf_clamped), 0.0, 1.0)
    oil_c = np.clip(
        np.maximum(
            _bilinear_crop(_safe_dict_field(npz_fields, "resource_hydrocarbons", (h, w), np.float32), rf_clamped, cf_clamped),
            _bilinear_crop(_safe_dict_field(npz_fields, "resource_offshore_hydrocarbons", (h, w), np.float32), rf_clamped, cf_clamped),
        ),
        0.0, 1.0,
    )
    precious_c = np.clip(
        np.maximum(
            _bilinear_crop(_safe_dict_field(npz_fields, "resource_precious", (h, w), np.float32), rf_clamped, cf_clamped),
            _bilinear_crop(_safe_dict_field(npz_fields, "resource_diamonds", (h, w), np.float32), rf_clamped, cf_clamped),
        ),
        0.0, 1.0,
    )
    energy_c = np.maximum.reduce([coal_c, oil_c, salt_c, precious_c])

    wind_u_c = _bilinear_crop(_safe_dict_field(npz_fields, "wind_u", (h, w), np.float32), rf_clamped, cf_clamped)
    wind_v_c = _bilinear_crop(_safe_dict_field(npz_fields, "wind_v", (h, w), np.float32), rf_clamped, cf_clamped)
    wmag = np.maximum(1e-4, np.hypot(wind_u_c, wind_v_c))
    wu_i8 = np.clip(np.round((wind_u_c / wmag) * 120.0), -127, 127).astype(np.int8)
    wv_i8 = np.clip(np.round((wind_v_c / wmag) * 120.0), -127, 127).astype(np.int8)

    map_image_data_url = (
        None if map_style == "none"
        else _crop_world_map_png(world_dir, map_style, r0_f / h, r1_f / h, c0_f / w, c1_f / w, out_w=map_w, out_h=map_h)
    )
    backdrop_world_url = (
        None if (map_style == "none" or whole_map)
        else _crop_world_map_png(world_dir, map_style, 0.0, 1.0, 0.0, 1.0, out_w=1920, out_h=960)
    )
    sim_rect_world = {
        "x0": round(c0_f / max(1, w), 5),
        "y0": round(r0_f / max(1, h), 5),
        "x1": round(c1_f / max(1, w), 5),
        "y1": round(r1_f / max(1, h), 5),
    }

    # Water classification: 0=land, 1=river, 2=major_river, 3=lake, 4=sea
    water_u8 = np.zeros((out_h, out_w), dtype=np.uint8)
    water_u8[~land_c] = 4
    water_u8[lake_c] = 3
    major_riv = land_c & ~lake_c & ((disch_c >= 80.0) | (sord_c >= 4))
    minor_riv = land_c & ~lake_c & (river_c | (disch_c >= 12.0)) & ~major_riv
    water_u8[minor_riv] = 1
    water_u8[major_riv] = 2
    if np.any(oob_w_mask):
        water_u8[oob_w_mask] = 5

    disch_u8 = np.clip(np.round(np.log1p(np.maximum(0.0, disch_c)) / 9.5 * 255.0), 0, 255).astype(np.uint8)
    slope_u8 = np.clip(np.round(slope_c * 1000.0), 0, 255).astype(np.uint8)
    elev_i16 = np.clip(np.round(elev_c), -12000, 12000).astype(np.int16)
    wild_w = _derive_wilderness_field(land_c, lake_c, elev_c, slope_c, timber_c, arid_c)
    arid_u8_w = np.clip(np.round(np.clip(arid_c, 0.0, 2.5) / 2.5 * 255.0), 0, 255).astype(np.uint8)
    wild_u8_w = np.clip(np.round(wild_w * 255.0), 0, 255).astype(np.uint8)

    dry_mw = land_c & ~lake_c
    coast_bw = np.zeros_like(dry_mw, dtype=bool)
    for dy in (-6, -3, 0, 3, 6):
        for dx in (-6, -3, 0, 3, 6):
            if dx == 0 and dy == 0:
                continue
            coast_bw |= np.roll(np.roll(dry_mw, dy, axis=0), dx, axis=1)
    fish_area_w = np.where((water_u8 == 4) & coast_bw, fish_c, 0.0)

    nodes = _extract_resource_nodes(
        land_c,
        lake_c,
        {
            "food": food_c,
            "fish": fish_c,
            "timber": timber_c,
            "salt": salt_c,
            "metal": metal_c,
            "coal": coal_c,
            "oil": oil_c,
            "precious": precious_c,
        },
        slope_c,
        max_per_kind=max_per_kind,
    )

    return JsonResponse({
        "world": meta,
        "width": out_w,
        "height": out_h,
        "span_km": round(span_km, 1),
        "cell_km": round(span_km / out_w, 3),
        "wrap_x": bool(whole_map and wrap_x_world),
        "wrap_y": bool(whole_map and wrap_y_world),
        "projection": None,
        "center": {"lat": round(lat, 3), "lon": round(lon, 3)},
        "bounds": {
            "lat_n": round(lat_n, 4),
            "lat_s": round(lat_s, 4),
            "lon_w": round(lon - dlon, 4),
            "lon_e": round(lon + dlon, 4),
        },
        "elevation_i16_b64": _b64(elev_i16),
        "slope_u8_b64": _b64(slope_u8),
        "water_u8_b64": _b64(water_u8),
        "discharge_u8_b64": _b64(disch_u8),
        "food_u8_b64": _b64(np.clip(np.round(food_c * 255.0), 0, 255).astype(np.uint8)),
        "fish_u8_b64": _b64(np.clip(np.round(fish_area_w * 255.0), 0, 255).astype(np.uint8)),
        "timber_u8_b64": _b64(np.clip(np.round(timber_c * 255.0), 0, 255).astype(np.uint8)),
        "metal_u8_b64": _b64(np.clip(np.round(metal_c * 255.0), 0, 255).astype(np.uint8)),
        "energy_u8_b64": _b64(np.clip(np.round(energy_c * 255.0), 0, 255).astype(np.uint8)),
        "wilderness_u8_b64": _b64(wild_u8_w),
        "aridity_u8_b64": _b64(arid_u8_w),
        "wind_u_i8_b64": _b64(wu_i8),
        "wind_v_i8_b64": _b64(wv_i8),
        "map_image_data_url": map_image_data_url,
        "backdrop_image_data_url": backdrop_world_url,
        "sim_rect_norm": sim_rect_world,
        "nodes": nodes,
    })


def _safe_filename(text: Any, fallback: str = "Entry", limit: int = 72) -> str:
    from world.windows_safe import windows_safe_name
    title = unicodedata.normalize("NFC", str(text or ""))
    cleaned = re.sub(r"[^\w ()-]+", "-", title).strip(" .-")
    return windows_safe_name(re.sub(r" +", " ", cleaned)[:limit].strip(" .-") or fallback)


def _safe_slug(text: Any, limit: int = 56) -> str:
    """Keep the Compendium's Unicode letters, including wholly non-Latin titles."""
    from world.codex import _slug
    from world.windows_safe import windows_safe_name
    title = unicodedata.normalize("NFC", str(text or "").lower())
    stem = _slug(re.sub(r"[^\w-]+", "-", title))
    stem = re.sub(r"-+", "-", stem).strip("-_")[:limit].strip("-_")
    return windows_safe_name(stem or "run-" + hashlib.sha256(title.encode()).hexdigest()[:16])


def _pin_prefix(slug: str) -> str:
    # Hotspot IDs are ASCII. Folder names and the links pointing to them
    # stay readable. Keep short existing ASCII IDs on a repeat save.
    token = slug if slug.isascii() and len(slug) <= 48 else hashlib.sha256(slug.encode()).hexdigest()[:32]
    return f"esim_{token}_"


# The engine stores stable kinds, while the Compendium shows their labels.
_KINDS = {
    "war": "War", "diplomacy": "Diplomacy", "governance": "Government",
    "organization": "Organisation", "poi": "Great work", "migration": "Migration",
    "conquest": "Conquest", "plague": "Plague", "drought": "Drought", "disaster": "Disaster",
    "capital": "Capital", "provincial_capital": "Provincial capital",
    "settlement": "Settlement", "ruin": "Ruin", "event": "Event",
}


#: The committed runs: one authored file per world (world/storage.py
#: AUTHORED_FILES, world/manifest.py AUTHORITATIVE_FILES, NOT_RESTORED).
REGISTRY_FILE = "empire_vaults.json"
#: Where a Compendium page a re-commit replaces is kept, inside the world
#: (world/storage.py counts ``revisions`` as safety copies).
_BACKUP_DIR = os.path.join("revisions", "empire-chronicles")


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _write_text(path: str, content: str, *, world_dir: str, written: dict[str, str]) -> None:
    """Write a page atomically; one the author has edited is kept first under
    the world's revisions, beside any kept before it, so their edits to a
    re-committed run survive every later save. ``written`` is the registry's
    digest of each page as this route last wrote it."""
    from world.windows_safe import atomic_write_text

    os.makedirs(os.path.dirname(path), exist_ok=True)
    rel = os.path.relpath(os.path.abspath(path), os.path.abspath(world_dir)).replace(os.sep, "/")
    before, written[rel] = written.get(rel), _digest(content)
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as fh:
                found = fh.read()
        except (OSError, UnicodeDecodeError):
            found = None
        if found == content:
            return
        if found is None or _digest(found) != before:
            stem, extension = os.path.splitext(os.path.join(world_dir, _BACKUP_DIR, rel))
            backup, copy = stem + extension, 1
            while os.path.exists(backup):
                copy += 1
                backup = f"{stem}-{copy}{extension}"
            os.makedirs(os.path.dirname(backup), exist_ok=True)
            shutil.copy2(path, backup)
    atomic_write_text(path, content)


def _drop_gone_empire_pages(world_dir: str, run_slug: str, current: set[str],
                            written: dict[str, str]) -> list[str]:
    """Drop this run's empire pages that the new save no longer writes.

    A page is removed only when the registry digest shows the author never
    changed it. A page the author edited is left, and named in the list
    returned so the answer can say so."""
    prefix = f"codex/Empire Chronicles/{run_slug}/Empires/"
    left: list[str] = []
    for rel in list(written):
        if not isinstance(rel, str) or not rel.startswith(prefix) or rel in current:
            continue
        path = os.path.join(world_dir, rel.replace("/", os.sep))
        recorded = written.get(rel)
        if not os.path.isfile(path):
            written.pop(rel, None)
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                found = fh.read()
        except (OSError, UnicodeDecodeError):
            found = None
        if found is not None and isinstance(recorded, str) and _digest(found) == recorded:
            os.remove(path)
            written.pop(rel, None)
        else:
            left.append(rel)
    return left


def _chron_root(world_dir: str) -> str:
    return os.path.join(world_dir, "codex", "Empire Chronicles")


def _vault_registry_path(world_dir: str) -> str:
    return os.path.join(world_dir, REGISTRY_FILE)


def _load_vault_registry(world_dir: str) -> dict[str, Any]:
    try:
        with open(_vault_registry_path(world_dir), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {"version": 1, "vaults": {}}
    if isinstance(data, dict) and isinstance(data.get("vaults"), dict):
        return data
    return {"version": 1, "vaults": {}}


def get_empire_lore(
    _world_id: str,
    world_dir: str,
    _query: Query,
    _params: Mapping[str, str],
) -> JsonResponse:
    """Return committed Empire Chronicles vault registry + hotspot pin budget + 1.3.1 calendar eras."""
    from world import world_hotspots
    from world import calendar_eras

    reg = _load_vault_registry(world_dir)
    vaults = sorted(
        reg.get("vaults", {}).values(),
        key=lambda v: (int(v.get("world_start", 0)), int(v.get("world_end", 0)), str(v.get("run_title", ""))),
    )
    try:
        hs = world_hotspots.read_file(world_dir)
        existing_pins = len(hs.get("pins") or [])
    except (OSError, ValueError):
        existing_pins = 0
    try:
        cal_doc = calendar_eras.read(world_dir)
        eras = cal_doc.get("eras") if isinstance(cal_doc, Mapping) else []
    except (OSError, ValueError):
        eras = []
    return JsonResponse({
        "vaults": vaults,
        "existing_pins": existing_pins,
        "max_pins": world_hotspots.MAX_PINS,
        "regional_maps": world_hotspots.regional_maps(world_dir),
        "calendar_eras": eras,
    })


def post_empire_lore(
    _world_id: str,
    world_dir: str,
    body: Mapping[str, Any],
    _context: Mapping[str, Any],
) -> JsonResponse:
    """Persist an Empire Sim vault run as granular Compendium wiki pages + map hotspot pins."""
    from world import world_hotspots
    from world.manager import invalidate_search_index
    from world.manifest import atomic_write_json, preserve_unreadable_json
    from world.ui_text import Figure, Text, error_body, language, say

    try:
        if not isinstance(body, Mapping):
            raise ValueError(Text("The Empire Builder sent nothing to save."))

        code = language(body.get("language") or body.get("lang"))

        def tr(key, **values):
            return say(Text(str(key), **values), code)

        def number(value):
            return Figure(value, ",").said(code)

        def year(value, era):
            return f"{number(value)} {era}".strip()

        def field(label, value):
            return f"- **{tr(label)}** {value}"

        def kind(value):
            return tr(_KINDS.get(str(value), value))

        run_title = str(body.get("run_title") or "").strip()[:160] or tr("Regional chronicle")
        run_slug = _safe_slug(body.get("run_slug") or run_title)
        region_label = str(body.get("region_label") or "").strip()[:120] or tr("Region")
        map_id = str(body.get("map_id") or "").strip() or None

        from world import calendar_eras

        epoch = body.get("epoch") if isinstance(body.get("epoch"), Mapping) else {}
        cal_name = str(epoch.get("calendar_name") or "Custom").strip()[:80]
        era_abbr = str(epoch.get("era_abbr") or "AE").strip()[:24]
        try:
            year_zero_offset = int(epoch.get("year_zero_offset") or 0)
            sim_year = max(0, int(epoch.get("sim_year") or 0))
        except (TypeError, ValueError) as exc:
            raise ValueError(Text("The calendar year to save from is not a whole number.")) from exc
        reckoning = calendar_eras.load(world_dir)
        eras = (reckoning or {}).get("eras") or []
        # The world calendar is author data and wins over a browser's stale or
        # local epoch: every year shown, written and pinned uses its offset.
        if eras:
            first_era = eras[0]
            year_zero_offset = int(first_era.get("first", 0)) - int(first_era.get("start", 0))
            cal_name = str(first_era.get("name") or cal_name).strip()[:80]
            era_abbr = str(first_era.get("short") or first_era.get("name") or era_abbr).strip()[:24]

        def era_for(value):
            if eras:
                era = calendar_eras.era_for(reckoning, int(value))
                if era:
                    return str(era.get("short") or era.get("name") or era_abbr).strip()
            return era_abbr

        def year_number(value):
            return (calendar_eras.number(reckoning, int(value)) if eras
                    else year_zero_offset + int(value))

        def year(value):
            mark = era_for(value)
            shown = number(year_number(value))
            return f"{shown} {mark}".strip()

        def shown(value, mark):
            return f"{number(value)} {mark}".strip()

        world_start = year_number(0)
        world_end = year_number(sim_year)
        committed_at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")

        raw_empires = body.get("empires") if isinstance(body.get("empires"), list) else []
        raw_events = body.get("events") if isinstance(body.get("events"), list) else []
        raw_pins = body.get("pins") if isinstance(body.get("pins"), list) else []

        # The pin budget is checked before any page is written, so a run that
        # cannot be pinned leaves the Compendium as it was.
        before_pins = world_hotspots.read_file(world_dir).get("pins") or []
        prefix = _pin_prefix(run_slug)

        def belongs_to_run(pin):
            head, _, index = str(pin.get("id", "")).rpartition("_")
            return head + "_" == prefix and index.isdecimal()

        kept_count = sum(1 for p in before_pins if not belongs_to_run(p))
        if kept_count + sum(1 for p in raw_pins if isinstance(p, Mapping)) > world_hotspots.MAX_PINS:
            raise ValueError(Text("Too many map pins: a world keeps at most {limit}. Choose fewer places to pin.",
                                  limit=world_hotspots.MAX_PINS))

        # An unreadable registry is set aside, never written over.
        preserve_unreadable_json(_vault_registry_path(world_dir))
        reg = _load_vault_registry(world_dir)
        written = reg.get("pages") if isinstance(reg.get("pages"), dict) else {}
        reg["pages"] = written

        chron_root = _chron_root(world_dir)
        run_dir = os.path.join(chron_root, run_slug)
        emp_dir = os.path.join(run_dir, "Empires")
        loc_dir = os.path.join(run_dir, "Locations")
        os.makedirs(emp_dir, exist_ok=True)
        os.makedirs(loc_dir, exist_ok=True)

        chronicle_rel = f"codex/Empire Chronicles/{run_slug}/Chronicle.md"
        timeline_rel = "codex/Empire Chronicles/_Vault_Timeline.md"

        # 1) Write individual Empire pages cleanly without filename collisions
        used_emp_stems: set[str] = set()
        emp_page_map: dict[str, tuple[int, str]] = {}  # name -> (population, path)
        for idx, emp in enumerate(raw_empires):
            if not isinstance(emp, Mapping):
                continue
            ename = str(emp.get("name") or tr("Empire {number}", number=idx + 1)).strip()[:100]
            stem = _safe_filename(ename, f"Empire-{idx + 1}")
            base_stem = stem
            n_try = 2
            while stem.lower() in used_emp_stems:
                stem = f"{base_stem} ({n_try})"
                n_try += 1
            used_emp_stems.add(stem.lower())
            rel_path = f"codex/Empire Chronicles/{run_slug}/Empires/{stem}.md"

            gov = str(emp.get("governance_name") or emp.get("governance") or "Chiefdom")
            temp = str(emp.get("temperament") or "Neutral")
            tech = str(emp.get("tech_name") or tr("Level {level}", level=emp.get("tech_tier", 0)))
            ethos_list = [tr(str(x)) for x in (emp.get("ethos") or []) if x]
            ruler = emp.get("ruler") if isinstance(emp.get("ruler"), Mapping) else {}
            ruler_line = (
                f"{tr(ruler.get('title') or 'Leader')} {ruler.get('name') or tr('Unknown')} "
                f"({ruler.get('dynasty') or tr('Unknown')})" if ruler else tr("Unspecified")
            )
            pop_now = int(emp.get("pop") or 0)
            emp_page_map[ename] = (pop_now, rel_path)
            town_cnt = int(emp.get("towns") or 0)
            cap_name = str(emp.get("capital_name") or tr("Capital"))

            reigns = emp.get("reign_history") if isinstance(emp.get("reign_history"), list) else []
            reign_lines = [
                f"- **{year(int(r.get('startYear', 0)))}–"
                f"{year(int(r.get('endYear', sim_year)))}**: "
                f"{tr(r.get('title') or 'Leader')} {r.get('name', '')} ({r.get('dynasty', '')}) — {tr(r.get('reason') or 'Unknown')}"
                for r in reigns[-16:] if isinstance(r, Mapping)
            ]

            emp_events = [
                ev for ev in raw_events
                if isinstance(ev, Mapping) and (ename in str(ev.get("title") or ""))
            ]
            ev_lines = [
                f"- **{year(int(ev.get('sim_year', 0)))}** "
                f"*({kind(ev.get('kind') or 'event')})*: {ev.get('title', '')}"
                for ev in emp_events[:60]
            ]

            md_lines = [
                "---",
                "type: empire_dossier",
                f"run_id: {run_slug}",
                f"chronicle: {json.dumps(f'[[{chronicle_rel}|{run_title}]]', ensure_ascii=False)}",
                f"empire: {json.dumps(ename)}",
                f"governance: {json.dumps(gov)}",
                f"temperament: {json.dumps(temp)}",
                f"tech_tier: {json.dumps(tech)}",
                f"world_span: \"{world_start}..{world_end} {era_for(sim_year)}\"",
                "---",
                "",
                f"# {ename}",
                "",
                f"> [[{chronicle_rel}|{run_title}]] · {year(0)} – {year(sim_year)}",
                "",
                "## " + tr("Realm profile"),
                field("Capital", f"[[{cap_name}]]"),
                field("Government", tr(gov)),
                field("Current ruler", ruler_line),
                field("Temperament", tr(temp)),
                field("Technology", tr(tech)),
                field("Cultural values", ", ".join(ethos_list) or tr("Balanced")),
                "",
                "## " + tr("At the end of the run"),
                field("Population", number(pop_now)),
                field("Settlements", number(town_cnt)),
                "",
                "## " + tr("Rulers and dynasties"),
                *(reign_lines or [tr("No earlier reigns recorded.")]),
                "",
                "## " + tr("Major events"),
                *(ev_lines or [tr("No events recorded.")]),
                "",
            ]
            _write_text(os.path.join(emp_dir, f"{stem}.md"), "\n".join(md_lines), world_dir=world_dir, written=written)

        # 2) Write individual Location pages & prepare hotspot pins
        used_loc_stems: set[str] = set()
        location_entries: list[dict[str, Any]] = []
        new_pins: list[dict[str, Any]] = []
        valid_maps = world_hotspots.regional_maps(world_dir)
        if map_id and map_id not in valid_maps:
            raise ValueError(Text("That regional map is not in this world. Reload hotspots and try again."))

        for idx, pin in enumerate(raw_pins):
            if not isinstance(pin, Mapping):
                continue
            lat = float(pin.get("lat", 0.0))
            lon = float(pin.get("lon", 0.0))
            if not (math.isfinite(lat) and math.isfinite(lon)) or abs(lat) > 90.0:
                continue
            if abs(lon) > 180.0:            # a region across the date line counts on past it
                lon = _wrap_lon(lon)
            loc_name = str(pin.get("name") or pin.get("label") or tr("Site {number}", number=idx + 1)).strip()[:80]
            loc_kind = str(pin.get("kind") or "settlement").strip()
            arch = str(pin.get("archetype") or loc_kind)
            emp_name = str(pin.get("empire_name") or "").strip()
            pop_val = int(pin.get("pop") or 0)
            peak_pop = int(pin.get("peak_pop") or pop_val)
            founded_sim = int(pin.get("founded_sim_year") or 0)
            died_sim = pin.get("died_sim_year")
            note_txt = str(pin.get("note") or "").strip()[:480]

            stem = _safe_filename(loc_name, f"Location-{idx + 1}")
            base_stem = stem
            n_try = 2
            while stem.lower() in used_loc_stems:
                stem = f"{base_stem} ({n_try})"
                n_try += 1
            used_loc_stems.add(stem.lower())
            loc_rel_path = f"codex/Empire Chronicles/{run_slug}/Locations/{stem}.md"

            emp_link = (
                f"[[{emp_page_map[emp_name][1]}|{emp_name}]]"
                if emp_name in emp_page_map else (emp_name or tr("Independent or unclaimed"))
            )
            founded_str = year(founded_sim)
            status_str = (
                tr("Fell into ruin in {year}", year=year(int(died_sim)))
                if died_sim is not None else tr("Still active in {year}", year=year(sim_year))
            )
            classification = kind(loc_kind)
            if arch != loc_kind:
                classification += f" ({tr(pin.get('archetype_name') or arch.replace('_', ' ').title())})"
            loc_events = [
                ev for ev in raw_events
                if isinstance(ev, Mapping) and loc_name.lower() in str(ev.get("title") or "").lower()
            ]
            loc_ev_lines = [
                f"- **{year(int(ev.get('sim_year', 0)))}**: {ev.get('title', '')}"
                for ev in loc_events[:40]
            ]

            loc_md = [
                "---",
                "type: empire_location",
                f"run_id: {run_slug}",
                f"location: {json.dumps(loc_name)}",
                f"category: {json.dumps(loc_kind)}",
                f"archetype: {json.dumps(arch)}",
                f"lat: {round(lat, 5)}",
                f"lon: {round(lon, 5)}",
                f"founded_world_year: {year_number(founded_sim)}",
                f"peak_pop: {peak_pop}",
                "---",
                "",
                f"# {loc_name}",
                "",
                f"> [[{chronicle_rel}|{run_title}]]",
                "",
                "## " + tr("Location"),
                field("Coordinates", f"`{say(round(lat, 4), code)}° · {say(round(lon, 4), code)}°`"),
                field("Classification", classification),
                field("Allegiance", emp_link),
                field("Founded|year", founded_str),
                field("Status", status_str),
                field("Population", number(pop_val)),
                field("Peak population", number(peak_pop)),
                field("Notes", note_txt or tr("Recorded in the regional chronicle.")),
                "",
                "## " + tr("Local history"),
                *(loc_ev_lines or [tr("No events recorded.")]),
                "",
            ]
            _write_text(os.path.join(loc_dir, f"{stem}.md"), "\n".join(loc_md), world_dir=world_dir, written=written)

            location_entries.append({
                "name": loc_name,
                "kind": loc_kind,
                "archetype": arch,
                "lat": round(lat, 5),
                "lon": round(lon, 5),
                "empire_name": emp_name,
                "pop": pop_val,
                "peak_pop": peak_pop,
                "world_year_start": year_number(founded_sim),
                "world_year_end": year_number(died_sim if died_sim is not None else sim_year),
                "path": loc_rel_path,
            })

            pin_id = f"{prefix}{idx}"
            pin_note = f"[{year(0)}–{year(sim_year)}] {note_txt}".strip()[:500]
            pin_row: dict[str, Any] = {
                "id": pin_id,
                "label": loc_name,
                "lat": round(lat, 6),
                "lon": round(lon, 6),
                "note": pin_note,
                "target": {"kind": "article", "title": loc_name[:200], "path": loc_rel_path},
            }
            if map_id:
                pin_row["map"] = map_id
            new_pins.append(pin_row)

        # 3) Write master Chronicle.md for this vault/run
        annals_sorted = sorted(
            [ev for ev in raw_events if isinstance(ev, Mapping)],
            key=lambda ev: int(ev.get("sim_year", 0)),
        )
        annals_lines = [
            f"- **{year(int(ev.get('sim_year', 0)))}** "
            f"*[{kind(ev.get('kind') or 'event')}]* — {ev.get('title', '')}"
            for ev in annals_sorted
        ]
        emp_links_md = [
            f"- [[{rel}|{ename}]] — {tr('Population')} {number(pop)}"
            for ename, (pop, rel) in emp_page_map.items()
        ]
        loc_links_md = [
            f"- [[{le['path']}|{le['name']}]] *({kind(le['kind'])})* — "
            f"{le['empire_name'] or tr('Independent or unclaimed')}"
            for le in location_entries
        ]
        calendar = tr("Custom era") if cal_name == "Custom" else cal_name
        chron_md = [
            "---",
            "type: empire_chronicle",
            f"run_id: {run_slug}",
            f"title: {json.dumps(run_title)}",
            f"region: {json.dumps(region_label)}",
            f"calendar: {json.dumps(cal_name)}",
            f"era: {json.dumps(era_abbr)}",
            f"epoch_offset: {year_zero_offset}",
            f"world_start: {world_start}",
            f"world_end: {world_end}",
            f"committed_at: {committed_at}",
            "---",
            "",
            f"# {run_title}",
            "",
            f"> [[{timeline_rel}|{tr('Regional timelines')}]]",
            "",
            "## " + tr("Calendar and region"),
            field("Region", region_label),
            field("Simulation year zero", f"{year(0)} ({calendar})"),
            field("Years simulated", f"{number(sim_year)} ({year(0)} → {year(sim_year)})"),
            field("Realms", number(len(emp_page_map))),
            field("Map pins", number(len(new_pins))),
            field("Events", number(len(annals_sorted))),
            "",
            "## " + tr("Realms and dynasties"),
            *(emp_links_md or [tr("No empires recorded.")]),
            "",
            "## " + tr("Landmarks and settlements"),
            *(loc_links_md or [tr("No places pinned.")]),
            "",
            "## " + tr("Chronology"),
            *(annals_lines or [tr("No events recorded.")]),
            "",
        ]
        _write_text(os.path.join(run_dir, "Chronicle.md"), "\n".join(chron_md), world_dir=world_dir, written=written)

        # 4) Update empire_vaults.json & regenerate _Vault_Timeline.md
        reg["vaults"][run_slug] = {
            "run_slug": run_slug,
            "run_title": run_title,
            "region_label": region_label,
            "map_id": map_id,
            "calendar_name": cal_name,
            "era_abbr": era_for(sim_year),
            "epoch_offset": year_zero_offset,
            "world_start": world_start,
            "world_end": world_end,
            "empire_count": len(emp_page_map),
            "event_count": len(annals_sorted),
            "pin_count": len(new_pins),
            "chronicle_path": chronicle_rel,
            "committed_at": committed_at,
            "landmarks": location_entries,
        }

        ordered_vaults = sorted(
            reg["vaults"].values(),
            key=lambda v: (int(v.get("world_start", 0)), int(v.get("world_end", 0)), str(v.get("run_title", ""))),
        )
        tl_lines = [
            "---",
            "type: vault_timeline",
            f"updated_at: {committed_at}",
            "---",
            "",
            "# " + tr("Regional timelines"),
            "",
            "| " + " | ".join(map(tr, ("First year", "Last year", "Title", "Region",
                                       "Realms", "Pins", "Chronicle"))) + " |",
            "| :--- | :--- | :--- | :--- | ---: | ---: | :--- |",
        ]
        for v in ordered_vaults:
            v_era = str(v.get("era_abbr") or "")
            tl_lines.append(
                f"| {shown(int(v.get('world_start', 0)), v_era)} "
                f"| {shown(int(v.get('world_end', 0)), v_era)} "
                f"| {v.get('run_title', '')} "
                f"| {v.get('region_label', '')} "
                f"| {int(v.get('empire_count', 0))} "
                f"| {int(v.get('pin_count', 0))} "
                f"| [[{v.get('chronicle_path', '')}|{tr('Open chronicle')}]] |"
            )
        tl_lines.append("")
        _write_text(os.path.join(chron_root, "_Vault_Timeline.md"), "\n".join(tl_lines), world_dir=world_dir, written=written)
        pages_left = _drop_gone_empire_pages(
            world_dir, run_slug, {rel for _pop, rel in emp_page_map.values()}, written)
        atomic_write_json(_vault_registry_path(world_dir), reg)

        # 5) Commit map hotspot pins idempotently after Markdown files exist on disk
        before = world_hotspots.read_file(world_dir)
        kept_pins = [p for p in (before.get("pins") or []) if not belongs_to_run(p)]
        merged_pins = kept_pins + new_pins
        world_hotspots.save(world_dir, {"revision": before["revision"], "pins": merged_pins})
        invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))

        answer = {
            "ok": True,
            "run_slug": run_slug,
            "chronicle_path": chronicle_rel,
            "timeline_path": timeline_rel,
            "empires_written": len(emp_page_map),
            "locations_written": len(location_entries),
            "pins_added": len(new_pins),
            "pins_total": len(merged_pins),
            "max_pins": world_hotspots.MAX_PINS,
            "pages_left": pages_left,
        }
        if pages_left:
            note = Text("These empire pages were left because they were edited: {pages}.",
                        pages=", ".join(pages_left))
            answer["note"] = str(note)
            answer["i18n"] = {"note": note.message()}
        return JsonResponse(answer)
    except world_hotspots.HotspotConflict as exc:
        return JsonResponse(error_body(exc), 409)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
