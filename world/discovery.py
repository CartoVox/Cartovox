"""Named point-in-time reveal states for a campaign.

CartoVox already tracks *what* a table has discovered: per-feature
`revealed_feature_ids`, per-category `visible_lore_categories`, and a
`player_visible` flag on every track and region. What it could not do is
remember what that state looked like *last month* — so an author who reveals
a secret cannot un-reveal it without reconstructing the whole board by hand,
and cannot show the party the map as it stood at session twelve.

A snapshot is that memory: a label, a timestamp, and the complete reveal
state at the moment it was taken.

**Snapshots store full state, not diffs.** The obvious design is to store
each snapshot as a delta against the one before it, and the storage saving
is real — but it makes every snapshot depend on every earlier one, so
deleting a snapshot from the middle silently corrupts all of its
descendants, and a single bad record breaks the chain rather than one entry.
That is the B13 failure mode with worse consequences. Full state costs a few
hundred kilobytes for a heavily used campaign and cannot be corrupted by its
neighbours. Diffs are computed on demand instead, by `compare()`.

Snapshots capture presentation state only. They never touch simulation
output, and restoring one cannot change the world — only what the players
are shown of it.
"""

from __future__ import annotations

from typing import Any, Dict, Mapping, Sequence

from . import annotations as anno

#: Campaign fields a snapshot preserves verbatim.
LIST_FIELDS = ("revealed_feature_ids", "visible_lore_categories",
               "visible_map_views")
TEXT_FIELDS = (("base_map_view", 120), ("player_title", 120),
               ("player_summary", 1200))

#: Annotation collections whose per-record visibility is captured: the
#: table's tokens, quests and operation arrows are shown or kept back the
#: same way journeys and regions are.
VISIBILITY_COLLECTIONS = ("tracks", "regions", "tokens", "quests", "operations", "territory")

#: A campaign keeps this many snapshots. Beyond it the oldest are dropped,
#: which is reported rather than silent — see `prune()`.
MAX_SNAPSHOTS = 40

MAX_LABEL = 120
MAX_NOTES = 1200


def _state(campaign: Mapping[str, Any]) -> Dict[str, Any]:
    """The reveal state of a campaign, as stored inside a snapshot."""
    state: Dict[str, Any] = {}
    for field in LIST_FIELDS:
        state[field] = anno.unique_strings(campaign.get(field) or [])
    for field, limit in TEXT_FIELDS:
        state[field] = anno.text(campaign.get(field), limit)
    visibility: Dict[str, Dict[str, bool]] = {}
    for collection in VISIBILITY_COLLECTIONS:
        visibility[collection] = {
            anno.text(row.get("id"), 80): bool(row.get("player_visible", True))
            for row in campaign.get(collection) or []
            if isinstance(row, Mapping) and row.get("id")
        }
    state["visibility"] = visibility
    # The fog on the players' map is what they have explored: kept whole.
    from .campaign_fog import clean as clean_fog
    state["fog"] = clean_fog(campaign.get("fog"))
    return state


def capture(campaign: Mapping[str, Any], label: str = "",
            notes: str = "") -> Dict[str, Any]:
    """Record the campaign's current reveal state as a new snapshot."""
    return {
        "id": anno.identifier("snapshot"),
        "label": anno.text(label, MAX_LABEL) or "Untitled snapshot",
        "notes": anno.text(notes, MAX_NOTES),
        "captured_at": anno.timestamp(),
        "state": _state(campaign),
    }


def normalise(value: Mapping[str, Any]) -> Dict[str, Any]:
    """Validate one stored snapshot.

    A snapshot whose state is missing or unreadable is not silently repaired
    into an empty one — an empty reveal state looks exactly like "the party
    knows nothing", which would quietly hide the whole world on restore.
    """
    state = value.get("state")
    if not isinstance(state, Mapping):
        raise ValueError("A discovery snapshot needs a saved state")
    stored: Dict[str, Any] = {}
    for field in LIST_FIELDS:
        stored[field] = anno.unique_strings(state.get(field) or [])
    for field, limit in TEXT_FIELDS:
        stored[field] = anno.text(state.get(field), limit)
    raw = state.get("visibility")
    raw = raw if isinstance(raw, Mapping) else {}
    stored["visibility"] = {
        collection: {
            anno.text(key, 80): bool(flag)
            for key, flag in (raw.get(collection) or {}).items()
            if anno.text(key, 80)
        }
        for collection in VISIBILITY_COLLECTIONS
    }
    # Snapshots taken before the fog existed carry none, and restoring one
    # leaves the fog as it is.
    if isinstance(state.get("fog"), Mapping):
        from .campaign_fog import clean as clean_fog
        stored["fog"] = clean_fog(state["fog"])
    return {
        "id": anno.text(value.get("id"), 80) or anno.identifier("snapshot"),
        "label": anno.text(value.get("label"), MAX_LABEL)
                 or "Untitled snapshot",
        "notes": anno.text(value.get("notes"), MAX_NOTES),
        "captured_at": anno.timestamp(value.get("captured_at")),
        "state": stored,
    }


def restore(campaign: Dict[str, Any], snapshot: Mapping[str, Any]) -> Dict[str, Any]:
    """Apply a snapshot's reveal state back onto a campaign, in place.

    Records created since the snapshot was taken keep their current
    visibility rather than being hidden: the snapshot has no opinion about a
    track that did not exist when it was captured, and defaulting those to
    hidden would make restoring an old snapshot quietly blank new work.
    Records deleted since are simply absent.

    Returns a report of what the restore actually touched.
    """
    state = snapshot.get("state") or {}
    for field in LIST_FIELDS:
        campaign[field] = list(state.get(field) or [])
    for field, _limit in TEXT_FIELDS:
        if state.get(field):
            campaign[field] = state[field]
    # A restored base view must still be one the campaign offers.
    views = campaign.get("visible_map_views") or []
    if views and campaign.get("base_map_view") not in views:
        campaign["base_map_view"] = views[0]

    if isinstance(state.get("fog"), Mapping):
        from .campaign_fog import clean as clean_fog
        campaign["fog"] = clean_fog(state["fog"])
    visibility = state.get("visibility") or {}
    changed = 0
    unknown = 0
    for collection in VISIBILITY_COLLECTIONS:
        flags = visibility.get(collection) or {}
        for row in campaign.get(collection) or []:
            if not isinstance(row, Mapping):
                continue
            if row["id"] not in flags:
                unknown += 1
                continue
            if bool(row.get("player_visible", True)) != flags[row["id"]]:
                row["player_visible"] = flags[row["id"]]
                changed += 1
    return {
        "snapshot_id": snapshot.get("id"),
        "label": snapshot.get("label"),
        "revealed_features": len(campaign.get("revealed_feature_ids") or []),
        "visibility_changed": changed,
        "records_newer_than_snapshot": unknown,
    }


def compare(before: Mapping[str, Any],
            after: Mapping[str, Any]) -> Dict[str, Any]:
    """What changed between two snapshots, or a snapshot and a campaign.

    Either argument may be a snapshot or a live campaign; both are reduced
    to a reveal state first, so "what has the party learned since session
    twelve" and "how do these two sessions differ" are the same question.
    """
    start = before.get("state") if "state" in before else _state(before)
    end = after.get("state") if "state" in after else _state(after)
    start, end = start or {}, end or {}

    report: Dict[str, Any] = {}
    for field in LIST_FIELDS:
        was, now = set(start.get(field) or []), set(end.get(field) or [])
        report[field] = {"added": sorted(now - was),
                         "removed": sorted(was - now)}
    for field, _limit in TEXT_FIELDS:
        if start.get(field) != end.get(field):
            report.setdefault("changed_fields", {})[field] = {
                "from": start.get(field), "to": end.get(field)}

    hidden, shown = [], []
    for collection in VISIBILITY_COLLECTIONS:
        was = start.get("visibility", {}).get(collection) or {}
        now = end.get("visibility", {}).get(collection) or {}
        for key in set(was) & set(now):
            if was[key] and not now[key]:
                hidden.append({"collection": collection, "id": key})
            elif not was[key] and now[key]:
                shown.append({"collection": collection, "id": key})
    report["visibility"] = {"hidden": hidden, "shown": shown}
    fog_changed = (start.get("fog") or {}) != (end.get("fog") or {})
    if fog_changed:
        report["fog"] = {"steps_before": len((start.get("fog") or {}).get("steps") or []),
                         "steps_after": len((end.get("fog") or {}).get("steps") or [])}
    report["total_changes"] = int(fog_changed) + (
        sum(len(report[field]["added"]) + len(report[field]["removed"])
            for field in LIST_FIELDS)
        + len(report.get("changed_fields") or {})
        + len(hidden) + len(shown))
    return report


def summarise(snapshot: Mapping[str, Any]) -> Dict[str, Any]:
    """A short listing row for a snapshot, without its full state."""
    state = snapshot.get("state") or {}
    visibility = state.get("visibility") or {}
    return {
        "id": snapshot.get("id"),
        "label": snapshot.get("label"),
        "notes": snapshot.get("notes"),
        "captured_at": snapshot.get("captured_at"),
        "revealed_features": len(state.get("revealed_feature_ids") or []),
        "visible_lore_categories": len(
            state.get("visible_lore_categories") or []),
        "hidden_annotations": sum(
            1 for collection in VISIBILITY_COLLECTIONS
            for flag in (visibility.get(collection) or {}).values()
            if not flag),
    }


def prune(snapshots: Sequence[Mapping[str, Any]],
          limit: int = MAX_SNAPSHOTS) -> tuple[list[Dict[str, Any]], int]:
    """Keep the newest `limit` snapshots and report how many were dropped.

    Dropping is reported rather than silent so the UI can say so. A snapshot
    is a deliberate act by the author; losing one without a word is the kind
    of thing that is only noticed when it is needed.

    Timestamps are whole seconds, so two snapshots taken in quick succession
    tie. Position breaks the tie, which means the stored order has to stay
    insertion order — oldest first — across repeated prunes. Returning
    newest-first instead reversed the list on every capture, so position
    stopped meaning anything and the ceiling discarded arbitrary snapshots.
    """
    ordered = sorted(enumerate(snapshots),
                     key=lambda pair: (pair[1].get("captured_at") or 0,
                                       pair[0]))
    dropped = max(0, len(ordered) - limit)
    return [row for _position, row in ordered[dropped:]], dropped
