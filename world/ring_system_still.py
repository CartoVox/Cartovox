"""3D orbital still renderer for multi-ring systems (K10b).

Produces a crisp, anti-aliased still of the System view — all 2-5 concentric
rings nested round their shared star at true relative radii, widths, plane
tilts and ascending nodes, each inner face textured with its own natural-colour
saved terrain and shaded with K11b analytical eclipse shadows.

Used by:
* :mod:`world.card_picture` for Library cards and the Continue band;
* :mod:`world.title_picture` for the Title screen's still frame (reduced
  motion, Safe graphics, software renderer, or before WebGL2 arrives);
* :mod:`world.world_collection` for collection thumbnails.

Uses only NumPy and Pillow (zero third-party 3D dependencies, deterministic,
fast on CPU). Single-ring worlds and planets never call this module.
"""

from __future__ import annotations

import math
import os
from typing import Any, Mapping

import numpy as np
from PIL import Image

from .ring_system import (
    COPLANAR_PEAK_DEPTH,
    ECLIPSE_UMBRA_DEPTH,
    MAX_ECLIPSE_DEPTH,
    PENUMBRA_MIN_DEG,
    load_system,
    plane_basis,
    ring_dir,
    rings_by_radius,
)

#: Star colour tints by world/ring_system.py STAR_TYPES (0..1 RGB).
STAR_COLOURS: dict[str, tuple[float, float, float]] = {
    "g": (1.00, 0.95, 0.82),
    "k": (1.00, 0.79, 0.50),
    "m": (1.00, 0.56, 0.36),
    "fusion": (0.78, 0.90, 1.00),
    "diffuse": (0.92, 0.95, 1.00),
}

#: Minimum visual unit width so astronomical-radius rings stay legible.
MIN_VISUAL_UNIT_WIDTH = 0.022


def _zup_to_gl(vec: np.ndarray) -> np.ndarray:
    """Map world/ring_system.py Z-up (X, Y, Z) -> WebGL Y-up (X, Z, -Y)."""
    return np.array([vec[0], vec[2], -vec[1]], dtype=np.float32)


def _normalize(vec: np.ndarray) -> np.ndarray:
    norm = float(np.linalg.norm(vec))
    return vec / norm if norm > 1e-12 else np.array([0.0, 1.0, 0.0], dtype=np.float32)


def _smoothstep(edge0: float, edge1: float, x: np.ndarray) -> np.ndarray:
    diff = float(edge1) - float(edge0)
    if abs(diff) < 1e-12:
        return np.where(x >= edge1, 1.0, 0.0).astype(np.float32)
    t = np.clip((x - edge0) / diff, 0.0, 1.0)
    return (t * t * (3.0 - 2.0 * t)).astype(np.float32)


def _ring_strip_rgb(sheet_dir: str, tex_w: int, tex_h: int) -> np.ndarray:
    """Return a ``(tex_h, tex_w, 3)`` float32 (0..1) natural-colour map strip."""
    npz_path = os.path.join(sheet_dir, "world_data.npz")
    if os.path.isfile(npz_path):
        try:
            from . import relief_light
            from .flat_library import saved_grid
            from .natural_colour import WATER_RGB, native_rgb, source_spec
            from .species_ranges import saved_radius_km

            radius_km = saved_radius_km(sheet_dir)
            with np.load(npz_path, allow_pickle=False) as data:
                spec = source_spec(data)
                rgb = native_rgb(data, radius_km=radius_km, spec=spec,
                                 sea_ice=False, world_dir=sheet_dir).astype(np.float32)
                elevation = np.asarray(data["elevation"], dtype=np.float32)
                land = np.asarray(data["land"], dtype=bool)
                names = set(data.files)
                lake = np.asarray(data["lake"], dtype=bool) if "lake" in names else np.zeros(land.shape, bool)
                inside = np.asarray(data["flat_inside"], dtype=bool) if "flat_inside" in names else None
            grid = saved_grid(sheet_dir, {"flat_inside": inside} if inside is not None else None)
            cell_x = np.asarray(getattr(grid, "dlon_km", grid.cell_km), dtype=np.float64)
            cell_y = float(grid.dlat_km)
            ground = np.maximum(elevation, 0.0)
            terms = relief_light.cell_terms(ground, land, cell_x, cell_y, wrap=True)
            east, south = relief_light.slopes(ground, float(np.mean(cell_x)), cell_y, wrap=True)
            val = relief_light.relief(relief_light.hillshade(east, south), terms["ambient"], terms["valley"])
            rgb = rgb.copy()
            rgb[lake & land] = WATER_RGB
            lit = relief_light.apply(rgb, val, land, sea=0.0)
            img = Image.fromarray(np.clip(lit, 0, 255).astype(np.uint8), "RGB")
            if img.size != (tex_w, tex_h):
                img = img.resize((tex_w, tex_h), Image.Resampling.BILINEAR)
            return np.asarray(img, dtype=np.float32) / 255.0
        except (OSError, KeyError, ValueError):
            pass

    for rel in ("maps/relief.png", "01_relief.png", "maps/biomes.png", "02_biomes.png"):
        path = os.path.join(sheet_dir, rel)
        if os.path.isfile(path):
            with Image.open(path) as opened:
                img = opened.convert("RGB").resize((tex_w, tex_h), Image.Resampling.BILINEAR)
                return np.asarray(img, dtype=np.float32) / 255.0

    # Neutral ocean-and-land fallback if a partial ring has no saved raster yet.
    return np.full((tex_h, tex_w, 3), (0.18, 0.34, 0.48), dtype=np.float32)


def _planet_rgb(sheet_dir: str, tex_w: int = 512, tex_h: int = 256) -> np.ndarray:
    """Return a ``(tex_h, tex_w, 3)`` float32 (0..1) banner-free equirectangular planet map."""
    npz_path = os.path.join(sheet_dir, "world_data.npz")
    if os.path.isfile(npz_path):
        try:
            from . import relief_light
            from .natural_colour import WATER_RGB, native_rgb, source_spec
            from .species_ranges import saved_radius_km

            radius_km = saved_radius_km(sheet_dir)
            with np.load(npz_path, allow_pickle=False) as data:
                spec = source_spec(data)
                rgb = native_rgb(data, radius_km=radius_km, spec=spec,
                                 sea_ice=True, world_dir=sheet_dir).astype(np.float32)
                elevation = np.asarray(data["elevation"], dtype=np.float32)
                land = np.asarray(data["land"], dtype=bool)
                names = set(data.files)
                lake = np.asarray(data["lake"], dtype=bool) if "lake" in names else np.zeros(land.shape, bool)
            h, w = elevation.shape
            cell_y = math.pi * radius_km / max(h, 1)
            cell_x = (math.tau * radius_km / max(w, 1)) * np.cos(
                np.linspace(math.pi / 2.0, -math.pi / 2.0, h, endpoint=False) - math.pi / (2.0 * h)
            )
            cell_x = np.maximum(cell_x, cell_y * 0.25)[:, None]
            ground = np.maximum(elevation, 0.0)
            terms = relief_light.cell_terms(ground, land, cell_x, cell_y, wrap=True)
            east, south = relief_light.slopes(ground, float(np.mean(cell_x)), cell_y, wrap=True)
            val = relief_light.relief(relief_light.hillshade(east, south), terms["ambient"], terms["valley"])
            rgb = rgb.copy()
            rgb[lake & land] = WATER_RGB
            lit = relief_light.apply(rgb, val, land, sea=0.0)
            img = Image.fromarray(np.clip(lit, 0, 255).astype(np.uint8), "RGB")
            if img.size != (tex_w, tex_h):
                img = img.resize((tex_w, tex_h), Image.Resampling.BILINEAR)
            return np.asarray(img, dtype=np.float32) / 255.0
        except (OSError, KeyError, ValueError):
            pass
    try:
        from .title_picture import picture
        import io
        blob = picture(sheet_dir, 1024)
        with Image.open(io.BytesIO(blob)) as opened:
            img = opened.convert("RGB").resize((tex_w, tex_h), Image.Resampling.BILINEAR)
            return np.asarray(img, dtype=np.float32) / 255.0
    except Exception:
        pass
    return np.full((tex_h, tex_w, 3), (0.18, 0.38, 0.56), dtype=np.float32)


def _sample_bilinear(tex: np.ndarray, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """Wrap-horizontal, clamp-vertical bilinear lookup on ``(H, W, 3)``."""
    h, w, _ = tex.shape
    fx = (u % 1.0) * w - 0.5
    fy = np.clip(v, 0.0, 1.0) * (h - 1)
    x0 = np.floor(fx).astype(np.int32)
    y0 = np.floor(fy).astype(np.int32)
    tx = (fx - x0)[..., None]
    ty = (fy - y0)[..., None]
    x0 = x0 % w
    x1 = (x0 + 1) % w
    y0 = np.clip(y0, 0, h - 1)
    y1 = np.clip(y0 + 1, 0, h - 1)
    c00 = tex[y0, x0]
    c10 = tex[y0, x1]
    c01 = tex[y1, x0]
    c11 = tex[y1, x1]
    return (c00 * (1.0 - tx) + c10 * tx) * (1.0 - ty) + (c01 * (1.0 - tx) + c11 * tx) * ty


def render_system_still(
    world_dir: str,
    width: int,
    height: int,
    *,
    day: float = 0.0,
    pitch_deg: float = 29.0,
    yaw_deg: float = -24.0,
    system: Mapping[str, Any] | None = None,
) -> Image.Image:
    """Render an anti-aliased 3D still of all rings of the system round its star."""
    sys_data = dict(system) if system is not None else load_system(world_dir)
    width = max(16, int(width))
    height = max(16, int(height))
    if not sys_data or not sys_data.get("rings"):
        return Image.new("RGB", (width, height), (10, 15, 24))

    ordered = rings_by_radius(sys_data)
    max_r = max((float(r.get("radius_km") or 0.0) for r in ordered), default=1.0)
    if max_r <= 0.0:
        max_r = 1.0

    planet = sys_data.get("planet") if (
        sys_data.get("system_mode") == "planet_ring" and isinstance(sys_data.get("planet"), Mapping)
    ) else None
    habitat_mode = str(sys_data.get("habitat_mode") or "inside")
    star = sys_data.get("star") if isinstance(sys_data.get("star"), Mapping) else {}
    light_source = "orbital" if planet is not None else str(star.get("light_source") or "central").lower()
    star_type = str(star.get("star_type") or "g").lower()
    star_colour = np.array(STAR_COLOURS.get(star_type, STAR_COLOURS["g"]), dtype=np.float32)

    clock = sys_data.get("clock") if isinstance(sys_data.get("clock"), Mapping) else {}
    eclipses_on = (planet is None) and bool(clock.get("eclipses_enabled", True)) and light_source != "distributed"
    syzygy_days = float(clock.get("syzygy_days") or 360.0)
    prec_on = bool(clock.get("precession_enabled", False))

    # Supersample lightly for smooth silhouettes without heavy CPU cost.
    ss = 2 if width <= 760 else 1
    rw = width * ss
    rh = height * ss
    tex_w = 512 if width <= 900 else 1024
    tex_h = 96 if width <= 900 else 160

    ring_records = []
    for row in ordered:
        r_km = max(1.0, float(row.get("radius_km") or 1.0))
        w_km = max(1.0, float(row.get("width_km") or 100.0))
        plane = row.get("plane") if isinstance(row.get("plane"), Mapping) else {}
        tilt = float(plane.get("tilt_deg") or 0.0)
        node = float(plane.get("node_deg") or 0.0)
        k_prec = int(plane.get("precession_k") or 0)
        u_z, v_z, n_z = plane_basis(tilt, node, k_prec, day=day,
                                    syzygy_days=syzygy_days, precession_enabled=prec_on)
        u_gl = _normalize(_zup_to_gl(u_z))
        v_gl = _normalize(_zup_to_gl(v_z))
        n_gl = _normalize(_zup_to_gl(n_z))
        col0 = u_gl
        col1 = n_gl
        col2 = -v_gl
        folder = ring_dir(world_dir, str(row["id"]))
        ring_records.append({
            "id": str(row["id"]),
            "r": float(r_km / max_r),
            "half": 0.5 * max(MIN_VISUAL_UNIT_WIDTH, float(w_km / max_r)),
            "col0": col0,
            "col1": col1,
            "col2": col2,
            "n": n_gl,
            "tex": _ring_strip_rgb(folder, tex_w, tex_h),
        })

    # Perspective camera framing the outermost ring comfortably inside the card.
    aspect = rw / float(rh)
    fov_y = math.radians(34.0)
    tan_y = math.tan(fov_y * 0.5)
    tan_x = tan_y * aspect
    # Ensure both horizontal and vertical spans clear the outermost ring + tilt.
    max_half = max(r["half"] for r in ring_records)
    extent = 1.08 + max_half * 0.35
    dist = max(extent / (0.86 * tan_y), extent / (0.86 * tan_x))

    pitch = math.radians(pitch_deg)
    yaw = math.radians(yaw_deg)
    eye = np.array([
        dist * math.cos(pitch) * math.sin(yaw),
        dist * math.sin(pitch),
        dist * math.cos(pitch) * math.cos(yaw),
    ], dtype=np.float32)
    forward = _normalize(-eye)
    right = _normalize(np.cross(forward, np.array([0.0, 1.0, 0.0], dtype=np.float32)))
    cam_up = np.cross(right, forward)

    # Pixel NDC grid -> world ray directions (rh, rw, 3).
    xs = ((np.arange(rw, dtype=np.float32) + 0.5) / rw * 2.0 - 1.0) * tan_x
    ys = (1.0 - (np.arange(rh, dtype=np.float32) + 0.5) / rh * 2.0) * tan_y
    gx, gy = np.meshgrid(xs, ys)
    dirs = (
        forward[None, None, :]
        + gx[..., None] * right[None, None, :]
        + gy[..., None] * cam_up[None, None, :]
    )
    dir_len = np.linalg.norm(dirs, axis=-1, keepdims=True)
    dirs = dirs / np.maximum(dir_len, 1e-8)

    # Deep space observatory gradient backdrop.
    rad_bg = np.sqrt((gx / max(tan_x, 1e-4)) ** 2 + (gy / max(tan_y, 1e-4)) ** 2)
    bg_mix = np.clip(1.0 - rad_bg * 0.72, 0.0, 1.0)[..., None]
    bg_inner = np.array([0.055, 0.082, 0.135], dtype=np.float32)
    bg_outer = np.array([0.024, 0.036, 0.062], dtype=np.float32)
    frame = bg_outer + (bg_inner - bg_outer) * bg_mix
    zbuf = np.full((rh, rw), 1e9, dtype=np.float32)

    # Central star depth & ray glow (drawn in front of background / far rings, occluded by near rings).
    star_depth = float(np.dot(-eye, forward))
    star_glow = None
    if light_source == "central":
        inner_r = ring_records[0]["r"]
        star_r = max(0.085, min(0.22, inner_r * 0.52))
        # Closest distance from each ray to origin (0,0,0).
        proj_t = np.sum((-eye)[None, None, :] * dirs, axis=-1)
        closest = eye[None, None, :] + proj_t[..., None] * dirs
        d_star = np.linalg.norm(closest, axis=-1) / star_r
        core = np.exp(-d_star * d_star * 20.0)
        halo = np.exp(-d_star * 3.8) * 0.65
        outer = np.power(np.clip(1.0 - d_star * 0.45, 0.0, 1.0), 3.0) * 0.22
        star_alpha = np.clip(core + halo + outer, 0.0, 1.0)
        star_col = (
            star_colour[None, None, :] * (1.0 - np.clip(core * 1.1, 0.0, 1.0)[..., None])
            + np.array([1.0, 0.99, 0.96], dtype=np.float32)[None, None, :] * np.clip(core * 1.1, 0.0, 1.0)[..., None]
        )
        star_glow = (star_col, star_alpha)

    key_dir = _normalize(np.array([-0.45, 0.72, 0.52], dtype=np.float32))
    air_col = np.array([0.42, 0.62, 0.92], dtype=np.float32)
    hull_col = np.array([0.14, 0.17, 0.22], dtype=np.float32)
    rim_col = np.array([0.44, 0.37, 0.25], dtype=np.float32)
    star_tint = 0.72 + 0.28 * star_colour

    # Central planet sphere for Planet + ring systems (textured globe with atmosphere limb).
    if planet is not None:
        planet_r_km = max(100.0, float(planet.get("radius_km") or 6371.0))
        planet_r = max(0.18, min(0.84, planet_r_km / max_r))
        p_tex = _planet_rgb(ring_dir(world_dir, "planet"), tex_w, max(128, tex_w // 2))
        b_sp = 2.0 * np.sum(eye[None, None, :] * dirs, axis=-1)
        c_sp = float(np.dot(eye, eye)) - planet_r * planet_r
        disc_sp = b_sp * b_sp - 4.0 * c_sp
        hit_sp = disc_sp >= 0.0
        if np.any(hit_sp):
            t_sp = 0.5 * (-b_sp[hit_sp] - np.sqrt(np.maximum(disc_sp[hit_sp], 0.0)))
            valid_sp = t_sp > 1e-3
            if np.any(valid_sp):
                ys_idx, xs_idx = np.nonzero(hit_sp)
                ys_idx, xs_idx, t_sel = ys_idx[valid_sp], xs_idx[valid_sp], t_sp[valid_sp]
                pos = eye[None, :] + t_sel[:, None] * dirs[ys_idx, xs_idx]
                norm = pos / planet_r
                lon = np.arctan2(norm[:, 0], norm[:, 2])
                lat = np.arcsin(np.clip(norm[:, 1], -1.0, 1.0))
                u_p = (0.5 + lon / (2.0 * math.pi)) % 1.0
                v_p = np.clip(0.5 - lat / math.pi, 0.0, 1.0)
                p_rgb = _sample_bilinear(p_tex, u_p, v_p)
                view_p = -dirs[ys_idx, xs_idx]
                facing_p = np.clip(np.sum(norm * view_p, axis=-1), 0.0, 1.0)
                sun_p = np.clip(norm @ key_dir, 0.0, 1.0)
                limb = np.power(1.0 - facing_p, 2.8)
                lit_p = p_rgb * star_tint[None, :] * (0.18 + 0.92 * sun_p)[:, None]
                lit_p = lit_p * (1.0 - 0.34 * limb[:, None]) + air_col[None, :] * (0.42 * limb * (0.35 + 0.65 * sun_p))[:, None]
                frame[ys_idx, xs_idx] = np.clip(lit_p, 0.0, 1.0)
                zbuf[ys_idx, xs_idx] = t_sel

    # Precompute ray-cylinder hits for each ring (both outer hull t1 and inner face t2).
    for idx, rec in enumerate(ring_records):
        c0, c1, c2 = rec["col0"], rec["col1"], rec["col2"]
        r = rec["r"]
        half = rec["half"]
        ox = float(np.dot(eye, c0))
        oy = float(np.dot(eye, c1))
        oz = float(np.dot(eye, c2))
        dx = dirs[..., 0] * c0[0] + dirs[..., 1] * c0[1] + dirs[..., 2] * c0[2]
        dy = dirs[..., 0] * c1[0] + dirs[..., 1] * c1[1] + dirs[..., 2] * c1[2]
        dz = dirs[..., 0] * c2[0] + dirs[..., 1] * c2[1] + dirs[..., 2] * c2[2]

        a = dx * dx + dz * dz
        b = 2.0 * (ox * dx + oz * dz)
        c = (ox * ox + oz * oz) - r * r
        disc = b * b - 4.0 * a * c
        valid = (a > 1e-10) & (disc >= 0.0)
        if not np.any(valid):
            continue
        sqrt_d = np.sqrt(np.maximum(disc, 0.0))
        inv_2a = np.where(valid, 0.5 / np.maximum(a, 1e-10), 0.0)
        t1 = (-b - sqrt_d) * inv_2a
        t2 = (-b + sqrt_d) * inv_2a

        # 1. Inner inhabited face (ray exits cylinder -> far side of band).
        y2 = oy + t2 * dy
        hit_in = valid & (t2 > 1e-3) & (np.abs(y2) <= half) & (t2 < zbuf)
        if np.any(hit_in):
            t_sel = t2[hit_in]
            lx = ox + t_sel * dx[hit_in]
            ly = y2[hit_in]
            lz = oz + t_sel * dz[hit_in]
            ang = np.arctan2(lx, lz)
            u_tex = (1.0 - ang / (2.0 * math.pi)) % 1.0
            v_tex = np.clip((half - ly) / max(2.0 * half, 1e-6), 0.0, 1.0)
            tex_rgb = _sample_bilinear(rec["tex"], u_tex, v_tex)

            world_pos = eye[None, :] + t_sel[:, None] * dirs[hit_in]
            in_norm = -(lx[:, None] * c0[None, :] + lz[:, None] * c2[None, :]) / max(r, 1e-6)
            view_dir = -dirs[hit_in]
            facing = np.clip(np.sum(in_norm * view_dir, axis=-1), 0.0, 1.0)
            graze = np.power(1.0 - facing, 2.8)

            to_star = -world_pos / np.maximum(np.linalg.norm(world_pos, axis=-1, keepdims=True), 1e-6)
            if planet is not None:
                sun_dot = np.clip(in_norm @ key_dir, 0.0, 1.0)
                star_lit = 0.32 + 0.78 * sun_dot
            else:
                star_lit = 0.25 + 0.85 * np.clip(np.sum(in_norm * to_star, axis=-1), 0.0, 1.0)
            if planet is not None and habitat_mode == "outside":
                lit = hull_col[None, :] * (0.42 + 0.58 * star_lit)[:, None]
            else:
                lit = tex_rgb * star_tint[None, :] * (0.82 + 0.18 * facing)[:, None] * star_lit[:, None]

            # K11b analytical eclipse shadows from all inner rings j < idx.
            if eclipses_on and idx > 0:
                d_hat = -to_star
                trans = np.ones(t_sel.shape[0], dtype=np.float32)
                for j in range(idx):
                    caster = ring_records[j]
                    nj = caster["n"]
                    rj = caster["r"]
                    hj = caster["half"]
                    delta_j = max(0.15 * hj, rj * math.tan(math.radians(PENUMBRA_MIN_DEG)))
                    d_par = d_hat @ nj
                    d_perp = np.sqrt(np.maximum(1.0 - d_par * d_par, 1e-10))
                    zj = rj * (d_par / d_perp)
                    geom = _smoothstep(hj + delta_j, hj - delta_j, np.abs(zj))
                    alpha = math.acos(min(1.0, abs(float(np.dot(rec["n"], nj)))))
                    theta_j = math.atan2(hj, rj)
                    cop_w = float(1.0 - _smoothstep(0.0, max(theta_j, math.radians(1.0)), np.array(alpha)))
                    atten = ECLIPSE_UMBRA_DEPTH * geom
                    if cop_w > 1e-5:
                        mid_sigma = max(0.32 * half, 1e-4)
                        core_m = np.exp(-0.5 * (ly / mid_sigma) ** 2)
                        cop_atten = COPLANAR_PEAK_DEPTH * geom * (0.35 + 0.65 * core_m)
                        atten = (1.0 - cop_w) * atten + cop_w * cop_atten
                    trans *= 1.0 - np.clip(atten, 0.0, ECLIPSE_UMBRA_DEPTH)
                eclipse = np.clip(1.0 - trans, 0.0, MAX_ECLIPSE_DEPTH)
                dusk = lit * np.array([0.18, 0.24, 0.40], dtype=np.float32)[None, :]
                lit = lit * (1.0 - eclipse[:, None]) + dusk * eclipse[:, None]
            else:
                eclipse = np.zeros(t_sel.shape[0], dtype=np.float32)

            rim_band = _smoothstep(0.88 * half, half, np.abs(ly))
            out_col = lit * (1.0 - 0.28 * graze[:, None]) + air_col[None, :] * (0.28 * graze * (1.0 - 0.5 * eclipse))[:, None]
            out_col = out_col * (1.0 - 0.55 * rim_band[:, None]) + rim_col[None, :] * (0.85 * rim_band[:, None])
            frame[hit_in] = out_col
            zbuf[hit_in] = t_sel

        # 2. Outer structural hull (ray enters cylinder -> near side of band).
        y1 = oy + t1 * dy
        hit_out = valid & (t1 > 1e-3) & (np.abs(y1) <= half) & (t1 < zbuf)
        if np.any(hit_out):
            t_sel = t1[hit_out]
            lx = ox + t_sel * dx[hit_out]
            ly = y1[hit_out]
            lz = oz + t_sel * dz[hit_out]
            out_norm = (lx[:, None] * c0[None, :] + lz[:, None] * c2[None, :]) / max(r, 1e-6)
            view_dir = -dirs[hit_out]
            facing = np.clip(np.sum(out_norm * view_dir, axis=-1), 0.0, 1.0)
            graze = np.power(1.0 - facing, 2.5)
            key_lit = np.clip(out_norm @ key_dir, 0.0, 1.0)
            rim_band = _smoothstep(0.84 * half, half, np.abs(ly))
            if planet is not None and habitat_mode == "outside":
                ang_o = np.arctan2(lx, lz)
                u_o = (1.0 - ang_o / (2.0 * math.pi)) % 1.0
                v_o = np.clip((half - ly) / max(2.0 * half, 1e-6), 0.0, 1.0)
                tex_o = _sample_bilinear(rec["tex"], u_o, v_o)
                base = tex_o * star_tint[None, :] * (1.0 - 0.55 * rim_band[:, None]) + rim_col[None, :] * (0.85 * rim_band[:, None])
                shaded = base * (0.35 + 0.78 * key_lit)[:, None] + air_col[None, :] * (0.24 * graze)[:, None]
            else:
                base = hull_col[None, :] * (1.0 - rim_band[:, None]) + rim_col[None, :] * rim_band[:, None]
                shaded = base * (0.48 + 0.72 * key_lit)[:, None] + air_col[None, :] * (0.16 * graze)[:, None]
            frame[hit_out] = np.clip(shaded, 0.0, 1.0)
            zbuf[hit_out] = t_sel

    # Composite central star glow wherever the star is in front of the z-buffer.
    if star_glow is not None:
        star_col, star_alpha = star_glow
        visible_star = (zbuf > star_depth) & (star_alpha > 1e-3)
        if np.any(visible_star):
            a = star_alpha[visible_star][:, None]
            frame[visible_star] = np.clip(frame[visible_star] * (1.0 - 0.65 * a) + star_col[visible_star] * a, 0.0, 1.0)

    image = Image.fromarray(np.clip(frame * 255.0 + 0.5, 0, 255).astype(np.uint8), "RGB")
    if ss > 1:
        image = image.resize((width, height), Image.Resampling.LANCZOS)
    return image
