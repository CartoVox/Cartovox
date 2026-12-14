"""What an edit actually costs, and what it leaves alone.

A world takes thirty to seventy minutes to build. UX5's point is that it should
then behave like a durable project rather than a disposable result — and the
thing standing in the way is not that revision is slow, it is that **every edit
was priced the same**. CartoVox re-ran the whole cascade from plate tectonics
whether the author raised a mountain or dropped a story pin, and the interface
said the same sentence either way: *"will rebuild every dependent world layer"*.

For a mountain that is true. For a pin it is not, and this module is where the
difference is worked out. Since Delta V2 a rebuild whose simulation inputs are
unchanged starts at the names (:mod:`world.stage_checkpoint`), and the plan
prices it that way when the caller says the world's saved simulation answers
the batch.

**The classification is read from the code, not asserted.** Each edit kind
declares the stage it *enters* the pipeline at, and that was established by
reading `world/override.py`:

* an **elevation nudge** is applied to the elevation array immediately after
  tectonics and before climate, so everything downstream genuinely is
  different;
* a **story pin** is appended to ``fant.regions`` *after* ``Fantasy.run()`` and
  *after* ``Settlements.run()`` have both finished — it cannot move a
  settlement, a realm or a road, because they were already decided when it
  arrives. It reaches the written world and the maps, and nothing else.

That is a measurable difference of eleven pipeline stages, and it is the whole
argument for a selective rebuild.

Nothing here rebuilds anything. This module describes; `world/override.py`
still does the work, and a test asserts the separation.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

SCHEMA_VERSION = 1


# ---------------------------------------------------------------------------
# The pipeline, as an ordered list of things that can go stale
# ---------------------------------------------------------------------------
# Deliberately the same ordering `setting_help.SYSTEMS` uses, and derived from
# it, so an edit and a setting that reach the same stage are described the same
# way. The names here are the author's, not the module's.

def _stages() -> List[Dict[str, Any]]:
    from world.setting_help import SYSTEMS
    return [
        {"id": row["id"], "name": row["name"], "stage": row["stage"],
         "kind": row["kind"]}
        for row in SYSTEMS
        if row["stage"] is not None
    ]


def stage_order() -> Dict[str, int]:
    return {row["id"]: row["stage"] for row in _stages()}


def downstream_of(stage_id: str) -> List[Dict[str, Any]]:
    """Everything from this stage onward — what a change here invalidates."""
    order = stage_order()
    if stage_id not in order:
        return []
    floor = order[stage_id]
    return [row for row in _stages() if row["stage"] >= floor]


def upstream_of(stage_id: str) -> List[Dict[str, Any]]:
    """Everything before this stage — what a change here provably leaves alone."""
    order = stage_order()
    if stage_id not in order:
        return []
    floor = order[stage_id]
    return [row for row in _stages() if row["stage"] < floor]


# ---------------------------------------------------------------------------
# The edit kinds CartoVox actually supports
# ---------------------------------------------------------------------------
# Every one was read in the code before it was written here, and `evidence`
# says where to look, because an unsourced claim about a dependency is the kind
# of thing that rots quietly.
#
#: ``needs`` is the earliest stage the edit could possibly affect. ``applied_via``
#: is what CartoVox does about it **today**. Keeping the two apart is the whole
#: point: a story pin *needs* the lore stage and is *applied by* a full
#: re-simulation, and an interface that quoted the first as the price would be
#: telling the author a forty-minute rebuild was instant.
EDIT_KINDS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "elevation_nudges",
        "name": "Terrain change",
        "summary": "Raising, lowering or smoothing a brush or selected feature footprint.",
        "needs": "climate",
        "applied_via": "resimulation",
        "evidence": "override.py applies the nudges to the elevation array "
                    "straight after tectonics and before the climate solve, so "
                    "every later stage sees different ground.",
    },
    {
        "id": "feature_removals",
        "name": "Generated-feature change",
        "summary": "Changing generated water, biome, settlement, route, realm, or magical-region features.",
        "needs": "hydrology",
        "applied_via": "resimulation",
        "evidence": "override.py applies hydrology exclusions immediately "
                    "after Hydrology.run() and biome replacements immediately "
                    "after biome classification. Settlement removals and moves "
                    "are applied after Civilization.run() but before roads, "
                    "realms, names and lore are built. Route exclusions and "
                    "avoid zones participate in pathfinding; realm border "
                    "bands are replayed after realm growth. Magical-region "
                    "footprints enter after Fantasy.run() and before route "
                    "solving, then leylines are regenerated from their nodes.",
    },
    {
        "id": "custom_pois",
        "name": "Story pin",
        "summary": "An authored place of power, landmark or site.",
        "needs": "lore",
        "applied_via": "resimulation",
        "evidence": "override.py appends the pin to fant.regions after both "
                    "Fantasy.run() and Settlements.run() have returned. It "
                    "cannot move a settlement, realm or road, because those "
                    "were already decided when it arrives. When nothing else "
                    "the simulation reads has changed since the last rebuild, "
                    "the rebuild resumes from that one's saved simulation and "
                    "starts at the names (world/stage_checkpoint.py).",
    },
    {
        "id": "region_briefs",
        "name": "Described region",
        "summary": "An authored shape whose words can move terrain, paint a region, and add it to the written world.",
        "needs": "fantasy",
        "applied_via": "resimulation",
        "evidence": "region_briefs.terrain_operations compiles terrain words "
                    "into the same elevation operations override.py applies "
                    "before climate. Described regions without a terrain instruction "
                    "are painted after Fantasy.run(), then enter names, lore "
                    "and maps. The current Apply action re-simulates either "
                    "kind through the full rebuild path.",
    },
    {
        "id": "renames",
        "name": "Renaming a place",
        "summary": "A locked name for a realm, settlement or feature.",
        "needs": "names",
        "applied_via": "immediate",
        "evidence": "The name choice is written to name_choices.json and the "
                    "lore is reapplied in place. No simulation runs.",
    },
    {
        "id": "lore_overrides",
        "name": "Editing the written world",
        "summary": "Rewriting a realm, culture, religion or hook.",
        "needs": "lore",
        "applied_via": "immediate",
        "evidence": "lore_override.reapply_to_world rewrites the saved lore "
                    "without touching any solved field.",
    },
    {
        "id": "annotations",
        "name": "Campaign and chronicle marks",
        "summary": "Tracks, regions, pins, events and what players can see.",
        "needs": None,
        "applied_via": "immediate",
        "evidence": "Annotations are stored beside the world and read at "
                    "display time. They are not part of the pipeline at all.",
    },
    {
        "id": "settings",
        "name": "Changing a setting",
        "summary": "Any control from Advanced Settings.",
        "needs": None,          # resolved per field from its measured reach
        "applied_via": "resimulation",
        "evidence": "The stage comes from the same measured reach the settings "
                    "help panel shows, per field.",
    },
)

EDIT_INDEX = {row["id"]: row for row in EDIT_KINDS}

#: Edit kinds ``overrides.json`` declares and nothing applies. There are none.
#:
#: There was one — ``custom_realms``, declared in ``get_world_overrides`` and
#: merged by ``_merge_overrides`` and then read by nobody, with no producer in
#: the editor either. It is gone from the file shape rather than listed here,
#: because naming an absence is what you do while the feature is still coming,
#: and this one was not: describing realms is the realm roster
#: (`nation_brief`), which was built and works. A plan can only price an
#: edit that exists, which is now every edit there is.
UNIMPLEMENTED_EDITS: Tuple[str, ...] = ()


# The planner and the save-point keys share the first consumer of an
# operation. Realm and dam edits reach the hearths before the road solver.
FEATURE_STAGES = {
    "hydrology": "hydrology", "ecology": "biomes", "civilization": "civilization",
    "fantasy": "fantasy", "settlement": "settlement",
    ("settlement", "realm"): "civilization", ("settlement", "dam"): "civilization",
    ("civilization", "settlement", "move"): "settlement",
}


def feature_stage(op):
    domain, kind, action = (str(op.get(k) or "") for k in ("domain", "feature_type", "action"))
    for key in ((domain, kind, action), (domain, kind), domain):
        if key in FEATURE_STAGES:
            return FEATURE_STAGES[key]
    return "hydrology"


def entry_stage(kind: str, fields: Sequence[str] = ()) -> Optional[str]:
    """The earliest stage this edit could possibly affect, or None."""
    row = EDIT_INDEX.get(kind)
    if row is None:
        raise KeyError(f"There is no edit kind called {kind}")
    if kind != "settings":
        return row["needs"]
    # A settings edit is only as deep as the deepest field it changes, and
    # which stage that is has already been measured once.
    from world.setting_help import systems_for
    order = stage_order()
    reached = [system for field in fields for system in systems_for(field)
               if system in order]
    if not reached:
        return None
    return min(reached, key=lambda system: order[system])


# ---------------------------------------------------------------------------
# What it costs
# ---------------------------------------------------------------------------

COSTS: Dict[str, Dict[str, str]] = {
    "none": {
        "id": "none",
        "label": "Instant",
        "detail": "Nothing is re-simulated and no map changes. This is saved "
                  "as soon as you make it.",
    },
    "redraw": {
        "id": "redraw",
        "label": "Instant, maps go stale",
        "detail": "Nothing is re-simulated. The written world updates at once; "
                  "the drawn sheets still show the old text until they are "
                  "redrawn.",
    },
    "late": {
        "id": "late",
        "label": "The written world and the maps",
        "detail": "The physical planet, its people and their borders are all "
                  "unaffected. Only what is written and drawn would change.",
    },
    "local": {
        "id": "local",
        "label": "The area around your edit",
        "detail": "The edit reaches a small part of the world, so its climate, "
                  "water and ground are solved again there with the rest of the "
                  "world held as it is; settlements, roads, realms, names, lore "
                  "and maps are made again everywhere.",
    },
    "full": {
        "id": "full",
        "label": "The whole world",
        "detail": "This reaches the simulation, so terrain, climate, water, "
                  "biomes, settlements and everything downstream are solved "
                  "again from the start.",
    },
}

#: The stage from which a rebuild is no longer about the planet or its people.
_LATE_STAGE = 70
#: Where a rebuild that resumes from the saved simulation starts.
RESUME_STAGE = "names"
#: Where a rebuild that resumes from the saved ground starts.
PEOPLES_STAGE = "civilization"


def cost_for(stage_id: Optional[str], *, simulated: bool,
             stale_maps: bool = False) -> Dict[str, str]:
    if stage_id is None:
        return dict(COSTS["redraw"] if stale_maps else COSTS["none"])
    order = stage_order()
    if not simulated:
        return dict(COSTS["redraw"] if stale_maps else COSTS["late"])
    return dict(COSTS["full"] if order[stage_id] < _LATE_STAGE else COSTS["late"])


# ---------------------------------------------------------------------------
# The plan for a batch of pending edits
# ---------------------------------------------------------------------------

def plan(edits: Optional[Mapping[str, Any]] = None, *,
         settings_fields: Sequence[str] = (),
         history: Optional[Sequence[Mapping[str, Any]]] = None,
         width: int = 0, height: int = 0,
         tier: str = "full", atlas: bool = False,
         resumes: bool = False, resumes_at_peoples: bool = False,
         saved_stage: Optional[str] = None,
         local_share: Optional[float] = None,
         plates: Optional[Tuple[int, int]] = None,
         whole_plates: Optional[Tuple[int, int]] = None,
         atlas_finish: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """What applying this batch would rebuild, leave alone, and cost.

    ``edits`` is the pending batch in ``overrides.json`` shape — the same
    dictionary the editor already keeps — plus any settings the author changed.
    ``resumes`` says the world's saved simulation answers this batch
    (:func:`world.stage_checkpoint.would_resume`, which the caller asks,
    because this module never reads a world): the rebuild starts at the names.
    ``resumes_at_peoples`` says the saved ground answers it
    (:func:`world.stage_checkpoint.would_resume_terrain`): a batch of
    settlement, road and realm edits starts at the peoples.
    ``saved_stage`` names the latest matching intermediate save point.
    ``local_share`` is the share of the world a local rebuild would solve
    again (:mod:`world.edit_influence`), when the edits reach only that much.
    ``plates`` is how many atlas plates the world has and how many this
    rebuild draws again (:func:`world.build_estimate.plates_to_draw`), and
    ``whole_plates`` the same for a whole rebuild: the quote prices the
    plates the rebuild's own bar counts, at ``atlas_finish`` (the world's
    last ``atlas_render``: the quality and sheets it draws them to).
    """
    edits = dict(edits or {})
    unknown = sorted(
        str(kind) for kind, value in edits.items()
        if kind not in EDIT_INDEX and kind != "settings" and bool(value))
    if unknown:
        raise ValueError(
            "The rebuild planner does not recognise edit bucket"
            f"{'s' if len(unknown) != 1 else ''}: {', '.join(unknown)}")
    present = []
    for kind, row in EDIT_INDEX.items():
        if kind == "settings":
            if settings_fields:
                present.append((kind, len(settings_fields)))
            continue
        count = len(edits.get(kind) or [])
        if count:
            present.append((kind, count))

    order = stage_order()
    entries = []
    for kind, count in present:
        stage = entry_stage(kind, settings_fields)
        if kind == "feature_removals":
            operation_stages = [
                feature_stage(operation)
                for operation in (edits.get(kind) or [])
                if isinstance(operation, Mapping)
            ]
            if operation_stages:
                stage = min(operation_stages, key=lambda item: order[item])
        elif kind == "region_briefs":
            # The exact interpreter used by override.py decides whether these
            # words move terrain. This keeps the plan and execution from
            # silently assigning different consequences to the same prose.
            from world.region_briefs import terrain_operations
            if terrain_operations(edits.get(kind) or []):
                stage = "climate"
        entries.append({
            "kind": kind,
            "name": EDIT_INDEX[kind]["name"],
            "summary": EDIT_INDEX[kind]["summary"],
            "count": count,
            "needs": stage,
            "needs_name": next(
                (row["name"] for row in _stages() if row["id"] == stage), None),
            "applied_via": EDIT_INDEX[kind]["applied_via"],
            "evidence": EDIT_INDEX[kind]["evidence"],
        })

    # What this batch genuinely requires…
    needed = [row["needs"] for row in entries if row["needs"]]
    shallowest = min(needed, key=lambda stage: order[stage]) if needed else None

    # The actual cost also depends on which signed save points still match.
    resimulated = [row for row in entries
                   if row["applied_via"] == "resimulation"]
    resuming = bool(resimulated) and bool(resumes) and not settings_fields
    at_peoples = (bool(resimulated) and not resuming and bool(resumes_at_peoples)
                  and not settings_fields)
    local = (bool(resimulated) and not resuming and not at_peoples
             and local_share is not None and not settings_fields)
    restart = None
    if saved_stage and resimulated and not resuming and not settings_fields:
        restart = _restart(saved_stage, width, height, atlas, history, whole_plates, atlas_finish)
    if resuming:
        cost = dict(COSTS["late"])
        rebuilds = downstream_of(RESUME_STAGE)
        untouched = upstream_of(RESUME_STAGE)
    elif at_peoples:
        cost = dict(COSTS["late"])
        rebuilds = downstream_of(PEOPLES_STAGE)
        untouched = upstream_of(PEOPLES_STAGE)
    elif local:
        cost = dict(COSTS["local"])
        rebuilds = _stages()
        untouched = []
    elif resimulated:
        cost = dict(COSTS["full"])
        rebuilds = _stages()
        untouched = []
    elif entries:
        cost = dict(COSTS["redraw"] if shallowest else COSTS["none"])
        rebuilds = downstream_of(shallowest) if shallowest else []
        untouched = upstream_of(shallowest) if shallowest else []
    else:
        cost = dict(COSTS["none"])
        rebuilds, untouched = [], []

    result = {
        "schema_version": SCHEMA_VERSION,
        "edits": entries,
        "total": sum(row["count"] for row in entries),
        "applied_via": ("resume" if resuming else "resume_peoples" if at_peoples else
                        "local" if local else
                        "resimulation" if resimulated else "immediate"),
        "cost": cost,
        "rebuilds": rebuilds,
        "untouched": untouched,
        # The minimum this batch actually requires, kept separate from the
        # price so the gap between them is visible rather than implied.
        "needs": {
            "stage": shallowest,
            "stage_name": next(
                (row["name"] for row in _stages() if row["id"] == shallowest),
                None),
            "rebuilds": downstream_of(shallowest) if shallowest else [],
            "untouched": upstream_of(shallowest) if shallowest else [],
        },
        "checkpoint": _checkpoint_note(bool(resimulated)),
        "estimate": _with_band(
            (_resume_estimate(atlas) if resuming else
             _peoples_estimate(atlas) if at_peoples else
             _local_estimate(float(local_share), atlas) if local else
             _estimate(bool(resimulated), history, width=width,
                       height=height, tier=tier, atlas=atlas)),
            ("names_rebuild" if resuming else "peoples_rebuild" if at_peoples
             else "local_rebuild" if local else "rebuild" if resimulated else None),
            history, width=width, height=height, atlas=atlas,
            plates=plates, whole_plates=whole_plates, finish=atlas_finish, restart=restart),
        "waste": (None if resuming or at_peoples or local else
                  _waste_note(entries, bool(resimulated), shallowest)),
        "browsing": "The map, the Compendium and every export stay usable while "
                    "edits are pending. Nothing is applied until you say so.",
        "unimplemented": list(UNIMPLEMENTED_EDITS),
    }

    if restart:
        result["restart"] = restart
        if not local:
            first = restart["stage"]
            result.update(applied_via="resume_stage", cost=dict(COSTS["late"]), waste=None,
                          rebuilds=downstream_of(first), untouched=upstream_of(first))
    if restart or resuming or at_peoples:
        from .ui_text import sidecars
        return sidecars(result)
    return result


def _restart(after, width, height, atlas, history, plates, finish):
    """Price the same phases that execution skips at this boundary."""
    from .build_estimate import quote
    from .stage_points import SKIP
    from .ui_text import Text

    first, lead = {
        "tec": ("climate", Text("Rebuilds from terrain edits onward. The plates stay as they are.")),
        "clim": ("glaciation", Text("Rebuilds from glaciers onward.")),
        "glacial": ("hydrology", Text("Rebuilds from rivers onward.")),
        "hyd": ("biomes", Text("Rebuilds from biomes onward.")),
        "surface": ("resources", Text("Rebuilds from resources onward.")),
        "civ": ("fantasy", Text("Rebuilds from places of power onward.")),
        "fant": ("settlement", Text("Rebuilds from settlements onward.")),
    }[after]
    band = quote("peoples_rebuild" if after in ("civ", "fant") else "rebuild",
                 width=width, height=height, atlas=atlas, history=history, plates=plates,
                 finish=finish, skip=SKIP[after])
    return {"after": after, "stage": first, "text": lead, "band": band}


def _checkpoint_note(resimulated: bool) -> Dict[str, Any]:
    """Every simulation-changing edit has to leave a way back.

    Precisely: the way back is the revision the world is on *now*. Revisions
    copy ``overrides.json`` among their authoritative files, and sculpt edits
    accumulate rather than replace, so the current revision still holds the
    smaller set of edits that made the world as it stands. A new revision is
    written after the rebuild, not before it — which is worth stating plainly
    rather than describing this as a snapshot taken at the moment you press
    Apply, because those are not the same promise if the rebuild fails.
    """
    return {
        "created": True,
        "restorable": True,
        "before": resimulated,
        "text": ("The revision you are on stays restorable, and a new one is "
                 "recorded when the rebuild finishes. If it goes wrong, or you "
                 "simply prefer what you had, restoring the previous revision "
                 "brings the world back."
                 if resimulated else
                 "This is recorded as a revision, so it can be undone."),
    }


def _estimate(resimulated: bool,
              history: Optional[Sequence[Mapping[str, Any]]],
              *, width: int, height: int, tier: str, atlas: bool
              ) -> Dict[str, Any]:
    """How long applying this would take, from this machine's own builds.

    A re-simulation runs the same cascade a build does, so the same recorded
    history answers both. An edit that never reaches the simulation has nothing
    to estimate, and says so.
    """
    if not resimulated:
        return {"known": True, "seconds": 0,
                "text": "Applies immediately — nothing is re-simulated."}
    from world.creation_checklist import estimate as build_estimate
    record = build_estimate(history, tier=tier, atlas=atlas,
                            width=width, height=height)
    record["text"] = ("Re-simulating runs the same cascade a build does. "
                      + record["text"])
    return record


def _with_band(record: Dict[str, Any], kind: Optional[str],
               history: Optional[Sequence[Mapping[str, Any]]], *,
               width: int, height: int, atlas: bool,
               plates: Optional[Tuple[int, int]] = None,
               whole_plates: Optional[Tuple[int, int]] = None,
               finish: Optional[Mapping[str, Any]] = None,
               restart: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """The band the rebuild's window will open with (world/build_estimate.py),
    said before it starts, so the review and the build quote the same figure."""
    if restart and kind != "local_rebuild":
        from .ui_text import Joined
        lead, band = restart["text"], restart["band"]
        if not band:
            return {"known": False, "text": lead}
        return {"band": band, "known": band["basis"] == "history",
                "range_seconds": band["range_seconds"], "text": Joined([lead, band["text"]])}
    if kind is None or not width or not height:
        return record
    from world.build_estimate import quote
    band = quote(kind, width=width, height=height, atlas=atlas, history=history,
                 plates=plates, finish=finish)
    if band is None:
        return record
    if kind == "rebuild":
        # Read from this machine's rebuilds, or its new worlds' pace, rather
        # than from new worlds of the grid alone.
        return {**record, "band": band, "known": band["basis"] == "history",
                "range_seconds": band["range_seconds"],
                "text": f"Re-simulating runs the whole cascade again. {band['text']}"}
    if kind == "local_rebuild":
        # At Sketch a local rebuild is no faster than a whole one: the maps,
        # names and lore it makes again everywhere are most of either. The
        # review says so, and the editor offers the whole rebuild as the
        # choice that costs nothing more.
        whole = restart["band"] if restart else quote(
            "rebuild", width=width, height=height, atlas=atlas, history=history,
            plates=whole_plates, finish=finish)
        if whole is not None and sum(whole["range_seconds"]) <= sum(band["range_seconds"]):
            from world.ui_text import Text
            said = Text("A whole rebuild takes about as long at this size ({time}).",
                        time=whole["range_text"])
            return {**record, "band": band, "whole_band": whole, "whole_as_fast": True,
                    "text": f"{record['text']} {band['text']} {said}"}
    return {**record, "band": band, "text": f"{record['text']} {band['text']}"}


def _resume_estimate(atlas: bool) -> Dict[str, Any]:
    return {"known": False,
            "text": ("Starts at the names: the simulated world is kept from the "
                     "last rebuild, and only names, lore and maps are drawn again."
                     + (" Redrawing the atlas plates is most of that time."
                        if atlas else ""))}


def _peoples_estimate(atlas: bool) -> Dict[str, Any]:
    return {"known": False,
            "text": ("Starts at the peoples: the terrain, climate and rivers are "
                     "kept from the last rebuild, and only the settlements, roads, "
                     "realms, names, lore and maps are made again."
                     + (" Redrawing the atlas plates is most of that time."
                        if atlas else ""))}


def local_share_text(share: float) -> str:
    """"about 3%" of the world, never "about 0%"."""
    percent = 100.0 * float(share)
    return "less than 1%" if percent < 1.0 else f"about {percent:.0f}%"


def _local_estimate(share: float, atlas: bool) -> Dict[str, Any]:
    return {"known": False,
            "text": (f"Rebuilds the area around your edit: {local_share_text(share)} of "
                     "the world. The rest of the planet's climate and water are kept "
                     "from the last rebuild; the peoples, names, lore and maps are made "
                     "again everywhere."
                     + (" Redrawing the atlas plates is most of that time."
                        if atlas else ""))}


def _waste_note(entries: Sequence[Mapping[str, Any]], resimulated: bool,
                shallowest: Optional[str]) -> Optional[Dict[str, Any]]:
    """What the rebuild redoes that this batch could not have changed.

    Stated because it is true. A story pin arrives after the settlements have
    already been placed; when the world has no saved simulation it can start
    from (its first rebuild, or one whose last rebuild changed what the
    simulation reads back), CartoVox still re-solves the plates to apply it.
    Quoting the cheap price this edit *deserves* would be a lie; saying nothing
    would hide the finding. So it says both.
    """
    if not resimulated or not shallowest or not entries:
        return None
    redone = upstream_of(shallowest)
    if not redone:
        return None
    return {
        "stages": len(redone),
        "from": redone[0]["name"],
        "text": (f"Nothing in this batch could have changed the first "
                 f"{len(redone)} stages — everything from "
                 f"{redone[0]['name'].lower()} up to "
                 f"{redone[-1]['name'].lower()} comes out identical. CartoVox "
                 f"re-solves them anyway: a rebuild starts partway through only "
                 f"when nothing the simulation reads has changed since the "
                 f"last rebuild, and this world's last rebuild is not one it "
                 f"can start from."),
    }


def validate() -> List[str]:
    """Problems a test should fail on rather than a user discovering."""
    problems = []
    order = stage_order()
    for row in EDIT_KINDS:
        stage = row["needs"]
        if stage is not None and stage not in order:
            problems.append(f"{row['id']} needs unknown stage {stage}")
        if row["applied_via"] not in ("immediate", "resimulation"):
            problems.append(f"{row['id']} is applied by an unknown route")
        if not row["evidence"].strip():
            problems.append(f"{row['id']} claims a stage with no evidence")
    return problems
