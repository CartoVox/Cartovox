"""Shared dynamic-map field interface and declared data dependencies."""

from __future__ import annotations

import numpy as np

from .upsample import SCALED_VIEW_REGISTRY, scaled_view_required_fields


DYNAMIC_MAP_SCHEMA_VERSION = 8


DYNAMIC_VIEW_IDS = frozenset(
    view_id for view_id, spec in SCALED_VIEW_REGISTRY.items()
    if spec.get("dynamic_filter")
)


_VIEW_ARRAY = {
    view_id: str(spec["primary_field"])
    for view_id, spec in SCALED_VIEW_REGISTRY.items()
    if spec.get("dynamic_filter") and spec.get("primary_field")
}


_REQUIRED_FIELDS = {
    view_id: set(scaled_view_required_fields(view_id))
    for view_id in DYNAMIC_VIEW_IDS
}


class _FieldBundle:
    """The small npz-like interface used by the painters after resampling."""

    def __init__(self, fields: dict[str, np.ndarray]):
        self._fields = fields
        self.files = tuple(fields)

    def __getitem__(self, name: str) -> np.ndarray:
        return self._fields[name]
