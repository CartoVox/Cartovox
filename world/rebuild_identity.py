"""Draft-owned decisions and evidence-bound identities for accepted rebuild copies."""
import copy
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import uuid
from .manifest import read_json, atomic_write_json

FILE = "entity_identities.json"


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def subject_key(category, subject):
    return f"{category}:{subject.get('tier', '')}:{subject['id']}"


def binding(subject):
    return digest(subject)


def inventory(directory):
    from .rebuild_continuity import GROUPS, _settlements, _routes, _public_place, _public_route
    summary = read_json(str(Path(directory) / "world_summary.json"), {}) or {}
    groups = [group for group in GROUPS if isinstance(summary.get(group[0]), list)]
    places, _ = _settlements(summary, groups)
    routes, _ = _routes(directory)
    values = [("settlement", _public_place(row)) for row in places]
    values += [("route", _public_route(row)) for row in (routes or [])]
    counts = Counter(subject_key(category, row) for category, row in values)
    return {subject_key(category, row): {"category": category, "subject": row, "binding": binding(row)}
            for category, row in values if counts[subject_key(category, row)] == 1}


def _ledger(directory):
    value = read_json(str(Path(directory) / FILE), {}) or {}
    return value.get("records", {}) if isinstance(value, dict) and value.get("schema_version") == 1 and isinstance(value.get("records"), dict) else {}


def enrich(directory, report):
    """Freeze review keys and source identity evidence with the numerical report."""
    manifest = read_json(str(Path(directory) / "world.json"), {}) or {}
    origin = {"world": manifest.get("id") or Path(directory).name, "revision": manifest.get("active_revision")}
    ledger = _ledger(directory)
    entity_counts = Counter(row.get("entity_id") for row in ledger.values() if isinstance(row, dict) and isinstance(row.get("entity_id"), str))
    counts = {side: Counter(subject_key(row["category"], row[side]) for row in report["rows"] if side in row)
              for side in ("before", "after")}
    for i, row in enumerate(report["rows"]):
        row["review_key"] = digest({"index": i, "row": row})[:24]
        row["reviewable"] = all(side in row and counts[side][subject_key(row["category"], row[side])] == 1 for side in counts)
        if "before" in row:
            key = subject_key(row["category"], row["before"]); evidence = binding(row["before"])
            saved = ledger.get(key, {})
            valid = isinstance(saved, dict) and saved.get("binding") == evidence and re.fullmatch(r"[a-f0-9]{32}", str(saved.get("entity_id", ""))) and entity_counts[saved["entity_id"]] == 1
            identity = saved["entity_id"] if valid else uuid.uuid5(uuid.NAMESPACE_URL, digest({**origin, "key": key, "binding": evidence})).hex
            row["source_identity"] = {"entity_id": identity, "registered": bool(valid), "binding": evidence}
    report["identity_review_version"] = 1
    return report


def review_state(state):
    return state.get("identity_review") or {"version": 0, "decisions": {}}


def dependencies(report, row):
    """A route can inherit identity only with confirmed endpoint correspondence."""
    if row["category"] != "route": return []
    mapping = {item["before"]["id"]: item for item in report["rows"]
               if item["category"] == "settlement" and item.get("reviewable")}
    old_ends, new_ends = row["before"].get("endpoints", []), row["after"].get("endpoints", [])
    if len(old_ends) != 2 or any(end not in mapping for end in old_ends):
        return None
    if sorted(mapping[end]["after"]["id"] for end in old_ends) != sorted(new_ends): return None
    return [mapping[end]["review_key"] for end in old_ends]


def _pairable(report):
    """Only unmatched records with unique saved keys can enter a manual pair."""
    counts = {side: Counter(subject_key(row["category"], row[side]) for row in report["rows"] if side in row)
              for side in ("before", "after")}
    return {row["review_key"]: row for row in report["rows"]
            if row["status"] in {"original_only", "rebuilt_only"}
            and all(counts[side][subject_key(row["category"], row[side])] == 1 for side in counts if side in row)}


def released_target_key(key):
    return digest({"released_rebuilt_record": key})[:24]


def _unmatched_report(state):
    """Split rejected proposals into stable original/rebuilt candidates."""
    report = copy.deepcopy((state.get("report") or {}).get("continuity"))
    if not report or report.get("identity_review_version") != 1: return report
    released = set(review_state(state).get("released_pairs", []))
    rows = []
    for row in report["rows"]:
        key = row["review_key"]
        if key not in released:
            rows.append(row); continue
        if not row.get("reviewable") or "before" not in row or "after" not in row:
            raise ValueError("A released proposal no longer has unique evidence")
        proposal = {field: row[field] for field in ("after", "basis", "status")}
        rows.append({"review_key": key, "category": row["category"], "status": "original_only",
                     "before": row["before"], "source_identity": row["source_identity"], "reviewable": False,
                     "basis": "Automatic proposal rejected and released for reassignment.", "changes": [],
                     "released_proposal": proposal})
        rows.append({"review_key": released_target_key(key), "category": row["category"], "status": "rebuilt_only",
                     "after": row["after"], "reviewable": False, "released_from": key,
                     "basis": "Rebuilt record released from a rejected automatic proposal.", "changes": []})
    if released - {row["review_key"] for row in report["rows"]}:
        raise ValueError("A released proposal is missing from the saved evidence")
    report["rows"] = rows
    return report


def _release(state, payload):
    report = (state.get("report") or {}).get("continuity") or {}
    if report.get("identity_review_version") != 1: raise ValueError("Build a new comparison draft to review identities")
    version, key, choice = payload.get("review_version"), payload.get("review_key"), payload.get("decision")
    if type(version) is not int or version < 0: raise ValueError("A valid review version is required")
    row = next((row for row in report["rows"] if row["review_key"] == key), None)
    if not row or not row.get("reviewable"):
        raise ValueError("Only a unique automatic proposal can be released or restored")
    review = copy.deepcopy(review_state(state)); released = set(review.get("released_pairs", []))
    if choice == "release" and key in released or choice == "restore" and key not in released:
        return review  # Harmless retry, including a lost successful response.
    if review["version"] != version: raise RuntimeError("The match review changed elsewhere. Refresh drafts before reviewing again.")
    if choice == "release":
        if review["decisions"].get(key) != "reject": raise ValueError("Reject the automatic match before releasing its records")
        released.add(key); review["decisions"].pop(key, None)
    else:
        pairs = review.get("manual_pairs", {})
        if key in pairs or released_target_key(key) in pairs.values():
            raise ValueError("Remove the manual pair using either of these records before restoring the proposal")
        released.remove(key); review["decisions"][key] = "reject"
    review["released_pairs"] = sorted(released)
    review["version"] += 1
    state["identity_review"] = review
    return review


def _paired_report(state):
    """Project author pairings without altering the frozen comparison evidence."""
    report = _unmatched_report(state)
    if not report or report.get("identity_review_version") != 1: return report
    available = _pairable(report)
    pairs = review_state(state).get("manual_pairs", {})
    used = set()
    for key, target in pairs.items():
        left, right = available.get(key), available.get(target)
        if (not left or not right or left["status"] != "original_only" or right["status"] != "rebuilt_only"
                or left["category"] != right["category"] or target in used
                or left["category"] == "route" and left["before"]["tier"] != right["after"]["tier"]):
            raise ValueError("A manual pair no longer has unique compatible evidence")
        used.add(target)
        left.update(after=copy.deepcopy(right["after"]), status="manual", reviewable=True, manual_pair_target=target,
                    basis="Author-selected pair; review both records before confirming their identity.")
        before, after = left["before"], left["after"]
        left["changes"] = [label + " changed" for field, label in
                           [("name", "Name"), ("tier", "Settlement tier"), ("position", "Location"),
                            ("kind", "Settlement character"), ("port", "Port status"),
                            ("endpoints", "Saved endpoints"), ("route_class", "Route class"), ("geometry_digest", "Saved path")]
                           if before.get(field) != after.get(field)]
        if left["category"] == "settlement":
            from .rebuild_continuity import _distance
            distance = _distance(before.get("position"), after.get("position"), report.get("radius_km"))
            left["distance_km"] = round(distance, 3) if distance is not None else None
        else:
            a, b = before.get("length_km"), after.get("length_km")
            left["length_delta_km"] = round(b-a, 3) if a is not None and b is not None else None
    report["rows"] = [row for row in report["rows"] if row["review_key"] not in used]
    for row in report["rows"]:
        row["manual_pairable"] = row["review_key"] in available and row["status"] in {"original_only", "rebuilt_only"}
    report["counts"] = dict(Counter(row["status"] for row in report["rows"]))
    return report


def _pair(state, payload):
    report = _unmatched_report(state) or {}
    if report.get("identity_review_version") != 1: raise ValueError("Build a new comparison draft to review identities")
    version, key, choice = payload.get("review_version"), payload.get("review_key"), payload.get("decision")
    if type(version) is not int or version < 0: raise ValueError("A valid review version is required")
    available = _pairable(report)
    left = available.get(key) if isinstance(key, str) else None
    if not left or left["status"] != "original_only": raise ValueError("Choose a unique unmatched original record")
    review = copy.deepcopy(review_state(state)); pairs = review.setdefault("manual_pairs", {})
    target = payload.get("target_key")
    if choice == "pair":
        right = available.get(target) if isinstance(target, str) else None
        if not right or right["status"] != "rebuilt_only" or right["category"] != left["category"]:
            raise ValueError("Choose a unique unmatched rebuilt record of the same category")
        if left["category"] == "route" and left["before"]["tier"] != right["after"]["tier"]:
            raise ValueError("Pair roads with roads and sea lanes with sea lanes")
        if pairs.get(key) == target: return review  # Retry after a lost response.
    elif key not in pairs: return review
    if review["version"] != version: raise RuntimeError("The match review changed elsewhere. Refresh drafts before reviewing again.")
    cleared = 0
    if choice == "pair":
        if key in pairs or target in pairs.values(): raise ValueError("That record is already paired. Remove its manual pair first.")
        pairs[key] = target
    else:
        # Find dependent routes before removing the endpoint correspondence.
        previous = _paired_report(state)
        for row in previous["rows"]:
            if row["category"] == "route" and row.get("reviewable") and key in (dependencies(previous, row) or []):
                if review["decisions"].get(row["review_key"]) == "confirm":
                    review["decisions"].pop(row["review_key"]); cleared += 1
        pairs.pop(key)
    review["decisions"].pop(key, None)
    review["cleared_route_confirmations"] = cleared
    review["version"] += 1
    state["identity_review"] = review
    return review


def project(state):
    report = _paired_report(state)
    if not report or report.get("identity_review_version") != 1: return report
    review = review_state(state); decisions = review["decisions"]
    report["review_version"] = review["version"]
    report["review_counts"] = {choice: sum(value == choice for value in decisions.values()) for choice in ("confirm", "reject")}
    for row in report["rows"]:
        row["decision"] = decisions.get(row["review_key"], "unreviewed")
        row["can_release_proposal"] = bool(row.get("reviewable") and not row.get("manual_pair_target") and row["decision"] == "reject")
        if row.get("released_proposal"):
            pairs = review.get("manual_pairs", {})
            row["can_restore_proposal"] = row["review_key"] not in pairs and released_target_key(row["review_key"]) not in pairs.values()
        needs = dependencies(report, row) if row.get("reviewable") else None
        row["can_confirm"] = needs is not None and all(decisions.get(key) == "confirm" for key in needs)
        if row["can_confirm"]: hint = ""
        elif row.get("reviewable"): hint = "Confirm the corresponding endpoint settlements first."
        elif row.get("manual_pairable"):
            hint = "Choose a rebuilt record below to review a manual pair." if row["status"] == "original_only" else "Find its unmatched original to choose a pair."
        else: hint = "This record has no unique pair; duplicate saved keys cannot carry identity."
        row["confirmation_hint"] = hint
    from .rebuild_references import project as reference_impact
    report["reference_impact"] = reference_impact((state.get("report") or {}).get("references"), report, state["target_id"], state.get("reference_selections"), state.get("status") == "accepted", state.get("name_owner_decisions"))
    report["cleared_reference_selections"] = state.get("cleared_reference_selections", 0)
    return report


def _decide(state, payload):
    report = _paired_report(state) or {}
    if report.get("identity_review_version") != 1: raise ValueError("Build a new comparison draft to review identities")
    key, choice, version = payload.get("review_key"), payload.get("decision"), payload.get("review_version")
    if choice not in {"confirm", "reject", "clear"}: raise ValueError("Unknown identity review decision")
    if type(version) is not int or version < 0: raise ValueError("A valid review version is required")
    row = next((row for row in report["rows"] if row["review_key"] == key), None)
    if not row or not row.get("reviewable"): raise ValueError("Only a unique proposed pair can be reviewed")
    review = copy.deepcopy(review_state(state)); desired = None if choice == "clear" else choice
    if review["decisions"].get(key) == desired: return review  # Safe retry after an uncertain response.
    if review["version"] != version: raise RuntimeError("The match review changed elsewhere. Refresh drafts before reviewing again.")
    if choice == "confirm":
        needs = dependencies(report, row)
        if needs is None or any(review["decisions"].get(dep) != "confirm" for dep in needs):
            raise RuntimeError("Confirm both corresponding endpoint settlements before this route")
        review["decisions"][key] = choice
    elif choice == "reject": review["decisions"][key] = choice
    else: review["decisions"].pop(key, None)
    cleared = 0
    if row["category"] == "settlement" and choice != "confirm":
        for other in report["rows"]:
            if other["category"] != "route" or not other.get("reviewable"): continue
            if key in (dependencies(report, other) or []) and review["decisions"].get(other["review_key"]) == "confirm":
                review["decisions"].pop(other["review_key"]); cleared += 1
    review["version"] += 1; review["cleared_route_confirmations"] = cleared
    state["identity_review"] = review
    return review


def confirm_matches(state):
    """Adopting a rebuild in place keeps every identity that still matches.

    Accepting a copy starts it with fresh identities except the pairs the
    author confirms, because the original keeps its own. Replacing the
    original in place is the other way round: every unique pair the author
    has not rejected keeps its identity, settlements before the routes that
    run between them, so links, notes and mentions keep pointing at the same
    places. Only places truly new or gone, and rejected pairs, change.
    Returns the number of pairs this confirmed.
    """
    report = _paired_report(state) or {}
    if report.get("identity_review_version") != 1:
        return 0
    review = copy.deepcopy(review_state(state))
    decisions = review["decisions"]
    added = 0
    rows = [row for row in report["rows"] if row.get("reviewable")]
    for row in sorted(rows, key=lambda row: row["category"] == "route"):
        key = row["review_key"]
        if key in decisions:
            continue
        needs = dependencies(report, row)
        if needs is None or any(decisions.get(dep) != "confirm" for dep in needs):
            continue
        decisions[key] = "confirm"
        added += 1
    if added:
        review["version"] += 1
        state["identity_review"] = review
    return added


def decide(state, payload):
    if payload.get("decision") in {"release", "restore"}:
        if "changes" in payload: raise ValueError("Release or restore one automatic proposal at a time")
        return _release(state, payload)
    if payload.get("decision") in {"pair", "unpair"}:
        if "changes" in payload: raise ValueError("Pair one original and rebuilt record at a time")
        return _pair(state, payload)
    changes = payload.get("changes")
    if changes is None: return _decide(state, payload)
    if not isinstance(changes, list) or not 1 <= len(changes) <= 20 or any(not isinstance(row, dict) for row in changes):
        raise ValueError("Review at most 20 visible pairs at a time")
    keys = [row.get("review_key") for row in changes]
    if any(not isinstance(key, str) for key in keys) or len(set(keys)) != len(keys): raise ValueError("Each review pair must occur once")
    candidate = copy.deepcopy(state); current = review_state(state)
    version = payload.get("review_version")
    if type(version) is not int or version < 0: raise ValueError("A valid review version is required")
    if version != current["version"]:
        if all(row.get("decision") in {"confirm", "reject", "clear"} and current["decisions"].get(row["review_key"]) == (None if row["decision"] == "clear" else row["decision"]) for row in changes):
            # Validate identities even when accepting a harmless retry.
            for row in changes: _decide(candidate, {**row, "review_version": current["version"]})
            return current
        raise RuntimeError("The match review changed elsewhere. Refresh drafts before reviewing again.")
    for row in changes: _decide(candidate, {**row, "review_version": review_state(candidate)["version"]})
    state["identity_review"] = review_state(candidate)
    return state["identity_review"]


def publish(target, state):
    """Write the accepted copy's ledger; never mutate the original world."""
    report = _paired_report(state) or {}
    # Legacy reports cannot transfer copied source bindings to an unreviewed rebuild.
    current = inventory(target); decisions = review_state(state)["decisions"]
    records = {key: {"entity_id": uuid.uuid5(uuid.NAMESPACE_URL, state["id"] + ":" + key).hex,
                     "binding": value["binding"], "origin": "new_in_copy"} for key, value in current.items()}
    if report.get("identity_review_version") == 1:
        inherited = set()
        for row in report["rows"]:
            if decisions.get(row["review_key"]) != "confirm": continue
            if not row.get("reviewable"): raise ValueError("A confirmed correspondence is not unique")
            needs = dependencies(report, row)
            if needs is None or any(decisions.get(key) != "confirm" for key in needs):
                raise RuntimeError("A confirmed route needs confirmed endpoint settlements")
            key = subject_key(row["category"], row["after"])
            if key not in current or current[key]["binding"] != binding(row["after"]):
                raise RuntimeError("The draft's entity evidence changed after review. Build a fresh draft.")
            identity = row["source_identity"]["entity_id"]
            if identity in inherited: raise RuntimeError("Two confirmed records cannot inherit the same identity")
            inherited.add(identity)
            records[key].update(entity_id=identity, origin="confirmed", source_world_id=state["source_id"],
                                source_revision=state["submission"]["active_revision"], review_key=row["review_key"])
    atomic_write_json(str(Path(target) / "identity_review.json"), {"schema_version": 1, "draft_id": state["id"],
                      "source_world_id": state["source_id"], "report": project(state)})
    atomic_write_json(str(Path(target) / FILE), {"schema_version": 1, "draft_id": state["id"],
                      "review_version": review_state(state)["version"], "records": records})
