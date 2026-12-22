"""Cross-output checks for market potential, source evidence and access costs.

These validate agreement with the declared model. They do not establish actual
production, transport capacity, demand or historical economic activity.
"""
from __future__ import annotations

import pickle
from pathlib import Path

from .economic_facts import resource_views
from .freshness import file_hash
from .manifest import load_json
from .species_ranges import saved_radius_km
from .lore_status import field_status
from .market_transport import connections, saved_records
from .markets import GOODS, REACH_KM, MARKET_RULES_VERSION, _craft_markets, reckon


def check_saved_economy(world_dir):
    from .scientific_validation import InvariantResult

    root = Path(world_dir)
    issues, missing = [], []
    counts = {"markets": 0, "priced_connections": 0}

    def read(name):
        return load_json(root / name)

    try:
        lore = read("world_lore.json")
        markets = lore.get("markets") or []
        if not markets:
            return InvariantResult("lore.economic_evidence", "pass", "No market claims to cross-check", counts)
        if lore.get("economic_evidence_version") != 1:
            return InvariantResult("lore.economic_evidence", "warning", "These saved markets predate economic evidence records", counts)
        versions = {(row.get("provenance") or {}).get("version") for row in markets}
        if versions and all(isinstance(version, int) and 0 < version < MARKET_RULES_VERSION for version in versions):
            return InvariantResult("lore.economic_evidence", "warning",
                                   "These markets use earlier goods rules; regenerate their views to check against the current habitat model",
                                   {**counts, "saved_rules": sorted(versions), "current_rules": MARKET_RULES_VERSION})
        if versions != {MARKET_RULES_VERSION}:
            issues.append("Missing, mixed or unsupported market rule versions")
        from .deposits import RULES_VERSION as deposit_rules
        saved_deposit_rules = {(row.get("provenance", {}).get("ground_evidence") or {}).get("deposit_rules_version")
                               for row in markets if row.get("provenance", {}).get("deposits_known")}
        if saved_deposit_rules and all(type(version) is int and 0 < version < deposit_rules
                                       for version in saved_deposit_rules):
            return InvariantResult("lore.economic_evidence", "warning",
                "These markets use earlier mineral access rules; regenerate their views to check against recorded road segments",
                {**counts, "saved_deposit_rules": sorted(saved_deposit_rules), "current_deposit_rules": deposit_rules})
        if saved_deposit_rules and saved_deposit_rules != {deposit_rules}:
            issues.append("Missing, mixed or unsupported mineral access rule versions")
        config = read("world_config.json")
        radius = float(config["radius_km"])
        summary = read("world_summary.json") if config.get("save_json", True) else None
        source = read("transport_source.json") if (root / "transport_source.json").exists() else {}
        names = summary.get("names", {}) if summary is not None else source.get("names", {})
        access = connections(saved_records(root, names), [row["settlement"] for row in markets], REACH_KM)
        if access is None:
            missing.append("recorded transport source; legacy straight-line proxy retained")
        from .lore_override import get_lore_overrides
        from .markets import clean_overrides, generated, present_prices
        options = clean_overrides(get_lore_overrides(str(root)).get("markets"))
        edits = options["edits"]
        if summary is not None and (root / "provinces.json").exists():
            memberships = read("provinces.json")["realms"]
            # Re-read real habitat/deposit inputs rather than trusting an
            # output row whose total and contributor list were edited together.
            fresh_rows = generated(lore, summary, memberships, names, radius,
                                   world_dir=str(root) if config.get("save_npz", True) else None,
                                   transport=saved_records(root, names))
            fresh_by_id = {row["id"]: row for row in fresh_rows}
            if set(fresh_by_id) != {row["id"] for row in markets}:
                issues.append("Markets disagree with their recorded realm seats and settlements")
            for row in markets:
                fresh = fresh_by_id.get(row["id"], {})
                # The ways towns and metals reach the seat, and the seat's
                # ways to other markets' makers, price its goods, so they are
                # checked against the saved routes like the rest.
                for field in ("raw_supply", "goods_evidence", "realm_id", "towns", "collection_paths",
                              "landing_paths", "carried_inland", "unlanded_catch", "maker_paths", "bronze_paths",
                              "provenance"):
                    if row.get(field) != fresh.get(field):
                        issues.append(f"{row['id']}.{field} disagrees with source settlements and ground")
        elif summary is not None:
            missing.append("province membership source; local market assignment cannot be independently checked")
        seen = set()
        for row in markets:
            counts["markets"] += 1
            fid = row["id"]
            if fid in seen:
                issues.append(f"Duplicate market {fid}")
            seen.add(fid)
            for field in ("added", "removed"):
                if row.get(field, []) != edits.get(fid, {}).get(field, []):
                    issues.append(f"{fid}.{field} disagrees with saved author choices")
            raw = row.get("raw_supply")
            if raw is None:
                issues.append(f"{fid} is missing its raw supply evidence")
            else:
                evidence = row.get("goods_evidence") or {}
                total = {good: sum(item["weight"] for item in contributors) for good, contributors in evidence.items()}
                if raw != total:
                    issues.append(f"{fid} raw supply differs from its weighted contributors")
                # Its towns, and the coastal towns of inland markets that
                # land only their sea catch here.
                members = {row["settlement"], *(row.get("towns") or [])}
                landing = set(row.get("landing_paths") or {})
                if any(item["settlement"] not in members
                       and not (item["settlement"] in landing and (good == "salt" or GOODS.get(good, ("", ""))[1] == "sea"))
                       for good, values in evidence.items() for item in values):
                    issues.append(f"{fid} includes goods outside its local collection area")
            ground = (row.get("provenance") or {}).get("ground_evidence") or {}
            missing.extend(ground.get("missing") or [])
            for name, fingerprint in (ground.get("source_files") or {}).items():
                # Older evidence fingerprinted the whole settings file.
                if name not in {"world_data.npz", "world_config.json"} or fingerprint != file_hash(root / name):
                    issues.append(f"{fid} has stale ground evidence: {name}")
            settings = ground.get("ground_settings")
            if settings is not None and settings != {"radius_km": float(saved_radius_km(str(root)))}:
                issues.append(f"{fid} has stale ground evidence: planet radius")
            wanted = access["connections"][row["settlement"]] if access is not None else None
            if row.get("market_connections") != wanted:
                issues.append(f"{fid} access differs from recorded transport paths")
            if access is not None and row.get("transport_basis") != {key: value for key, value in access.items() if key != "connections"}:
                issues.append(f"{fid} transport cost assumptions are stale")
            counts["priced_connections"] += sum(price.get("method") in ("mapped_path_cost", "maker_path_cost")
                                                for price in (row.get("prices") or {}).values())
        # Plain rows read from a file: copied four times quicker than by deepcopy.
        expected = pickle.loads(pickle.dumps(markets))
        _craft_markets(expected, radius)
        # Ordered by the counts the text was written with (markets.held_counts).
        reckon(expected, radius, (lore.get("market_counts") or {}).get("markets"))
        # The saved prices include the author's conversion and unit. Derive
        # those again from the overrides, independently of the saved rows.
        present_prices(expected, options.get("currency"))
        for actual, fresh in zip(markets, expected):
            for field in ("supply", "currency", "prices", "sells", "staples", "buys"):
                if actual.get(field) != fresh.get(field):
                    issues.append(f"{actual['id']}.{field} disagrees with its inputs and mapped access")
        trade = lore.get("trade") or {}
        if field_status(trade, "resources") != "author":
            if trade.get("resource_evidence_version") != 1 or trade.get("resources") != resource_views(markets, lore):
                issues.append("Resource descriptions disagree with their market goods")
        if summary is not None and (summary.get("lore") or {}).get("economic_evidence_version") == 1:
            saved = summary["lore"]
            for field in ("markets", "trade"):
                if saved.get(field) != lore.get(field):
                    issues.append(f"Summary {field} disagrees with saved lore")
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError) as error:
        issues.append(f"Economic evidence could not be read: {type(error).__name__}: {error}")
    return InvariantResult("lore.economic_evidence", "error" if issues else "warning" if missing else "pass",
                           "Economic claims disagree with saved evidence" if issues else
                           "Market views agree; some evidence is unavailable" if missing else
                           "Goods, market access, cost estimates and resource views agree",
                           {**counts, "issues": issues[:30], "issue_count": len(issues), "missing": sorted(set(missing))})
