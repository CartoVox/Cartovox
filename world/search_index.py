"""Search across every world in the library, not just the one that is open.

Search in CartoVox has always been per-world, per-Compendium-section, and done
in the browser by matching markdown snippets. That works for one world and
stops working somewhere around the tenth, which is exactly when an author
starts asking the questions search is for: *which* world had the salt road,
where did I put that drowned city, have I used this name before.

The unit here is a **record**: one named thing in one world, with a kind, a
title, some text to match against, and enough coordinates to jump to it. A
world's records are built once when its index entry is rebuilt and cached
beside the library, so a query reads one file rather than opening every
world.

Scope, deliberately
-------------------

Metadata and named things — realms, settlements, physiographic regions,
chronicle eras, lore entries, campaigns — plus their summaries. Not the full
text of every handbook. Full-text over a library of worlds is a different
program with different storage; names and summaries are what an author
actually gropes for, and they fit in a file small enough to load in one read.

Matching is substring and token based rather than fuzzy. A misremembered name
will not be found, and that is a real limit, reported in the response rather
than papered over with edit distance that would make "Aurun" match "Auburn".
"""

from __future__ import annotations

import json
import os
import re
import time
import zipfile
import zlib
from typing import Any, Dict, Iterable, List, Mapping, Optional

SCHEMA_VERSION = 2

INDEX_FILENAME = "search_index.json"

#: How many records one world may contribute. A world with ten thousand
#: named cells would otherwise crowd out every other world in the library.
MAX_RECORDS_PER_WORLD = 4000

#: Longest snippet returned with a hit.
SNIPPET_CHARS = 220

MAX_RESULTS = 200

_TOKEN_RE = re.compile(r"[^a-z0-9]+")

#: Weight per record kind, so a realm outranks a passing mention.
KIND_WEIGHT = {
    "world": 5.0,
    "realm": 3.0,
    "settlement": 2.5,
    "region": 2.2,
    "era": 2.0,
    "lore": 1.8,
    "campaign": 1.6,
    "species": 1.6,
    "aquifer": 1.2,
    "constellation": 1.4,
    "note": 1.0,
}


def tokens(text: Any) -> List[str]:
    """Lowercase word tokens, with the empties dropped."""
    return [part for part in _TOKEN_RE.split(str(text or "").lower()) if part]


def _text(value: Any, limit: int = 400) -> str:
    return str(value or "").strip()[:limit]


def _record(world_id: str, world_name: str, kind: str, title: str,
            body: str = "", *, lat=None, lon=None,
            reference: str = "") -> Optional[Dict[str, Any]]:
    title = _text(title, 200)
    if not title:
        return None
    record = {
        "world_id": world_id,
        "world_name": world_name,
        "kind": kind,
        "title": title,
        "body": _text(body, 600),
        "reference": _text(reference, 120),
    }
    if lat is not None and lon is not None:
        try:
            record["latitude_deg"] = round(float(lat), 3)
            record["longitude_deg"] = round(float(lon), 3)
        except (TypeError, ValueError):
            pass
    return record


def _json(path: str, default):
    from .manifest import load_json
    try:
        return load_json(path)
    except (OSError, ValueError, TypeError):
        return default


def _rows(value: Any) -> Iterable[Mapping[str, Any]]:
    if isinstance(value, Mapping):
        value = value.values()
    if not isinstance(value, (list, tuple)):
        return ()
    return (row for row in value if isinstance(row, Mapping))


def build_world_records(world_dir: str, world_id: str,
                        world_name: str = "") -> List[Dict[str, Any]]:
    """Every named thing in one world, as searchable records.

    Reads only the small saved documents. A world missing any of them
    contributes whatever it does have rather than nothing at all.
    """
    from .manifest import load_world_brief
    summary = _json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    lore = _json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    manifest = _json(os.path.join(world_dir, "world.json"), {}) or {}
    # The display name lives in the manifest; the summary carries the
    # generated one, and an author who renamed a world means the new name.
    world_name = (world_name or _text(manifest.get("name"), 120)
                  or _text(lore.get("world_name"), 120) or world_id)
    records: List[Dict[str, Any]] = []
    # The same place is described by more than one saved document — a place
    # of power appears both in the lore overlay and in the summary — so the
    # first description of a given title-and-location wins and the rest are
    # dropped. Without this a search for it returns it twice.
    seen: set = set()

    def add(*args, **kwargs):
        record = _record(world_id, world_name, *args, **kwargs)
        if record is None or len(records) >= MAX_RECORDS_PER_WORLD:
            return
        marker = (record["title"].lower(),
                  record.get("latitude_deg"), record.get("longitude_deg"))
        if record["kind"] == "species":
            marker = ("species", record["reference"])
        elif str(record.get("reference") or "").startswith("lore:"):
            marker = ("lore", record["reference"])
        if marker in seen:
            return
        seen.add(marker)
        records.append(record)

    add("world", world_name,
        " ".join(filter(None, [
            _text(manifest.get("notes"), 400),
            _text(" ".join(manifest.get("tags") or []), 200),
            _text((load_world_brief(world_dir) or {}).get("thesis"), 400)])),
        reference="world")

    from .species_ranges import GROUP_LABELS, catalogue_rows
    for row in catalogue_rows(world_dir):
        body = " ".join((GROUP_LABELS[row["group"]], row["note"], *row.get("uses", ())))
        add("species", row["name"], body, reference=f"species:{row['id']}")

    # Every named place, joined once by the lore overlay rather than
    # re-derived from four saved files here.
    try:
        from .lore_map import build_lore_overlay
        overlay = build_lore_overlay(world_dir)
    except (OSError, ValueError, TypeError, EOFError, zipfile.BadZipFile, zlib.error):
        # A map file cut short: the world's written pages are still searched.
        overlay = {}
    # A settlement is the one kind whose whole description is the author's.
    # Indexing only what the simulation knows about it would mean an author
    # who wrote "the weir is failing" could search their own library for
    # "weir" and be told their world does not mention one.
    from .lore_override import SETTLEMENT_PROSE_LABELS
    from .settlement_faith import settlement_faiths
    faiths = settlement_faiths(lore)

    described: Dict[str, str] = {}
    for entry in _rows(lore.get("settlements")):
        name = str(entry.get("name") or "").strip().casefold()
        if not name:
            continue
        described[name] = " ".join(filter(None, [
            _text(entry.get(field), 300)
            for field, _ in SETTLEMENT_PROSE_LABELS]))

    for feature in _rows(overlay.get("features")):
        category = str(feature.get("category") or "")
        kind = ("settlement" if category in ("capitals", "settlements",
                                             "ports") else "place")
        name = str(feature.get("name") or "").strip()
        add(kind, feature.get("name"),
            " ".join(filter(None, [
                _text(feature.get("summary"), 400),
                _text(feature.get("kind"), 80),
                _text(feature.get("realm"), 80),
                _text(feature.get("culture"), 80),
                faiths.get(str(feature.get("id") or "").removeprefix("cities:"), "") if kind == "settlement" else "",
                described.pop(name.casefold(), "")])),
            lat=feature.get("lat"), lon=feature.get("lon"),
            reference=f"lore-map:{category}")

    # Author Underworld places the overlay does not carry (and the author's
    # own names for those it does; add() drops the duplicate): a world with
    # no edits file contributes none, so its records stay byte-identical.
    try:
        from . import underworld_edits
        if underworld_edits.active(world_dir):
            from .underworld import KIND_LABELS, TIERS, named_places, world_underworld
            under_records, _grids = world_underworld(world_dir, write_cache=False)
            tiers = {key: label for _value, key, label, _note in TIERS}
            for row in named_places(under_records):
                if not row.get("name") or row.get("lat") is None or row.get("lon") is None:
                    continue
                add("place", row["name"],
                    " ".join(filter(None, [
                        KIND_LABELS.get(str(row.get("kind") or ""), ""),
                        tiers.get(str(row.get("tier") or ""), ""),
                        "underworld", _text(row.get("reason"), 300)])),
                    lat=row["lat"], lon=row["lon"], reference=f"underworld:{row['id']}")
    except (OSError, ValueError, KeyError, TypeError, EOFError, zipfile.BadZipFile, zlib.error):
        pass

    # Anything written about a settlement the overlay does not carry still
    # belongs in the index: the author wrote it, so they will look for it.
    for entry in _rows(lore.get("settlements")):
        body = described.pop(
            str(entry.get("name") or "").strip().casefold(), "")
        if body:
            add("settlement", entry.get("name"), body,
                reference="settlement")

    for realm in _rows(lore.get("realms")):
        add("realm", realm.get("name"),
            " ".join(filter(None, [
                _text(realm.get("summary") or realm.get("character"), 500),
                _text(realm.get("government"), 120)])),
            reference="realm")
    for culture in _rows(lore.get("cultures")):
        add("realm", culture.get("name"),
            " ".join(filter(None, [
                _text(culture.get("philosophy"), 400),
                _text(culture.get("archetype"), 120),
                _text(culture.get("environment"), 120)])),
            reference="culture")
    for religion in _rows(lore.get("religions")):
        add("lore", religion.get("name"),
            " ".join(filter(None, [
                _text(religion.get("author_question"), 400),
                _text(religion.get("focus_suggestion"), 500),
                _text(" ".join(
                    str(row.get("value") or "")
                    for row in _rows(religion.get("measured_basis"))), 500),
                # Compatibility with authored and pre-policy worlds.
                _text(religion.get("summary") or religion.get("doctrine"), 500),
            ])),
            reference="religion")
    for hook in _rows(lore.get("story_hooks")):
        chain = " ".join(
            " ".join(filter(None, [str(step.get("label") or ""),
                                    str(step.get("detail") or "")]))
            for step in _rows(hook.get("causal_chain")))
        add("lore", hook.get("title"), " ".join(filter(None, [
            _text(hook.get("synopsis"), 500),
            _text(chain, 400),
            _text(hook.get("author_question"), 300),
        ])),
            reference="story-hook")
    for entry in _rows(lore.get("timeline")):
        add("era", entry.get("era") or entry.get("title"),
            _text(entry.get("summary") or entry.get("event"), 600),
            reference="lore-timeline")
        for event in _rows(entry.get("events")):
            evidence = " ".join(
                str(row.get("value") or "")
                for row in _rows(event.get("measured_evidence")))
            add("era", event.get("event") or event.get("title"),
                " ".join(filter(None, [
                    _text(event.get("cause"), 400),
                    _text(event.get("result"), 400),
                    _text(event.get("author_question"), 400),
                    _text(evidence, 500),
                    _text(event.get("canon_status"), 80),
                ])),
                reference="lore-timeline")

    # Named natural features from the world's own measurements.
    for key, kind in (("mountain_ranges", "region"), ("deserts", "region"),
                      ("water_bodies", "place"), ("landmasses", "region"),
                      ("places_of_power", "place"), ("built_islands", "place")):
        for feature in _rows(summary.get(key)):
            add(kind, feature.get("name"),
                " ".join(filter(None, [
                    _text(feature.get("why") or feature.get("summary"), 400),
                    _text(feature.get("kind"), 80)])),
                lat=feature.get("lat"), lon=feature.get("lon"),
                reference=key)

    physiography = _json(os.path.join(world_dir, "physiography.json"), {}) or {}
    regions = _rows(physiography.get("regions"))
    if os.path.isfile(os.path.join(world_dir, "own_regions.json")):
        # The natural regions as the author edited them, and their own
        # regions beside them (world/own_regions.py).
        from .own_regions import KIND_LABELS, effective_natural_regions, own_regions
        regions = effective_natural_regions(world_dir)
        for region in own_regions(world_dir):
            anchor = region.get("anchor") or region.get("centroid") or {}
            add("region", region.get("name"),
                " ".join(filter(None, [KIND_LABELS.get(region.get("kind"), "Region"),
                                       _text(region.get("notes"), 400)])),
                lat=anchor.get("latitude_deg"), lon=anchor.get("longitude_deg"),
                reference=f"own_regions:{region['id']}")
    for region in regions:
        centroid = region.get("centroid") or {}
        region_id = _text(region.get("id"), 100)
        add("region", region.get("name") or region.get("label"),
            " ".join(filter(None, [
                _text(region.get("label"), 200),
                _text(region.get("character"), 80),
                _text(region.get("landform"), 80),
            ])),
            lat=centroid.get("latitude_deg"),
            lon=centroid.get("longitude_deg"),
            reference=(f"physiography:{region_id}"
                       if region_id else "physiography"))

    domestication = _json(
        os.path.join(world_dir, "domestication.json"), {}) or {}
    crop_names = {
        str(crop.get("id")): str(crop.get("name") or crop.get("id"))
        for crop in _rows(domestication.get("crops")) if crop.get("id")
    }
    for index, centre in enumerate(_rows(domestication.get("centres"))):
        founders = [
            crop_names.get(str(crop_id), str(crop_id).replace("_", " "))
            for crop_id in (centre.get("founder_crops") or [])
        ]
        add("place", f"Agricultural cradle {index + 1}",
            "Founder crops: " + ", ".join(founders),
            lat=centre.get("latitude_deg"),
            lon=centre.get("longitude_deg"),
            reference="domestication")

    chronicle = _json(os.path.join(world_dir, "historical_map.json"), {}) or {}
    from .history_years import reader_eras
    for era in reader_eras(world_dir, _rows(chronicle.get("eras"))):
        add("era", era.get("title"), _text(era.get("summary"), 600),
            reference="chronicle")
        for event in _rows(era.get("events")):
            add("era", event.get("title"),
                _text(event.get("description"), 600), reference="chronicle")

    campaigns = _json(os.path.join(world_dir, "campaigns.json"), {}) or {}
    for campaign in _rows(campaigns.get("campaigns")):
        add("campaign", campaign.get("name"),
            _text(campaign.get("player_summary"), 600), reference="campaign")
        for track in _rows(campaign.get("tracks")):
            add("note", track.get("title"), _text(track.get("notes"), 400),
                reference="campaign-track")
        for region in _rows(campaign.get("regions")):
            add("note", region.get("title"), _text(region.get("notes"), 400),
                lat=region.get("lat"), lon=region.get("lon"),
                reference="campaign-region")

    aquifers = _json(os.path.join(world_dir, "aquifers.json"), {}) or {}
    for body in _rows(aquifers.get("aquifers")):
        if not body.get("supports_arid_settlement"):
            continue
        centroid = body.get("centroid") or {}
        add("aquifer", f"Aquifer {body.get('id')}",
            "Water under dry country; supports settlement.",
            lat=centroid.get("latitude_deg"),
            lon=centroid.get("longitude_deg"), reference="aquifers")

    # The constellations the author drew or wrote about, with their stories
    # and the names they gave them among the peoples: only the saved edits
    # (world/sky_constellations.py) are read, so a library search never
    # draws a world's sky. Every figure is in the world's own gazetteer.
    edits = _json(os.path.join(world_dir, "sky_constellations.json"), {}) or {}
    written = set()
    for figure in _rows(edits.get("figures")):
        if figure.get("deleted") or not figure.get("name"):
            continue
        lore = figure.get("lore") if isinstance(figure.get("lore"), Mapping) else {}
        names = [str(name) for name in (lore.get("names") or {}).values() if name]
        add("constellation", figure.get("name"),
            " ".join(filter(None, ["Constellation.", ", ".join(names), _text(lore.get("story"), 400)])),
            reference=f"sky:{figure.get('id')}")
        written.update({str(figure.get("id")), str(figure.get("name"))})
    # The generated figures nobody touched, and the names the peoples give
    # them, from the small index written when the world was built or opened
    # (world/sky_lore.py NAMES_INDEX), never by drawing the sky here.
    from .sky_lore import names_index
    for figure in names_index(world_dir):
        if str(figure.get("id")) in written or str(figure.get("name")) in written:
            continue
        said = [str(name) for name in figure.get("names") or [] if name]
        add("constellation", figure.get("name"),
            " ".join(filter(None, ["Constellation.", ", ".join(said)])),
            reference=f"sky:{figure.get('id')}")

    # Anything user extensions contributed when the world was built.
    for row in _rows((summary.get("extensions") or {}).get("dossier_lines")):
        add("note", _text(row.get("line"), 200),
            reference=f"extension:{row.get('extension')}")

    # Author lore entries (notes, imported pages, magic systems, pantheons, faction charts).
    try:
        from .lore_scope import catalog as lore_catalog, without_secrets
        from .lore_structured import search_terms as structured_search_terms
        for row in lore_catalog(world_dir, text=True).get("entries") or ():
            public_text = without_secrets(row.get("text") or "")
            body = " ".join(filter(None, [
                _text(row.get("category_label"), 80),
                _text(structured_search_terms(row.get("structured")), 400),
                _text(public_text, 600),
            ]))
            add("lore", row.get("title"), body, reference=str(row.get("id") or "lore"))
    except (OSError, ValueError, TypeError):
        pass

    for record in records:
        record["_tokens"] = sorted(set(tokens(record["title"]))
                                   | set(tokens(record["body"])))
    return records


def build_index(worlds_root: str, world_ids: Iterable[str] = None,
                names: Mapping[str, str] = None) -> Dict[str, Any]:
    """Build the whole library's search index."""
    names = names or {}
    if world_ids is None:
        try:
            world_ids = sorted(
                name for name in os.listdir(worlds_root)
                if not name.startswith(".")
                and os.path.isdir(os.path.join(worlds_root, name)))
        except OSError:
            world_ids = []

    from .manifest import load_manifest
    from .region_worlds import unchosen_host
    worlds = {}
    total = 0
    for world_id in world_ids:
        world_dir = os.path.join(worlds_root, world_id)
        if not os.path.isdir(world_dir):
            continue
        # A region world's host planet before its region is chosen is part
        # of that region world, not a world of its own.
        if unchosen_host(load_manifest(world_dir)):
            continue
        try:
            records = build_world_records(world_dir, world_id,
                                          names.get(world_id, ""))
        except (OSError, ValueError, KeyError, TypeError, EOFError, zipfile.BadZipFile, zlib.error):
            # A damaged world is not searched; the other worlds still are.
            records = []
        worlds[world_id] = records
        total += len(records)
    return {
        "schema_version": SCHEMA_VERSION,
        "built_at": int(time.time()),
        "world_count": len(worlds),
        "record_count": total,
        "worlds": worlds,
    }


def write_index(worlds_root: str, **kwargs) -> Dict[str, Any]:
    """Build the index and save it beside the library."""
    from .manifest import atomic_write_json
    index = build_index(worlds_root, **kwargs)
    atomic_write_json(os.path.join(worlds_root, INDEX_FILENAME), index)
    return index


def load_index(worlds_root: str) -> Dict[str, Any]:
    index = _json(os.path.join(worlds_root, INDEX_FILENAME), {})
    return index if isinstance(index, Mapping) and index.get("schema_version") == SCHEMA_VERSION else {}


def _snippet(body: str, terms: List[str]) -> str:
    """The part of the body a reader would want to see."""
    if not body:
        return ""
    lowered = body.lower()
    position = -1
    for term in terms:
        position = lowered.find(term)
        if position >= 0:
            break
    if position < 0:
        return body[:SNIPPET_CHARS]
    start = max(0, position - SNIPPET_CHARS // 3)
    piece = body[start:start + SNIPPET_CHARS]
    return ("..." if start else "") + piece


def search(index: Mapping[str, Any], query: str, *, limit: int = 40,
           world_id: str = "", kinds: Iterable[str] = None
           ) -> Dict[str, Any]:
    """Rank records in the library against a query.

    A record scores for every query term it carries. Whole-token matches
    count fully and prefix matches partly, so "Aur" finds "Aurun" but
    "Aurun" does not find "Auburn" — no edit distance, because a search that
    guesses is worse than one that admits it found nothing.
    """
    terms = tokens(query)
    limit = max(1, min(int(limit), MAX_RESULTS))
    kinds = set(kinds) if kinds else None
    if not terms:
        return {"query": str(query or ""), "terms": [], "results": [],
                "total": 0,
                "note": "Type something to search the library."}

    hits = []
    for candidate_id, records in (index.get("worlds") or {}).items():
        if world_id and candidate_id != world_id:
            continue
        for record in records or []:
            if kinds and record.get("kind") not in kinds:
                continue
            available = record.get("_tokens") or []
            score = 0.0
            matched = 0
            for term in terms:
                if term in available:
                    score += 3.0
                    matched += 1
                elif any(token.startswith(term) for token in available):
                    score += 1.4
                    matched += 1
            if not matched:
                continue
            # Every term present is worth much more than several copies of
            # one: an author searching two words means both.
            if matched == len(terms):
                score *= 1.8
            score *= KIND_WEIGHT.get(record.get("kind"), 1.0)
            hits.append((score, record))

    hits.sort(key=lambda pair: (-pair[0], pair[1]["world_name"],
                                pair[1]["title"]))
    results = []
    for score, record in hits[:limit]:
        row = {key: value for key, value in record.items()
               if key != "_tokens"}
        row["score"] = round(float(score), 3)
        row["snippet"] = _snippet(record.get("body", ""), terms)
        results.append(row)
    return {
        "query": str(query or ""),
        "terms": terms,
        "results": results,
        "total": len(hits),
        "searched_worlds": index.get("world_count", 0),
        "note": ("Names and summaries only, matched by whole word or prefix. "
                 "A misremembered spelling will not be found."),
    }
