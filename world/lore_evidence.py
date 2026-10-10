"""Cross-check generated geographic claims against their saved source records.

This checks map agreement, not the truth of author canon or of political,
economic and historical hypotheses. Legacy descriptions remain readable and
are reported as unverified rather than supplied with invented provenance.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from .held_passes import passes_in_range, range_centre
from .lore_status import field_status
from .measurements import label_adjacency, spherical_midpoint
from .transport_facts import transport_records, transport_features, validate_transport_source


def check_saved_lore(world_dir):
    from .scientific_validation import InvariantResult

    root = Path(world_dir)
    issues = []
    counts = {"connections": 0, "border_records": 0, "authored_route_lists": 0,
              "held_pass_records": 0}

    def read(name):
        value = json.loads((root / name).read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError(f"{name} must contain an object")
        return value

    try:
        lore = read("world_lore.json")
        if not lore.get("geographic_evidence_version"):
            return InvariantResult("lore.geographic_evidence", "warning",
                                   "This world's descriptions predate geographic evidence records", counts)
        if lore["geographic_evidence_version"] != 1:
            raise ValueError("Unsupported geographic evidence version")
        config, source = (read(name) for name in ("world_config.json", "transport_source.json"))
        validate_transport_source(source)
        names = (read("world_summary.json")["names"] if config.get("save_json", True)
                 else source["names"])
        with np.load(root / "world_data.npz", allow_pickle=False) as archive:
            owners = archive["realm"]
        height, width = owners.shape
        grid = SimpleNamespace(h=height, w=width, radius_km=float(config["radius_km"]))
        if source.get("schema_version") != 1 or source.get("grid") != {
                "width": width, "height": height, "radius_km": grid.radius_km}:
            issues.append("Saved route source has an incompatible schema or planet grid")
        records = transport_records(SimpleNamespace(**source["settlement"]),
                                    names, grid=grid)
        recorded = {row["id"]: row for row in records}
        expected_geometry = {row["properties"]["id"]: row["geometry"] for row in
            transport_features(SimpleNamespace(**source["settlement"]), names, grid=grid)}
        features = read("world_features.geojson")["features"]
        mapped = {}
        for feature in features:
            properties = feature.get("properties") or {}
            fid = properties.get("id")
            if fid in recorded:
                if fid in mapped:
                    issues.append(f"Duplicate mapped transport identity: {fid}")
                mapped[fid] = properties
                if feature.get("geometry") != expected_geometry[fid]:
                    issues.append(f"Mapped {fid}.geometry disagrees with native cell centres or seam cuts")
        for fid, record in recorded.items():
            properties = mapped.get(fid) or {}
            for field in ("name", "length_km", "source_fingerprint"):
                if properties.get(field) != record[field]:
                    issues.append(f"Mapped {fid}.{field} disagrees with the saved transport path")
            if properties.get("endpoints") != [role for role in record["endpoints"] if role]:
                issues.append(f"Mapped {fid}.endpoints disagree with saved endpoint roles")
        trade = lore.get("trade") or {}
        if field_status(trade, "routes") == "author":
            counts["authored_route_lists"] += 1
        else:
            if trade.get("transport_evidence_version") != 1:
                issues.append("Generated route descriptions are missing their evidence version")
            seen = set()
            for route in trade.get("routes") or []:
                evidence = route.get("evidence") or {}
                fid = evidence.get("feature_id")
                record = recorded.get(fid)
                if not record or not record["connection_known"] or fid in seen:
                    issues.append(f"Unresolved or repeated route evidence: {fid}")
                    continue
                seen.add(fid)
                counts["connections"] += 1
                if evidence.get("source_fingerprint") != record["source_fingerprint"]:
                    issues.append(f"Lore {fid} has stale path evidence")
                for field, source_field in (("name", "name"), ("origin", "origin"),
                                             ("destination", "destination"), ("length_km", "length_km"),
                                             ("endpoint_ids", "endpoints"), ("kind", "kind")):
                    if route.get(field) != record[source_field]:
                        issues.append(f"Lore {fid}.{field} disagrees with the saved transport record")
                for field in ("goods_traded", "major_hazard"):
                    if route.get(field) is not None and field_status(route, field) != "author":
                        issues.append(f"Lore {fid}.{field} claims more than its path establishes")
            expected = {fid for fid, row in recorded.items() if row["connection_known"]}
            if seen != expected:
                issues.append("Generated connection coverage disagrees with the saved network")
        adjacency = label_adjacency(owners)
        realms = lore.get("realms") or []
        by_owner = {int(row["provenance"]["realm_owner_id"]): row for row in realms}
        for owner, realm in by_owner.items():
            expected = {other for other in adjacency.get(owner, set()) if other in by_owner}
            if set(realm.get("neighbours") or []) != {by_owner[other]["name"] for other in expected}:
                issues.append(f"{realm['id']} neighbours disagree with saved territory")
            borders = realm.get("border_evidence") or []
            if len(borders) != len(expected) or {row.get("realm_id") for row in borders} != {
                    by_owner[other]["id"] for other in expected}:
                issues.append(f"{realm['id']} border evidence coverage disagrees with saved territory")
            for border in borders:
                counts["border_records"] += 1
                other = next((key for key, row in by_owner.items() if row["id"] == border.get("realm_id")), None)
                cells = border.get("cells") or []
                if len(cells) != 2:
                    issues.append(f"{realm['id']} is missing a border sample")
                    continue
                (r1, c1), (r2, c2) = cells
                in_bounds = all(0 <= r < height and 0 <= c < width for r, c in cells)
                adjacent = (r1 == r2 and (c1 - c2) % width in (1, width - 1)) or (c1 == c2 and abs(r1 - r2) == 1)
                if not in_bounds or not adjacent or {int(owners[r1, c1]), int(owners[r2, c2])} != {owner, other}:
                    issues.append(f"{realm['id']} border sample is not on its shared border")
                    continue
                positions = [(90 - (r + .5) * 180 / height, -180 + (c + .5) * 360 / width) for r, c in cells]
                lat, lon = spherical_midpoint(*positions)
                if border.get("sample") != {"lat": round(lat, 4), "lon": round(lon, 4)}:
                    issues.append(f"{realm['id']} border focus disagrees with its sample cells")
        # A realm's count of a nearby range's held passes is derived: it must
        # still be what the saved passes and range give by the shared rule.
        if (root / "world_summary.json").is_file():
            summary = read("world_summary.json")
            ranges = summary.get("mountain_ranges") or []
            passes = summary.get("passes") or []
            for realm in realms:
                for feature in (realm.get("pressures") or {}).get("nearby_features") or []:
                    if not isinstance(feature, dict) or "held_passes" not in feature:
                        continue
                    counts["held_pass_records"] += 1
                    fid = str(feature.get("id") or "")
                    index = int(fid[1:]) if fid[:1] == "M" and fid[1:].isdigit() else 0
                    record = ranges[index - 1] if 0 < index <= len(ranges) else None
                    centre = range_centre(record) if isinstance(record, dict) else None
                    expected = (len(passes_in_range(passes, centre, record, (height, width),
                                                    grid.radius_km)) if centre else None)
                    if feature["held_passes"] != expected:
                        issues.append(f"{realm['id']} held passes near {feature.get('name')} "
                                      "disagree with the saved passes")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError) as error:
        issues.append(f"Geographic evidence cannot be checked: {error}")
    return InvariantResult("lore.geographic_evidence", "error" if issues else "pass",
                           "Generated lore disagrees with saved map evidence" if issues else
                           "Generated connections and neighbours agree with saved map evidence",
                           {**counts, "issue_count": len(issues), "issues": issues[:30]})
