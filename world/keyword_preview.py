"""What one thesis phrase does on its own: the same world with and without it.

A tester asked for "a gallery working off of the same base but with one major
change". The reading already knows what each phrase sets; this builds the
structural preview twice from one seed — once from the default brief, once
with only that phrase's request applied — and says which settings moved.

The structural preview is the tectonic stage (~0.5 s at 360x180). Phrases
that reach climate, life, magic, peoples or story do not change it, and the
answer says so rather than showing two identical pictures as if they proved
something.
"""
from __future__ import annotations

import copy
import dataclasses
import functools
from typing import Any, Dict, Mapping, Optional

import numpy as np

from .brief import (THESIS_CUES, THESIS_FIELD_CONTROLS, THESIS_PLANET_CUES,
                    THESIS_SETTING_CUES, _plain_value, _readable,
                    _resolved_config, normalize_brief)
from .preview import image_to_base64, render_fast_relief, structure_for_config

WIDTH, HEIGHT = 360, 180
DEFAULT_SEED = 7
#: Fields that only say where and how big the preview is.
_FRAME = {"seed", "width", "height"}


def _row(kind: str, index: int):
    table = {"brief": THESIS_CUES, "planet": THESIS_PLANET_CUES,
             "settings": THESIS_SETTING_CUES}.get(kind)
    if table is None:
        raise ValueError("kind must be brief, planet or settings")
    if not 0 <= index < len(table):
        raise ValueError("That phrase is not in the vocabulary")
    return table[index]


def _with_brief_field(brief: Dict[str, Any], field: str, value: Any):
    raw = {key: (dict(item) if isinstance(item, dict) else item)
           for key, item in brief.items()}
    if "." in field:
        section, key = field.split(".", 1)
        raw.setdefault(section, {})
        raw[section][key] = value
    else:
        raw[field] = value
    return normalize_brief(raw)


def _changed(before, after) -> Dict[str, Dict[str, Any]]:
    moved = {}
    for field in dataclasses.fields(before):
        name = field.name
        if name in _FRAME:
            continue
        old, new = getattr(before, name), getattr(after, name)
        if isinstance(old, float) and isinstance(new, float):
            same = abs(old - new) <= 1e-9
        else:
            same = old == new
        if not same:
            moved[name] = {"from": _plain_value(old), "to": _plain_value(new)}
    return moved


def _picture(cfg, seed: int):
    """(what the card shows, land mask, elevation) for one config."""
    cfg = dataclasses.replace(cfg, seed=seed, width=WIDTH, height=HEIGHT)
    grid, _tec, elev, land = structure_for_config(cfg, seed)
    area = grid.cell_area_km2
    land_share = float(area[land].sum() / grid.total_area_km2)
    shown = {
        "image": image_to_base64(render_fast_relief(grid, elev, land),
                                 format="JPEG", quality=82),
        "land_percent": round(land_share * 100.0, 1),
        "highest_m": round(float(elev[land].max())) if land.any() else 0,
    }
    return shown, land, elev


@functools.lru_cache(maxsize=4)
def _default_picture(seed: int):
    """Every phrase is compared with the same default world."""
    return _picture(_resolved_config(normalize_brief(None), None, None), seed)


def keyword_preview(kind: str, index: int,
                    seed: Optional[int] = None) -> Dict[str, Any]:
    """The default world and the same world with one phrase applied."""
    index = int(index)
    _row(kind, index)
    seed = DEFAULT_SEED if seed is None else int(seed)
    if not 0 <= seed < 2 ** 31:
        raise ValueError("seed is out of range")
    return copy.deepcopy(_keyword_preview(kind, index, seed))


@functools.lru_cache(maxsize=64)
def _keyword_preview(kind: str, index: int, seed: int) -> Dict[str, Any]:
    row = _row(kind, index)
    base_brief = normalize_brief(None)
    if kind == "brief":
        pattern, field, value, label = row
        after_cfg = _resolved_config(
            _with_brief_field(base_brief, field, value), None, None)
        sets = {"control": THESIS_FIELD_CONTROLS.get(field, ""),
                "field": field, "value": value}
    elif kind == "planet":
        pattern, value, label = row
        after_cfg = _resolved_config(base_brief, value, None)
        sets = {"control": "planet-pills", "field": "planet.profile",
                "value": value}
    else:
        pattern, values, label = row
        after_cfg = _resolved_config(base_brief, None, dict(values))
        sets = {"control": "settings-body", "field": "settings",
                "value": {name: _plain_value(item)
                          for name, item in values.items()}}
    before_cfg = _resolved_config(base_brief, None, None)
    moved = _changed(before_cfg, after_cfg)
    before, before_land, before_elevation = _default_picture(seed)
    after, after_land, after_elevation = _picture(after_cfg, seed)
    same_shape = bool(np.array_equal(before_land, after_land)
                      and np.allclose(before_elevation, after_elevation,
                                      atol=0.5))
    if not moved:
        note = ("The default world already asks for this, so the two "
                "previews are the same world.")
    elif same_shape:
        note = ("This phrase acts after the land takes shape — on relief, "
                "climate, rivers, life, peoples or story — so the shape of "
                "the land stays as it is here. The settings below are what "
                "it changes.")
    else:
        note = ("Same seed, same default brief; only this phrase differs. "
                "Low-resolution tectonic preview: a full build adds climate, "
                "rivers and erosion on top.")
    return {
        "schema_version": 1,
        "kind": kind,
        "index": index,
        "phrases": _readable(pattern),
        "reads_as": label,
        "sets": sets,
        "seed": seed,
        "changed": moved,
        "changes_shape": not same_shape,
        "before": before,
        "after": after,
        "note": note,
    }


def preview_request(body: Mapping[str, Any]) -> Dict[str, Any]:
    kind = str(body.get("kind") or "")
    try:
        index = int(body.get("index"))
    except (TypeError, ValueError) as exc:
        raise ValueError("index must be a whole number") from exc
    seed = body.get("seed")
    if seed is not None:
        try:
            seed = int(seed)
        except (TypeError, ValueError) as exc:
            raise ValueError("seed must be a whole number") from exc
    return keyword_preview(kind, index, seed)
