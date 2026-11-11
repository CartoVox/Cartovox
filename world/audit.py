"""Multi-seed tendency auditing for honest generator evaluation."""

from __future__ import annotations

import base64
import io
import json
import math
import os
from itertools import combinations
from typing import Any, Dict, Iterable, List, Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .metrics import evaluate_topology, shape_distance
from .preview import generate_preview
from .ui_text import signed_figure


METRICS = {
    "major_continent_count": "major continents",
    "island_count": "substantial islands",
    "land_fraction": "land fraction",
    "largest_land_share": "largest landmass share",
    "polar_land_share": "polar land share",
    "coast_complexity": "coast complexity",
    "inland_sea_area_mkm2": "enclosed sea area (M km²)",
    "ridge_boundary_share": "spreading-ridge boundary share",
    "convergent_boundary_share": "convergent boundary share",
    "four_way_plate_junctions": "unresolved four-plate junctions",
}

# Ignore mathematically large z-scores produced by differences too small to be
# meaningful to a map reader (for example 29.995% versus 30.004% land).
OUTLIER_MIN_SPAN = {
    "major_continent_count": 2.0,
    "island_count": 3.0,
    "land_fraction": 0.005,
    "largest_land_share": 0.02,
    "polar_land_share": 0.02,
    "coast_complexity": 1.0,
    "inland_sea_area_mkm2": 0.2,
    "ridge_boundary_share": 0.02,
    "convergent_boundary_share": 0.02,
    "four_way_plate_junctions": 1.0,
}


def _matches_preset(contract: Dict[str, Any]) -> bool:
    """Treat a soft-check `near` result honestly instead of as a full match."""
    if not contract:
        return True
    if "status" in contract:
        return contract.get("status") == "match"
    return bool(contract.get("passed", True))


def judged_against_preset(preview: Dict[str, Any], preset: str) -> Dict[str, Any]:
    """A structural preview with its preset's own land-shape promise judged.

    The preview itself no longer carries one: the search judges every seed
    against the author's brief instead, and threw the preview's away.
    """
    return {**preview, "contract": evaluate_topology(preset, preview.get("metrics") or {})}


def warnings_for_preview(preview: Dict[str, Any]) -> List[str]:
    """Return reader-relevant tendency flags for one structural preview."""
    metrics = preview.get("metrics") or {}
    warnings = []
    if metrics.get("largest_land_share", 0.0) > 0.82:
        warnings.append("dominant blob")
    if metrics.get("polar_land_share", 0.0) > 0.28:
        warnings.append("polar-heavy land")
    if metrics.get("major_continent_count", 0) < 2:
        warnings.append("single major continent")
    if metrics.get("coast_complexity", 999.0) < 18.0:
        warnings.append("simple coastline")
    if metrics.get("island_count", 999) < 4:
        warnings.append("few substantial islands")
    if metrics.get("ridge_boundary_share", 1.0) <= 0.0:
        warnings.append("no spreading ridges")
    if metrics.get("convergent_boundary_share", 1.0) <= 0.0:
        warnings.append("no convergent margins")
    if metrics.get("four_way_plate_junctions", 0) > 0:
        warnings.append("four-way plate junction")
    contract = preview.get("contract") or {}
    if not _matches_preset(contract):
        warnings.append("misses preset target")
    return warnings


def analyze_previews(previews: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Summarise distributions, outliers, repetition, and warning rates."""
    if not previews:
        raise ValueError("at least one preview is required")

    distributions = {}
    for key, label in METRICS.items():
        values = np.asarray(
            [float((preview.get("metrics") or {}).get(key, 0.0))
             for preview in previews], dtype=float)
        distributions[key] = {
            "label": label,
            "min": round(float(values.min()), 4),
            "median": round(float(np.median(values)), 4),
            "mean": round(float(values.mean()), 4),
            "max": round(float(values.max()), 4),
            "stddev": round(float(values.std()), 4),
        }

    pairs = []
    for left, right in combinations(previews, 2):
        pairs.append({
            "seed_a": int(left["seed"]),
            "seed_b": int(right["seed"]),
            "distance": shape_distance(left, right),
        })
    pairs.sort(key=lambda row: row["distance"])
    distances = np.asarray([row["distance"] for row in pairs], dtype=float)

    warning_rows = []
    counts: Dict[str, int] = {}
    for preview in previews:
        warnings = warnings_for_preview(preview)
        warning_rows.append({"seed": int(preview["seed"]), "warnings": warnings})
        for warning in warnings:
            counts[warning] = counts.get(warning, 0) + 1
    warning_rates = [
        {"warning": warning, "count": count,
         "rate": round(count / len(previews), 4)}
        for warning, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]

    outliers = []
    for key in METRICS:
        values = np.asarray(
            [float((preview.get("metrics") or {}).get(key, 0.0))
             for preview in previews], dtype=float)
        std = float(values.std())
        if std <= 1e-9 or float(np.ptp(values)) < OUTLIER_MIN_SPAN[key]:
            continue
        zscores = (values - values.mean()) / std
        for preview, value, zscore in zip(previews, values, zscores):
            if abs(zscore) >= 1.75:
                outliers.append({
                    "seed": int(preview["seed"]), "metric": key,
                    "value": round(float(value), 4), "zscore": round(float(zscore), 2),
                })
    outliers.sort(key=lambda row: -abs(row["zscore"]))

    passed = sum(_matches_preset(preview.get("contract") or {})
                 for preview in previews)
    return {
        "schema_version": 1,
        "seed_count": len(previews),
        "seeds": [int(preview["seed"]) for preview in previews],
        "preset": str(previews[0].get("preset", "balanced")),
        "contract_pass_rate": round(passed / len(previews), 4),
        "distributions": distributions,
        "shape_diversity": {
            "pair_count": len(pairs),
            "minimum_distance": round(float(distances.min()), 4) if len(distances) else None,
            "median_distance": round(float(np.median(distances)), 4) if len(distances) else None,
            "near_duplicate_pair_count": int((distances < 0.12).sum()) if len(distances) else 0,
            "closest_pairs": pairs[:5],
        },
        "warning_rates": warning_rates,
        "world_warnings": warning_rows,
        "outliers": outliers[:12],
    }


def _thumbnail(preview: Dict[str, Any]) -> Image.Image:
    encoded = str(preview.get("thumbnail", ""))
    if not encoded.startswith("data:image") or "," not in encoded:
        raise ValueError(f"preview {preview.get('seed')} has no thumbnail")
    raw = base64.b64decode(encoded.split(",", 1)[1])
    return Image.open(io.BytesIO(raw)).convert("RGB")


def render_contact_sheet(previews: Sequence[Dict[str, Any]], output_path: str,
                         columns: int = 3) -> str:
    """Render untouched previews with identical scale and diagnostic captions."""
    if not previews:
        raise ValueError("at least one preview is required")
    columns = max(1, int(columns))
    thumbs = [_thumbnail(preview) for preview in previews]
    tile_w = max(image.width for image in thumbs)
    image_h = max(image.height for image in thumbs)
    caption_h = 76
    gap = 12
    margin = 20
    rows = math.ceil(len(thumbs) / columns)
    sheet = Image.new(
        "RGB",
        (margin * 2 + columns * tile_w + (columns - 1) * gap,
         margin * 2 + rows * (image_h + caption_h) + (rows - 1) * gap),
        (18, 20, 24),
    )
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default()
    for index, (preview, thumb) in enumerate(zip(previews, thumbs)):
        row, col = divmod(index, columns)
        x = margin + col * (tile_w + gap)
        y = margin + row * (image_h + caption_h + gap)
        if thumb.size != (tile_w, image_h):
            thumb = thumb.resize((tile_w, image_h), Image.Resampling.LANCZOS)
        sheet.paste(thumb, (x, y))
        metrics = preview.get("metrics") or {}
        warning_text = ", ".join(warnings_for_preview(preview)) or "no tendency flags"
        lines = [
            f"seed {preview['seed']}  |  {metrics.get('major_continent_count', 0)} continents  "
            f"|  {metrics.get('land_fraction', 0) * 100:.0f}% land",
            f"largest {metrics.get('largest_land_share', 0) * 100:.0f}%  |  "
            f"islands {metrics.get('island_count', 0)}  |  {warning_text}",
        ]
        draw.multiline_text((x + 6, y + image_h + 8), "\n".join(lines),
                            font=font, fill=(230, 232, 236), spacing=5)
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    sheet.save(output_path)
    return output_path


def format_report(analysis: Dict[str, Any]) -> str:
    """Return a compact human-readable audit report."""
    lines = [
        "WORLD GENERATOR TENDENCY AUDIT",
        "=" * 32,
        f"Preset: {analysis['preset']}",
        f"Seeds: {analysis['seed_count']}",
        f"Preset target match rate: {analysis['contract_pass_rate']:.0%}",
        "",
        "DISTRIBUTIONS",
    ]
    for row in analysis["distributions"].values():
        lines.append(
            f"- {row['label']}: {row['min']:g} .. {row['max']:g} "
            f"(median {row['median']:g}, mean {row['mean']:g})")
    diversity = analysis["shape_diversity"]
    lines.extend([
        "",
        "SHAPE DIVERSITY",
        f"- minimum pair distance: {diversity['minimum_distance']}",
        f"- median pair distance: {diversity['median_distance']}",
        f"- near-duplicate pairs (<0.12): {diversity['near_duplicate_pair_count']}",
    ])
    for pair in diversity["closest_pairs"][:3]:
        lines.append(
            f"  seeds {pair['seed_a']} / {pair['seed_b']}: {pair['distance']:.4f}")
    lines.append("")
    lines.append("RECURRING FLAGS")
    if analysis["warning_rates"]:
        for row in analysis["warning_rates"]:
            lines.append(f"- {row['warning']}: {row['count']} ({row['rate']:.0%})")
    else:
        lines.append("- none")
    if analysis["outliers"]:
        lines.extend(["", "OUTLIERS"])
        for row in analysis["outliers"][:8]:
            lines.append(
                f"- seed {row['seed']}: {row['metric']}={row['value']:g} "
                f"(z {signed_figure(row['zscore'], 2)})")
    return "\n".join(lines) + "\n"


def run_audit(seeds: Iterable[int], *, preset: str = "balanced",
              out_dir: str = "out/audit", width: int = 360, height: int = 180,
              columns: int = 3) -> Dict[str, Any]:
    """Generate previews and save a contact sheet, JSON, and text report."""
    seed_list = [int(seed) for seed in seeds]
    if not seed_list:
        raise ValueError("at least one seed is required")
    previews = [
        judged_against_preset(
            generate_preview(seed, preset=preset, width=width, height=height,
                             include_image=True), preset)
        for seed in seed_list
    ]
    analysis = analyze_previews(previews)
    os.makedirs(out_dir, exist_ok=True)
    gallery_path = render_contact_sheet(
        previews, os.path.join(out_dir, "gallery.png"), columns=columns)
    json_path = os.path.join(out_dir, "audit.json")
    report_path = os.path.join(out_dir, "report.txt")
    serialisable_previews = [
        {key: value for key, value in preview.items() if key != "thumbnail"}
        for preview in previews
    ]
    with open(json_path, "w", encoding="utf-8") as handle:
        json.dump({"analysis": analysis, "previews": serialisable_previews},
                  handle, indent=2, sort_keys=True)
    with open(report_path, "w", encoding="utf-8") as handle:
        handle.write(format_report(analysis))
    return {
        "analysis": analysis,
        "gallery": gallery_path,
        "json": json_path,
        "report": report_path,
    }
