"""Durable author-edit records shared by Studio and the simulator.

The first sculpt format was deliberately tiny: a list of anonymous elevation
nudges and a list of anonymous story pins.  Anonymous records can be replayed,
but they cannot be selected, edited, disabled, or referred to safely by a
future feature-aware editor.  This module adds that identity without changing
what legacy worlds mean.

Existing operation fields stay at the top level so the terrain and lore
pipelines continue to read them.  The added metadata is descriptive and safe
for older consumers to ignore.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Dict, Iterable, Mapping


SCHEMA_VERSION = 2
EDIT_ID_PATTERN = re.compile(r"edit_[a-z0-9_-]{8,80}$")
EDIT_BUCKETS = ("elevation_nudges", "feature_removals", "custom_pois",
                "region_briefs")


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, default=str)


def _legacy_id(bucket: str, index: int, operation: Mapping[str, Any]) -> str:
    """Give an old anonymous record a stable identity for its current order."""
    payload = {
        "bucket": str(bucket),
        "index": int(index),
        "operation": {
            key: value for key, value in operation.items()
            if key not in {"id", "schema_version"}
        },
    }
    digest = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()[:16]
    return f"edit_legacy_{digest}"


def valid_edit_id(value: Any) -> bool:
    return bool(EDIT_ID_PATTERN.fullmatch(str(value or "")))


def normalise_operation(bucket: str, operation: Mapping[str, Any],
                        index: int = 0) -> Dict[str, Any]:
    """Return one backward-compatible operation with durable metadata."""
    if not isinstance(operation, Mapping):
        raise TypeError("Author edits must be objects")
    out = dict(operation)
    if not valid_edit_id(out.get("id")):
        out["id"] = _legacy_id(bucket, index, out)
    out["schema_version"] = SCHEMA_VERSION
    out["enabled"] = bool(out.get("enabled", True))

    if bucket == "elevation_nudges":
        out.setdefault("domain", "terrain")
        out.setdefault("action", "reshape")
    elif bucket == "feature_removals":
        out.setdefault("domain", "world")
        out.setdefault("action", "remove")
    elif bucket == "custom_pois":
        out.setdefault("domain", "story")
        out.setdefault("action", "add")
    elif bucket == "region_briefs":
        # A drawn shape with a sentence attached. It is an author edit like
        # any other -- listed, disableable and durable -- so it carries the
        # same identity and enabled flag rather than a scheme of its own.
        out.setdefault("domain", "story")
        out.setdefault("action", "describe")
    else:
        out.setdefault("domain", str(bucket))
        out.setdefault("action", "edit")

    if "geometry" not in out and "lat" in out and "lon" in out:
        try:
            latitude = float(out["lat"])
            longitude = float(out["lon"])
        except (TypeError, ValueError):
            pass
        else:
            out["geometry"] = {
                "type": "Point",
                "coordinates": [longitude, latitude],
            }
    return out


def normalise_overrides(data: Mapping[str, Any] | None) -> Dict[str, Any]:
    """Migrate known edit lists while preserving unknown future/legacy keys."""
    source = dict(data or {})
    out = dict(source)
    for bucket in EDIT_BUCKETS:
        values = source.get(bucket) or []
        if not isinstance(values, list):
            raise TypeError(f"{bucket} must be a list")
        out[bucket] = [
            normalise_operation(bucket, operation, index)
            for index, operation in enumerate(values)
        ]
    out["schema_version"] = SCHEMA_VERSION
    return out


def enabled_operations(operations: Iterable[Mapping[str, Any]]) -> list[dict]:
    """Return only records that should participate in an active rebuild."""
    return [dict(operation) for operation in operations
            if isinstance(operation, Mapping)
            and bool(operation.get("enabled", True))]


def flatten_operations(data: Mapping[str, Any] | None) -> list[dict]:
    """Describe every known operation with its storage bucket."""
    normalised = normalise_overrides(data)
    rows = []
    for bucket in EDIT_BUCKETS:
        for operation in normalised[bucket]:
            rows.append({"bucket": bucket, **operation})
    return rows
