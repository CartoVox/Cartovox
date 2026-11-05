"""What a world is built from, read once for the search, its previews and the build.

A candidate is a promise: "this seed, built, looks like this card". The card
is drawn by the search and the world by the build, and the two used to be
handed different inputs. The search and every preview sent only the
Advanced settings; the build added the planet profile and the tectonic
drawing on top. Under a thin, cold planet a card with six continents was
built as one.

Every request that draws or builds a world now carries the same four
structural fields, assembled in one place in the browser
(``AtlasCreateWorkflow.generationInputs``) and read in one place here:

``brief``            the World Brief, as the build validates it, with the
                     climates it places (``climate_zones``): the build
                     applies them to its climate and every card to its own
``overrides``        the author's Advanced changes -- the build's
                     ``overrides``, which win last
``planet_profile``   which planet the author chose; composed here, under
                     the brief's choices, and read by the thesis reading
``tectonic_intent``  plate seeds, cratons and margins the author drew

The planet's settings used to travel inside ``overrides``, applied after
the brief, so the planet silently beat the author's explicit choices. The
four layers are now composed in one place (:mod:`world.composition`) from
these fields, for the cards and the build alike.

:func:`inputs_hash` names one set of them, so a card can say which inputs it
was drawn from and the build can say whether it was given the same ones.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any, Dict, Optional, Tuple

#: Bumped when the fields hashed, or how they are read, change.
#: 2: ``overrides`` holds the Advanced changes only; the planet is composed
#: from ``planet_profile`` under the brief.
#: 3: the brief's placed climates (``climate_zones``) are applied to every
#: card as the build applies them (world/card_climate.py), so a card drawn
#: before that, without its desert, is not the card its build now shows.
INPUTS_SCHEMA_VERSION = 3

#: Grid and run identity: a preview draws at its own size and seed, so an
#: Advanced grid width must not turn a 240 x 120 card into a full-size run.
_RUN_FIELDS = frozenset(("seed", "width", "height", "out_dir"))


def tectonic_intent(raw: Any) -> Optional[Dict[str, Any]]:
    """The tectonic drawing as the generate route accepts it, or None."""
    if not isinstance(raw, Mapping):
        return None
    from .tectonic_intent import is_empty, normalise
    candidate = normalise(dict(raw))
    return None if is_empty(candidate) else candidate


def structural_inputs(body: Mapping[str, Any]) -> Dict[str, Any]:
    """The four structural fields of a search, preview or generate request.

    The tectonic drawing stays as it was sent: reading it gives a record the
    drawing did not name a fresh random id, so each consumer reads it itself
    (:func:`tectonic_intent`, :func:`intent_as_built`) and the hash names
    the drawing the author made.
    """
    brief = body.get("brief")
    profile = body.get("planet_profile")
    intent = body.get("tectonic_intent")
    return {
        "brief": brief if isinstance(brief, dict) else None,
        "overrides": body.get("overrides") or {},
        "planet_profile": profile if isinstance(profile, str) and profile else None,
        "tectonic_intent": dict(intent) if isinstance(intent, Mapping) else None,
    }


def compiled_overrides(inputs: Mapping[str, Any], preset: Optional[str] = None
                       ) -> Tuple[str, Dict[str, Any]]:
    """The archetype and the config overrides these inputs build with.

    The same composition as ``brief.compile_brief``, which the build uses
    (:func:`world.composition.compose`): the land shape, the planet, the
    brief's choices on them, the Advanced changes last. A request with no
    brief starts from ``preset``. Grid size and seed belong to the run, not
    the inputs.
    """
    from .composition import compose
    composed = compose(inputs.get("brief"), inputs.get("planet_profile"),
                       inputs.get("overrides") or {}, preset=preset)
    return composed["archetype"], {key: value for key, value
                                   in composed["overrides"].items()
                                   if key not in _RUN_FIELDS}


def intent_as_built(intent: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The intent the build's tectonics will read, for a preview to draw with.

    The build writes the accepted intent beside the world and the tectonic
    stage reads it back through ``load_intent``, which normalises it again
    and ignores a drawing with no plate seed and no craton. A preview reads
    it the same way, through the same JSON, so the two cannot differ.
    """
    accepted = tectonic_intent(intent)
    if accepted is None:
        return None
    from .tectonic_intent import normalise
    built = normalise(json.loads(json.dumps(accepted, default=str)))
    return built if built["plates"] or built["cratons"] else None


def inputs_hash(inputs: Mapping[str, Any]) -> str:
    """A short, stable name for one set of structural inputs."""
    from .brief import normalize_brief
    brief = inputs.get("brief")
    overrides = inputs.get("overrides")
    intent = inputs.get("tectonic_intent")
    normalised = normalize_brief(brief) if brief is not None else None
    if normalised is not None and not normalised.get("region_briefs"):
        # No placed features asks for nothing: the same inputs as a brief
        # from before the field existed, under the same name.
        normalised.pop("region_briefs", None)
    if normalised is not None and not normalised.get("mountain_guide"):
        # Nor do mountains nobody marked.
        normalised.pop("mountain_guide", None)
    if normalised is not None:
        # A dismissed suggestion changes the reading, never the world.
        normalised.pop("dismissed", None)
        # Fields added after a brief was named keep its name while they ask
        # for nothing: one world and connected peoples are what an older
        # brief already meant.
        for section, key, default in (("topology", "ocean_divide", "none"),
                                      ("civilisation", "overseas_contact", "connected")):
            group = normalised.get(section)
            if isinstance(group, dict) and group.get(key) == default:
                group.pop(key, None)
        # The default family range widened from 2-4 to 2-6 when families began
        # to follow the land. It names tongues, never the ground a card shows,
        # so the default keeps the name Delta V8 gave it.
        naming = normalised.get("naming")
        if isinstance(naming, dict) and naming.get("family_count") == [2, 6]:
            naming["family_count"] = [2, 4]
    payload = {
        "schema_version": INPUTS_SCHEMA_VERSION,
        "brief": normalised,
        "overrides": dict(overrides) if isinstance(overrides, Mapping) else {},
        "planet_profile": inputs.get("planet_profile") or None,
        # A drawing the build would ignore is no drawing.
        "tectonic_intent": intent if tectonic_intent(intent) is not None else None,
    }
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      default=str, ensure_ascii=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
