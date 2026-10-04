"""Saved contracts for the climate solver's diagnostic moisture accounting."""

from __future__ import annotations

import os
from typing import Any, Dict

import numpy as np

from .manifest import atomic_write_json


SCHEMA_VERSION = 2
PROVENANCE_FILENAME = "moisture_provenance.json"
SOURCE_FIELD_NAMES = (
    "precip_ocean_source_mm",
    "precip_recycled_source_mm",
    "precip_unresolved_source_mm",
    "moisture_unresolved_fraction",
    "ocean_evaporation_mm",
    "land_evapotranspiration_mm",
    "evaporation_annual_mm",
)


def moisture_export_fields(climate: Any) -> Dict[str, np.ndarray]:
    """Return optional versioned fields without weakening legacy saves."""
    fields: Dict[str, np.ndarray] = {}
    for name in SOURCE_FIELD_NAMES:
        value = getattr(climate, name, None)
        if value is not None:
            fields[name] = np.asarray(value, dtype=np.float32)
    if fields:
        fields["moisture_provenance_schema"] = np.asarray(
            [SCHEMA_VERSION], dtype=np.int16)
    return fields


def write_moisture_provenance(out_dir: str, climate: Any) -> Dict[str, Any]:
    """Write the JSON-readable moisture budget produced by ``Climate``."""
    report = dict(getattr(climate, "moisture_provenance", {}) or {})
    report.setdefault("schema_version", SCHEMA_VERSION)
    report.setdefault("available", bool(report))
    report.setdefault("fields", list(SOURCE_FIELD_NAMES))
    report.setdefault(
        "legacy_compatibility",
        "Worlds without these optional fields retain the ocean-fetch diagnostic.")
    atomic_write_json(os.path.join(out_dir, PROVENANCE_FILENAME), report)
    return report
