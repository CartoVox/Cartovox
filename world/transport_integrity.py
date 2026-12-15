"""Independent checks of native generated lines against their saved ground.

Authored lines may intentionally cross water, mountains or other obstacles.
They remain author canon and are counted separately, never certified as a
generated ground route. Legacy paths remain readable without new proof.
"""
from __future__ import annotations

import numpy as np

from .feature_routes import ROUTE_LISTS
from .transport_routing import MODEL_VERSION


def native_route_issues(source, land=None, lake=None):
    settlement = source.get("settlement") or {}
    model = settlement.get("routing_model")
    counts = {"generated": 0, "authored": 0, "routing_model": model}
    issues = []
    if model is None:
        return issues, counts
    if type(model) is not int or model != MODEL_VERSION:
        return ["Unsupported native routing model"], counts
    height, width = source["grid"]["height"], source["grid"]["width"]
    plane = source["grid"].get("plane")
    ground = marine = None
    if land is not None:
        land = np.asarray(land, dtype=bool)
        lake = np.zeros_like(land) if lake is None else np.asarray(lake, dtype=bool)
        if land.shape != (height, width) or lake.shape != land.shape:
            return ["Route ground differs from its saved grid"], counts
        ground, marine = land & ~lake, ~land & ~lake
        canal = np.asarray(settlement.get("canal_cells") or [], dtype=np.int64).reshape(-1, 2)
        if len(canal):
            # A canal the author cut is sea to a ship (world/canals.py).
            canal = canal[(canal[:, 0] >= 0) & (canal[:, 0] < height)
                          & (canal[:, 1] >= 0) & (canal[:, 1] < width)]
            marine = marine.copy()
            marine[canal[:, 0], canal[:, 1]] = True
    places = settlement.get("route_places") or {}
    if not isinstance(places, dict):
        return ["Native route places must be a mapping"], counts
    for kind, path_key, role_key, drawn_key, _name_key in ROUTE_LISTS:
        paths = settlement.get(path_key) or []
        ends = settlement.get(role_key) or []
        drawn = settlement.get(drawn_key) or []
        for i, value in enumerate(paths):
            identity = f"{kind}_{i + 1}"
            author = kind in ("railway", "river_service") or (i < len(drawn) and drawn[i])
            counts["authored" if author else "generated"] += 1
            path = np.asarray(value)
            if (path.ndim != 2 or path.shape[1:] != (2,) or len(path) < 2
                    or path.dtype.kind not in "iu" or np.any(path < 0)
                    or np.any(path[:, 0] >= height) or np.any(path[:, 1] >= width)):
                issues.append(f"{identity}: invalid native cell path")
                continue
            delta = np.abs(np.diff(path.astype(np.int64), axis=0))
            # Older recorded sheets did not distinguish open edges in their
            # path validation. They keep their original readable contract.
            if plane is None or plane.get("wraps") or plane.get("adjacency_version", 1) == 1:
                delta[:, 1] = np.minimum(delta[:, 1], width - delta[:, 1])
            if plane is not None and plane.get("wraps_y", plane.get("wraps")):
                delta[:, 0] = np.minimum(delta[:, 0], height - delta[:, 0])
            if np.any(delta > 1) or np.any(np.max(delta, axis=1) == 0):
                issues.append(f"{identity}: missing, repeated or nonadjacent path cells")
            if kind == "river_service":
                pair = ends[i] if i < len(ends) else []
                if (len(pair) != 2 or pair[0] == pair[1]
                        or (places and any(role not in places for role in pair))):
                    issues.append(f"{identity}: river service must link two recorded settlements")
                continue
            if author:
                continue
            pair = ends[i] if i < len(ends) else []
            if (len(pair) != 2 or pair[0] == pair[1] or any(role not in places for role in pair)
                    or list(path[0]) != places.get(pair[0]) or list(path[-1]) != places.get(pair[-1])):
                issues.append(f"{identity}: path does not reach its two recorded settlements")
            pieces = [(path, ground)]
            if kind == "sea_lane":
                accesses = settlement.get("sea_lane_access") or []
                access = accesses[i] if i < len(accesses) else None
                if (not isinstance(access, list) or len(access) != 2
                        or any(type(n) is not int or n < 1 for n in access)
                        or sum(access) >= len(path)):
                    issues.append(f"{identity}: missing or invalid harbour access lengths")
                    continue
                first, last = access
                pieces = [(path[:first], ground), (path[first:-last], marine), (path[-last:], ground)]
                # A quay crosses an edge, never the corner of a water cell.
                if delta[first - 1].sum() != 1 or delta[-last].sum() != 1:
                    issues.append(f"{identity}: harbour does not meet an adjacent shore edge")
            for piece, mask in pieces:
                if mask is None:
                    continue
                if not mask[piece[:, 0], piece[:, 1]].all():
                    issues.append(f"{identity}: traverses forbidden ground or water")
                for (r, c), (rr, cc) in zip(piece, piece[1:]):
                    if r != rr and c != cc and (not mask[r, cc] or not mask[rr, c]):
                        issues.append(f"{identity}: crosses a blocked corner")
                        break
    return issues, counts


def saved_route_ground_check(world_dir, archive):
    from .scientific_validation import InvariantResult
    from .transport_facts import read_transport_source
    try:
        source = read_transport_source(world_dir)
        if source is None or source["settlement"].get("routing_model") is None:
            return InvariantResult("routes.ground", "warning",
                "Legacy transport paths have no native ground verification", {})
        if "land" not in archive or "lake" not in archive:
            raise ValueError("Native transport verification needs saved land and lake fields")
        issues, counts = native_route_issues(source, archive["land"], archive["lake"])
        from pathlib import Path
        import json
        from .manifest import load_json
        root = Path(world_dir)
        config = json.loads((root / "world_config.json").read_text(encoding='utf-8')) if (root / "world_config.json").exists() else {}
        if config.get("save_json", True) and (root / "world_summary.json").exists():
            summary = load_json(root / "world_summary.json")
            places = {f"{prefix}{i+1}": [int(row["row"]), int(row["col"])]
                for prefix, key in (("C", "cradles"), ("s", "secondary_centres"), ("t", "towns"))
                for i, row in enumerate(summary.get(key) or [])}
            counts["place_source"] = "world_summary.json"
            if places != source["settlement"].get("route_places"):
                issues.append("Native transport settlement cells disagree with the world summary")
        else:
            counts["place_source"] = "compact transport records"
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
        issues, counts = [str(error)], {}
    return InvariantResult("routes.ground", "error" if issues else "pass",
        "Generated paths disagree with saved ground" if issues else
        "Generated paths reach their settlements on valid ground and sea; drawn paths remain author canon",
        {**counts, "issues": issues[:30], "issue_count": len(issues)})
