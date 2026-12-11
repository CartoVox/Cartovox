"""Creating a world as a sequence, not as a character sheet.

The tester's finding was that CartoVox "exposes too much of its model at once,
with too little guidance about sequence, necessity, and consequence". C1 fixed
*where am I* by routing the opening question; the dashboard overhaul fixed
*where does this live*. What neither fixed is **what do I do next, and am I
done** — Create still opens on a recipe and a seed, with every setting behind
one button.

So this module holds the sequence: six steps, each with a question, a
completion state, a concise summary when collapsed, and a real set of controls.
It lives in Python for the reasons C1's routing does — the knowledge is real
configuration, it can be tested, and the desktop shell and the web client get
the same answer.

**Which settings belong to which step is derived, not listed.** A fourth
hand-written list of field names would drift away from the other three within a
month. Instead:

* *which step* comes from `setting_help`'s measured reach — a setting that
  reaches the physical simulation is step 3, one that reaches only people and
  the words about them is step 4, one that only changes the drawing is step 5.
  That is the same measurement the help panel shows, so the checklist and the
  help cannot disagree.
* *headline or tuning* comes from the setting's own type. A switch, a count or
  a named choice is a **decision** and belongs in the sequence; a continuous
  scalar is **calibration** and belongs in Expert view. This is what takes step
  4 from 43 controls to 18, and it is a rule rather than a taste.

Nothing is hidden. Every setting remains in Advanced Settings, which is the
Expert view, and the step says how many of its settings are sitting at their
recommended default.

This module reads and describes. It never applies a config, and a test asserts
that.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from world.config import CONFIG, config_schema
from world.setting_help import cost_for
from world.ui_text import Figure, Joined, Text

SCHEMA_VERSION = 1


# ---------------------------------------------------------------------------
# Which step a setting belongs to
# ---------------------------------------------------------------------------
# Derived from the measured reach. The mapping is small enough to read, and it
# is the only place the two ideas are joined.

_STEP_FOR_COST = {
    "deep": "physical",       # reaches the planet itself
    "late": "society",        # reaches the people on it
    "narrative": "society",   # reaches what is written about them
    "presentation": "output",  # reaches only the drawing
    "tooling": "output",
    "none": None,             # reaches nothing; not offered as a choice
}


def step_for(field: str) -> Optional[str]:
    """Which step a setting is a decision in, or None if it decides nothing."""
    return _STEP_FOR_COST[cost_for(field)["id"]]


def is_headline(field: Mapping[str, Any]) -> bool:
    """A decision, rather than a calibration.

    A switch, a count or a named choice is something an author *chooses*. A
    continuous scalar is something they *tune*, and tuning is what Expert view
    is for. Applied to the society step this is the difference between "should
    this world have roads" and "how much a road detours around a 4,000 m wall".
    """
    return (field["type"] in ("bool", "str")
            or (field["type"] == "int" and field["name"].startswith("n_")))


# ---------------------------------------------------------------------------
# The six steps
# ---------------------------------------------------------------------------
# `required` means the sequence cannot produce a valid world without an answer.
# Two steps are required, and that is worth stating plainly rather than
# decorating thirty fields with asterisks: every setting in CartoVox has a
# recommended default, so the only things an author must do are choose how to
# begin and look at the run before starting it.

STEPS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "begin",
        "number": 1,
        "name": Text("Choose how to begin"),
        "question": Text("Where does this world come from?"),
        "why": Text("It decides which later settings matter."),
        "required": True,
        "settings_step": None,
        "tab": "explorer",
        "element": "create-start",
    },
    {
        "id": "goal",
        "number": 2,
        "name": Text("Say what it is for"),
        "question": Text("What are you making this world for, and what is it about?"),
        "why": Text("The purpose decides the atlas; the brief guides the search."),
        "required": False,
        "optional_note": Text("Skip it for a world without a seed search."),
        "settings_step": None,
        "tab": "explorer",
        "element": "brief-thesis",
    },
    {
        "id": "peoples",
        "number": 3,
        "name": Text("Name the peoples and their tongues"),
        "question": Text("Who are the empires, and what do their places sound like?"),
        "why": Text("Named realms are placed and checked; your tongues name their places."),
        "required": False,
        "optional_note": Text("Skip it and CartoVox invents the peoples."),
        "settings_step": None,
        "tab": "explorer",
        "element": "nation-brief-panel",
    },
    {
        "id": "physical",
        "number": 4,
        "name": Text("Shape the physical world"),
        "question": Text("What kind of planet, and what kind of geography?"),
        "why": Text("These feed the simulation itself."),
        "required": False,
        "optional_note": Text("The planet and geography choices set most of them."),
        "settings_step": "physical",
        "tab": "explorer",
        "element": "planet-pills",
    },
    {
        "id": "society",
        "number": 5,
        "name": Text("Choose society and fantasy"),
        "question": Text("Who lives here, and is the world magical?"),
        "why": Text("These run after the planet; terrain is untouched."),
        "required": False,
        "optional_note": Text("Left alone: an inhabited, magical world."),
        "settings_step": "society",
        "tab": "explorer",
        # The dense sheet's group anchors are generated at render time, so a
        # step pointing at one could not be checked against the markup and
        # would break silently. This step shows its own decisions inline
        # anyway; Expert view is deliberately the whole sheet.
        "element": "settings-body",
    },
    {
        "id": "review",
        "number": 6,
        "name": Text("Review before spending time"),
        "question": Text("Is this the run you meant to start?"),
        "why": Text("Changes, conflicts, outputs and time, in one place."),
        "required": True,
        "settings_step": "output",
        "tab": "explorer",
        "element": "btn-generate-full",
    },
)

STEP_INDEX = {row["id"]: row for row in STEPS}


# ---------------------------------------------------------------------------
# What does not apply, given how you began
# ---------------------------------------------------------------------------
# The item's acceptance criterion is that an author "never needs to scan
# settings that do not apply to the chosen starting method". Each entry below
# is a claim about the code, and each was read before it was written down —
# `not_applicable` means the field is genuinely not read on that path,
# `overridden` means it is read but something else decides the outcome.

APPLICABILITY: Dict[str, Dict[str, Dict[str, str]]] = {
    "generate": {
        field: {
            "state": "not_applicable",
            "why": Text("Only used when you import a heightfield."),
        }
        for field in ("terrain_image_mode", "terrain_sea_level_fraction",
                      "terrain_land_max_m", "terrain_ocean_depth_m",
                      "terrain_height_gamma")
    },
    "import": {
        "target_land_fraction": {
            "state": "overridden",
            "why": Text("Your image decides the coastline. This still shapes the "
                        "plate mosaic underneath it, but it no longer sets how much "
                        "of the world is land."),
        },
        "center_continents": {
            "state": "not_applicable",
            "why": Text("The seam is never moved on an imported map — your image "
                        "keeps the longitudes you drew it at."),
        },
        "seam_window_km": {
            "state": "not_applicable",
            "why": Text("Part of the same seam move, which imports skip."),
        },
    },
    "deep_time": {
        **{
            field: {
                "state": "not_applicable",
                "why": Text("The promoted era supplies the plate mosaic, so the "
                            "plate generator never runs."),
            }
            for field in ("n_plates", "plate_speed_min", "plate_speed_max",
                          "plate_boundary_warp", "plate_junction_repair_passes",
                          "primary_ridge_count", "plate_motion_coherence",
                          "plate_motion_twist", "ridge_anchor_separation_deg")
        },
        "n_microcontinents": {
            "state": "not_applicable",
            "why": Text("Held at zero when an era is promoted; the era's own "
                        "terranes are the fragments."),
        },
        **{
            field: {
                "state": "not_applicable",
                "why": Text("Only used when you import a heightfield."),
            }
            for field in ("terrain_image_mode", "terrain_sea_level_fraction",
                          "terrain_land_max_m", "terrain_ocean_depth_m",
                          "terrain_height_gamma")
        },
    },
}

#: Paths that cannot be combined, and what happens if they are. CartoVox raises on
#: this pairing rather than choosing one, which is right — and saying so before
#: the run is better than saying it forty seconds in.
EXCLUSIONS: Tuple[Dict[str, str], ...] = (
    {
        "fields": "terrain_heightmap_path + geologic_foundation_path",
        "text": Text("An imported heightfield and a promoted deep-time era both "
                     "replace the terrain, so CartoVox refuses the pair rather than "
                     "silently picking one. Choose one starting point."),
    },
)


def applicability(path_id: str) -> Dict[str, Dict[str, str]]:
    """Settings that do not apply, or are overridden, on a given path.

    An unanswered first step excludes nothing. Defaulting to the generate path
    would have told an author that five settings "do not apply on this path"
    before they had chosen a path — a confident statement about a decision they
    had not made.
    """
    if not path_id:
        return {}
    return dict(APPLICABILITY.get(path_id, {}))


# ---------------------------------------------------------------------------
# The settings of a step
# ---------------------------------------------------------------------------

def _schema(preset_config=None) -> List[Dict[str, Any]]:
    return config_schema(preset_config or CONFIG)


def settings_for(step_id: str, preset_config=None,
                 path_id: str = "", *, schema=None) -> Dict[str, Any]:
    """The decisions in a step, and an honest count of what is behind it."""
    excluded = applicability(path_id)
    headline, tuning, hidden = [], [], []
    for group in schema if schema is not None else _schema(preset_config):
        for field in group["fields"]:
            if step_for(field["name"]) != step_id:
                continue
            record = dict(field)
            record["group"] = group["id"]
            note = excluded.get(field["name"])
            if note:
                record["applies"] = note["state"]
                record["why_not"] = note["why"]
                hidden.append(record)
                continue
            record["applies"] = "yes"
            (headline if is_headline(field) else tuning).append(record)
    return {
        "headline": headline,
        "tuning_count": len(tuning),
        "tuning": [f["name"] for f in tuning],
        "not_applicable": hidden,
    }


# ---------------------------------------------------------------------------
# How long it takes
# ---------------------------------------------------------------------------
# Recorded rather than guessed. `world/build_history.py` keeps what this
# machine's own finished builds actually took; until there is one, the estimate
# says it has nothing to measure instead of inventing a number.

def estimate(history: Optional[Sequence[Mapping[str, Any]]] = None, *,
             tier: str = "full", atlas: bool = False,
             samples_per_year: int = 4,
             width: int = 0, height: int = 0) -> Dict[str, Any]:
    """Roughly how long this run would take on this machine.

    The shape of the run matters more than any single setting, and the grid is
    most of the shape: cost is roughly linear in cells, so a build of a
    different size is not evidence about this one.

    Matching on the grid rather than on the tier name also keeps the
    estimate clean of the project's own test fixtures. The suite builds real
    worlds at 180x90 and 120x60, which take six seconds and are recorded like
    any other build — anyone who had run the tests would have been told their
    next world would take about six seconds.
    """
    # New worlds only: a rebuild records its own timing as a rebuild, and one
    # that starts at the names says nothing about how long a world takes.
    def new_world(row: Mapping[str, Any]) -> bool:
        workload = row.get("workload")
        kind = workload.get("build_kind") if isinstance(workload, Mapping) else None
        return kind in (None, "generation", "unknown")

    rows = [row for row in (history or []) if row.get("seconds") and new_world(row)]
    shape = _shape_note(tier, atlas, samples_per_year)
    if not rows:
        return {
            "known": False,
            "text": Text("No finished build has been timed on this machine yet, so "
                         "there is nothing to estimate from. The first one will be "
                         "recorded and this will say something useful afterwards."),
            "samples": 0,
            "shape": shape,
        }

    def same_grid(row: Mapping[str, Any]) -> bool:
        if not width or not height:
            return str(row.get("tier") or "") == tier
        return (int(row.get("width") or 0) == int(width)
                and int(row.get("height") or 0) == int(height))

    same_levers = [row for row in rows
                   if same_grid(row) and bool(row.get("atlas")) == bool(atlas)]

    # No extrapolation across shapes. Resolution and the illustrated atlas each
    # move a build time by close to an order of magnitude, and the factor
    # between them is not something this module knows — inventing one produced
    # a first draft that quoted the same forty-five minutes whether or not the
    # atlas was being drawn. Reporting the observed spread and saying it does
    # not match is worth more than a confident wrong number.
    if not same_levers:
        seconds = sorted(float(row["seconds"]) for row in rows)
        return {
            "known": False,
            "samples": len(rows),
            "range_seconds": [round(seconds[0]), round(seconds[-1])],
            "text": Text("No build of this shape has been timed on this machine "
                         "yet. The {count} that have took between {low} and {high}, "
                         "but they were built differently, so that is a spread "
                         "rather than an estimate.", count=len(rows),
                         low=_duration(seconds[0]), high=_duration(seconds[-1])),
            "shape": shape,
        }

    seconds = sorted(float(row["seconds"]) for row in same_levers)
    middle = seconds[len(seconds) // 2]
    same_samples = [row for row in same_levers
                    if int(row.get("samples_per_year", 4) or 4) == int(samples_per_year)]
    text: Any = (Text("About {duration}, from the {count} build of this shape already "
                      "timed on this machine.", duration=_duration(middle),
                      count=len(same_levers))
                 if len(same_levers) == 1 else
                 Text("About {duration}, from the {count} builds of this shape already "
                      "timed on this machine.", duration=_duration(middle),
                      count=len(same_levers)))
    if not same_samples:
        text = Joined([text, Text(
            "None of them solved rainfall at {samples} samples a year, which is the "
            "most expensive phase in the run, so expect longer.",
            samples=int(samples_per_year))])
    return {
        "known": True,
        "seconds": round(middle),
        "text": text,
        "exact_shape": True,
        "same_sampling": bool(same_samples),
        "samples": len(same_levers),
        "range_seconds": [round(seconds[0]), round(seconds[-1])],
        "shape": shape,
    }


#: What each simulation tier costs the author, in their terms.
TIER_NOTES = {
    "sketch": Text("Sketch resolution — a fast look, blocky coastlines."),
    "quick": Text("Half resolution — much faster, coarser coastlines."),
    "full": Text("Full resolution."),
}


def _shape_note(tier: str, atlas: bool, samples_per_year: int) -> List[str]:
    notes = []
    notes.append(TIER_NOTES.get(tier, TIER_NOTES["full"]))
    notes.append(Text("Drawing the illustrated atlas, which is by far the slowest "
                      "stage.") if atlas else Text("No illustrated atlas."))
    if int(samples_per_year) >= 8:
        notes.append(Text("Rainfall solved at {samples} samples a year rather than "
                          "four, which is the most expensive phase in the run.",
                          samples=int(samples_per_year)))
    return notes


def _duration(seconds: float) -> str:
    # Half up, not round()'s even neighbour: 2.5 minutes is "3 minutes".
    seconds = max(0.0, float(seconds))
    if seconds < 90:
        return Text("{count} seconds", count=int(seconds + 0.5))
    minutes = seconds / 60.0
    if minutes < 60:
        return Text("{count} minutes", count=int(minutes + 0.5))
    hours = minutes / 60.0
    return Text("{count} hours", count=Figure(hours, ".1f"))


# ---------------------------------------------------------------------------
# What comes out
# ---------------------------------------------------------------------------

def outputs(*, atlas: bool = False, purpose_id: str = "") -> List[Dict[str, str]]:
    """What a run of this shape actually produces.

    Listed because "expected outputs" is one of the five things the review step
    is supposed to show, and because an author who did not realise the atlas
    was off is the person this step exists for.
    """
    rows = [
        {"id": "maps", "name": Text("Data maps"),
         "detail": Text("Relief, biomes, climate, resources and more.")},
        {"id": "vectors", "name": Text("Vector sheet"),
         "detail": Text("Coastlines and rivers as paths.")},
        {"id": "dossier", "name": Text("Dossier and numeric record"),
         "detail": Text("Every solved field, with health checks.")},
        {"id": "lore", "name": Text("Lore, cultures and history"),
         "detail": Text("With the linked Obsidian vault.")},
    ]
    rows.append(
        {"id": "atlas", "name": Text("Illustrated atlas plates"),
         "detail": Text("World, continent and regional plates.")}
        if atlas else
        {"id": "atlas", "name": Text("No illustrated atlas"), "absent": "true",
         "detail": Text("The slowest stage; draw them later if you like.")})
    return rows


# ---------------------------------------------------------------------------
# The assembled sequence
# ---------------------------------------------------------------------------

def plan(*, path_id: str = "", purpose_id: str = "",
         values: Optional[Mapping[str, Any]] = None,
         preset_config=None, tier: str = "full", atlas: bool = False,
         atlas_options: Optional[Mapping[str, Any]] = None,
         history: Optional[Sequence[Mapping[str, Any]]] = None,
         visited: Sequence[str] = (),
         width: int = 0, height: int = 0, storage_path=None,
         memory_profile: str = 'standard', generation_inputs: Optional[Mapping[str, Any]] = None,
         source_kind: str = 'procedural', morphology: str = '',
         fit_budget_bytes: Optional[int] = None) -> Dict[str, Any]:
    """The six steps, resolved against what the author has answered so far."""
    values = dict(values or {})
    visited = set(visited or ())
    samples = int(values.get("climate_samples_per_year", 4) or 4)
    cost_cfg, cost_overrides = preset_config or CONFIG, values
    if generation_inputs is not None:
        from .composition import compose
        from .presets import PRESETS
        composed = compose(generation_inputs.get('brief') or None, generation_inputs.get('planet_profile'),
                           generation_inputs.get('overrides') or {},
                           preset=generation_inputs.get('preset'))
        cost_cfg, cost_overrides = composed['config'], {}
        width, height = 0, 0  # Resolve the composed Advanced grid as the build does.
        morphology = PRESETS.get(composed['archetype'], {}).get('name', Text('Custom land shape'))
        if generation_inputs.get('overrides'):
            morphology = Text('{shape} · custom settings', shape=morphology)
        from .generation_inputs import tectonic_intent
        # An imported map stays the source: motions given to its plate map's
        # regions do not make it a drawn world.
        if (tectonic_intent(generation_inputs.get('tectonic_intent')) is not None
                and source_kind != 'imported'):
            source_kind = 'drawn'

    steps = []
    schema = _schema(preset_config)
    for row in STEPS:
        record = {key: value for key, value in row.items()}
        settings_step = row["settings_step"]
        if settings_step:
            resolved = settings_for(settings_step, preset_config, path_id, schema=schema)
            record["settings"] = resolved
            changed = [f["name"] for f in resolved["headline"]
                       if f["name"] in values]
            record["changed"] = changed
            record["summary"] = _settings_summary(resolved, changed)
        if row["id"] == "begin":
            record["answered"] = bool(path_id)
            record["summary"] = _begin_summary(path_id)
        elif row["id"] == "goal":
            record["answered"] = bool(purpose_id)
            record["summary"] = _goal_summary(purpose_id)
        else:
            record["answered"] = row["id"] in visited

        # Three states, not two. An optional step nobody has opened is not
        # "done" — it is *not in your way*, which is a different thing, and
        # ticking it would claim the author had made a decision they have not
        # even seen. Only `answered` earns a tick.
        if record["answered"]:
            record["state"] = "done"
        elif row["required"]:
            record["state"] = "blocking"
        else:
            record["state"] = "optional"
        record["blocks"] = record["state"] == "blocking"
        steps.append(record)

    # The checklist still only reads and describes.  The preflight module owns
    # resolution of a temporary config value so its cost model matches the run.
    from world.generation_preflight import preflight as generation_preflight
    preflight = generation_preflight(
        cfg=cost_cfg,
        overrides=cost_overrides,
        tier=tier,
        atlas=atlas,
        atlas_options=atlas_options,
        history=history,
        samples_per_year=samples,
        storage_path=storage_path,
        width=width,
        height=height,
        memory_profile=memory_profile,
        source_kind=source_kind, morphology=morphology,
        fit_budget_bytes=(fit_budget_bytes if not atlas else None),
    )

    # What each of the Build step's choices costs, beside the one chosen.
    # The Fit to my memory card is priced before the author picks it, from
    # the same default budget a first pick would send; otherwise it read
    # "Checking…" until chosen, as if the estimate had stalled.
    from world.generation_preflight import fit_budget_default_bytes, make_choices
    card_budget = fit_budget_bytes
    if card_budget is None and memory_profile != 'low_memory':
        card_budget = fit_budget_default_bytes()
    choices = make_choices(
        cfg=cost_cfg,
        overrides=cost_overrides,
        atlas_options=atlas_options,
        atlas_tier=tier if atlas else "full",
        memory_profile=memory_profile,
        history=history,
        samples_per_year=samples,
        storage_path=storage_path,
        source_kind=source_kind, morphology=morphology,
        fit_budget_bytes=card_budget,
    )

    blocking = [row["id"] for row in steps if row["blocks"]]
    answered = [row["id"] for row in steps if row["answered"]]
    return {
        "schema_version": SCHEMA_VERSION,
        "steps": steps,
        "blocking": blocking,
        "answered": answered,
        "ready": not blocking,
        "estimate": preflight["time"],
        "preflight": preflight,
        "choices": choices,
        "outputs": outputs(atlas=atlas, purpose_id=purpose_id),
        "exclusions": [dict(row) for row in EXCLUSIONS],
        "expert": {
            "label": Text("Expert view"),
            "detail": Text("Every setting, including the ones no step offers as a "
                           "choice. Nothing here is removed from there."),
            "tab": "explorer",
            "element": "settings-body",
        },
        "note": Text("Which settings belong to which step is derived from the same "
                     "measured reach the help panel shows, so the two cannot "
                     "disagree."),
    }


def _settings_summary(resolved: Mapping[str, Any],
                      changed: Sequence[str]) -> str:
    headline = len(resolved["headline"])
    tuning = resolved["tuning_count"]
    hidden = len(resolved["not_applicable"])
    if changed and len(changed) > 3:
        parts = [Text("{changed} of {total} changed — {names} and {more} more",
                      changed=len(changed), total=headline, names=", ".join(changed[:3]),
                      more=len(changed) - 3)]
    elif changed:
        parts = [Text("{changed} of {total} changed — {names}", changed=len(changed),
                      total=headline, names=", ".join(changed[:3]))]
    else:
        parts = [Text("{count} choices at default", count=headline)]
    if tuning:
        parts.append(Text("{count} more in Expert view", count=tuning))
    if hidden:
        parts.append(Text("{count} not on this path", count=hidden))
    return parts[0] if len(parts) == 1 else Joined(parts, " · ")


def _begin_summary(path_id: str) -> str:
    from world.workflows import PATH_INDEX
    row = PATH_INDEX.get(path_id)
    # The paths' names are the catalogue's (world/workflows.py).
    return Text(row["name"]) if row else Text("Not chosen yet")


def _goal_summary(purpose_id: str) -> str:
    from world.workflows import PURPOSE_INDEX
    row = PURPOSE_INDEX.get(purpose_id)
    if row:
        return Text(row["name"])
    return Text("Not set")


def validate() -> List[str]:
    """Problems a test should fail on rather than a user discovering."""
    problems = []
    known = {f["name"] for group in _schema() for f in group["fields"]}
    for path, fields in APPLICABILITY.items():
        for field, note in fields.items():
            if field not in known:
                problems.append(f"{path} excludes unknown setting {field}")
            if note["state"] not in ("not_applicable", "overridden"):
                problems.append(f"{path}/{field} has an unknown state")
            if not note["why"].strip():
                problems.append(f"{path}/{field} is excluded with no reason")
    for row in STEPS:
        step = row["settings_step"]
        if step and step not in set(_STEP_FOR_COST.values()):
            problems.append(f"step {row['id']} claims unknown bucket {step}")
    return problems
