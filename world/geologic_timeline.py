"""Timeline markers read from a saved Deep Time history."""

from collections.abc import Mapping
from math import isfinite
from typing import Any

from .ui_text import Text, sidecars


def _record(value: Any) -> Mapping:
    return value if isinstance(value, Mapping) else {}


def _active(count: Any) -> bool:
    return isinstance(count, (float, int)) and isfinite(count) and count > 0


def timeline_events(snapshots: list) -> list[dict[str, Any]]:
    """Mark changes between saved eras, using measured land and solver events.

    The age is the saved era at the right of the interval where the event was
    observed. An ongoing boundary event gets one marker when its activity
    starts. The Icehouse state comes from the model, so an older archive with
    no icehouse record cannot imply that an ice age has ended.
    """
    marks = []
    previous = {}
    for index, snapshot in enumerate(snapshots):
        snapshot = _record(snapshot)
        age = snapshot.get("age_myr")
        if not isinstance(age, (int, float)) or not isfinite(age):
            previous = {}
            continue
        metrics = _record(snapshot.get("metrics"))
        counts = _record(snapshot.get("events_since_previous_snapshot"))
        share = metrics.get("largest_land_component_share")
        assembled = share >= .75 if isinstance(share, (int, float)) and isfinite(share) else None
        ice = _record(metrics.get("glacial_epoch")).get("state")
        activity = {
            "rift": _active(counts.get("opened_rift")),
            "collision": _active(counts.get("continental_collision")),
            "mountain": _active(counts.get("terrane_suture")),
        }
        events = []

        def add(kind, caption):
            events.append({"kind": kind, "caption": caption})

        if assembled is True and not index:
            add("supercontinent", Text("A supercontinent holds most of the dry land."))
        elif assembled is True and previous.get("assembled") is False:
            add("supercontinent", Text("A supercontinent assembles."))
        if assembled is False and previous.get("assembled") is True:
            add("supercontinent", Text("The supercontinent breaks apart."))
        if activity["rift"] and not previous.get("rift"):
            add("rift", Text("Rifts open in the continental crust."))
        if activity["collision"] and not previous.get("collision"):
            add("collision", Text("Continental plates collide."))
        if activity["mountain"] and not previous.get("mountain"):
            add("mountain", Text("Mountain building lifts newly joined crust."))
        if ice == "icehouse" and previous.get("ice") == "greenhouse":
            add("ice", Text("An ice age begins."))
        elif ice == "greenhouse" and previous.get("ice") == "icehouse":
            add("ice", Text("The ice age ends."))
        elif ice == "icehouse" and not previous.get("ice"):
            add("ice", Text("An ice age is already underway."))
        if events:
            marks.append({"index": index, "age_myr": age, "events": events})
        previous = {"assembled": assembled, "ice": ice, **activity}
    return marks


def public_timeline_events(snapshots: list) -> list[dict[str, Any]]:
    return sidecars(timeline_events(snapshots))

