"""One-page publication sheet for a ring system: all rings, radii, tilts and syzygy."""
from __future__ import annotations

import math
import textwrap
from typing import Any, Mapping

import numpy as np

from .climograph import figure_bytes, new_figure, plain
from .ring_system import (
    DEFAULT_LAMP_WM2,
    DEFAULT_SYZYGY_DAYS,
    eclipse_context,
    load_system,
    orbital_season_context,
    rings_by_radius,
)
from .ring_system_story import load_shared_story
from .ui_text import Figure, Text, say
from .vector_map import PAPER_MM

FORMATS = {
    "svg": "image/svg+xml; charset=utf-8",
    "pdf": "application/pdf",
    "png": "image/png",
}

_SHORT_EDGES = {
    "a4": 210.0,
    "a3": 297.0,
    "letter": 215.9,
}

PAPER_BG = "#fcfaf5"
PANEL_BG = "#f4efe4"
INK = "#242b35"
MUTED = "#5e6775"
RULE = "#c9c1b0"
STAR_CORE = "#f2b84b"
STAR_HALO = "#f7dfa1"
RING_PALETTE = (
    "#2c6e8a",
    "#b85c38",
    "#3f7d58",
    "#755091",
    "#a57926",
    "#8e3c5a",
)

_ROLE_LABELS = {
    "inner": "Inner",
    "middle": "Middle",
    "primary": "Primary",
    "outer": "Outer",
    "companion": "Companion",
    "band": "Band",
}


def _display_radii(rings: list[dict[str, Any]]) -> list[float]:
    """Map physical radii monotonically into [0.24, 0.92] with clear separation."""
    if not rings:
        return []
    raw = [max(1.0, float(r.get("radius_km") or 1.0)) for r in rings]
    max_r = max(raw)
    if len(raw) == 1:
        return [0.68]
    # Blend square-root scaling with even spacing so neither very close nor
    # very wide systems crowd the central star or overlap labels.
    sqrt_scaled = [0.24 + 0.68 * math.sqrt(v / max_r) for v in raw]
    even_scaled = [0.24 + 0.68 * (idx / (len(raw) - 1)) for idx in range(len(raw))]
    blended = [0.55 * s + 0.45 * e for s, e in zip(sqrt_scaled, even_scaled)]
    min_gap = min(0.11, 0.68 / max(len(raw), 1))
    out = [blended[0]]
    for val in blended[1:]:
        out.append(max(val, out[-1] + min_gap))
    if out[-1] > 0.92 and out[-1] > out[0]:
        span = out[-1] - out[0]
        out = [0.24 + (v - out[0]) * (0.68 / span) for v in out]
    return out


def _project_ring(radius: float, tilt_deg: float, node_deg: float, samples: int = 361):
    """Project a tilted 3D circle onto the sheet's oblique camera plane."""
    phi = np.linspace(0.0, math.tau, samples)
    tilt = math.radians(tilt_deg)
    node = math.radians(node_deg)
    x0 = radius * np.cos(phi)
    y0 = radius * np.sin(phi)
    x1 = x0
    y1 = y0 * math.cos(tilt)
    z1 = y0 * math.sin(tilt)
    cn, sn = math.cos(node), math.sin(node)
    X = x1 * cn - y1 * sn
    Y = x1 * sn + y1 * cn
    Z = z1
    elev = math.radians(26.0)
    azim = math.radians(-22.0)
    ca, sa = math.cos(azim), math.sin(azim)
    u = X * ca - Y * sa
    depth = X * sa + Y * ca
    v = depth * math.sin(elev) + Z * math.cos(elev)
    return u, v, depth


def _draw_segmented(axes, u, v, mask, *, color: str, lw: float, alpha: float, zorder: int):
    """Plot contiguous masked runs without bridging across front/back jumps."""
    idx = np.flatnonzero(mask)
    if idx.size < 2:
        return
    breaks = np.where(np.diff(idx) > 1)[0] + 1
    for run in np.split(idx, breaks):
        if run.size >= 2:
            axes.plot(u[run], v[run], color=color, lw=lw, alpha=alpha,
                      solid_capstyle="round", zorder=zorder)


def _body_label(text: str, width: int) -> str:
    """Keep whole words when possible, including a recognizable start for compound names."""
    label = textwrap.shorten(text, width=width, placeholder="…")
    return text.strip()[:width - 1] + "…" if label == "…" else label


def _draw_system_diagram(figure, system: Mapping[str, Any], rings: list[dict[str, Any]],
                         radii: list[float], scale: float, language: str) -> None:
    axes = figure.add_axes((0.032, 0.115, 0.525, 0.725))
    axes.set(xlim=(-1.12, 1.12), ylim=(-1.04, 1.04), aspect="equal")
    axes.set_facecolor(PANEL_BG)
    for spine in axes.spines.values():
        spine.set_edgecolor(RULE)
        spine.set_linewidth(0.75 * scale)
    axes.set_xticks([])
    axes.set_yticks([])

    # Reference ecliptic plane (0 deg) and cardinal crosshair.
    eu, ev, _ = _project_ring(0.98, 0.0, 0.0, samples=241)
    axes.plot(eu, ev, color=RULE, lw=0.7 * scale, ls="--", zorder=1)
    axes.plot([-1.02, 1.02], [0.0, 0.0], color=RULE, lw=0.45 * scale, ls=":", zorder=1)
    axes.plot([0.0, 0.0], [-0.52, 0.52], color=RULE, lw=0.45 * scale, ls=":", zorder=1)
    axes.text(0.99, -0.06, "0°", fontsize=7.0 * scale, color=MUTED, ha="right", va="top", zorder=2)

    planet = system.get("planet")
    max_width = max((float(r.get("width_km") or 1000.0) for r in rings), default=1000.0)
    projected = []
    for idx, (ring, disp_r) in enumerate(zip(rings, radii)):
        plane = ring.get("plane") or {}
        tilt = float(plane.get("tilt_deg") or 0.0)
        node = float(plane.get("node_deg") or 0.0)
        colour = RING_PALETTE[idx % len(RING_PALETTE)]
        lw = (1.9 + 2.1 * (float(ring.get("width_km") or 1000.0) / max(max_width, 1.0))) * scale
        u, v, depth = _project_ring(disp_r, tilt, node)
        projected.append((idx + 1, ring, disp_r, colour, lw, u, v, depth))
        # In the oblique view (elev > 0), depth > 0 is the upper/far arc behind
        # the central planet, while depth < 0 is the lower/near arc in front.
        back_mask = (depth > 0.0) if planet else (depth < 0.0)
        _draw_segmented(axes, u, v, back_mask, color=colour, lw=lw, alpha=0.45 if planet else 0.42, zorder=2)

    if planet:
        from matplotlib.patches import Circle
        ratio = float(planet["radius_km"]) / max(float(rings[0]["radius_km"]), 1.0)
        # Keep the schematic globe proportional to R_p/R yet compact enough
        # inside the foreshortened ellipse so the ring and any tethers read cleanly.
        globe_r = max(0.15, min(radii[0] * 0.34, radii[0] * ratio * 0.38))
        # Draw radial tether lines for outside orbital rings (back tethers behind globe, front in front).
        if system.get("habitat_mode") == "outside":
            plane = rings[0].get("plane") or {}
            tilt_r = float(plane.get("tilt_deg") or 0.0)
            node_r = float(plane.get("node_deg") or 0.0)
            tether_angles = (0.0, math.pi) if abs(tilt_r) >= 1.0 else (0.0, math.pi / 2, math.pi, 1.5 * math.pi)
            tu_in, tv_in, td_in = _project_ring(globe_r, tilt_r, node_r, samples=361)
            tu_out, tv_out, td_out = _project_ring(radii[0], tilt_r, node_r, samples=361)
            for ang in tether_angles:
                idx_pt = int(round(ang / math.tau * 360)) % 360
                is_front = td_out[idx_pt] <= 0.0
                tz = 5.5 if is_front else 2.5
                axes.plot([tu_in[idx_pt], tu_out[idx_pt]], [tv_in[idx_pt], tv_out[idx_pt]],
                          color=INK, lw=1.25 * scale, ls="--", alpha=0.85 if is_front else 0.5, zorder=tz)
                axes.plot(tu_out[idx_pt], tv_out[idx_pt], marker="o", ms=3.2 * scale,
                          color=INK, markeredgecolor="white", markeredgewidth=0.5 * scale, zorder=6.5)
        axes.add_patch(Circle((0, 0), globe_r * 1.12, facecolor="#9bc2cf", edgecolor="none", alpha=0.35, zorder=3))
        axes.add_patch(Circle((0, 0), globe_r, facecolor="#3f7387", edgecolor=INK, lw=0.9 * scale, zorder=4))
        p_label = plain(_body_label(str(planet["name"]), 22))
        if globe_r >= 0.14 and len(p_label) <= 14:
            axes.text(0, 0, p_label, ha="center", va="center", color="white",
                      fontsize=(7.2 if globe_r < 0.20 else 7.8) * scale, weight="bold", zorder=5)
        else:
            axes.annotate(
                p_label, xy=(0, -globe_r), xytext=(0, -globe_r - 0.16),
                ha="center", va="top", fontsize=7.6 * scale, weight="bold", color=INK, zorder=8,
                bbox={"boxstyle": "round,pad=0.22", "fc": PAPER_BG, "ec": INK, "lw": 0.6 * scale},
                arrowprops={"arrowstyle": "-", "color": INK, "lw": 0.65 * scale},
            )
    else:
        # Central shared star with halo.
        axes.plot(0.0, 0.0, marker="o", ms=18.0 * scale, color=STAR_HALO,
                  markeredgecolor="none", alpha=0.8, zorder=3)
        axes.plot(0.0, 0.0, marker="o", ms=9.5 * scale, color=STAR_CORE,
                  markeredgecolor=INK, markeredgewidth=0.6 * scale, zorder=4)

    # Front-half arcs drawn over the central body.
    for _, _, _, colour, lw, u, v, depth in projected:
        front_mask = (depth <= 0.0) if planet else (depth >= 0.0)
        _draw_segmented(axes, u, v, front_mask, color=colour, lw=lw, alpha=0.95, zorder=6)

    # Numbered callout badges spaced cleanly around the front perimeter.
    used_points: list[tuple[float, float]] = [(0.0, 0.0)]
    count = max(len(projected), 1)
    for idx, (num, ring, _, colour, _, u, v, depth) in enumerate(projected):
        # Spread preferred anchor angles across the front arc so tags never collide.
        front = np.flatnonzero(depth <= 0.0) if planet else np.flatnonzero(depth >= 0.0)
        if front.size == 0:
            front = np.arange(len(u))
        pick = front[int((idx + 0.5) / count * len(front)) % len(front)]
        px, py = float(u[pick]), float(v[pick])
        # Push tag outward radially along the ring anchor if close to another tag.
        ang = math.atan2(py, px)
        tx, ty = px + 0.11 * math.cos(ang), py + 0.11 * math.sin(ang)
        for _ in range(8):
            if all(math.hypot(tx - ox, ty - oy) > 0.14 for ox, oy in used_points):
                break
            tx += 0.05 * math.cos(ang)
            ty += 0.05 * math.sin(ang)
        tx = max(-1.02, min(1.02, tx))
        ty = max(-0.94, min(0.94, ty))
        used_points.append((tx, ty))
        axes.plot(px, py, marker="o", ms=4.2 * scale, color=colour,
                  markeredgecolor="white", markeredgewidth=0.6 * scale, zorder=7)
        axes.annotate(
            str(num),
            xy=(px, py),
            xytext=(tx, ty),
            ha="center",
            va="center",
            fontsize=8.0 * scale,
            weight="bold",
            color="white",
            zorder=8,
            bbox={"boxstyle": "circle,pad=0.22", "fc": colour, "ec": "white", "lw": 0.7 * scale},
            arrowprops={"arrowstyle": "-", "color": colour, "lw": 0.75 * scale},
        )

    caption = say(Text("Oblique orbital schematic · dashed circle shows 0° reference plane"), language)
    axes.text(0.0, -0.99, plain(caption), fontsize=7.4 * scale, color=MUTED,
              ha="center", va="bottom", zorder=8)


def _draw_tilt_inset(figure, rings: list[dict[str, Any]], radii: list[float],
                     scale: float, language: str, *, has_planet: bool = False) -> None:
    axes = figure.add_axes((0.580, 0.625, 0.185, 0.215))
    axes.set(xlim=(-1.12, 1.12), ylim=(-0.92, 0.92), aspect="equal")
    axes.set_facecolor(PANEL_BG)
    for spine in axes.spines.values():
        spine.set_edgecolor(RULE)
        spine.set_linewidth(0.65 * scale)
    axes.set_xticks([])
    axes.set_yticks([])

    axes.plot([-1.02, 1.02], [0.0, 0.0], color=RULE, lw=0.65 * scale, ls="--", zorder=1)
    axes.plot(0.0, 0.0, marker="o", ms=(7.5 if has_planet else 5.5) * scale,
              color="#3f7387" if has_planet else STAR_CORE,
              markeredgecolor=INK, markeredgewidth=(0.5 if has_planet else 0.45) * scale, zorder=5)
    for idx, (ring, disp_r) in enumerate(zip(rings, radii)):
        plane = ring.get("plane") or {}
        tilt = float(plane.get("tilt_deg") or 0.0)
        rad = math.radians(tilt)
        colour = RING_PALETTE[idx % len(RING_PALETTE)]
        r = 0.28 + 0.66 * ((disp_r - 0.24) / 0.68 if len(rings) > 1 else 0.7)
        dx, dy = r * math.cos(rad), r * math.sin(rad)
        axes.plot([-dx, dx], [-dy, dy], color=colour, lw=1.8 * scale,
                  solid_capstyle="round", zorder=3)
        axes.plot([dx], [dy], marker="o", ms=3.2 * scale, color=colour, zorder=4)

    title = say(Text("Plane tilts"), language)
    axes.set_title(plain(title), fontsize=8.8 * scale, weight="bold", color=INK, pad=4 * scale)
    tilts = [float((r.get("plane") or {}).get("tilt_deg") or 0.0) for r in rings]
    low, high = min(tilts, default=0.0), max(tilts, default=0.0)
    span_note = (
        say(Text("Coplanar (0°)"), language)
        if high < 0.05
        else say(Text("{low}° – {high}°", low=Figure(low, ".1f"), high=Figure(high, ".1f")), language)
    )
    axes.text(0.0, -0.84, plain(span_note), fontsize=7.2 * scale, color=MUTED,
              ha="center", va="bottom")


def _draw_syzygy_inset(figure, system: Mapping[str, Any], rings: list[dict[str, Any]],
                       scale: float, language: str) -> None:
    clock = system.get("clock") or {}
    syzygy_days = float(clock.get("syzygy_days") or DEFAULT_SYZYGY_DAYS)
    prec_on = bool(clock.get("precession_enabled", False))
    eclipses_on = bool(clock.get("eclipses_enabled", True))

    axes = figure.add_axes((0.782, 0.625, 0.186, 0.215))
    axes.set(xlim=(-1.12, 1.12), ylim=(-0.92, 0.92), aspect="equal")
    axes.set_facecolor(PANEL_BG)
    for spine in axes.spines.values():
        spine.set_edgecolor(RULE)
        spine.set_linewidth(0.65 * scale)
    axes.set_xticks([])
    axes.set_yticks([])

    theta = np.linspace(0.0, math.tau, 181)
    axes.plot(0.66 * np.cos(theta), 0.66 * np.sin(theta), color=RULE, lw=1.0 * scale, zorder=1)
    # Syzygy realignment notch at 12 o'clock.
    axes.plot([0.0, 0.0], [0.54, 0.78], color=INK, lw=1.5 * scale, zorder=4)
    axes.plot(0.0, 0.66, marker="D", ms=4.5 * scale, color=STAR_CORE,
              markeredgecolor=INK, markeredgewidth=0.5 * scale, zorder=5)
    # Mark ring nodes around the clock dial.
    for idx, ring in enumerate(rings):
        plane = ring.get("plane") or {}
        node = math.radians(float(plane.get("node_deg") or 0.0))
        colour = RING_PALETTE[idx % len(RING_PALETTE)]
        r = 0.56 - 0.06 * (idx % 4)
        axes.plot(r * math.sin(node), r * math.cos(node), marker="o",
                  ms=3.8 * scale, color=colour, zorder=4)

    axes.text(0.0, 0.10, plain(say(Text("{days} d", days=Figure(syzygy_days, ",.0f")), language)),
              fontsize=10.2 * scale, weight="bold", color=INK, ha="center", va="center", zorder=6)
    cycle_word = say(Text("Syzygy"), language)
    axes.text(0.0, -0.14, plain(cycle_word), fontsize=7.4 * scale, color=MUTED,
              ha="center", va="center", zorder=6)

    title = say(Text("Syzygy cycle"), language)
    axes.set_title(plain(title), fontsize=8.8 * scale, weight="bold", color=INK, pad=4 * scale)
    sub = (
        say(Text("Precession active"), language)
        if prec_on
        else (say(Text("Eclipses active"), language) if eclipses_on else say(Text("Eclipses off"), language))
    )
    axes.text(0.0, -0.84, plain(sub), fontsize=7.2 * scale, color=MUTED,
              ha="center", va="bottom")


def _draw_coupled_inset(figure, system: Mapping[str, Any], scale: float, language: str) -> None:
    """Top-right inset for a planet + ring world: mode, gravity, eclipse & shine."""
    from .planet_ring import physics_summary
    phys = physics_summary(system)
    axes = figure.add_axes((0.782, 0.625, 0.186, 0.215))
    axes.set(xlim=(0.0, 1.0), ylim=(0.0, 1.0))
    axes.set_facecolor(PANEL_BG)
    for spine in axes.spines.values():
        spine.set_edgecolor(RULE)
        spine.set_linewidth(0.65 * scale)
    axes.set_xticks([])
    axes.set_yticks([])

    mode_key = {
        "orbit": "Orbiting habitat",
        "inside": "Inner surface · spin gravity",
        "outside": "Outer highway · planet gravity",
    }.get(phys["habitat_mode"], "Planet + ring")
    axes.set_title(plain(say(Text("Coupled light"), language)),
                   fontsize=8.8 * scale, weight="bold", color=INK, pad=4 * scale)

    mode_title = plain(say(Text(mode_key), language))
    if " · " in mode_title and len(mode_title) > 22:
        mode_title = mode_title.replace(" · ", "\n", 1)
    lines = [
        mode_title,
        plain(say(Text("Gravity {g} m/s² · Day {h} h",
                       g=Figure(phys["floor_gravity_ms2"], ".2f"),
                       h=Figure(phys["ring_day_hours"], ".2f")), language)),
    ]
    if phys["habitat_mode"] == "outside":
        lines.append(plain(say(Text("Altitude {alt} km · {n} tethers",
                                    alt=Figure(phys["altitude_km"], ",.0f"),
                                    n=phys["tether_count"]), language)))
        lines.append(plain(say(Text("Ringshine {shine} W/m²",
                                    shine=Figure(phys["ringshine_wm2"], ".1f")), language)))
    else:
        lines.append(plain(say(Text("Eclipse {ecl} h/cycle (equinox)",
                                    ecl=Figure(phys["eclipse_equinox_hours"], ".2f")), language)))
        lines.append(plain(say(Text("Planetshine {p} · Ringshine {r} W/m²",
                                    p=Figure(phys["planetshine_wm2"], ".1f"),
                                    r=Figure(phys["ringshine_wm2"], ".1f")), language)))
    ys = (0.80, 0.53, 0.33, 0.14) if "\n" in mode_title else (0.80, 0.58, 0.36, 0.15)
    for idx, (y_pos, text) in enumerate(zip(ys, lines)):
        axes.text(0.5, y_pos, text, ha="center", va="center",
                  fontsize=(7.0 if idx == 0 else 6.6) * scale,
                  weight="bold" if idx == 0 else "normal",
                  color=INK if idx < 2 else MUTED,
                  linespacing=1.18)


def _draw_ring_table(figure, system: Mapping[str, Any], rings: list[dict[str, Any]],
                     scale: float, language: str) -> None:
    clock = system.get("clock") or {}
    prec_on = bool(clock.get("precession_enabled", False))
    planet = system.get("planet") if system.get("system_mode") == "planet_ring" else None
    x0, top, width, height = 0.580, 0.578, 0.388, 0.455
    heading = say(Text("Bodies in this system") if planet else Text("Rings in this system"), language)
    figure.text(x0, top, plain(heading), va="top", fontsize=10.2 * scale, weight="bold", color=INK)

    # Rule under heading.
    line_y = top - 0.028
    figure.lines.append(
        _hline(figure, x0, x0 + width, line_y, color=RULE, lw=0.8 * scale)
    )

    # Dynamically size rows so 2 to 6 entries fit cleanly with zero overlap.
    n = max(len(rings) + (1 if planet else 0), 1)
    avail = height - 0.042
    row_step = min(0.092, avail / n)
    name_size = min(9.2, max(7.4, row_step * 96.0)) * scale
    detail_size = min(7.9, max(6.4, row_step * 82.0)) * scale
    y = line_y - 0.016

    if planet:
        from .planet_ring import physics_summary
        phys = physics_summary(system)
        figure.text(
            x0 + 0.008, y - 0.003, "P",
            va="top", ha="center", fontsize=7.6 * scale, weight="bold", color="white",
            bbox={"boxstyle": "circle,pad=0.20", "fc": "#3f7387", "ec": "none"},
        )
        p_title = f"{planet['name']} · {say(Text('Planet'), language)}"
        figure.text(x0 + 0.028, y, plain(_body_label(p_title, 42)),
                    va="top", fontsize=name_size, weight="bold", color=INK)
        p_geom = say(
            Text(
                "Radius {radius} km · Gravity {g} m/s² · Tilt {tilt}°",
                radius=Figure(float(planet["radius_km"]), ",.0f"),
                g=Figure(float(planet["gravity"]), ".2f"),
                tilt=Figure(float(planet["axial_tilt_deg"]), ".1f"),
            ),
            language,
        )
        figure.text(x0 + 0.028, y - row_step * 0.34, plain(p_geom), va="top",
                    fontsize=detail_size, color=INK)
        p_notes = [
            say(Text("Day {hours} h", hours=Figure(float(planet["day_length_hours"]), ".1f")), language),
            say(Text("Ringshine {shine} W/m²", shine=Figure(phys["ringshine_wm2"], ".1f")), language),
        ]
        figure.text(x0 + 0.028, y - row_step * 0.64, plain(" · ".join(p_notes)), va="top",
                    fontsize=detail_size * 0.94, color=MUTED)
        y -= row_step

    for idx, ring in enumerate(rings, 1):
        colour = RING_PALETTE[(idx - 1) % len(RING_PALETTE)]
        plane = ring.get("plane") or {}
        spin = ring.get("spin") or {}
        role_key = str(ring.get("role") or "").lower()
        role_text = say(Text(_ROLE_LABELS[role_key]), language) if role_key in _ROLE_LABELS else role_key
        tilt = float(plane.get("tilt_deg") or 0.0)
        node = float(plane.get("node_deg") or 0.0)
        prec_k = int(plane.get("precession_k") or 0)
        radius_km = float(ring.get("radius_km") or 0.0)
        width_km = float(ring.get("width_km") or 0.0)
        spin_h = float(spin.get("hours") or 0.0)

        ecl = eclipse_context(system, ring["id"])
        orb = orbital_season_context(system, ring["id"])

        # Number badge
        figure.text(
            x0 + 0.008, y - 0.003, str(idx),
            va="top", ha="center", fontsize=7.6 * scale, weight="bold", color="white",
            bbox={"boxstyle": "circle,pad=0.20", "fc": colour, "ec": "none"},
        )
        # Line 1: Ring name + role
        title_text = f"{ring['name']}" + (f" · {role_text}" if role_text else "")
        title_line = _body_label(title_text, 42)
        figure.text(x0 + 0.028, y, plain(title_line), va="top",
                    fontsize=name_size, weight="bold", color=INK)

        # Line 2: Physical geometry (radius, width, tilt, node)
        geom = say(
            Text(
                "Radius {radius} km · Width {width} km · Tilt {tilt}° · Node {node}°",
                radius=Figure(radius_km, ",.0f"),
                width=Figure(width_km, ",.0f"),
                tilt=Figure(tilt, ".1f"),
                node=Figure(node, ".0f"),
            ),
            language,
        )
        figure.text(x0 + 0.028, y - row_step * 0.34, plain(geom), va="top",
                    fontsize=detail_size, color=INK)

        # Line 3: Dynamics (spin, precession, eclipses, seasons)
        notes = [say(Text("Day {hours} h", hours=Figure(spin_h, ".1f")), language)]
        if prec_on and prec_k:
            notes.append(say(Text("Precession k={k}", k=prec_k), language))
        if ecl and ecl.get("casters"):
            notes.append(say(Text("Eclipsed by {count} inner", count=len(ecl["casters"])), language))
        if orb and orb.get("enabled"):
            notes.append(say(Text("Orbital seasons"), language))
        figure.text(x0 + 0.028, y - row_step * 0.64, plain(" · ".join(notes)), va="top",
                    fontsize=detail_size * 0.94, color=MUTED)

        y -= row_step


def _hline(figure, x0: float, x1: float, y: float, *, color: str, lw: float):
    from matplotlib.lines import Line2D
    return Line2D([x0, x1], [y, y], transform=figure.transFigure, color=color, linewidth=lw)


def draw(world_dir: str, *, fmt: str = "svg", paper: str = "a4", language: str = "en") -> bytes:
    """Render a one-page ring-system sheet as SVG, PDF or PNG."""
    fmt_key = str(fmt or "svg").strip().lower()
    if fmt_key not in FORMATS:
        raise ValueError(say(Text("The ring system sheet downloads as SVG, PDF or PNG."), language))
    paper_key = str(paper or "a4").strip().lower()
    if paper_key not in _SHORT_EDGES:
        raise ValueError(say(Text("Choose A4, Letter or A3 paper for the ring system sheet."), language))
    system = load_system(world_dir)
    if system is None:
        raise FileNotFoundError(say(Text("This world is not a ring system."), language))

    rings = rings_by_radius(system)
    radii = _display_radii(rings)
    long_mm = PAPER_MM[paper_key]
    short_mm = _SHORT_EDGES[paper_key]
    figure = new_figure(long_mm / 25.4, short_mm / 25.4)
    figure.set_facecolor(PAPER_BG)
    scale = short_mm / 210.0

    # Header
    name = str(system.get("name") or say(Text("Ring system"), language))
    title_font = min(20.0, 560.0 / max(len(name), 12)) * scale
    figure.text(0.032, 0.955, plain(name), va="top", fontsize=title_font, weight="bold", color=INK)

    star = system.get("star") or {}
    clock = system.get("clock") or {}
    syzygy_days = float(clock.get("syzygy_days") or DEFAULT_SYZYGY_DAYS)
    flux = float(star.get("stellar_irradiance_wm2") or DEFAULT_LAMP_WM2)
    shared = bool(system.get("shared_story", False))
    story_label = (
        say(Text("Shared story across all rings"), language)
        if shared
        else say(Text("Independent ring histories"), language)
    )
    subtitle = say(
        Text(
            "{count} rings · Star {flux} W/m² · Syzygy every {syzygy} days · {story}",
            count=len(rings),
            flux=Figure(flux, ",.0f"),
            syzygy=Figure(syzygy_days, ",.0f"),
            story=story_label,
        ),
        language,
    )
    if planet := system.get("planet"):
        mode_key = {
            "orbit": "Orbiting habitat",
            "inside": "Inner surface · spin gravity",
            "outside": "Outer highway · planet gravity",
        }.get(str(system.get("habitat_mode") or ""), "Planet + ring")
        paired_story = (
            say(Text("Shared story across planet and ring"), language)
            if shared
            else say(Text("Independent per body"), language)
        )
        subtitle = say(
            Text(
                "{kind} · {mode} · Star {flux} W/m² · {story}",
                kind=say(Text("Planet + ring"), language),
                mode=say(Text(mode_key), language),
                flux=Figure(flux, ",.0f"),
                story=paired_story,
            ),
            language,
        )
    figure.text(0.032, 0.900, plain(subtitle), va="top", fontsize=9.2 * scale, color=MUTED)
    figure.text(0.968, 0.950, plain(say(Text("Ring system sheet"), language)),
                va="top", ha="right", fontsize=9.4 * scale, weight="bold", color=MUTED)
    figure.lines.append(_hline(figure, 0.032, 0.968, 0.866, color=RULE, lw=0.9 * scale))

    # Main schematic, insets, and ring catalogue table
    _draw_system_diagram(figure, system, rings, radii, scale, language)
    _draw_tilt_inset(figure, rings, radii, scale, language, has_planet=bool(planet))
    if planet:
        _draw_coupled_inset(figure, system, scale, language)
    else:
        _draw_syzygy_inset(figure, system, rings, scale, language)
    _draw_ring_table(figure, system, rings, scale, language)

    # Footer
    figure.lines.append(_hline(figure, 0.032, 0.968, 0.088, color=RULE, lw=0.75 * scale))
    story = load_shared_story(world_dir) if shared else None
    if story:
        peoples = len(story.get("spanning_peoples") or ())
        routes = len(story.get("inter_ring_routes") or ())
        eras = len((story.get("timeline") if planet else None) or story.get("chronicle") or ())
        footer_left = say(
            Text(
                "Shared story: {peoples} spanning peoples · {routes} routes · {eras} chronicle entries"
                if planet else
                "Shared story: {peoples} spanning peoples · {routes} inter-ring routes · {eras} chronicle entries",
                peoples=peoples,
                routes=routes,
                eras=eras,
            ),
            language,
        )
    elif shared:
        footer_left = say(
            Text("Shared story across planet and ring") if planet else Text("Shared story across all rings"),
            language,
        )
    else:
        footer_left = say(
            Text("Planet and ring each keep their own peoples, lore and history.")
            if planet else Text("Each ring keeps its own peoples, lore and history."),
            language,
        )
    figure.text(0.032, 0.064, plain(footer_left), va="top", fontsize=8.0 * scale, color=MUTED)
    seed_note = say(Text("Seed {seed} · CartoVox", seed=system.get("seed", "")), language)
    figure.text(0.968, 0.064, plain(seed_note), va="top", ha="right", fontsize=8.0 * scale, color=MUTED)

    return figure_bytes(figure, fmt_key)
