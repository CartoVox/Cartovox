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


def project(state):
    report = copy.deepcopy((state.get("report") or {}).get("continuity"))
    if not report or report.get("identity_review_version") != 1: return report
    review = review_state(state); decisions = review["decisions"]
    report["review_version"] = review["version"]
    report["review_counts"] = {choice: sum(value == choice for value in decisions.values()) for choice in ("confirm", "reject")}
    for row in report["rows"]:
        row["decision"] = decisions.get(row["review_key"], "unreviewed")
        needs = dependencies(report, row) if row.get("reviewable") else None
        row["can_confirm"] = needs is not None and all(decisions.get(key) == "confirm" for key in needs)
        row["confirmation_hint"] = "" if row["can_confirm"] else "Confirm the corresponding endpoint settlements first." if row.get("reviewable") else "This row has no unique proposed pair. Manual pairing is not available yet."
    return report


def _decide(state, payload):
    report = (state.get("report") or {}).get("continuity") or {}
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


def decide(state, payload):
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
    report = (state.get("report") or {}).get("continuity") or {}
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
