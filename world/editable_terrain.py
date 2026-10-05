"""Convert saved-world terrain evidence into editable native vector objects.

Each vector carries an ``origin``: the world revision it was made from, the
terrain and detail of the conversion, and a fingerprint of the vector as it was
made. After the world is rebuilt the Studio can tell a vector is stale, and
:func:`refresh` replaces the ones the author has not changed with vectors from
the rebuilt ground while every vector the author moved, resized, restyled or
regrouped stays exactly as they left it.
"""

from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
from typing import Any

import numpy as np

from . import map_illustration, map_objects, render_studio


MODES = ("mountains", "forests", "both")
AMOUNTS = {"light": 120, "balanced": 300, "rich": 600}
LAYER_STEM = "terrain-generated"

_RELIEF_KINDS = ("mountain", "hill", "volcano")
_TREE_KINDS = ("tree", "broadleaf_tree", "palm_tree", "dead_tree", "marsh_reeds")
_LABELS = {
    "mountain": "Mountain from saved relief",
    "hill": "Hill from saved relief",
    "volcano": "Volcano from saved tectonics",
    "tree": "Pine from saved biome",
    "broadleaf_tree": "Broadleaf tree from saved biome",
    "palm_tree": "Palm from saved biome",
    "dead_tree": "Dead tree from saved conditions",
    "marsh_reeds": "Reeds from saved wetland",
}
_STYLES = {
    "mountain": {"stroke": "#343c38", "fill": "#aebaae", "width": 1.25,
                 "shadow": .2, "shadow_blur": 2, "shadow_x": 1, "shadow_y": 2},
    "hill": {"stroke": "#465936", "fill": "#a9be72", "width": 1,
             "shadow": .1, "shadow_blur": 1.5, "shadow_x": 1, "shadow_y": 1.5},
    "volcano": {"stroke": "#342a28", "fill": "#685852", "width": 1.25,
                "shadow": .2, "shadow_blur": 2, "shadow_x": 1.5, "shadow_y": 2},
    "tree": {"stroke": "#1e3a22", "fill": "#3e6c3a", "width": 1,
             "shadow": .15, "shadow_blur": 1.5, "shadow_x": 1, "shadow_y": 1.5},
    "broadleaf_tree": {"stroke": "#264824", "fill": "#5c943e", "width": 1,
                       "shadow": .15, "shadow_blur": 1.5, "shadow_x": 1, "shadow_y": 1.5},
    "palm_tree": {"stroke": "#305424", "fill": "none", "width": 1.25,
                  "shadow": .1, "shadow_blur": 1, "shadow_x": 1, "shadow_y": 1},
    "dead_tree": {"stroke": "#625044", "fill": "none", "width": 1,
                  "shadow": .1, "shadow_blur": 1, "shadow_x": 1, "shadow_y": 1},
    "marsh_reeds": {"stroke": "#52683c", "fill": "none", "width": 1,
                    "shadow": 0},
}


#: What an author changes when they edit a vector made from terrain. Its
#: fingerprint covers these, normalised as the Studio stores them, so an edit
#: and its undo leave the vector exactly as it was made.
_SHAPE_FIELDS = ("kind", "name", "x", "y", "size", "aspect", "angle", "flip", "opacity",
                 "visible", "locked", "stroke", "fill", "width", "points", "asset", "texture",
                 "group", "group_path", "layer", "dash", "cap", "join", "door_state", "shadow", "shadow_blur", "shadow_x",
                 "shadow_y", "shadow_color", "blur", "blend", "masks", "handles", "height")
#: Edits that came later than the fields above. They join the fingerprint
#: only when set, so every vector made before them keeps its fingerprint.
_LATER_SHAPE_FIELDS = ("shear_x", "shear_y", "clip")


def _normal(value: Any) -> Any:
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return round(float(value), 5)
    if isinstance(value, str) and value.startswith("#"):
        return value.lower()
    if isinstance(value, list):
        return [_normal(item) for item in value]
    if isinstance(value, dict):
        return {key: _normal(item) for key, item in value.items()}
    return value


def shape_fingerprint(item: dict[str, Any]) -> str:
    merged = {**map_objects.DEFAULT, **item}
    shape = {key: _normal(merged.get(key)) for key in _SHAPE_FIELDS}
    shape.update({key: _normal(merged[key]) for key in _LATER_SHAPE_FIELDS if merged.get(key)})
    return hashlib.sha256(json.dumps(shape, sort_keys=True, separators=(",", ":"),
                                     default=str).encode("utf-8")).hexdigest()[:16]


def revision_token(world_dir: str | Path) -> str:
    """The world revision as an origin records it."""
    from .manifest import load_manifest
    revision = str((load_manifest(str(world_dir)) or {}).get("active_revision") or "legacy")
    return re.sub(r"[^A-Za-z0-9_.-]", "-", revision)[:40] or "legacy"


def parse_origin(origin: Any) -> dict[str, str] | None:
    if not isinstance(origin, str) or not map_objects.ORIGIN.fullmatch(origin):
        return None
    revision, mode, amount, fingerprint = origin.split("/")
    return {"revision": revision, "mode": mode, "amount": amount, "fingerprint": fingerprint}


def _identifier(seed: int, kind: str, x: float, y: float, variant: int) -> str:
    evidence = f"{seed}:{kind}:{x:.5f}:{y:.5f}:{variant}".encode("ascii")
    return f"terrain-{kind}-{hashlib.sha256(evidence).hexdigest()[:14]}"


def _layer(appearance: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    layers = appearance["object_layers"]
    for layer in layers:
        if layer["id"] == LAYER_STEM and layer["visible"] and not layer["locked"]:
            return layer, False
    if len(layers) >= map_objects.MAX_LAYERS:
        raise ValueError("Unlock the Editable terrain layer or remove a drawing layer first")
    used = {layer["id"] for layer in layers}
    identifier = LAYER_STEM
    suffix = 2
    while identifier in used:
        identifier = f"{LAYER_STEM}-{suffix}"
        suffix += 1
    return {**map_objects.LAYER_DEFAULT, "id": identifier,
            "name": "Editable terrain"}, True


def _candidate(seed: int, family: str, kind: str, x: float, y: float,
               extent: float, variant: int, mirror: bool,
               width: int, height: int) -> dict[str, Any]:
    size = max(.25, min(100.0, extent / width * 100.0))
    centre_y = np.clip(y - extent * .45, 0.0, float(height))
    return {
        "id": _identifier(seed, kind, x, y, variant),
        "kind": kind, "name": _LABELS[kind],
        "x": round(float(x) / width * 100.0, 5),
        "y": round(float(centre_y) / height * 100.0, 5),
        "size": round(size, 5),
        "aspect": round((.9, 1.0, 1.08, .96)[variant % 4], 3),
        "angle": 0, "flip": bool(mirror),
        **_STYLES[kind],
        "source_family": family,
    }


def _candidates(source: render_studio.Source, plan: dict[str, Any],
                mode: str) -> list[dict[str, Any]]:
    width, height = (plan["resolution"][key] for key in ("width", "height"))
    cache: dict[str, Any] = {}
    rows: list[dict[str, Any]] = []
    if mode in {"mountains", "both"}:
        placed = map_illustration.relief_placements(source, plan, cache)
        for index in range(len(placed["x"])):
            kind = _RELIEF_KINDS[int(placed["kind"][index])]
            rows.append(_candidate(
                source.seed, "relief", kind, placed["x"][index], placed["y"][index],
                placed["width"][index], int(placed["variant"][index]),
                bool(placed["mirror"][index]), width, height))
    if mode in {"forests", "both"}:
        placed = map_illustration.tree_placements(source, plan, cache)
        for index in range(len(placed["x"])):
            kind = _TREE_KINDS[int(placed["kind"][index])]
            rows.append(_candidate(
                source.seed, "canopy", kind, placed["x"][index], placed["y"][index],
                placed["height"][index], int(placed["variant"][index]),
                bool(placed["mirror"][index]), width, height))
    return rows


def _varied_order(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Preserve natural abundance while retaining one example of each available kind."""
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        priority = hashlib.sha256(row["id"].encode("ascii")).hexdigest()
        row["_priority"] = priority
        buckets[row["kind"]].append(row)
    for values in buckets.values():
        values.sort(key=lambda item: item["_priority"])
    kinds = [kind for kind in (*_RELIEF_KINDS, *_TREE_KINDS) if buckets[kind]]
    ordered = [buckets[kind].pop(0) for kind in kinds]
    ordered.extend(sorted(
        (row for values in buckets.values() for row in values),
        key=lambda item: item["_priority"]))
    for row in ordered:
        row.pop("_priority", None)
    return ordered


def generate(world_dir: str | Path, *, mode: str, amount: str,
             base: str = "full", appearance: dict[str, Any] | None = None,
             layer_order: list[str] | None = None) -> dict[str, Any]:
    """Return bounded, editable objects derived from one saved world."""
    if mode not in MODES:
        raise ValueError("Choose mountains, forests or both terrain families")
    if amount not in AMOUNTS:
        raise ValueError("Choose light, balanced or rich editable terrain")
    wanted_layers = ["mountains"] if mode == "mountains" else (
        ["forests"] if mode == "forests" else ["mountains", "forests"])
    plan = render_studio.plan(
        str(world_dir), resolution=1024, base=base, layers=wanted_layers,
        appearance=appearance, layer_order=layer_order)
    if plan["coordinates"]["space"] != "geographic":
        raise ValueError("Editable generated terrain is available on geographic world maps")
    source = render_studio.Source(str(world_dir))
    eligible = _varied_order(_candidates(source, plan, mode))
    current = plan["appearance"]["objects"]
    existing = {item["id"] for item in current}
    target = min(AMOUNTS[amount], len(eligible))
    selected = eligible[:target]
    fresh = [item for item in selected if item["id"] not in existing]
    capacity = map_objects.MAX_OBJECTS - len(current)
    fresh = fresh[:max(0, capacity)]
    layer, created = _layer(plan["appearance"])
    revision = revision_token(world_dir)
    for item in fresh:
        item.pop("source_family", None)
        item["layer"] = layer["id"]
        item["origin"] = f"{revision}/{mode}/{amount}/{shape_fingerprint(item)}"
    combined = map_objects.clean_objects([*current, *fresh], plan["appearance"]["assets"])
    candidate_layers = [*plan["appearance"]["object_layers"]]
    if created:
        candidate_layers.append(layer)
    map_objects.clean_layers(candidate_layers, combined)
    counts = Counter(item["kind"] for item in fresh)
    return {
        "version": 1,
        "mode": mode,
        "amount": amount,
        "layer": layer,
        "layer_created": created,
        "objects": fresh,
        "eligible": len(eligible),
        "target": target,
        "already_present": sum(item["id"] in existing for item in selected),
        "capacity_remaining": capacity - len(fresh),
        "omitted": max(0, len(eligible) - target) + max(0, len(selected) - len(fresh)
                       - sum(item["id"] in existing for item in selected)),
        "kind_counts": dict(sorted(counts.items())),
        "disable_layers": wanted_layers,
        "source": ("Saved elevation and local relief, volcanic boundaries and provinces, "
                   "biome, canopy, wetlands, snowline and the world seed"),
    }


def refresh(world_dir: str | Path, *, base: str = "full",
            appearance: dict[str, Any] | None = None,
            layer_order: list[str] | None = None) -> dict[str, Any]:
    """Bring the vectors made from terrain up to the rebuilt world.

    A vector made before the world's current revision that the author has not
    changed is replaced by what the same conversion makes from the rebuilt
    ground; one they changed, and anything on a hidden or locked layer, stays.
    """
    # Only the cleaned composition is read from the plan; any layer will do.
    plan = render_studio.plan(
        str(world_dir), resolution=1024, base=base, layers=["mountains"],
        appearance=appearance, layer_order=layer_order)
    current = plan["appearance"]["objects"]
    layers = {layer["id"]: layer for layer in plan["appearance"]["object_layers"]}
    revision = revision_token(world_dir)
    stale: dict[tuple[str, str], list[str]] = defaultdict(list)
    # An edited vector joins the rebuilt world as it is: its origin moves to
    # this revision and keeps the fingerprint it was made with, so it stays
    # recognisably changed by the author and no later refresh replaces it.
    retag: dict[str, str] = {}
    edited = held = up_to_date = 0
    for item in current:
        origin = parse_origin(item.get("origin"))
        if origin is None:
            continue
        if origin["revision"] == revision:
            up_to_date += 1
        elif shape_fingerprint(item) != origin["fingerprint"]:
            edited += 1
            retag[item["id"]] = (f"{revision}/{origin['mode']}/{origin['amount']}/"
                                 f"{origin['fingerprint']}")
        elif (not layers.get(item.get("layer"), {}).get("visible", True)
              or layers.get(item.get("layer"), {}).get("locked", False)):
            held += 1
        elif origin["mode"] in MODES and origin["amount"] in AMOUNTS:
            stale[(origin["mode"], origin["amount"])].append(item["id"])
    removed = {identifier for identifiers in stale.values() for identifier in identifiers}
    remaining = [item for item in current if item["id"] not in removed]
    added: list[dict[str, Any]] = []
    layer = None
    created = False
    for (mode, amount), _identifiers in sorted(stale.items()):
        result = generate(world_dir, mode=mode, amount=amount, base=base,
                          appearance={**plan["appearance"], "objects": remaining + added},
                          layer_order=layer_order)
        added.extend(result["objects"])
        layer = layer or result["layer"]
        created = created or result["layer_created"]
    return {
        "version": 1,
        "refresh": True,
        "revision": revision,
        "remove": sorted(removed),
        "objects": added,
        "retag": retag,
        "layer": layer,
        "layer_created": created,
        "edited_kept": edited,
        "held": held,
        "up_to_date": up_to_date,
    }
