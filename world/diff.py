"""
Continuity diffing: what did that sculpt actually change?

Every generation and re-simulation stores a snapshot of world_summary.json in
<world>/snapshots/. Diffing the current summary against the latest snapshot
that differs from it answers the author's real question after an edit: which
rivers moved, which hearths drifted, whose frontier shrank — measured, not
guessed.

    from world.diff import snapshot_world, diff_world
    snapshot_world("worlds/world_60613_balanced")
    print(diff_world("worlds/world_60613_balanced"))
"""

import json
import os
import time
from typing import Any, Dict, List, Optional

from .names import resolve_hearth_display_names

MAX_SNAPSHOTS = 40


def snapshots_dir(world_dir: str) -> str:
    return os.path.join(world_dir, "snapshots")


def snapshot_world(world_dir: str, stats: Optional[Dict[str, Any]] = None,
                   label: Optional[str] = None) -> Optional[str]:
    """
    Store a copy of the world summary. Returns the snapshot path, or None when
    there is no summary to snapshot (e.g. a folder that is not a world).

    The copy is kept once in the revision store (``revisions/objects``),
    written exactly as the summary itself is, so a rebuild's snapshot and its
    revision share one object instead of two 13 MB copies. ``meta.json``
    names it by digest; older rows name a ``summary-*.json`` file here.
    """
    from .manifest import (atomic_write_json, object_path,
                           prune_revision_objects, store_json_object,
                           store_object)

    path = os.path.join(world_dir, "world_summary.json")
    if stats is None:
        if not os.path.exists(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                json.load(f)
            digest = store_object(world_dir, path)
        except Exception:
            return None
    else:
        digest = store_json_object(world_dir, stats)

    d = snapshots_dir(world_dir)
    os.makedirs(d, exist_ok=True)
    ts = time.strftime("%Y%m%d-%H%M%S")
    meta = _list_snapshots(world_dir)
    meta.append({"ts": ts, "label": label or "snapshot", "object": digest})
    meta = meta[-MAX_SNAPSHOTS:]
    atomic_write_json(os.path.join(d, "meta.json"), meta)

    # prune old files: a dropped row's object goes once nothing names it
    kept = {m.get("file") for m in meta}
    for fname in os.listdir(d):
        if fname.startswith("summary-") and fname not in kept:
            try:
                os.remove(os.path.join(d, fname))
            except OSError:
                pass
    try:
        prune_revision_objects(world_dir)
    except OSError:
        pass
    return object_path(world_dir, digest)


def snapshot_path(world_dir: str, row: Dict[str, Any]) -> Optional[str]:
    """The file holding one snapshot listed in ``meta.json``."""
    from .manifest import object_path

    try:
        if row.get("object"):
            return object_path(world_dir, row["object"])
        return os.path.join(snapshots_dir(world_dir), os.path.basename(row["file"]))
    except (KeyError, TypeError, ValueError):
        return None


def _list_snapshots(world_dir: str) -> List[Dict[str, Any]]:
    meta_path = os.path.join(snapshots_dir(world_dir), "meta.json")
    if not os.path.exists(meta_path):
        return []
    try:
        with open(meta_path, "r", encoding="utf-8") as f:
            rows = json.load(f)
    except Exception:
        return []
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


# ---------------------------------------------------------------------------
# Measured differences
# ---------------------------------------------------------------------------

def _fmt(n, unit="", dp=1):
    try:
        v = float(n)
    except (TypeError, ValueError):
        return str(n)
    return f"{v:,.{dp}f}{unit}"


def _km_between(lat0, lon0, lat1, lon1):
    import math
    r = 6100.0
    p0 = math.radians(lat0), math.radians(lon0)
    p1 = math.radians(lat1), math.radians(lon1)
    d = math.acos(min(1.0, max(-1.0,
        math.sin(p0[0]) * math.sin(p1[0]) +
        math.cos(p0[0]) * math.cos(p1[0]) * math.cos(p0[1] - p1[1]))))
    return d * r


def diff_stats(old: Dict[str, Any], new: Dict[str, Any]) -> List[str]:
    """Return a list of human-readable change lines, measured not invented."""
    lines: List[str] = []
    old_nm = old.get("names") or {}
    new_nm = new.get("names") or {}

    def hearth_name(index):
        feature_id = f"C{index}"
        for summary, names in ((new, new_nm), (old, old_nm)):
            resolved = resolve_hearth_display_names(
                names, {"hearth_ids": [feature_id]},
                summary.get("name_registry"))
            if resolved and resolved[0] != f"Hearth {index}":
                return resolved[0]
        return f"Hearth {index}"

    op, np_ = old.get("planet") or {}, new.get("planet") or {}
    if op and np_:
        for key, label, unit, dp in [
            ("land_fraction", "land fraction", "%", 1),
            ("land_area_km2", "land area", " M km²", 2),
            ("highest_point_m", "highest point", " m", 0),
            ("deepest_point_m", "deepest trench", " m", 0),
            ("mean_land_elevation_m", "mean land elevation", " m", 0),
        ]:
            a, b = op.get(key), np_.get(key)
            if a is None or b is None or abs(float(b) - float(a)) < 1e-9:
                continue
            if key == "land_fraction":
                lines.append(f"planet: {label} {float(a)*100:,.1f}% → "
                             f"{float(b)*100:,.1f}%")
            elif key == "land_area_km2":
                lines.append(f"planet: {label} {_fmt(a/1e6, ' M km²', 2)} → "
                             f"{_fmt(b/1e6, ' M km²', 2)}")
            else:
                lines.append(f"planet: {label} {_fmt(a, unit, dp)} → {_fmt(b, unit, dp)}")

    old_lm = old.get("landmasses") or []
    new_lm = new.get("landmasses") or []
    if len(old_lm) != len(new_lm):
        lines.append(f"landmasses: {len(old_lm)} → {len(new_lm)}")
    for i in range(min(len(old_lm), len(new_lm))):
        a, b = old_lm[i], new_lm[i]
        da = abs(b.get("area_km2", 0) - a.get("area_km2", 0))
        if da > 50000:
            lines.append(f"landmass #{i+1}: area {_fmt(a['area_km2']/1e6, ' M km²')} → "
                         f"{_fmt(b['area_km2']/1e6, ' M km²')} "
                         f"({'+' if b['area_km2'] > a['area_km2'] else ''}{_fmt(da/1e6, ' M km²')})")

    old_cr = old.get("cradles") or []
    new_cr = new.get("cradles") or []
    if len(old_cr) != len(new_cr):
        lines.append(f"hearths: {len(old_cr)} → {len(new_cr)}")
    for i in range(min(len(old_cr), len(new_cr))):
        a, b = old_cr[i], new_cr[i]
        km = _km_between(a.get("lat", 0), a.get("lon", 0),
                         b.get("lat", 0), b.get("lon", 0))
        if km > 40:
            lines.append(f"{hearth_name(i + 1)}: moved {_fmt(km, ' km', 0)} "
                         f"({a.get('kind')} → {b.get('kind') if a.get('kind') != b.get('kind') else 'same character'})")
        elif a.get("kind") != b.get("kind"):
            lines.append(f"{hearth_name(i + 1)}: character "
                         f"{a.get('kind')} → {b.get('kind')}")

    # realms: territory share from lore, paired by name. A realm's id is its
    # place in the list, so pairing by place read a realm that ended and
    # another that began in its slot as one frontier collapsing
    # ("Sultanate of Ixamaat: territory 4.3% → 0.1%").
    old_lo = old.get("lore") or {}
    new_lo = new.get("lore") or {}
    old_re, new_re = old_lo.get("realms") or [], new_lo.get("realms") or []
    if old_re and new_re:
        old_share = {r["name"]: r.get("territory_share_pct") for r in old_re if r.get("name")}
        new_share = {r["name"]: r.get("territory_share_pct") for r in new_re if r.get("name")}
        for name, b in new_share.items():
            if name not in old_share:
                lines.append(f"realm {name}: new, territory {_fmt(b, '%')}")
                continue
            a = old_share[name]
            if a is not None and b is not None and abs(b - a) >= 0.05:
                lines.append(f"realm {name}: territory {_fmt(a, '%')} → {_fmt(b, '%')}")
        for name, a in old_share.items():
            if name not in new_share:
                lines.append(f"realm {name}: gone, territory was {_fmt(a, '%')}")

    old_pp = old.get("places_of_power") or []
    new_pp = new.get("places_of_power") or []
    if len(old_pp) != len(new_pp):
        lines.append(f"places of power: {len(old_pp)} → {len(new_pp)}")

    if old_nm and new_nm:
        # Said by what the place is: the registry's keys (t387, P1) are
        # internal and meant nothing in the build log.
        for bucket, noun in (("continents", "continent"), ("oceans", "ocean"),
                             ("ranges", "mountain range"), ("rivers", "river"),
                             ("cities", "city"), ("realms", "realm"),
                             ("powers", "place of power")):
            a = old_nm.get(bucket) or {}
            b = new_nm.get(bucket) or {}
            for k in sorted(set(a) & set(b)):
                if a[k] != b[k]:
                    lines.append(f"renamed {noun}: {a[k]} → {b[k]}")

    return lines


def diff_world(world_dir: str) -> str:
    """
    Compare the current world_summary.json with the most recent snapshot that
    differs from it, and return a markdown report (empty string when there is
    no baseline or no change).
    """
    cur_path = os.path.join(world_dir, "world_summary.json")
    if not os.path.exists(cur_path):
        return ""
    try:
        with open(cur_path, "r", encoding="utf-8") as f:
            current = json.load(f)
    except Exception:
        return ""

    meta = _list_snapshots(world_dir)
    baseline = None
    for m in reversed(meta):
        snap_path = snapshot_path(world_dir, m)
        if not snap_path or not os.path.exists(snap_path):
            continue
        try:
            with open(snap_path, "r", encoding="utf-8") as f:
                snap = json.load(f)
        except Exception:
            continue
        if snap != current:
            baseline = (m, snap)
            break

    if baseline is None:
        return ""

    m, old = baseline
    lines = diff_stats(old, current)
    if not lines:
        return ""

    out = [f"## Continuity diff vs {m['ts']} ({m.get('label', 'snapshot')})", ""]
    out += [f"- {ln}" for ln in lines]
    out.append("")
    return "\n".join(out)
