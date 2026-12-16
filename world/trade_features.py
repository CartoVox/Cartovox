"""Translate a server-held trade run into the existing feature edit vocabulary.

This step is pure. The settlement builder checks land, fit and occupancy and
lays each route through configure_author_roads. Filing follows those checks.
"""
from __future__ import annotations

import math
import re

from .edit_schema import normalise_operation
from .feature_edits import author_road
from .trade_ground import MODES


def feature_operations(run):
    """Only surviving additions. Never copy inherited towns or recorded links.

    The returned coordinates are geographic. Region work belongs to that
    region's publisher and must never be submitted on the parent cell grid.
    """
    run_id = run["run_id"]
    if run["schema_version"] != 1 or not re.fullmatch(r"[0-9a-f]{32}", run_id):
        raise ValueError("Invalid trade run")
    final, points = run["final"], run["points"]
    if tuple(run["modes"]) != MODES or len(final["modes"]) != len(run["edges"]):
        raise ValueError("Invalid trade links")
    operations = []
    places = {}

    def add(key, lon, lat, **fields):
        if not (math.isfinite(lon) and math.isfinite(lat) and -180 <= lon <= 180 and -90 <= lat <= 90):
            raise ValueError("Invalid trade position")
        edit = dict(id=f"edit_trade_{run_id}_{key}", origin="trade", trade_run=run_id,
                    lon=lon, lat=lat, **fields)
        operations.append(normalise_operation("feature_removals", edit))

    for town in final["towns"]:
        if town["ended"] is not None or town["parcel"] < 0:
            continue
        parcel = town["parcel"]
        name = town["name"]
        places.setdefault(parcel, name)
        if town["founded"] is None:
            continue
        lon, lat = town["at"]
        if not name.strip() or len(name) > 80 or points[parcel] != town["at"]:
            raise ValueError("Invalid trade settlement")
        add(f"town_{parcel}", lon, lat, domain="civilization", action="add",
            feature_type="settlement", feature_id="civilization:settlement:author",
            feature_name=name, feature_role="t", settlement_tier="town", author_name=name,
            target_lat=lat, target_lon=lon, trade_role=town["role"], trade_town=town["id"])

    for (a, b, recorded), mode in zip(run["edges"], final["modes"], strict=True):
        if recorded or not mode:
            continue
        if mode not in (1, 2, 3) or not 0 <= a < b < len(points):
            raise ValueError("Invalid trade corridor")
        ends = [places.get(p, "") for p in (a, b)]
        kind = MODES[mode]
        add(f"link_{a}_{b}", *points[a], domain="settlement", action="draw",
            feature_type=kind, points=[points[a][:], points[b][:]], ends=ends,
            feature_name=" – ".join(ends) if all(ends) else "",
            **({"road_class": "mainline" if mode == 3 else "spur"} if mode != 2 else {}))
        if author_road(operations[-1]) is None:
            raise ValueError("Invalid trade course")
    if len({op["id"] for op in operations}) != len(operations):
        raise ValueError("Duplicate trade feature")
    if run.get("region") or run.get("local"):
        from .trade_regions import project
        project(run, operations)
    return operations


def state(folder, run):
    """Determine the next permitted action from durable edits, including after undo."""
    from .override import get_world_overrides

    wanted = {op["id"]: op for op in feature_operations(run)}
    if wanted:
        saved = {op["id"]: op for op in get_world_overrides(str(folder))["feature_removals"]
                 if op["id"] in wanted}
        if saved:
            if saved != wanted:
                return "changed"
            if run.get("region"):
                from .region_peoples import read
                record = read(str(folder), *run["region"], build_missing=False)
                built = {row["id"] for group in ("places", "roads") for row in record[group]}
                return "file" if wanted.keys() <= built else "incomplete"
            from .manifest import read_json
            from pathlib import Path
            summary = read_json(str(Path(folder)/"world_summary.json"), {})
            reports = summary.get("feature_edits", {})
            built = {row["id"] for group in ("civilization", "settlement")
                     for row in reports.get(group, []) if row.get("status") == "applied"}
            return "file" if wanted.keys() <= built else "incomplete"
    if run["stale"]:
        return "changed"
    return "apply" if wanted else "file"


def application(folder, run_id):
    """No operations from the browser. Use the normal revision-checked rebuild."""
    from .manifest import load_manifest
    from .trade_preview import load

    run = load(folder)
    if not run or run.get("region") or run["run_id"] != run_id or state(folder, run) != "apply":
        raise ValueError("Trade preview is no longer current")
    manifest = load_manifest(str(folder)) or {}
    return {"active_revision": manifest.get("active_revision") or "legacy",
            "override_strategy": "append", "preset": manifest.get("preset") or "balanced",
            "overrides": {"feature_removals": feature_operations(run)}}


def add_to_region(folder, run_id):
    """Save through Applied edits. No parent terrain or settlement rebuild."""
    from .override import _merge_overrides, get_world_overrides, save_world_overrides
    from .trade_preview import load

    run = load(folder)
    if not run or not run.get("region") or run["run_id"] != run_id or state(folder, run) != "apply":
        raise ValueError("Trade preview is no longer current")
    updated = _merge_overrides(get_world_overrides(str(folder)), {"feature_removals": feature_operations(run)})
    save_world_overrides(str(folder), updated)
    return {"added": run_id}


def file_in_chronicle(folder, run_id, title):
    """Keep one dated entry on canon. Chronicle undo removes the entry and
    feature undo remains independent. The saved run is an immutable receipt.
    """
    from pathlib import Path
    from .historical_maps import update_historical_map
    from .manifest import atomic_write_json, read_json
    from .trade_preview import load, discard

    run = load(folder)
    if not run or run["run_id"] != run_id or state(folder, run) != "file":
        raise ValueError("Trade preview is no longer current")
    if not isinstance(title, str) or not 0 < len(title.strip()) <= 160:
        raise ValueError("Missing Chronicle title")
    root = Path(folder)
    history = read_json(str(root/"historical_map.json"), {})
    if history.get("active_branch_id") not in (None, "", "canon"):
        raise ValueError("File the trade run in canon")
    path = root/"history"/"trade"/(run["run_id"]+".json")
    run.pop("stale")
    start = run["params"]["start_year"]
    end = start+run["params"]["span"]-1
    event = dict(id="trade_"+run_id, source_event_id="trade_"+run_id, title=title, year=end,
                 type="other", participants=[r["name"] for r in run["final"]["realms"]])
    command = dict(action="write_events", era=dict(id="era_trade_"+run_id, title=title,
                   year_label=f"{start}–{end}", start_year=start, end_year=end), events=[event])
    existing = path.exists()
    if existing and read_json(str(path), None) != run:
        raise ValueError("Different trade receipt")
    if not existing:
        atomic_write_json(str(path), run, compact=True)
    try:
        update_historical_map(str(root), command)
    except Exception:
        if not existing:
            path.unlink(missing_ok=True)
        raise
    discard(folder, run_id)
    return {"filed": run_id}
