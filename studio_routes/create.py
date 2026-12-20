"""Create-workspace catalog and classification HTTP adapters."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from world.brief import list_starter_briefs, read_thesis, validate_brief, vocabulary
from world.celestial import describe as describe_celestial
from world.config import CONFIG, apply_dict_overrides
from world.planet_classes import (
    catalog as planet_catalog,
    resolve as resolve_planet,
)
from world.presets import list_presets
from world.ui_text import Text, error_body, sidecars
from world.workflows import catalog as workflow_catalog, resolve as resolve_workflow

from studio_routes.parsers import (
    JsonResponse,
    QueryParams,
    RequestValidationError,
    optional_object,
    query_value,
)


def get_workflows(query: QueryParams) -> JsonResponse:
    """Return the route catalog and optionally one resolved author path."""

    chosen_path = query_value(query, "path", "") or ""
    chosen_purpose = query_value(query, "purpose", "") or ""
    payload = workflow_catalog()
    if chosen_path or chosen_purpose:
        payload["resolved"] = resolve_workflow(
            chosen_path, chosen_purpose)
    return JsonResponse(payload)


def get_planet_classes() -> JsonResponse:
    """Return supported and documented planet classes and capabilities."""

    # Profile and land-shape names are interface text (world/ui_text.py):
    # each carries its message, which Create says in the reader's language.
    return JsonResponse(sidecars(planet_catalog()))


def get_presets() -> JsonResponse:
    """Return every stable generation preset without changing its envelope."""

    return JsonResponse({"presets": sidecars(list_presets())})


def get_briefs() -> JsonResponse:
    """Return every starter brief without changing its response envelope."""

    from world.region_effects import catalog as effect_catalog
    from world.brief import GENRE_STARTS
    return JsonResponse({"briefs": sidecars(list_starter_briefs()), "area_effects": effect_catalog(),
                         "genres": [dict(row) for row in GENRE_STARTS]})


def get_variation_controls() -> JsonResponse:
    """The variation dimensions and values the Candidates step may offer."""

    from world.variation_controls import catalog
    return JsonResponse(catalog())


def get_tongue_flavours() -> JsonResponse:
    """The sound systems a tongue can be blended from."""
    from world.shipped_tongues import catalog as shipped_catalog
    from world.tongues import FLAVOUR_ALIASES, MAX_TONGUES, MAX_WEIGHT, flavour_catalog
    return JsonResponse({"flavours": flavour_catalog(), "aliases": FLAVOUR_ALIASES,
                         "max_tongues": MAX_TONGUES, "max_weight": MAX_WEIGHT,
                         # Languages CartoVox ships whole, added in one click.
                         "shipped": shipped_catalog()})


def post_tongue_preview(body: Mapping[str, Any]) -> JsonResponse:
    """Names in a tongue as the author is defining it; nothing is saved."""
    from world.tongues import preview, settlement_examples
    if isinstance(body.get("family"), str):
        return JsonResponse({"names": settlement_examples(
            body["family"], body.get("max_syllables"), body.get("apostrophes"))})
    tongue = body.get("tongue")
    if not isinstance(tongue, dict):
        return JsonResponse({"error": "tongue must be an object"}, 400)
    try:
        seed = int(body.get("seed", 0) or 0)
    except (TypeError, ValueError):
        return JsonResponse({"error": "seed must be a whole number"}, 400)
    count = body.get("count", 12)
    try:
        count = max(1, min(40, int(count)))
    except (TypeError, ValueError):
        count = 12
    # The brief's other tongues, for a daughter tongue to descend from.
    kin = body.get("tongues")
    kin = [row for row in kin if isinstance(row, dict)] if isinstance(kin, list) else None
    # The brief's name length, so the card's names are as long as the world's.
    return JsonResponse(preview(tongue, seed=int(seed), count=count, kin=kin,
                                max_syllables=body.get("max_syllables")))


def post_brief_reading(body: Mapping[str, Any]) -> JsonResponse:
    """Read a thesis against the structured brief; suggest, never change.

    The author's Advanced changes and planet type come with the request so a
    cue that names one of those can say whether it is already set, rather
    than offering to apply something that is on already.
    """

    thesis = body.get("thesis")
    if thesis is not None and not isinstance(thesis, str):
        return JsonResponse({"error": "thesis must be text"}, 400)
    if isinstance(thesis, str) and len(thesis) > 4000:
        return JsonResponse(error_body(Text("A thesis is at most 4000 characters")), 400)
    if body.get("workshop_shape") in ("flat", "torus", "ringworld"):
        from world.shaped_story import read_workshop_story
        return JsonResponse(read_workshop_story(body["workshop_shape"], thesis or ""))
    brief = body.get("brief") if isinstance(body.get("brief"), dict) else None
    settings = body.get("settings") if isinstance(body.get("settings"), dict) else None
    profile = body.get("planet_profile")
    profile = str(profile) if isinstance(profile, str) else None
    touched = body.get("touched")
    touched = ([str(item) for item in touched[:64] if isinstance(item, str)]
               if isinstance(touched, list) else None)
    reading = read_thesis(thesis or "", brief, settings=settings, touched=touched,
                          output_options=body.get('output_options'),
                          planet_profile=profile, placement_anchors=(body.get('nation_brief') or {}).get('realms',[])
                          if isinstance(body.get('nation_brief'),dict) else None)
    # What the brief itself asks the author to settle, said while they write
    # it: these used to appear only once a candidate search had run.
    reading["messages"] = validate_brief(brief)
    # Which of the land shape, the planet, the brief or Advanced set each
    # graded value, so an author who picked a planet can see what it filled
    # and what they chose on top of it (world/composition.py).
    from world.composition import reading as composition_reading
    reading["composition"] = composition_reading(brief or {}, profile, settings)
    # The reading's sentences are interface text (world/ui_text.py): each
    # record that holds one carries its message beside the English, which
    # the Create panel says in the reader's language.
    return JsonResponse(sidecars(reading))


def get_brief_vocabulary() -> JsonResponse:
    """Every phrase the thesis reading knows, and what each one sets.

    A tester mapped this table by feeding the reading isolated sentences,
    because nothing in CartoVox said which words it understands. Guessing at
    a vocabulary is a reasonable thing to do and an unreasonable thing to
    require, so the table describes itself.
    """

    return JsonResponse(vocabulary())


def post_brief_placement(body: Mapping[str, Any]) -> JsonResponse:
    """Calculate a reviewable point using the generation composition's radius."""
    from world.brief_placement import resolve
    from world.generation_inputs import compiled_overrides, structural_inputs
    from world.presets import get_preset_config
    try:
        preset, overrides = compiled_overrides(structural_inputs(body))
        cfg = apply_dict_overrides(get_preset_config(preset), overrides)
        return JsonResponse(resolve(body.get("placement"), cfg.radius_km))
    except (TypeError, ValueError, OverflowError) as exc:
        return JsonResponse(error_body(exc), 400)


def post_brief_sizing(body: Mapping[str, Any]) -> JsonResponse:
    """Calculate dimensions for review without writing an area or world."""
    from world.brief_sizing import resolve
    from world.generation_inputs import compiled_overrides, structural_inputs
    from world.presets import get_preset_config
    try:
        preset, overrides = compiled_overrides(structural_inputs(body))
        cfg = apply_dict_overrides(get_preset_config(preset), overrides)
        return JsonResponse(resolve(body.get("sizing"), cfg.radius_km))
    except (TypeError, ValueError, OverflowError) as exc:
        return JsonResponse(error_body(exc), 400)


def post_brief_keyword_preview(body: Mapping[str, Any]) -> JsonResponse:
    """One thesis phrase on its own: the default world with and without it."""
    from world.keyword_preview import preview_request

    try:
        return JsonResponse(preview_request(body))
    except (TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def post_planet_class_resolution(body: Mapping[str, Any]) -> JsonResponse:
    """Compose the selected planet profile and geography preset."""

    profile = str(body.get("planet_profile") or "earthlike")
    geography = str(body.get("geography") or "balanced")
    try:
        # The card's stages, limits and clash notes are interface text
        # (world/planet_classes.py), each with its message beside it.
        return JsonResponse(sidecars(resolve_planet(profile, geography)))
    except ValueError as error:
        return JsonResponse(error_body(error), 400)


def post_celestial_summary(body: Mapping[str, Any]) -> JsonResponse:
    """Calculate immediate consequences for authored celestial settings."""

    try:
        values = optional_object(
            body, "values", label="Celestial settings values")
    except RequestValidationError as error:
        return error.response()
    resolved = apply_dict_overrides(CONFIG, values)
    return JsonResponse(describe_celestial(resolved))


def post_recipe_code_encode(body: Mapping[str, Any]) -> JsonResponse:
    """Pack a procedural recipe locally; nothing is uploaded or generated."""
    from world.recipe_code import encode
    try:
        return JsonResponse(encode(body.get("recipe")))
    except (TypeError, ValueError, OverflowError, RecursionError) as error:
        return JsonResponse(error_body(error), 422)


def post_recipe_code_decode(body: Mapping[str, Any]) -> JsonResponse:
    """Unpack into the same checked recipe used by file imports."""
    from world.recipe_code import decode
    try:
        return JsonResponse(decode(body.get("code")))
    except (TypeError, ValueError, OverflowError, RecursionError) as error:
        return JsonResponse(error_body(error), 422)


def post_described_region_reading(body: Mapping[str, Any]) -> JsonResponse:
    """What a drawn region's description asks for, and what went unread.

    The studio shows this back to the author before the region is saved, so
    they can see that "volcanic" was understood and "island" was not, rather
    than applying a sentence and leaving them to guess which half of it took
    effect. The vocabulary lives in Python and is read here rather than
    restated in the browser: two copies of a word list drift, and the half
    that drifts is always the half nobody tested.
    """
    from world.region_briefs import VOCABULARY, explain, normalise_region, read_description, read_region

    text = body.get("text")
    if text is not None and not isinstance(text, str):
        return JsonResponse({"error": "text must be text"}, 400)
    if isinstance(text, str) and len(text) > 4000:
        return JsonResponse(
            error_body(Text("A region description is at most 4000 characters")), 400)
    reading = read_description(text or "")
    shape = body.get("region")
    drawn = (normalise_region(dict(shape, text=text or ""))
             if isinstance(shape, Mapping) else None)
    found = None
    if drawn is not None:
        reading = read_region(drawn)
        # A built island or a wall is an edit of its own: answer with what
        # the Sculptor adds through those tools' records, and whether the
        # region itself is kept beside them.
        from world.region_briefs import additions, additions_sentence
        found = additions(drawn, reading)
    reading["reading"] = explain(reading, drawn)
    if found is not None:
        reading["reading"] += additions_sentence(found)
        reading.update(found)
    reading["vocabulary"] = sorted(
        {term["kind"] for term in VOCABULARY if term["kind"]})
    # The brushes its ground words make on a continent or region map: the
    # first, and every one in the order written.
    from world.region_briefs import brush_for, brushes_for
    reading["brush"] = brush_for(reading)
    reading["brushes"] = brushes_for(reading)
    # With the drawn shape attached, answer with the ground edits the
    # sentence will make, so the Sculptor can show them live before the
    # region is even saved -- the same records the rebuild derives.
    if isinstance(shape, Mapping):
        from world.region_briefs import terrain_operations
        try:
            reading["terrain_operations"] = terrain_operations(
                [dict(shape, text=text or "", enabled=True)])
        except (TypeError, ValueError):
            reading["terrain_operations"] = []
    return JsonResponse(reading)


def post_region_world_plan(body: Mapping[str, Any]) -> JsonResponse:
    """A region world before it is made: each detail level's finest cell and
    estimate on this machine, the host planet's tier and build time, and what
    the choices and the brief were read as (world/region_worlds.py)."""
    from world import region_worlds as rw
    from world.manager import worlds_dir
    from world.region_maps import RegionError, machine_room
    if body.get("shape") == "disc":
        return _disc_world_plan(body)
    try:
        size = rw.clean_size(body)
        planned = rw.plan(size, machine_room(worlds_dir()))
        planned["reading"] = rw.read_aim(body.get("brief"), body.get("latitude_band"),
                                         body.get("choices"))
        rw.clean_planet(body.get("choices"))
    except (rw.RegionWorldError, RegionError) as exc:
        return JsonResponse(error_body(exc), 400)
    planned["presets"] = [dict(row, label=rw.size_label(row)) for row in rw.SIZE_PRESETS]
    planned["planets"] = rw.planet_choices()
    planned["latitude_bands"] = {key: list(value) for key, value in rw.LATITUDE_BANDS.items()}
    return JsonResponse(planned)


def _disc_world_plan(body: Mapping[str, Any]) -> JsonResponse:
    """A disc world before it is made (world/disc_worlds.py): each detail
    level's cell and estimate, its globe's tier and build time, and what the
    menus and the words were read as, the disc's own words among them."""
    from world import disc_worlds as dw
    from world import region_worlds as rw
    from world.manager import worlds_dir
    from world.region_maps import RegionError, machine_room
    try:
        disc = dw.clean_disc(body)
        planned = dw.plan(disc, machine_room(worlds_dir()))
        planned["reading"] = rw.read_aim(body.get("brief"), None, body.get("choices"))
        rw.clean_planet(body.get("choices"))
    except (dw.DiscWorldError, rw.RegionWorldError, RegionError) as exc:
        return JsonResponse(error_body(exc), 400)
    planned["words"] = dw.read_words(body.get("brief"))
    planned["presets"] = [dict(row, label=dw.size_label(row)) for row in dw.SIZE_PRESETS]
    planned["planets"] = rw.planet_choices()
    return JsonResponse(planned)
