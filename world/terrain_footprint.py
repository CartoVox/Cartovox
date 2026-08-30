"""Compact geographic masks for durable feature-shaped terrain edits."""

from __future__ import annotations

from typing import Any, Mapping

import numpy as np


ENCODING = "row_spans_v1"
MAX_SOURCE_SIDE = 16_384
MAX_SPANS = 100_000


def encode_mask(mask: np.ndarray) -> dict[str, Any]:
    """Encode a boolean grid as half-open row spans."""
    source = np.asarray(mask, dtype=bool)
    if source.ndim != 2 or not source.size:
        raise ValueError("Terrain footprint must be a non-empty 2D mask")
    spans: list[list[int]] = []
    for row in range(source.shape[0]):
        padded = np.pad(source[row].astype(np.int8), (1, 1))
        transitions = np.diff(padded)
        starts = np.flatnonzero(transitions == 1)
        ends = np.flatnonzero(transitions == -1)
        spans.extend([int(row), int(start), int(end)]
                     for start, end in zip(starts, ends))
    if not spans:
        raise ValueError("Terrain footprint has no selected cells")
    return {
        "encoding": ENCODING,
        "width": int(source.shape[1]),
        "height": int(source.shape[0]),
        "spans": spans,
    }


def decode_mask(value: Mapping[str, Any], shape: tuple[int, int]) -> np.ndarray:
    """Decode spans onto ``shape``, scaling normalized cells when necessary."""
    if not isinstance(value, Mapping) or value.get("encoding") != ENCODING:
        raise ValueError("Terrain footprint encoding is unsupported")
    try:
        source_width = int(value.get("width"))
        source_height = int(value.get("height"))
    except (TypeError, ValueError) as exc:
        raise ValueError("Terrain footprint dimensions are invalid") from exc
    target_height, target_width = map(int, shape)
    if (not 0 < source_width <= MAX_SOURCE_SIDE
            or not 0 < source_height <= MAX_SOURCE_SIDE
            or target_width <= 0 or target_height <= 0):
        raise ValueError("Terrain footprint dimensions are outside safe limits")
    raw_spans = value.get("spans")
    if not isinstance(raw_spans, list) or len(raw_spans) > MAX_SPANS:
        raise ValueError("Terrain footprint span list is invalid")
    out = np.zeros((target_height, target_width), dtype=bool)
    for raw in raw_spans:
        if not isinstance(raw, (list, tuple)) or len(raw) != 3:
            raise ValueError("Terrain footprint contains an invalid row span")
        try:
            row, start, end = map(int, raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "Terrain footprint contains a non-numeric row span") from exc
        if not (0 <= row < source_height and 0 <= start < end <= source_width):
            raise ValueError("Terrain footprint row span is outside its grid")
        y0 = int(np.floor(row * target_height / source_height))
        y1 = int(np.ceil((row + 1) * target_height / source_height))
        x0 = int(np.floor(start * target_width / source_width))
        x1 = int(np.ceil(end * target_width / source_width))
        out[y0:max(y0 + 1, y1), x0:max(x0 + 1, x1)] = True
    if not out.any():
        raise ValueError("Terrain footprint does not reach the current grid")
    return out
