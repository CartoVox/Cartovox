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
        "name": "Choose how to begin",
        "question": "Where does this world come from?",
        "why": "Each way in builds the world differently, and it decides "
               "which of the later settings matter at all.",
        "required": True,
        "settings_step": None,
        "tab": "explorer",
        "element": "create-start",
    },
    {
        "id": "goal",
        "number": 2,
        "name": "Say what it is for",
        "question": "What are you making this world for, and what is it about?",
        "why": "What the world is for sets up the run: whether the "
               "illustrated atlas is drawn is the difference between minutes "
               "and an afternoon. Your brief is what the seed search looks "
               "for.",
        "required": False,
        "optional_note": "Optional. Skipping it builds a world with no "
                         "description and no seed search, which is a perfectly "
                         "good world.",
        "settings_step": None,
        "tab": "explorer",
        "element": "brief-thesis",
    },
    {
        "id": "peoples",
        "number": 3,
        "name": "Name the peoples and their tongues",
        "question": "Who are the empires, and what do their places sound like?",
        "why": "Realms you describe here are placed, named and checked "
               "against the ground instead of being invented. A tongue you "
               "define — French with a little Russian, Old English and "
               "Cherokee — names every river, city and realm that speaks it.",
        "required": False,
        "optional_note": "Optional. Skipping it lets CartoVox invent the peoples "
                         "and pick from its six installed families.",
        "settings_step": None,
        "tab": "explorer",
        "element": "nation-brief-panel",
    },
    {
        "id": "physical",
        "number": 4,
        "name": "Shape the physical world",
        "question": "What kind of planet, and what kind of geography?",
        "why": "These go into the simulation itself, so they shape the "
               "terrain, the climate, the water and everything that grows "
               "from them.",
        "required": False,
        "optional_note": "Optional. Every one of these has a recommended "
                         "default, and the planet and geography choices set "
                         "most of them for you.",
        "settings_step": "physical",
        "tab": "explorer",
        "element": "planet-pills",
    },
    {
        "id": "society",
        "number": 5,
        "name": "Choose society and fantasy",
        "question": "Who lives here, and is the world magical?",
        "why": "These run after the planet is solved. They move settlements, "
               "realms, roads and names — and not one metre of terrain.",
        "required": False,
        "optional_note": "Optional. Leaving these alone gives an inhabited, "
                         "magical world with roads and realms.",
        "settings_step": "society",
        "tab": "settings",
        # The dense sheet's group anchors are generated at render time, so a
        # step pointing at one could not be checked against the markup and
        # would break silently. This step shows its own decisions inline
        # anyway; Expert view is deliberately the whole sheet.
        "element": "settings-body",
    },
    {
        "id": "review",
        "number": 6,
        "name": "Review before spending time",
        "question": "Is this the run you meant to start?",
        "why": "A full build is long enough that finding out afterwards is "
               "expensive. This is where what you changed, what it conflicts "
               "with, what comes out and roughly how long it takes are all in "
               "one place.",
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
            "why": "Only used when you import a heightfield.",
        }
        for field in ("terrain_image_mode", "terrain_sea_level_fraction",
                      "terrain_land_max_m", "terrain_ocean_depth_m",
                      "terrain_height_gamma")
    },
    "import": {
        "target_land_fraction": {
            "state": "overridden",
            "why": "Your image decides the coastline. This still shapes the "
                   "plate mosaic underneath it, but it no longer sets how much "
                   "of the world is land.",
        },
        "center_continents": {
            "state": "not_applicable",
            "why": "The seam is never moved on an imported map — your image "
                   "keeps the longitudes you drew it at.",
        },
        "seam_window_km": {
            "state": "not_applicable",
            "why": "Part of the same seam move, which imports skip.",
        },
    },
    "deep_time": {
        **{
            field: {
                "state": "not_applicable",
                "why": "The promoted era supplies the plate mosaic, so the "
                       "plate generator never runs.",
            }
            for field in ("n_plates", "plate_speed_min", "plate_speed_max",
                          "plate_boundary_warp", "plate_junction_repair_passes",
                          "primary_ridge_count", "plate_motion_coherence",
                          "plate_motion_twist", "ridge_anchor_separation_deg")
        },
        "n_microcontinents": {
            "state": "not_applicable",
            "why": "Held at zero when an era is promoted; the era's own "
                   "terranes are the fragments.",
        },
        **{
            field: {
                "state": "not_applicable",
                "why": "Only used when you import a heightfield.",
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
        "text": "An imported heightfield and a promoted deep-time era both "
                "replace the terrain, so CartoVox refuses the pair rather than "
                "silently picking one. Choose one starting point.",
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
                 path_id: str = "") -> Dict[str, Any]:
    """The decisions in a step, and an honest count of what is behind it."""
    excluded = applicability(path_id)
    headline, tuning, hidden = [], [], []
    for group in _schema(preset_config):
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
    rows = [row for row in (history or []) if row.get("seconds")]
    shape = _shape_note(tier, atlas, samples_per_year)
    if not rows:
        return {
            "known": False,
            "text": "No finished build has been timed on this machine yet, so "
                    "there is nothing to estimate from. The first one will be "
                    "recorded and this will say something useful afterwards.",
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
            "text": f"No build of this shape has been timed on this machine "
                    f"yet. The {len(rows)} that have took between "
                    f"{_duration(seconds[0])} and {_duration(seconds[-1])}, "
                    f"but they were built differently, so that is a spread "
                    f"rather than an estimate.",
            "shape": shape,
        }

    seconds = sorted(float(row["seconds"]) for row in same_levers)
    middle = seconds[len(seconds) // 2]
    same_samples = [row for row in same_levers
                    if int(row.get("samples_per_year", 4) or 4) == int(samples_per_year)]
    text = (f"About {_duration(middle)}, from the {len(same_levers)} build"
            f"{'' if len(same_levers) == 1 else 's'} of this shape already "
            f"timed on this machine.")
    if not same_samples:
        text += (f" None of them solved rainfall at {int(samples_per_year)} "
                 f"samples a year, which is the most expensive phase in the "
                 f"run, so expect longer.")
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
    "sketch": "Sketch resolution — a fast look, blocky coastlines.",
    "quick": "Half resolution — much faster, coarser coastlines.",
    "full": "Full resolution.",
}


def _shape_note(tier: str, atlas: bool, samples_per_year: int) -> List[str]:
    notes = []
    notes.append(TIER_NOTES.get(tier, TIER_NOTES["full"]))
    notes.append("Drawing the illustrated atlas, which is by far the slowest "
                 "stage." if atlas else "No illustrated atlas.")
    if int(samples_per_year) >= 8:
        notes.append(f"Rainfall solved at {int(samples_per_year)} samples a "
                     "year rather than four, which is the most expensive "
                     "phase in the run.")
    return notes


def _duration(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    if seconds < 90:
        return f"{round(seconds)} seconds"
    minutes = seconds / 60.0
    if minutes < 60:
        return f"{round(minutes)} minutes"
    hours = minutes / 60.0
    return f"{hours:.1f} hours"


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
        {"id": "maps", "name": "Data maps",
         "detail": "Relief, biomes, climate, resources and the rest — the "
                   "measured sheets."},
        {"id": "vectors", "name": "Vector sheet",
         "detail": "Coastlines and rivers as real paths, zoomable without "
                   "blurring."},
        {"id": "dossier", "name": "Dossier and numeric record",
         "detail": "Every solved field with its provenance, and the health "
                   "checks."},
        {"id": "lore", "name": "Lore, cultures and history",
         "detail": "The written world and the linked Obsidian vault."},
    ]
    rows.append(
        {"id": "atlas", "name": "Illustrated atlas plates",
         "detail": "Hand-drawn sheets of the world, its continents and its "
                   "regions."}
        if atlas else
        {"id": "atlas", "name": "No illustrated atlas", "absent": "true",
         "detail": "The drawn plates are the slowest stage by far. You can "
                   "turn them on now, or render them later from the finished "
                   "world."})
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
         width: int = 0, height: int = 0, storage_path=None) -> Dict[str, Any]:
    """The six steps, resolved against what the author has answered so far."""
    values = dict(values or {})
    visited = set(visited or ())
    samples = int(values.get("climate_samples_per_year", 4) or 4)

    steps = []
    for row in STEPS:
        record = {key: value for key, value in row.items()}
        settings_step = row["settings_step"]
        if settings_step:
            resolved = settings_for(settings_step, preset_config, path_id)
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
        cfg=preset_config or CONFIG,
        overrides=values,
        tier=tier,
        atlas=atlas,
        atlas_options=atlas_options,
        history=history,
        samples_per_year=samples,
        storage_path=storage_path,
        width=width,
        height=height,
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
        "outputs": outputs(atlas=atlas, purpose_id=purpose_id),
        "exclusions": [dict(row) for row in EXCLUSIONS],
        "expert": {
            "label": "Expert view",
            "detail": "Every setting, including the ones no step offers as a "
                      "choice. Nothing here is removed from there.",
            "tab": "settings",
            "element": "settings-body",
        },
        "note": "Which settings belong to which step is derived from the same "
                "measured reach the help panel shows, so the two cannot "
                "disagree.",
    }


def _settings_summary(resolved: Mapping[str, Any],
                      changed: Sequence[str]) -> str:
    headline = len(resolved["headline"])
    tuning = resolved["tuning_count"]
    hidden = len(resolved["not_applicable"])
    if changed:
        text = (f"{len(changed)} of {headline} changed — "
                + ", ".join(changed[:3])
                + (f" and {len(changed) - 3} more" if len(changed) > 3 else ""))
    else:
        text = f"{headline} choices, all at their recommended default"
    if tuning:
        text += f"; {tuning} finer settings in Expert view"
    if hidden:
        text += f"; {hidden} do not apply on this path"
    return text


def _begin_summary(path_id: str) -> str:
    from world.workflows import PATH_INDEX
    row = PATH_INDEX.get(path_id)
    return row["name"] if row else "Not chosen yet"


def _goal_summary(purpose_id: str) -> str:
    from world.workflows import PURPOSE_INDEX
    row = PURPOSE_INDEX.get(purpose_id)
    if row:
        return row["name"]
    return "Not set — the world will have no description and no seed search"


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
