"""The accepted, native Shape revision between Create and the first terrain point."""
from __future__ import annotations

from copy import copy
import hashlib
import json
from pathlib import Path
import re
from types import SimpleNamespace

import numpy as np

from .candidate_transforms import Conflict
from .manifest import atomic_write_json
from .progress import checkpoint

FILE = "candidate_shape.json"


def _numbers(value):
    # JSON.stringify emits 6100 for 6100.0 and 0 for negative zero.
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {key: _numbers(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_numbers(item) for item in value]
    return value


def digest(value):
    encoded = json.dumps(_numbers(value), sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def source_id(seed, choice, preset, stamp):
    return hashlib.sha256(json.dumps([seed, choice, preset, stamp]).encode()).hexdigest()


def _rivers(raw):
    """An accepted RV2a layer is already in the edited geographic frame."""
    if raw is None:
        return None
    if (not isinstance(raw, dict) or raw.keys() != {"schema_version", "revision", "rivers"}
            or type(raw["schema_version"]) is not int or raw["schema_version"] != 1
            or type(raw["revision"]) is not int or not 0 <= raw["revision"] < 2**53
            or not isinstance(raw["rivers"], list) or len(raw["rivers"]) > 128):
        raise ValueError("rivers")
    if not raw["rivers"]:
        return None
    from . import candidate_rivers
    ids = set()
    for row in raw["rivers"]:
        if (not isinstance(row, dict) or not isinstance(row.get("id"), str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", row["id"]) or row["id"] in ids
                or row.get("flags") or not isinstance(row.get("nodes"), list)
                or not 2 <= len(row["nodes"]) <= 256):
            raise ValueError("river")
        ids.add(row["id"])
        for node in row["nodes"]:
            if (not isinstance(node, dict) or node.get("anchor", "geographic") not in ("geographic", "landmass")
                    or (node.get("anchor") == "landmass" and not node.get("landmass_id"))
                    or any(type(node.get(k)) not in (int, float) or abs(node[k]) > bound
                           for k, bound in (("lon", 180), ("lat", 90)))):
                raise ValueError("node")
    return candidate_rivers.normalise_layer(raw)


def _explicit(op):
    op = dict(op)
    if op["kind"] in ("archipelago", "reroll"):
        return op
    if op["kind"] in ("add", "erase"):
        op.setdefault("hardness_ppm", 500000)
    else:
        op["targets"] = sorted(op["targets"])
        if op["kind"] != "delete":
            op.setdefault("destination", op["pivot"])
            op.setdefault("turn_udeg", 0)
            op.setdefault("scale_ppm", 1000000)
            op.setdefault("join", False)
    return op


def accept(history, revision, rivers=None):
    """Encode the prefix with explicit defaults and stable target order."""
    if not history:
        return None
    layer = _rivers(rivers)
    if not history["operations"] and not layer:
        return None
    record = dict(history, revision=revision, operations=[_explicit(op) for op in history["operations"]])
    if layer:
        record["rivers"] = layer
    return dict(record, digest=digest(record))


def validate(raw, *, source=None):
    """Check the envelope and replay budget before the job allocates any ground."""
    from .candidate_shape import MAX_BYTES, MAX_CELLS, _history, _integer
    if not isinstance(raw, dict) or len(json.dumps(raw, allow_nan=False)) > MAX_BYTES:
        raise ValueError("shape")
    history = raw.copy()
    signature = history.pop("digest")
    revision = _integer(history.pop("revision"))
    layer = history.pop("rivers", None)
    identity, frame = history["source"], history["frame"]
    if (not isinstance(identity, str) or not re.fullmatch("[0-9a-f]{64}", identity)
            or (source is not None and source != identity)
            or not isinstance(frame, dict) or frame.keys() != {
                "version", "generator_epoch", "width", "height", "radius_km", "seam_shift_cells",
                "shift_turns", "held", "reason", "ground_hash"}
            or _integer(frame["width"], 1, 2880) * _integer(frame["height"], 1, 1440) > MAX_CELLS):
        raise ValueError("source")
    _integer(frame["version"], 1, 1)
    _integer(frame["generator_epoch"], 1)
    _integer(frame["seam_shift_cells"], 0, frame["width"] - 1)
    if (type(frame["held"]) is not bool or not isinstance(frame["reason"], str)
            or type(frame["radius_km"]) not in (float, int) or frame["radius_km"] <= 0
            or frame["shift_turns"] != frame["seam_shift_cells"] / frame["width"]
            or not isinstance(frame["ground_hash"], str)
            or not re.fullmatch("[0-9a-f]{64}", frame["ground_hash"])):
        raise ValueError("frame")
    _history(history, identity)
    record = accept(history, revision, layer)
    if record is None or signature != record["digest"] or record != raw:
        raise ValueError("digest")
    return record


def from_request(body, seed, preset, stamp, *, unsupported):
    raw = body.get("candidate_shape")
    if raw is None:
        return None
    card = body.get("candidate") or {}
    if unsupported or not isinstance(card, dict) or card.get("seed", seed) != seed:
        raise ValueError("candidate")
    choice = card.get("choice_id", seed)
    if type(choice) is not int or not 0 <= choice < 2**53:
        raise ValueError("choice")
    from .build_stamp import GENERATOR_EPOCH
    record = validate(raw, source=source_id(seed, choice, preset, stamp))
    if record["frame"]["generator_epoch"] != GENERATOR_EPOCH:
        raise ValueError("epoch")
    return record


def install(folder, record, *, setup=None):
    """Save only in the new job directory. Rebuilds never overwrite the source."""
    from .override import get_world_overrides
    regions = get_world_overrides(folder).get("region_briefs", [])
    base = dict(regions=regions, setup=setup)
    data = dict(schema_version=1, shape=validate(record), base_digest=digest(base), **base)
    checkpoint()
    atomic_write_json(str(Path(folder) / FILE), data)


def read(folder, *, required=False):
    from .ui_text import Text
    path = Path(folder) / FILE
    if not required and not path.exists() and not path.is_symlink():
        return None
    try:
        if path.is_symlink() or path.stat().st_size > 4 * 1024**2:
            raise ValueError("shape")
        data = json.loads(path.read_text(encoding="utf8"))
        if (type(data["schema_version"]) is not int or data["schema_version"] != 1
                or not isinstance(data["regions"], list)
                or data["base_digest"] != digest(dict(regions=data["regions"], setup=data["setup"]))):
            raise ValueError("base")
        validate(data["shape"])
        return data
    except (KeyError, OSError, TypeError, ValueError, OverflowError, RecursionError) as exc:
        raise ValueError(Text("A map document is damaged. Its files were preserved; restore a project backup before editing.")) from exc


def complete(folder, report):
    data = read(folder, required=True)
    if data["shape"]["digest"] != report["digest"]:
        raise Conflict("digest")
    atomic_write_json(str(Path(folder) / FILE), dict(data, result=report))


def checkpoint_inputs(folder):
    """Nothing is added to an old world's keys, even a null value."""
    data = read(folder)
    if data is None:
        from .workshop_shape import read as workshop
        records = workshop(folder)
        return {"workshop_shape": digest(records)} if records else {}
    return {"candidate_shape": data["shape"]["digest"], "candidate_base": data["base_digest"]}


def compile_lines(layer, grid, index):
    if not layer:
        return []
    from . import candidate_rivers
    checked = candidate_rivers.review_outlets(layer, index.labels > 0)
    for river in checked["rivers"]:
        if river["flags"]:
            raise Conflict("river_outlet")
        for node in river["nodes"]:
            if node["anchor"] == "landmass":
                x = int((node["lon"] + 180) * grid.w / 360) % grid.w
                y = int((90 - node["lat"]) * grid.h / 180)
                if (index.hit(x, y) or {}).get("id") != node["landmass_id"]:
                    raise Conflict("river_anchor")
    return candidate_rivers.compile_to_river_lines(checked)


def apply(ctx, point, data):
    """Reconstruct the original preview ground before later author edits."""
    from .candidate_ground import ground_frame
    from .candidate_plates import transport
    from .candidate_replay import replay_parsed
    from .candidate_selection import selection
    from .candidate_transforms import operations
    from .override import apply_ground_edits
    from .tectonics import has_no_sea

    shape = data["shape"]
    checkpoint()
    initial = copy(ctx)
    initial.overrides_data = dict(region_briefs=data["regions"])
    initial.terrain_protection = initial.coast_lasso_scope = None
    foundation = (data.get("setup") or {}).get("foundation")
    if point.terrain_import is not None:
        from . import candidate_import
        if not foundation:
            raise Conflict("source")
        candidate_import.check_files(ctx.out_dir, foundation)
        initial.overrides_data["elevation_nudges"] = candidate_import.original_coasts(ctx)
    elif foundation:
        raise Conflict("source")
    apply_ground_edits(initial, point)
    actual = ground_frame(point)
    # Rebuild records that a shift was reused. Its grid and roll are identical.
    if any(actual[k] != v for k, v in shape["frame"].items() if k not in ("reason", "held")):
        raise Conflict("frame")
    grid, source = ctx.grid, shape["source"]
    index = selection(grid, point.land, source)
    parsed = operations(shape["operations"])
    held, sheet = candidate_import.constraints(ctx, point) if foundation else (None, None)
    result = replay_parsed(grid, point.elev, index, source, parsed, held=held, dry=has_no_sea(ctx.cfg))
    tec, decisions = transport(point.tec, point.land, result)
    checkpoint()
    changed = (result.elevation != point.elev) | (result.land != point.land)
    # An author may trace over water already at the requested depth.
    # Those cells are still part of the explicit connection.
    from .candidate_coast import _core
    for op in parsed:
        if op.brush:
            changed |= _core(grid, op.brush.points)
    if result.origin is not None:
        changed |= (result.origin < 0) | (result.motion != 0)
    lines = compile_lines(shape.get("rivers"), grid, result.index)
    point.tec, point.elev, point.land = tec, result.elevation, result.land
    report = dict(digest=shape["digest"], revision=shape["revision"], operations=result.reports,
                  plate_transport=decisions, rivers=len(lines), components=len(result.index.parts),
                  ground_hash=ground_frame(point)["ground_hash"])
    if foundation:
        candidate_import.carry(ctx, point, result)
        report["sheet"] = sheet
    if result.family:
        point.family = SimpleNamespace(tags=result.family.tags, names=result.family.names)
    point.shape = SimpleNamespace(mask=changed, land=result.land, lines=lines, report=report,
                                  consumed={digest(n) for n in point.nudges})


def protect(point, before, elevation, protection):
    from .coast_lasso import hold_mask
    shape = point.shape
    # A later deliberate Sculpt stroke supersedes the candidate at those cells.
    shape.mask = shape.mask & (before == elevation)
    return hold_mask(shape.mask.copy(), elevation, protection)


def verify(shape, land):
    if shape is None:
        return None
    lost = shape.mask & (shape.land != land)
    if lost.any():
        y, x = np.unravel_index(lost.argmax(), lost.shape)
        raise Conflict(f"topology:{x},{y}")
    return dict(shape.report, protected_cells=int(shape.mask.sum()), lost_cells=0,
                final_land_hash=hashlib.sha256(np.asarray(land, dtype="u1").tobytes()).hexdigest())
