"""Reproducible structural calibration cohorts and drift evidence."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import io
import json
import math
import hashlib
import platform
import shlex
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .audit import METRICS, judged_against_preset, warnings_for_preview
from .preview import generate_preview


CALIBRATION_SCHEMA_VERSION = 1
BASELINE_SCHEMA_VERSION = 1


def _collection_status_change(row: str) -> bool:
    """Omit either side of a collection rename, including quoted paths.

    The shared Git helper strips the first record's leading status space.
    Split the status rather than relying on fixed columns; unquote path
    boundaries before checking the ASCII collection root. Git's octal escapes
    can occur in the suffix without changing that root.
    """
    parts = row.strip().split(maxsplit=1)
    if len(parts) != 2:
        return False
    try:
        paths = shlex.split(parts[1])
    except ValueError:
        # Malformed status text must not accidentally publish a private path.
        return 'world-collection/' in parts[1]
    return any(path == 'world-collection' or path.startswith('world-collection/')
               for path in paths)


def calibration_source_snapshot() -> dict:
    """Bind diagnostic cohorts to code bytes, including already-dirty files."""
    from desktop.build.release_evidence import source_snapshot
    from .transport_kernel import library_path
    root = Path(__file__).resolve().parents[1]
    source = source_snapshot(root)
    # The caller may have an unrelated local collection beside the source.
    # Preserve dirty state and code-byte identity without publishing its IDs.
    changes = source.get('changes', [])
    source['changes'] = [row for row in changes if not _collection_status_change(row)]
    source['omitted_user_data_change_count'] = len(changes) - len(source['changes'])
    source['changes_policy'] = 'World collection authoring paths omitted; original dirty flag retained.'
    paths = [root/'generate.py', *(root/'world').glob('*.py')]
    paths.extend(path for path in (root/'native').rglob('*')
                 if path.is_file() and path.suffix in {'.c','.h','.mm','.rs','.toml','.py'}
                 and not {'build','target','__pycache__'}.intersection(path.relative_to(root).parts))
    hashes = {path.relative_to(root).as_posix():hashlib.sha256(path.read_bytes()).hexdigest()
              for path in sorted(paths)}
    source['source_hashes'] = hashes
    source['source_code_sha256'] = hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()
    library = library_path()
    source['runtime'] = {'python':platform.python_version(),'numpy':np.__version__,
        'transport_library_sha256':hashlib.sha256(library.read_bytes()).hexdigest() if library.is_file() else None}
    return source


def same_calibration_source(before: Mapping[str, Any],
                            after: Mapping[str, Any]) -> bool:
    return all(before.get(key) == after.get(key)
               for key in ('commit','tree','source_code_sha256','runtime'))


@dataclass(frozen=True)
class Cohort:
    name: str
    purpose: str
    seeds: tuple[int, ...]
    width: int
    height: int


COHORTS = {
    "fast": Cohort(
        "fast", "pull-request structural tendency check",
        (60613, 104729, 224737, 350377, 576601, 999983), 180, 90),
    "standard": Cohort(
        "standard", "scheduled structural calibration",
        (60613, 104729, 224737, 350377, 576601, 999983,
         1301081, 1603577, 1907861, 2203813, 2500529, 2801069,
         3101729, 3401023, 3700039, 4000037, 4300009, 4600013),
        360, 180),
    "release": Cohort(
        "release", "release-candidate structural calibration",
        (60613, 104729, 224737, 350377, 576601, 999983,
         1301081, 1603577, 1907861, 2203813, 2500529, 2801069,
         3101729, 3401023, 3700039, 4000037, 4300009, 4600013,
         4900033, 5200007, 5500039, 5800013, 6100001, 6400013,
         6700019, 7000003, 7300001, 7600013, 7900009, 8200007,
         8500003, 8800019, 9100033, 9400009, 9700003, 10000019),
        720, 360),
}


def _distribution(values: Sequence[float]) -> dict[str, float]:
    array = np.asarray(values, dtype=float)
    median = float(np.median(array))
    return {
        "minimum": round(float(np.min(array)), 6),
        "p10": round(float(np.quantile(array, 0.10)), 6),
        "median": round(median, 6),
        "p90": round(float(np.quantile(array, 0.90)), 6),
        "maximum": round(float(np.max(array)), 6),
        "mad": round(float(np.median(np.abs(array - median))), 6),
    }


def summarize_records(records: Sequence[Mapping[str, Any]], *,
                      cohort: Cohort, preset: str,
                      metric_labels: Mapping[str, str] | None = None
                      ) -> dict[str, Any]:
    """Summarize every success and failure without curating the cohort."""

    labels = dict(metric_labels) if metric_labels is not None else dict(METRICS)
    successes = [row for row in records if row.get("status") == "passed"]
    failures = [row for row in records if row.get("status") == "failed"]
    distributions = {}
    for key, label in labels.items():
        values = [float((row.get("metrics") or {})[key])
                  for row in successes
                  if (row.get("metrics") or {}).get(key) is not None]
        if values:
            distributions[key] = {"label": label, "count": len(values),
                                  **_distribution(values)}

    scores = []
    for row in successes:
        components = []
        for key, distribution in distributions.items():
            raw_value = (row.get("metrics") or {}).get(key)
            if raw_value is None:
                continue
            value = float(raw_value)
            scale = max(float(distribution["mad"]) * 1.4826,
                        abs(float(distribution["p90"])
                            - float(distribution["p10"])) / 2.56,
                        1e-9)
            components.append(abs(value - float(distribution["median"])) / scale)
        scores.append((max(components, default=0.0), int(row["seed"])))
    scores.sort()
    ordinary = scores[0][1] if scores else None
    outlier_count = max(1, math.ceil(len(scores) / 6)) if scores else 0
    outliers = [
        {"seed": seed, "robust_distance": round(score, 3)}
        for score, seed in sorted(scores, reverse=True)[:outlier_count]
    ]
    return {
        "schema_version": CALIBRATION_SCHEMA_VERSION,
        "cohort": cohort.name,
        "purpose": cohort.purpose,
        "preset": preset,
        "grid": {"width": cohort.width, "height": cohort.height},
        "requested_seeds": list(cohort.seeds),
        "seed_count": len(records),
        "success_count": len(successes),
        "failure_count": len(failures),
        "failure_rate": round(len(failures) / max(len(records), 1), 6),
        "ordinary_seed": ordinary,
        "outlier_seeds": outliers,
        "failed_seeds": [
            {"seed": int(row["seed"]), "error": str(row.get("error") or "")}
            for row in failures
        ],
        "distributions": distributions,
        "warning_rates": _warning_rates(successes),
    }


def _warning_rates(records: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    counts: dict[str, int] = {}
    for row in records:
        for warning in row.get("warnings") or ():
            counts[str(warning)] = counts.get(str(warning), 0) + 1
    return [
        {"warning": warning, "count": count,
         "rate": round(count / max(len(records), 1), 6)}
        for warning, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]


def baseline_from_summary(summary: Mapping[str, Any]) -> dict[str, Any]:
    """Create robust reviewed ranges, not exact stochastic expectations."""

    metrics = {}
    for key, row in (summary.get("distributions") or {}).items():
        span = max(float(row["p90"]) - float(row["p10"]), 1e-9)
        metrics[key] = {
            "median": row["median"],
            "robust_low": row["p10"],
            "robust_high": row["p90"],
            "material_tolerance": round(max(span * 0.35, abs(float(row["median"])) * 0.03), 6),
        }
    baseline = {
        "schema_version": BASELINE_SCHEMA_VERSION,
        "kind": "atlas-structural-calibration-baseline",
        "cohort": summary.get("cohort"),
        "preset": summary.get("preset"),
        "grid": summary.get("grid"),
        "seeds": summary.get("requested_seeds"),
        "metrics": metrics,
    }
    if summary.get("source"):
        baseline["source"] = summary["source"]
    return baseline


def compare_baseline(summary: Mapping[str, Any],
                     baseline: Mapping[str, Any]) -> dict[str, Any]:
    """Return material median drift and compatibility errors."""

    incompatibilities = []
    for field in ("cohort", "preset", "grid"):
        if baseline.get(field) != summary.get(field):
            incompatibilities.append({
                "field": field, "baseline": baseline.get(field),
                "current": summary.get(field),
            })
    if baseline.get("seeds") != summary.get("requested_seeds"):
        incompatibilities.append({"field": "seeds", "baseline": baseline.get("seeds"),
                                  "current": summary.get("requested_seeds")})
    drift = []
    current = summary.get("distributions") or {}
    for key, expected in (baseline.get("metrics") or {}).items():
        if key not in current:
            drift.append({"metric": key, "reason": "metric missing"})
            continue
        median = float(current[key]["median"])
        tolerance = float(expected["material_tolerance"])
        low = float(expected["robust_low"]) - tolerance
        high = float(expected["robust_high"]) + tolerance
        if median < low or median > high:
            drift.append({
                "metric": key, "baseline_median": expected["median"],
                "current_median": median, "accepted_low": round(low, 6),
                "accepted_high": round(high, 6),
            })
    return {
        "compatible": not incompatibilities,
        "incompatibilities": incompatibilities,
        "material_drift": drift,
        "requires_explanation": bool(incompatibilities or drift),
    }


def _decode_thumbnail(record: Mapping[str, Any], size: tuple[int, int]) -> Image.Image:
    encoded = str(record.get("thumbnail") or "")
    if encoded.startswith("data:image") and "," in encoded:
        raw = base64.b64decode(encoded.split(",", 1)[1])
        return Image.open(io.BytesIO(raw)).convert("RGB").resize(size)
    colour = (112, 34, 38) if record.get("status") == "failed" else (38, 43, 51)
    return Image.new("RGB", size, colour)


DEFAULT_CAPTION_METRICS = (
    ("land_fraction", "land {:.1%}"),
    ("major_continent_count", "continents {:.0f}"),
)


def render_contact_sheet(records: Sequence[Mapping[str, Any]], output: Path,
                         *, columns: int = 3,
                         caption_metrics: Sequence[tuple[str, str]] = DEFAULT_CAPTION_METRICS,
                         ) -> Path:
    """Render every requested seed, including failure cards, in input order."""

    tile = (360, 180)
    caption = 68
    gap, margin = 12, 18
    rows = max(1, math.ceil(len(records) / columns))
    sheet = Image.new("RGB", (
        margin * 2 + columns * tile[0] + (columns - 1) * gap,
        margin * 2 + rows * (tile[1] + caption) + (rows - 1) * gap,
    ), (18, 20, 24))
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default()
    for index, record in enumerate(records):
        row, column = divmod(index, columns)
        x = margin + column * (tile[0] + gap)
        y = margin + row * (tile[1] + caption + gap)
        sheet.paste(_decode_thumbnail(record, tile), (x, y))
        if record.get("status") == "failed":
            detail = "FAILED — " + str(record.get("error") or "unknown error")[:90]
        else:
            metrics = record.get("metrics") or {}
            parts = [template.format(float(metrics.get(key) or 0.0))
                     for key, template in caption_metrics]
            parts.append(f"flags {len(record.get('warnings') or [])}")
            detail = "; ".join(parts)
        draw.multiline_text(
            (x + 5, y + tile[1] + 7), f"seed {record['seed']}\n{detail}",
            font=font, fill=(238, 240, 244), spacing=4)
    output.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(output)
    return output


def format_summary(summary: Mapping[str, Any], comparison: Mapping[str, Any] | None,
                   drift_note: str = "",
                   title: str = "Atlas structural calibration") -> str:
    lines = [
        f"# {title}",
        "",
        f"- Cohort: `{summary['cohort']}` — {summary['purpose']}",
        f"- Preset/grid: `{summary['preset']}` at "
        f"{summary['grid']['width']}×{summary['grid']['height']}",
        f"- Outcomes: {summary['success_count']} passed, "
        f"{summary['failure_count']} failed of {summary['seed_count']}",
        f"- Ordinary seed: {summary['ordinary_seed']}",
        "- Outlier seeds: " + (", ".join(
            str(row["seed"]) for row in summary["outlier_seeds"]) or "none"),
        "", "## Distributions", "",
        "| Metric | Minimum | P10 | Median | P90 | Maximum | MAD |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for key, row in summary["distributions"].items():
        lines.append(
            f"| {key} | {row['minimum']} | {row['p10']} | {row['median']} | "
            f"{row['p90']} | {row['maximum']} | {row['mad']} |")
    lines.extend(["", "## Failed seeds", ""])
    if summary["failed_seeds"]:
        lines.extend(f"- `{row['seed']}`: {row['error']}"
                     for row in summary["failed_seeds"])
    else:
        lines.append("- None")
    if comparison is not None:
        lines.extend(["", "## Baseline comparison", ""])
        lines.append(
            f"- Material drift: {len(comparison['material_drift'])} metric(s)")
        lines.append(
            f"- Compatible cohort definition: {comparison['compatible']}")
        if comparison["requires_explanation"]:
            lines.append(f"- Explanation: {drift_note or 'MISSING — required before acceptance'}")
    lines.extend(["", "The contact sheet includes every requested seed; ordinary, "
                  "outlier, and failed outcomes are never filtered for appearance.", ""])
    return "\n".join(lines)


def run_calibration(
    cohort_name: str,
    *,
    preset: str = "balanced",
    out_dir: Path | str = "out/calibration",
    baseline_path: Path | str | None = None,
    drift_note: str = "",
    preview_builder: Callable[..., Mapping[str, Any]] = generate_preview,
) -> dict[str, Any]:
    cohort = COHORTS[cohort_name]
    source_before = calibration_source_snapshot()
    records = []
    for seed in cohort.seeds:
        try:
            preview = judged_against_preset(dict(preview_builder(
                seed, preset=preset, width=cohort.width, height=cohort.height,
                include_image=True)), preset)
            records.append({
                "seed": seed, "status": "passed",
                "metrics": preview.get("metrics") or {},
                "warnings": warnings_for_preview(preview),
                "contract": preview.get("contract") or {},
                "thumbnail": preview.get("thumbnail"),
            })
        except Exception as error:  # a failed seed is calibration evidence
            records.append({
                "seed": seed, "status": "failed",
                "error": f"{type(error).__name__}: {error}",
            })
    summary = summarize_records(records, cohort=cohort, preset=preset)
    source_after = calibration_source_snapshot()
    summary['source'] = source_after
    summary['source_unchanged'] = same_calibration_source(source_before, source_after)
    comparison = None
    if baseline_path:
        baseline = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
        comparison = compare_baseline(summary, baseline)
    root = Path(out_dir) / f"{cohort.name}-{preset}"
    root.mkdir(parents=True, exist_ok=True)
    raw_path = root / "raw.json"
    raw_path.write_text(json.dumps({
        "schema_version": CALIBRATION_SCHEMA_VERSION,
        "summary": summary, "comparison": comparison,
        "source_before": source_before,
        "drift_note": drift_note,
        "records": [{key: value for key, value in row.items()
                     if key != "thumbnail"} for row in records],
    }, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    summary_path = root / "summary.md"
    summary_path.write_text(
        format_summary(summary, comparison, drift_note), encoding="utf-8")
    contact_path = render_contact_sheet(records, root / "contact-sheet.png")
    return {
        "summary": summary, "comparison": comparison,
        "requires_explanation": bool(
            comparison and comparison["requires_explanation"] and not drift_note.strip()),
        "raw": str(raw_path), "human_summary": str(summary_path),
        "contact_sheet": str(contact_path),
        "baseline": baseline_from_summary(summary),
    }
