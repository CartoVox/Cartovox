"""Read and apply the map's world-local species and ecosystem rules."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from studio_routes.parsers import BinaryResponse, JsonResponse
from studio_routes.world_read_common import Query
from world import author_species as ecology
from world.custom_biomes import authored_signatures, normalise as normalise_biomes, validate_signature_species
from world.document_lock import DocumentBusy, document_lock
from world.manifest import atomic_write_json, content_revision, load_json, record_revision
from world.ui_text import Text, error_body


def _saved(path):
    try:
        current = load_json(path)
    except (OSError, ValueError, TypeError) as exc:
        raise ValueError(Text("The world’s saved settings could not be read.")) from exc
    if not isinstance(current, Mapping):
        raise ValueError(Text("The world’s saved settings could not be read."))
    return current


def _state(config, path):
    return {
        "revision": content_revision(path),
        "species": ecology.normalise(config.get("custom_species", ())),
        "ecosystem_mode": ecology.mode(config.get("ecosystem_mode", ecology.DEFAULT_MODE)),
    }


def _template(row, sea):
    envelope_keys = (ecology.SEA_BANDS.keys() | ecology.SEA_FACTORS.keys() if sea else
                     ecology.LAND_BANDS.keys() | ecology.LAND_FACTORS.keys() | {"water", "coast", "drainage"})
    group = row["group"]
    if sea:
        kind = "sea"
    elif group in {"fungi", "parasites"}:
        kind = "fungus" if group == "fungi" else "parasite"
    elif group in {"crops", "wild_plants", "medicinal", "toxic"}:
        kind = "plant"
    else:
        kind = "animal"
    return {
        "id": row["id"], "name": row["name"], "kind": kind, "domain": "sea" if sea else "land",
        "envelope": {key: row[key] for key in row if key in envelope_keys},
        "note": row["note"], "uses": list(row.get("uses", ())),
    }


def get_wildlife(_world_id: str, world_dir: str, _query: Query,
                 _params: Mapping[str, str]) -> JsonResponse:
    from world.species_ranges import MAP_SPECIES, is_sea_species

    path = Path(world_dir) / "world_config.json"
    try:
        with document_lock(world_dir, shared=True):
            state = _state(_saved(path), path)
    except DocumentBusy as exc:
        return JsonResponse(error_body(exc), 409)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
    return JsonResponse({**state, "builtins": [_template(row, is_sea_species(row)) for row in MAP_SPECIES],
                         "species_limit": ecology.MAX_SPECIES, "links_limit": ecology.MAX_LINKS})


def patch_wildlife(world_id: str, world_dir: str, body: Mapping[str, Any],
                   _params: Mapping[str, str]) -> JsonResponse:
    from world.jobs import REGISTRY

    path = Path(world_dir) / "world_config.json"
    try:
        # This is also called directly by the flat-world dispatcher.
        with document_lock(world_dir):
            with REGISTRY.lock:
                busy = world_id in REGISTRY.live_world_ids()
            if busy:
                return JsonResponse(error_body(Text("Wait for this world’s build to finish before editing its species.")), 409)
            current = _saved(path)
            previous = _state(current, path)
            rows = ecology.normalise(body["species"]) if "species" in body else previous["species"]
            mode = ecology.mode(body["ecosystem_mode"]) if "ecosystem_mode" in body else previous["ecosystem_mode"]
            if rows == previous["species"] and mode == previous["ecosystem_mode"]:
                return JsonResponse(previous)
            biomes = normalise_biomes(current.get("custom_biomes"))
            validate_signature_species(biomes, rows)
            if body.get("revision") != previous["revision"]:
                return JsonResponse(error_body(Text("The species rules changed. Open the editor again to see the current rules.")), 409)
            refresh_markets = False
            if rows != previous["species"]:
                from world.deposit_edits import own_goods
                from world.goods import authored_habitats

                goods = own_goods(world_dir)
                removed = {row["id"] for row in previous["species"]} - {row["id"] for row in rows}
                used = [good["name"] for good in goods if removed.intersection(good["species"])]
                if used:
                    raise ValueError(Text("Remove the selected species from {names} before deleting them.",
                                          names=", ".join(used)))
                refresh_markets = authored_habitats(goods, rows) != authored_habitats(goods, previous["species"])
            if authored_signatures(biomes, rows) != authored_signatures(biomes, previous["species"]):
                return JsonResponse({**error_body(Text("Changing this habitat also changes a custom biome.")),
                                     "reason": "signature_rebuild"}, 409)
            updated = {**current, "custom_species": rows, "ecosystem_mode": mode}
            if body.get("preview") is True:
                return JsonResponse({**previous, "species": rows, "ecosystem_mode": mode})
            atomic_write_json(path, updated)
            incomplete = []
            if refresh_markets:
                from world.lore_override import reapply_to_world

                try:
                    reapply_to_world(world_dir, incomplete=incomplete)
                except (OSError, RuntimeError, ValueError, KeyError, TypeError):
                    incomplete.append(str(Text("The species were saved, but the markets could not be refreshed.")))
            try:
                record_revision(world_dir, kind="wildlife", label=Text("Changed species rules"),
                                resolved_config=updated)
            except (OSError, ValueError):
                if not refresh_markets:
                    atomic_write_json(path, current)
                    raise
                incomplete.append(str(Text("The species were saved, but their revision could not be recorded.")))
            if rows != previous["species"]:
                from world.manager import invalidate_search_index
                invalidate_search_index(str(Path(world_dir).parent))
            result = _state(updated, path)
            if refresh_markets:
                result["lore_changed"] = True
            if incomplete:
                result["incomplete"] = incomplete
            return JsonResponse(result)
    except DocumentBusy as exc:
        return JsonResponse(error_body(exc), 409)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


# ---------------------------------------------------------------------------
# The food web of a biome (world/food_web.py) and the cuisine sheet of a
# realm or a town (world/foodways.py)
# ---------------------------------------------------------------------------

def _query(query: Query, key: str, default: str = "") -> str:
    from studio_routes.parsers import query_value
    return (query_value(query, key, default) or default).strip()


def _biome(world_dir: str, query: Query) -> int:
    from world import food_web
    raw = _query(query, "biome")
    if raw:
        if not raw.isdigit():
            raise ValueError(Text("Choose a biome of this world."))
        return int(raw)
    species = _query(query, "species")
    found = food_web.main_biome(world_dir, species) if species else None
    if found is not None:
        return found
    biomes = [row for row in food_web.biomes(world_dir) if not row["sea"]] or food_web.biomes(world_dir)
    if not biomes:
        raise KeyError(Text("This world has none of that biome."))
    return int(biomes[0]["id"])


def get_food_web(_world_id: str, world_dir: str, query: Query,
                 _params: Mapping[str, str]) -> JsonResponse:
    """One biome's web: its species, who eats whom, the world's biomes and
    the species that could be brought in."""
    from world import food_web
    from world.ui_text import sidecars
    try:
        biome = _biome(world_dir, query)
        body = food_web.web(world_dir, biome, extra=_query(query, "extra") or None)
        body["biomes"] = food_web.biomes(world_dir)
        body["candidates"] = food_web.candidates(world_dir, biome)
        return JsonResponse(sidecars(body))
    except KeyError as exc:
        return JsonResponse(error_body(exc.args[0] if exc.args else exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_food_web_cascade(_world_id: str, world_dir: str, query: Query,
                         _params: Mapping[str, str]) -> JsonResponse:
    """An estimate of what follows if one species vanished from a biome or
    arrived in it. Nothing is saved."""
    from world import food_web
    from world.ui_text import sidecars
    try:
        biome = _biome(world_dir, query)
        species = _query(query, "species")
        if not species:
            raise ValueError(Text("Choose a species of this world."))
        return JsonResponse(sidecars(food_web.cascade(world_dir, biome, species, _query(query, "change", "remove"))))
    except KeyError as exc:
        return JsonResponse(error_body(exc.args[0] if exc.args else exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def patch_food_web(_world_id: str, world_dir: str, body: Mapping[str, Any],
                   _params: Mapping[str, str]) -> JsonResponse:
    """Draw or remove a link, cut or restore an assumed one, or set what a
    species is in the web (world/food_web.py ``update``)."""
    from world import food_web
    try:
        with document_lock(world_dir):
            saved = food_web.update(world_dir, body)
        return JsonResponse(saved)
    except food_web.Conflict as exc:
        return JsonResponse(error_body(exc), 409)
    except DocumentBusy as exc:
        return JsonResponse(error_body(exc), 409)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def _sheet(world_dir: str, query: Query):
    from world import foodways
    entry = _query(query, "entry")
    if not entry:
        raise ValueError(Text("A cuisine sheet is made for a realm or a settlement."))
    return foodways.sheet(world_dir, entry)


def get_foodways_file(_world_id: str, world_dir: str, query: Query,
                      _params: Mapping[str, str]) -> BinaryResponse | JsonResponse:
    """The sheet as Markdown (``format=md``) or a printed PDF, in the
    reader's language (``lang``)."""
    from world import foodways
    try:
        value = _sheet(world_dir, query)
        fmt = _query(query, "format", "pdf").lower()
        lang = _query(query, "lang", "en")
        if fmt == "md":
            return BinaryResponse(foodways.markdown(value, lang).encode("utf-8"), "text/markdown; charset=utf-8",
                                  cache_control="no-store")
        if fmt != "pdf":
            raise ValueError(Text("The cuisine sheet downloads as Markdown or PDF."))
        paper = _query(query, "paper", "a4")
        return BinaryResponse(foodways.pdf(value, lang, paper if paper in ("a4", "letter") else "a4"),
                              "application/pdf", cache_control="no-store")
    except KeyError as exc:
        return JsonResponse(error_body(exc.args[0] if exc.args else exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
