"""
The Author's Lore Override Layer.

Generated lore is deterministic from the seed — that is what keeps map,
dossier and vault consistent. But an author must be able to rename a realm,
replace a ruler, append a timeline event or pin a private note WITHOUT losing
those edits when the world is re-simulated.

`lore_overrides.json` sits in the world folder next to `overrides.json`.
The forge generates fresh every run, then this layer is applied on top —
in generate.py, in override.py, and in the studio's fast re-apply path.

Renames are applied as a global text substitution over the whole lore payload,
so allies, rivals, trade-route endpoints, story hooks and Compendium wiki-links all
follow a rename automatically.
"""

import copy
import html
import json
import os
import re
import sys
import tempfile
import zipfile
from functools import lru_cache
from typing import Any, Callable, Dict, List, Optional, Tuple

from .lore_status import (FIELD_STATUS_KEY, ensure_lore_field_status,
                          field_status, mark_author_fields)
from .manifest import (
    UnreadableProjectFile, content_revision, preserve_unreadable_json,
    atomic_write_json, atomic_write_json_if_changed, load_json, read_json,
)
from .ui_text import Text
from .windows_safe import replace_file, replacing


EMPTY_OVERRIDES: Dict[str, Any] = {
    "renames": {      # {"realms": {id-or-name: new}, "cities": {...},
                      #  "cultures": {...}, "powers": {...},
                      #  "continents": {...}, "oceans": {...}, "world": "...",
                      #  "regions": {physiography id-or-name: new}}
    },
    "realms": {},     # {id-or-name: {field: value}} merged into the realm entry
    "cultures": {},   # {id-or-name: {field: value}} merged into the culture entry
    "religions": {},  # {name: {field: value}} merged into the religion entry
    "trade": {},      # {currency_system, resources, routes}
    "places_of_power": {},  # {id-or-name: {field: value}}
    "settlements": {},      # {feature-id-or-name: {field: value}} -- see below

    "presentation": {       # author-facing detail, never political-map data
        "political_detail": None,
    },
    "timeline": {"append": [], "eras": {}},
    "story_hooks": {"append": []},
    "notes": {},      # {slug: markdown} — the author's own articles
    # {slug: {"category": "faith", "scope": {"world": true} | {"entries":
    # [{"id": "realms:C1", "name": ...}]}}} — what each note is and what it
    # applies to (world/lore_scope.py). A note without one is a plain note.
    "note_meta": {},
    # {"pairs": {"<id>|<id>": stance}, "vassals": {vassal id: overlord id}}
    # — relations between realms (world/diplomacy.py), applied last.
    "diplomacy": {"pairs": {}, "vassals": {}},
    # {"size": "fewer"|"balanced"|"more", "edits": {province id: {name,
    # description}}} — the realms' provinces (world/provinces.py).
    "provinces": {"size": "balanced", "edits": {}},
    # {"edits": {id: {name, station, units, notes}}, "added": [...],
    # "removed": [ids]} — the realms' armies (world/regiments.py).
    "regiments": {"edits": {}, "added": [], "removed": []},
    # {"edits": {market id: {added, removed, famous_for, notes}}} — the
    # world's markets and their goods (world/markets.py).
    "markets": {"edits": {}},
    "lineages": {},
    # {realm id ("C3"): {strength, naval_reach, natural_borders}} — how a
    # generated nation claims ground when its peoples are next rebuilt
    # (world/nation_brief.powers_by_realm); only values off the default.
    "realm_powers": {},
    # {realm id ("C3"): {family, also?, share?}} -- the language a nation
    # speaks, and a second one in part of it, for the next rebuild of the
    # names (world/realm_tongues.py).
    "realm_tongues": {},
    # {"houses": {house id: arms}, "places": {town or province id: arms}}
    # -- the author's own arms for a noble house or a place, drawn instead
    # of the world's (world/heraldry.py house_arms, place_arms).
    "arms": {"houses": {}, "places": {}},
    # {"houses": {house id: {"file": path, "name": name}}, "places": {...}}
    # -- pictures the author imported for a house's or a place's arms
    # (world/arms_images.py), shown instead of the drawn ones. A realm's
    # imported arms and flag live on the realm itself ("arms_image",
    # "flag_image").
    "arms_images": {"houses": {}, "places": {}},
}


# Cities and towns are the one kind the forge never writes prose for. It
# measures them exhaustively -- where, why there, harbour, climate, soil,
# what the ground gives -- and then leaves the page blank on purpose, because
# a settlement is where an author's own story lives. So a settlement override
# is not a field merged into a generated entry the way a realm's motto is:
# it IS the entry, and `settlements` in the applied lore holds only the ones
# an author has actually written.
#
# Keys are the stable feature ids the map and the vault already use -- `C1`
# for a capital, `s3` for a secondary centre, `t42` for a town -- or the
# settlement's current name. The `cities:` prefix the name registry puts on
# its own ids is accepted and stripped, so a caller can pass either.
SETTLEMENT_FIELDS: tuple = (
    "summary",      # one line; what this place is, said quickly
    "known_for",    # what it is known for
    "who_runs_it",  # local power, which is rarely the realm's ruler
    "faith",        # empty inherits the realm's written faith
    "history",      # how it came to be, what happened here
    "trouble",      # what is wrong there now
    "sights",       # what a traveller would be shown
    "notes",        # anything else the author keeps about it
)

#: The same fields as they are said on a page, in reading order. The dossier
#: and the vault both render from this, so a settlement reads the same way
#: wherever an author meets it.
SETTLEMENT_PROSE_LABELS: tuple = (
    ("summary", "In a phrase"),
    ("known_for", "Known for"),
    ("who_runs_it", "Who runs it"),
    ("faith", "Faith"),
    ("history", "History"),
    ("trouble", "Trouble"),
    ("sights", "Worth seeing"),
    ("notes", "Notes"),
)

_SETTLEMENT_ORDER = {"C": 0, "s": 1, "t": 2}


def get_lore_overrides(world_dir: str) -> Dict[str, Any]:
    """Load canon edits with saved or default political hierarchy settings."""
    path = os.path.join(world_dir, "lore_overrides.json")
    # Absent means "no canon edits". Unreadable is refused rather than
    # defaulted: an empty override set that loads without complaint is
    # indistinguishable from erased edits, and the next save makes it so.
    data = {}
    if os.path.exists(path):
        try:
            data = load_json(path)
        except (OSError, ValueError) as exc:
            raise UnreadableProjectFile(path, str(exc)) from exc
    if not isinstance(data, dict):
        raise UnreadableProjectFile(path, "not a JSON object")
    from .divisions import settings_for
    merged = _merge_defaults(data)
    province_settings = merged.get("provinces")
    merged["provinces"] = {**(province_settings if isinstance(province_settings, dict) else {}),
                           **settings_for(world_dir, data.get("provinces"))}
    return merged


def lore_overrides_revision(world_dir: str) -> str:
    """The revision an editor read the overrides at. Many editors hold a
    copy of this one document; a save names the revision it was made from
    and the route refuses one made from an older copy."""
    return content_revision(os.path.join(world_dir, "lore_overrides.json"))


def save_lore_overrides(world_dir: str, data: Dict[str, Any]):
    """Persist the author's lore overrides next to the terrain overrides."""
    data = copy.deepcopy(data or {})
    path = os.path.join(world_dir, "lore_overrides.json")
    preserve_unreadable_json(path)
    if "dossier_pages" in data:
        from .dossier_edit import validate_pages
        validate_pages(data["dossier_pages"])
    settlements = data.get("settlements")
    for place_id in list(settlements) if isinstance(settlements, dict) else ():
        fields = settlements[place_id]
        if isinstance(fields, dict) and "town_roster" in fields:
            from .town_services import clean_roster
            fields["town_roster"] = clean_roster(fields["town_roster"])
        if not isinstance(fields, dict) or "target_area_km2" not in fields:
            continue
        value = fields["target_area_km2"]
        if value is None or value == "":
            del fields["target_area_km2"]
            if not fields:
                del settlements[place_id]
        elif type(value) not in (int, float) or not 0 < value <= sys.float_info.max:
            raise ValueError(Text("Enter an area greater than zero."))
    from .power_places import clean_position
    for fields in (data.get("places_of_power") or {}).values():
        if not isinstance(fields, dict):
            continue
        if "map_position" in fields:
            fields["map_position"] = clean_position(fields["map_position"])
    trade = data.get("trade")
    if isinstance(trade, dict) and "drawn_routes" in trade:
        from .trade_routes import clean_routes
        routes = clean_routes(trade.pop("drawn_routes"))
        if routes:
            trade["drawn_routes"] = routes
    from .markets import clean_currency, clean_town_specialties
    market_edits = data.get("markets")
    if isinstance(market_edits, dict) and "currency" in market_edits:
        market_edits["currency"] = clean_currency(market_edits["currency"])
    if isinstance(market_edits, dict) and "town_specialties" in market_edits:
        specialties = clean_town_specialties(market_edits["town_specialties"])
        summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
        known = set((summary.get("names") or {}).get("cities") or {})
        # A rebuild can retire a settlement: keep its already saved canon,
        # but reject a newly invented target when the settlement list is known.
        previous = read_json(path, {}) or {}
        retained = set((previous.get("markets") or {}).get("town_specialties") or {})
        if known and set(specialties) - known - retained:
            raise ValueError("Town specialty targets an unknown settlement")
        market_edits["town_specialties"] = specialties
    from . import flags, lineages
    from .names import installed_tongues
    from .tongues import specs_from_world_dir
    from .nations import clean_colour
    for realm in (data.get("realms") or {}).values():
        if isinstance(realm, dict):
            if "government" in realm:
                from .government import normalise as normalise_government
                realm["government"] = normalise_government(realm["government"])
            # Computed previews cannot be promoted as independent canon.
            realm.pop("government_design", None)
        if isinstance(realm, dict) and realm.get("flag") is not None:
            flags.clean_spec(realm["flag"])
        # An imported picture for the realm's arms or flag (world/arms_images.py):
        # only a record of a file kept in this world's pictures folder is saved.
        if isinstance(realm, dict):
            from . import arms_images
            for field, kind in (("arms_image", "arms"), ("flag_image", "flags")):
                if field not in realm:
                    continue
                if realm[field] is None:
                    realm.pop(field)
                else:
                    realm[field] = arms_images.clean_meta(realm[field], kind)
        # A realm's own colour (world/nations.py) is #rrggbb or nothing:
        # every realm picture reads it, so a typo is refused, not saved.
        if isinstance(realm, dict) and "colour" in realm:
            colour = clean_colour(realm["colour"])
            if colour is None:
                realm.pop("colour")
            else:
                realm["colour"] = colour
    if isinstance(data.get("arms"), dict):
        # A house's or a place's arms are drawn as they are saved: one that
        # cannot be drawn is refused here, not found broken on the page.
        from .heraldry import clean_spec as clean_arms
        for group in ("houses", "places"):
            bucket = data["arms"].get(group)
            if bucket is None:
                continue
            if not isinstance(bucket, dict):
                raise ValueError(f"arms.{group} must map ids to arms")
            data["arms"][group] = {str(key)[:120]: clean_arms(spec) for key, spec in bucket.items()
                                   if isinstance(spec, dict)}
    if isinstance(data.get("arms_images"), dict):
        # An imported picture for a house's or a place's arms is a saved
        # file record, held to the same folder as a realm's.
        from . import arms_images
        for group in ("houses", "places"):
            bucket = data["arms_images"].get(group)
            if bucket is None:
                continue
            if not isinstance(bucket, dict):
                raise ValueError(f"arms_images.{group} must map ids to imported pictures")
            data["arms_images"][group] = {
                str(key)[:120]: arms_images.clean_meta(meta, "arms")
                for key, meta in bucket.items() if isinstance(meta, dict)}
    if isinstance(data.get("realm_powers"), dict):
        # A generated nation's claim on ground: clamped, and kept only off
        # the default, as the roster keeps a roster nation's.
        from .nation_brief import powers_by_realm
        data["realm_powers"] = powers_by_realm(data)
    if isinstance(data.get("realm_tongues"), dict):
        # A nation's language: a family the world can name in, or nothing.
        from .names import family_order, installed_tongues
        from .realm_tongues import clean_all
        from .tongues import specs_from_world_dir
        with installed_tongues(specs_from_world_dir(world_dir)):
            data["realm_tongues"] = clean_all(data["realm_tongues"], set(family_order()))
    if data.get("lineages"):
        # Validate the proposed whole document against the immutable base,
        # so Undo can remove branches referenced by the currently applied lore.
        lore = read_json(os.path.join(world_dir, "world_lore.generated.json"), None)
        if lore is None:
            lore = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
        summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
        with installed_tongues(specs_from_world_dir(world_dir)):
            lineages.build(lore, summary.get("names"), data["lineages"], strict=True)
    atomic_write_json(path, _merge_defaults(data or {}))


def save_generated_lore(world_dir: str, lore: Dict[str, Any], *,
                        generated_names: Optional[Dict[str, Any]] = None,
                        names_used: Optional[Dict[str, Any]] = None) -> str:
    """Persist the immutable generated base used for every override reapply."""
    from .name_baseline import remove_before_rewrite, publish
    path = os.path.join(world_dir, "world_lore.generated.json")
    try:
        atomic_write_json(path, lore or {}, before_replace=lambda: remove_before_rewrite(world_dir))
        if generated_names is not None and names_used is not None:
            publish(world_dir, generated_names, names_used)
        else:
            remove_before_rewrite(world_dir)
    except BaseException:
        remove_before_rewrite(world_dir)
        raise
    return path


def save_generated_names(world_dir: str, names: Dict[str, Any]) -> str:
    """Persist the immutable generated labels behind stable author choices."""
    from .name_baseline import remove_before_rewrite
    path = os.path.join(world_dir, "world_names.generated.json")
    atomic_write_json(path, names or {}, before_replace=lambda: remove_before_rewrite(world_dir))
    return path


def load_generated_names(world_dir: str,
                         summary: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Load pristine labels, conservatively migrating an older saved world."""
    generated = read_json(
        os.path.join(world_dir, "world_names.generated.json"))
    if isinstance(generated, dict):
        return generated

    summary = summary or read_json(
        os.path.join(world_dir, "world_summary.json"), {}) or {}
    generated = copy.deepcopy(summary.get("names") or {})
    # Older summaries often retain the original generated form in their
    # embedded registry even after canonical choices changed. Recover those
    # values before freezing the migration snapshot.
    registry = summary.get("name_registry") or read_json(
        os.path.join(world_dir, "name_registry.json"), {}) or {}
    for record in registry.get("records") or []:
        bucket = str(record.get("type") or "")
        feature_id = str(record.get("feature_id") or "")
        original = record.get("generated")
        if (bucket and feature_id and original is not None
                and isinstance(generated.get(bucket), dict)):
            generated[bucket][feature_id] = original
    save_generated_names(world_dir, generated)
    return generated


def load_generated_lore(world_dir: str) -> Dict[str, Any]:
    """Load pristine generated lore, migrating a legacy world conservatively."""
    generated = read_json(os.path.join(world_dir, "world_lore.generated.json"))
    if isinstance(generated, dict):
        return generated

    # A legacy checkout has only the already-rendered lore.  Treat that as its
    # initial base once; subsequent saves are then idempotent.  We cannot infer
    # which prose was generated versus edited, so retaining all of it is safer.
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    legacy = summary.get("lore") if isinstance(summary, dict) else None
    if not isinstance(legacy, dict):
        legacy = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    if isinstance(legacy, dict):
        save_generated_lore(world_dir, legacy)
        return legacy
    return {}


def _merge_defaults(data: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(EMPTY_OVERRIDES)
    for key, value in (data or {}).items():
        if key in ("timeline", "story_hooks", "presentation") and isinstance(value, dict) \
                and isinstance(out[key], dict):
            for sub, subval in value.items():
                out[key][sub] = subval
        elif isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key].update(value)
        elif key == "dossier_pages" and isinstance(value, dict) and value:
            out[key] = copy.deepcopy(value)
        elif key in out:
            out[key] = value
    return out


def _settlement_id(key: Any) -> str:
    """The feature id a settlement override is filed under.

    The name registry calls a settlement `cities:C1`; the map, the vault and
    the city plans call it `C1`. Accept either so a caller never has to know
    which of the two it is holding.
    """
    text = str(key or "").strip()
    prefix = "cities:"
    return text[len(prefix):] if text.startswith(prefix) else text


def _settlement_sort_key(feature_id: str) -> tuple:
    """Capitals, then secondary centres, then towns, each in their own order.

    Ids are `C1`, `s3`, `t42`, so plain string order puts `t10` before `t9`
    and sorts every town above every capital. Neither is what a reader of the
    list expects.
    """
    match = re.fullmatch(r"([A-Za-z]+)(\d+)", feature_id or "")
    if not match:
        return (9, 0, feature_id or "")
    prefix, number = match.group(1), int(match.group(2))
    return (_SETTLEMENT_ORDER.get(prefix, 8), number, "")


def _authored_settlements(bucket: Any,
                          names: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The settlements an author has written something about, as lore entries.

    Only fields with text in them survive: clearing every box is how an
    author takes a description back, and an entry of empty strings would put
    a heading with nothing under it on the page and in the export.
    """
    city_names: Dict[str, str] = {}
    raw = (names or {}).get("cities")
    if isinstance(raw, dict):
        city_names = {str(k): str(v) for k, v in raw.items()}
    by_name = {name.casefold(): fid for fid, name in city_names.items()}

    out: List[Dict[str, Any]] = []
    for key, fields in (bucket or {}).items():
        if not isinstance(fields, dict):
            continue
        feature_id = _settlement_id(key)
        if feature_id not in city_names:
            feature_id = by_name.get(feature_id.casefold(), feature_id)
        written = {field: str(value) for field, value in fields.items()
                   if field in SETTLEMENT_FIELDS and str(value or "").strip()}
        if isinstance(fields.get("town_roster"), dict):
            written["town_roster"] = copy.deepcopy(fields["town_roster"])
        if not written:
            continue
        entry: Dict[str, Any] = {"id": feature_id,
                                 "name": city_names.get(feature_id, feature_id)}
        entry.update(written)
        mark_author_fields(entry, written)
        out.append(entry)
    out.sort(key=lambda entry: _settlement_sort_key(str(entry.get("id") or "")))
    return out


# ---------------------------------------------------------------------------
# Matching helpers: entries match on their id or their current name.
# ---------------------------------------------------------------------------

def _matches(entry: Dict[str, Any], key: Any) -> bool:
    key = str(key)
    return str(entry.get("id", "")) == key or str(entry.get("name", "")) == key


def _find(items: List[Dict[str, Any]], key: Any) -> Optional[Dict[str, Any]]:
    for it in items or []:
        if _matches(it, key):
            return it
    # Era names are long and punctuated; a substring match is friendlier than
    # demanding the exact string.
    if isinstance(key, str) and key.strip():
        low = key.strip().lower()
        for it in items or []:
            if low in str(it.get("name", "")).lower() or \
                    low in str(it.get("era", "")).lower():
                return it
    return None


def _index_of_realm(realms: List[Dict[str, Any]], key: str) -> Optional[int]:
    """Match a realm by id (realm_2), hearth key (C2) or current name."""
    for i, r in enumerate(realms):
        if _matches(r, key):
            return i
    m = re.fullmatch(r"C(\d+)", str(key))
    if m:
        idx = int(m.group(1)) - 1
        if 0 <= idx < len(realms):
            return idx
    return None


def _index_of_culture(cultures: List[Dict[str, Any]], key: str) -> Optional[int]:
    """Match a culture by stable lore id, hearth key, or current name."""
    for index, culture in enumerate(cultures):
        if _matches(culture, key):
            return index
    match = re.fullmatch(r"C(\d+)", str(key))
    if match:
        index = int(match.group(1)) - 1
        if 0 <= index < len(cultures):
            return index
    return None


def _canonical_renames(lore: Dict[str, Any], overrides: Dict[str, Any]) -> Dict[str, Any]:
    """The author's renames, each realm's under its id.

    A realm rename may be keyed by the realm's id, its hearth key or its
    name; it is resolved once against the pristine lore, before field merges
    or an earlier save's renames move the names it could match.
    """
    renames = copy.deepcopy(overrides.get("renames") or {})
    realms = lore.get("realms") or []
    resolved = {}
    for key, value in (renames.get("realms") or {}).items():
        index = _index_of_realm(realms, str(key))
        resolved[key if index is None else str(realms[index].get("id") or f"C{index + 1}")] = value
    renames["realms"] = resolved
    return renames


def _renamable(names: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """A copy of a name registry that :func:`_apply_renames` may change
    without changing ``names``: it sets a top-level name or one name in a
    bucket, so the buckets are copied and what they hold is shared. A deep
    copy also copied every name's etymology, nine tenths of the registry,
    three times a lore save."""
    if not isinstance(names, dict):
        return copy.deepcopy(names)
    return {key: dict(value) if isinstance(value, dict) else value
            for key, value in names.items()}


def _apply_renames(lore: Dict[str, Any], names: Optional[Dict[str, Any]],
                   renames: Dict[str, Any]) -> Dict[str, str]:
    """Collect every rename and update the separate name registry.

    Lore itself is deliberately left untouched here.  The whole pristine
    payload is rewritten once, simultaneously, after author fields and events
    have been merged.  Mutating a canonical field here and then replacing the
    old token globally turned ``Maunguta`` -> ``Maunguta QA QA`` because the
    inserted value still contained the old token.
    """
    subs: Dict[str, str] = {}
    realms = lore.get("realms", [])
    cultures = lore.get("cultures", [])
    powers = lore.get("places_of_power", [])
    religions = lore.get("religions", [])

    # --- world name ---
    if renames.get("world"):
        old, new = lore.get("world_name", ""), str(renames["world"])
        if old and new and old != new:
            subs[old] = new
            if names is not None:
                names["world"] = new

    # A city's rename reaches the realm lore only while it holds that seat.
    from .nations import capital_moves
    moves = capital_moves(names or {})
    capital_realms = {city: realm for realm, city in moves.items()}
    for key, new in (renames.get("cities") or {}).items():
        target = str(key)
        new_name = str(new)
        city_names = names.get("cities", {}) if names is not None else {}
        if isinstance(city_names, dict):
            if target not in city_names:
                target = next(
                    (feature_id for feature_id, current in city_names.items()
                     if str(current) == str(key)), target)
            if target in city_names:
                old = str(city_names[target])
                if old and new_name != old:
                    subs[old] = new_name
                    city_names[target] = new_name

        # Capital names are duplicated in generated realm lore. Include that
        # canonical value in the same substitution map; local settlements do
        # not have a realm object and are still valid stable-name targets.
        realm_key = capital_realms.get(target)
        if realm_key is None and target not in moves and str(key) not in moves:
            realm_key = target
        idx = _index_of_realm(realms, realm_key) if realm_key else None
        if idx is None and realm_key == target:
            idx = _index_of_realm(realms, str(key))
        if idx is not None:
            old = str(realms[idx].get("capital", ""))
            if old and new_name != old:
                subs[old] = new_name

    # --- realms ---
    for key, new in (renames.get("realms") or {}).items():
        idx = _index_of_realm(realms, str(key))
        if idx is None:
            continue
        r = realms[idx]
        old = r.get("name", "")
        if old and str(new) != old:
            subs[old] = str(new)
            if names is not None and isinstance(names.get("realms"), dict):
                rid = f"C{idx + 1}"
                if rid in names["realms"]:
                    names["realms"][rid] = str(new)

    # --- powers ---
    for key, new in (renames.get("powers") or {}).items():
        p = _find(powers, key)
        if p is None and str(key).startswith("P"):
            # "P1" -> poi_1
            p = _find(powers, "poi_" + str(key)[1:])
        if p is None:
            continue
        old = p.get("name", "")
        if old and str(new) != old:
            subs[old] = str(new)
            if names is not None and isinstance(names.get("powers"), dict):
                pid = f"P{powers.index(p) + 1}"
                if pid in names["powers"]:
                    names["powers"][pid] = str(new)

    # --- cultures ---
    for key, new in (renames.get("cultures") or {}).items():
        culture_index = _index_of_culture(cultures, key)
        if culture_index is None:
            continue
        c = cultures[culture_index]
        old = c.get("name", "")
        if old and str(new) != old:
            subs[old] = str(new)
            if names is not None and isinstance(names.get("cultures"), dict):
                culture_id = f"C{culture_index + 1}"
                if culture_id in names["cultures"]:
                    names["cultures"][culture_id] = str(new)
                demonym = re.sub(r"^the\s+", "", str(new), flags=re.I).strip()
                if demonym and isinstance(names.get("demonyms"), dict):
                    names["demonyms"][culture_id] = demonym
                if demonym and isinstance(names.get("peoples"), dict):
                    names["peoples"][culture_id] = f"the {demonym}"

    # --- religions ---
    for key, new in (renames.get("religions") or {}).items():
        rel = _find(religions, key)
        if rel is None:
            continue
        old = rel.get("name", "")
        if old and str(new) != old:
            subs[old] = str(new)

    if names is not None:
        tongues = names.get("tongues") or {}
        for key, label in (renames.get("tongues") or {}).items():
            if isinstance(tongues.get(key), dict) and isinstance(label, str) and label.strip():
                tongues[key] = {**tongues[key], "label": label.strip()}

    # --- geographic features live in the names dict --------------------
    if names is not None:
        for bucket in ("continents", "oceans", "waters", "ranges", "peaks", "rivers",
                       "rivers_far", "lakes", "deserts", "built"):
            source = bucket
            for key, new in (renames.get(bucket) or {}).items():
                src = names.get(source, {})
                if not isinstance(src, dict):
                    continue
                target = None
                if str(key) in src:
                    target = str(key)
                elif new is not None:
                    # match by current name
                    for k, v in src.items():
                        if v == str(key):
                            target = k
                            break
                if target is None:
                    continue
                old = src[target]
                if old and str(new) != old:
                    src[target] = str(new)
                    subs[old] = str(new)
        built = names.get("built") if isinstance(names.get("built"), dict) else {}
        for site in names.get("built_sites") or []:
            if isinstance(site, dict) and isinstance(built.get(site.get("id")), str):
                site["name"] = built[site["id"]]

    return subs


REGION_RENAME_BUCKET = "regions"
GENERATED_REGION_NAME = "generated_name"


def rename_regions(regions: List[Dict[str, Any]],
                   renames: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """Apply the author's natural-region renames in place.

    Natural regions (the hills, plains and ranges of the physiography
    report) are named by the forge, not by the lore, so they never passed
    through ``_apply_renames``. Keys match a region's stable id or its
    current name. A renamed region keeps the forge's name under
    ``generated_name`` so lifting the rename restores it; regions the author
    never touched are left exactly as generated.

    Returns the old -> new substitutions this pass made, for the derived
    text exports.
    """
    subs: Dict[str, str] = {}
    wanted = {str(key): str(value).strip()
              for key, value in (renames or {}).items()
              if value is not None and str(value).strip()}
    rows = [row for row in (regions or []) if isinstance(row, dict)]
    by_target: Dict[str, str] = {}
    for key, new in wanted.items():
        match = next((row for row in rows if str(row.get("id")) == key), None)
        if match is None:
            match = next(
                (row for row in rows
                 if key in (row.get("name"), row.get(GENERATED_REGION_NAME))),
                None)
        if match is not None:
            by_target[str(match.get("id"))] = new
    for row in rows:
        current = row.get("name")
        generated = row.get(GENERATED_REGION_NAME)
        new = by_target.get(str(row.get("id")))
        if new:
            base = generated if generated is not None else current
            if generated is None:
                row[GENERATED_REGION_NAME] = base
            row["name"] = new
            for old in (base, current):
                if old and str(old) != new:
                    subs[str(old)] = new
        elif generated is not None:
            row["name"] = generated
            del row[GENERATED_REGION_NAME]
            if current and str(current) != str(generated):
                subs[str(current)] = str(generated)
    return subs


def apply_region_renames(world_dir: str,
                         renames: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """Rename the saved physiography report's regions; write only on change."""
    path = os.path.join(world_dir, "physiography.json")
    if not os.path.isfile(path):
        return {}
    report = read_json(path, {}) or {}
    regions = report.get("regions")
    if not isinstance(regions, list):
        return {}
    before = [(row.get("name"), row.get(GENERATED_REGION_NAME))
              for row in regions if isinstance(row, dict)]
    subs = rename_regions(regions, renames)
    after = [(row.get("name"), row.get(GENERATED_REGION_NAME))
             for row in regions if isinstance(row, dict)]
    if before != after:
        atomic_write_json(path, report)
    return subs


def _replace_text(text: str, subs: Dict[str, str]) -> str:
    """Apply token-aware substitutions simultaneously and idempotently."""
    return _substitution(subs)(text)


def _substitution(subs: Dict[str, str]) -> Callable[[str], str]:
    """:func:`_replace_text` for these ``subs``, worked out once.

    A rename rewrites every string of the lore, a hundred thousand on a
    Sketch world, and almost none holds an old name; each was given the
    whole substitution again (its pairs, protections and pattern)."""
    pairs = tuple((str(old), str(new)) for old, new in subs.items()
                  if old and new and str(old) != str(new))
    return _compiled_substitution(pairs)


@lru_cache(maxsize=64)
def _compiled_substitution(items: Tuple[Tuple[str, str], ...]) -> Callable[[str], str]:
    pairs = dict(items)
    if not pairs:
        return lambda text: text
    # Protect already-final values that contain their former name.  This is
    # what makes a second save safe for expansions such as Aster -> Aster Bay.
    guarded = []
    for index, new in enumerate(sorted(set(pairs.values()), key=len, reverse=True)):
        if new in pairs:
            continue  # allow intentional swaps (A -> B and B -> A)
        if not any(old in new for old in pairs):
            continue
        guarded.append((f"\x00ATLAS_RENAME_{index}\x00", new))

    alternatives = sorted(pairs, key=len, reverse=True)
    # Invented names may include spaces, hyphens and apostrophes. Bound only
    # the first and final word character so possessives still follow a rename
    # while a name embedded inside a larger invented word does not.
    pattern = re.compile(
        r"(?<!\w)(?:" + "|".join(re.escape(old) for old in alternatives)
        + r")(?!\w)"
    )

    def replace(text: str) -> str:
        # Text no old name occurs in comes back as it was: protecting a
        # final value and putting it back again changes nothing.
        if not text or not pattern.search(text):
            return text
        protected: Dict[str, str] = {}
        for token, new in guarded:
            if new in text:
                text = text.replace(new, token)
                protected[token] = new
        text = pattern.sub(lambda match: pairs[match.group(0)], text)
        for token, new in protected.items():
            text = text.replace(token, new)
        return text
    return replace


def _rewrite_value(node: Any, subs: Dict[str, str]) -> Any:
    return _rewritten(node, _substitution(subs))


def _rewritten(node: Any, replace: Callable[[str], str]) -> Any:
    if isinstance(node, str):
        return replace(node)
    if isinstance(node, list):
        return [_rewritten(value, replace) for value in node]
    if isinstance(node, dict):
        return {key: _rewritten(value, replace) for key, value in node.items()}
    return node


def _rewrite_references(lore: Dict[str, Any], subs: Dict[str, str]):
    """Substitute every old name with its new one across the whole payload."""
    if not subs:
        return
    for key in list(lore.keys()):
        if key in ("author_notes", "author_note_meta"):
            continue
        lore[key] = _rewrite_value(lore[key], subs)


def _atomic_write_text(path: str, text: str) -> None:
    # A temporary name of its own: a fixed "<name>.tmp" collided between two
    # writers and stayed behind when a replace failed.
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=os.path.dirname(os.path.abspath(path)))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        replace_file(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _rewrite_literal_route_text(text: str, subs: Dict[str, str], labels: List[str]) -> str:
    """Shield complete literal authored route labels while place prose follows names."""
    if not labels:
        return _replace_text(text, subs)
    alternatives = sorted(set(filter(None, labels)), key=len, reverse=True)
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(label) for label in alternatives) + r")(?!\w)")
    protected = {}

    def protect(match):
        token = f"\x00ATLAS_LITERAL_ROUTE_{len(protected)}\x00"
        protected[token] = match.group(0)
        return token

    rewritten = _replace_text(pattern.sub(protect, text), subs)
    for token, value in protected.items():
        rewritten = rewritten.replace(token, value)
    return rewritten


#: The exports a rename rewrites, relative to the world's folder.
_DERIVED_EXPORTS = ("transport_source.json", "world_features.geojson", "WORLDBOOK.md",
                    os.path.join("vectors", "world_map.svg"), "vectors_bundle.zip")
#: Per world, the last rewrite of its exports that changed none of them:
#: its substitutions and names and the files' stamps (``_exports_key``).
_EXPORTS_CURRENT: Dict[str, str] = {}


def _exports_key(world_dir: str, subs: Dict[str, str], names: Optional[Dict[str, Any]]) -> Optional[str]:
    import hashlib
    import pickle
    from .freshness import stat_stamp
    try:
        return hashlib.blake2b(pickle.dumps((
            tuple(subs.items()), (names or {}).get("cities") if names is not None else None,
            [stat_stamp(os.path.join(world_dir, name)) for name in _DERIVED_EXPORTS]),
            protocol=5), digest_size=24).hexdigest()
    except (pickle.PicklingError, TypeError, AttributeError):
        return None


def _rewrite_derived_exports(world_dir: str, subs: Dict[str, str],
                             names: Optional[Dict[str, Any]] = None) -> None:
    """Keep text/vector exports consistent after a fast lore-only rename.

    Once a rename's exports are rewritten, every later save hands the same
    substitutions over and they change nothing; reading, rewriting and
    comparing the features and the map was a tenth of each such save. A
    rewrite that changed no file is remembered with the files' stamps, and
    the same substitutions and names over the same files are not worked
    through again.
    """
    if not subs:
        return
    root = os.path.abspath(world_dir)
    before = _exports_key(root, subs, names)
    if before is not None and _EXPORTS_CURRENT.get(root) == before:
        return
    _rewrite_exports(world_dir, subs, names)
    if before is not None and _exports_key(root, subs, names) == before:
        _EXPORTS_CURRENT[root] = before
    else:
        _EXPORTS_CURRENT.pop(root, None)


def _rewrite_exports(world_dir: str, subs: Dict[str, str], names: Optional[Dict[str, Any]]) -> None:
    from .transport_facts import (is_transport_feature, resolve_transport_source, transport_records,
                                   validate_transport_source)
    # Validate and calculate every native label before touching ANY export.
    # Corrupt source evidence is a refusal, not permission to rewrite prose.
    native_names, literal_names = {}, []
    canonical_city_labels = []
    transport_path = os.path.join(world_dir, "transport_source.json")
    source = None
    held_transport_names = None
    if os.path.isfile(transport_path):
        from types import SimpleNamespace
        saved = load_json(transport_path)
        source = resolve_transport_source(world_dir, saved)
        held_transport_names = saved.get("names")
        if names is not None and isinstance(names.get("cities"), dict):
            # An unrelated world/realm rename must not rename a city merely
            # because its literal label contains the former world/realm name.
            canonical_city_labels = [label for key, label in names["cities"].items()
                                     if label == source["names"]["cities"].get(key)
                                     and _replace_text(label, subs) != label
                                     and not any(label in old for old in subs)]
            # This is a label edit. The saved network owns its membership,
            # including endpoints omitted from a partial naming registry.
            source["names"] = {"cities": {
                key: names["cities"].get(key, old) for key, old in source["names"]["cities"].items()
            }}
            validate_transport_source(source)
        from .transport_facts import saved_grid
        records = transport_records(SimpleNamespace(**source["settlement"]), source["names"],
                                    grid=saved_grid(source))
        native_names = {row["id"]: row["name"] for row in records}
        literal_names = [row["name"] for row in records if row["edit_id"]]

    geojson_path = os.path.join(world_dir, "world_features.geojson")
    rewritten = None
    if os.path.isfile(geojson_path):
        geojson = read_json(geojson_path, {}) or {}
        rewritten = _rewrite_value(geojson, subs)
        city_names = (names or {}).get("cities") or {}
        for original, updated in zip(geojson.get("features") or [], rewritten.get("features") or []):
            properties = original.get("properties") or {}
            for key in ("id", "edit_id", "type", "source", "source_fingerprint", "provenance"):
                if key in properties:
                    updated["properties"][key] = copy.deepcopy(properties[key])
            # Settlement labels share the route endpoints' canonical registry.
            if (properties.get("id") in city_names
                    and (original.get("geometry") or {}).get("type") == "Point"):
                updated["properties"]["name"] = city_names[properties["id"]]
            if not is_transport_feature(original):
                continue
            properties = original.get("properties") or {}
            # Transport coordinates, stable identities and source facts are
            # not display-name references. Only the label follows final names.
            updated["geometry"] = copy.deepcopy(original["geometry"])
            updated["properties"] = copy.deepcopy(properties)
            feature_id = properties.get("id")
            if feature_id in native_names:
                updated["properties"]["name"] = native_names[feature_id]
            elif properties.get("source") == "author" and properties.get("edit_id"):
                literal_names.append(properties.get("name"))
            elif isinstance(properties.get("name"), str):
                # No native source survived: keep the old generated rename
                # behavior without changing geometry or machine metadata.
                updated["properties"]["name"] = _replace_text(properties["name"], subs)

    # A file is written only when its words changed. A save that renames
    # nothing new used to rewrite all of them, and the new file stamps then
    # made every reader keyed by them (the deposits, world/goods.py) read the
    # world afresh on each lore save.
    book_path = os.path.join(world_dir, "WORLDBOOK.md")
    if os.path.isfile(book_path):
        with open(book_path, "r", encoding="utf-8") as handle:
            book = handle.read()
        updated_book = _rewrite_literal_route_text(book, subs, literal_names + canonical_city_labels)
        if updated_book != book:
            _atomic_write_text(book_path, updated_book)
    if source is not None and source.get("names") != held_transport_names:
        atomic_write_json(transport_path, source)
    vectors_changed = False
    if rewritten is not None and rewritten != geojson:
        atomic_write_json(geojson_path, rewritten)
        vectors_changed = True

    svg_path = os.path.join(world_dir, "vectors", "world_map.svg")
    if os.path.isfile(svg_path):
        with open(svg_path, "r", encoding="utf-8") as handle:
            source = handle.read()
        escaped = {old: html.escape(new) for old, new in subs.items()}
        updated_svg = _rewrite_literal_route_text(
            source, escaped, [html.escape(label) for label in
                              literal_names + canonical_city_labels if label])
        if updated_svg != source:
            _atomic_write_text(svg_path, updated_svg)
            vectors_changed = True

    # The downloadable bundle must reflect the updated loose exports too.
    bundle_path = os.path.join(world_dir, "vectors_bundle.zip")
    if (os.path.isfile(svg_path) and os.path.isfile(geojson_path)
            and (vectors_changed or not os.path.isfile(bundle_path))):
        with replacing(bundle_path) as tmp:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.write(svg_path, os.path.basename(svg_path))
                archive.write(geojson_path, os.path.basename(geojson_path))


def power_sheet_for(source, overrides):
    if any(isinstance(fields, dict) and "map_position" in fields
           for fields in (overrides.get("places_of_power") or {}).values()):
        from .planar_grid import sheet_of
        return sheet_of(source)
    return None


def apply_lore_overrides(lore: Dict[str, Any], overrides: Optional[Dict[str, Any]],
                         names: Optional[Dict[str, Any]] = None,
                         rename_source_names: Optional[Dict[str, Any]] = None,
                         regiment_context: Optional[Dict[str, Any]] = None,
                         copy_lore: bool = True,
                         power_sheet=None,
                         ) -> Dict[str, Any]:
    """Return a copy of the lore with the author's overrides applied.

    ``copy_lore=False`` applies them to ``lore`` itself, for a caller that
    owns it and reads it no further (a save, whose copy of 4 MB of lore and
    markets cost a tenth of the save)."""
    out = ensure_lore_field_status(copy.deepcopy(lore or {}) if copy_lore else (lore if lore is not None else {}))
    ov = _merge_defaults(overrides or {})
    renames = _canonical_renames(out, ov)
    from .government import apply_design
    from .lore import government_implied_by_name
    for realm in out.get("realms") or []:
        if isinstance(realm, dict) and realm.get("government") is not None:
            previous = realm.get("government_design")
            previous = previous if isinstance(previous, dict) else {}
            provenance = previous.get("provenance")
            provenance = provenance if isinstance(provenance, dict) else {}
            source = provenance.get("source")
            source = source if source in ("author_roster", "author_lore_override") else "author_lore_override"
            apply_design(realm, realm["government"],
                         roster_realm_id=provenance.get("roster_realm_id"),
                         source=source,
                         named_government=government_implied_by_name(realm.get("name", "")))

    # Culture display names are author locks just like accepted map names. Keep
    # their stable IDs before substitutions change the display strings, so a
    # later collision can move a generated name but never the author's choice.
    locked_culture_ids = set()
    locked_culture_targets = {}
    for key, fields in (ov.get("cultures") or {}).items():
        if not isinstance(fields, dict) or "name" not in fields:
            continue
        culture = _find(out.get("cultures", []), key)
        if culture is not None and culture.get("id"):
            locked_culture_ids.add(str(culture["id"]))
    for key in (renames.get("cultures") or {}):
        rows = out.get("cultures", [])
        index = _index_of_culture(rows, key)
        culture = rows[index] if index is not None else None
        if culture is not None and culture.get("id"):
            locked_culture_ids.add(str(culture["id"]))
            locked_culture_targets[str(key)] = str(culture["id"])

    from .nations import capital_moves
    moves = capital_moves(names or {})
    # --- field merges FIRST, matched against the generated names -------
    for key, fields in (ov.get("realms") or {}).items():
        r = _find(out.get("realms", []), key)
        if r is None and re.fullmatch(r"C\d+", str(key)):
            idx = _index_of_realm(out.get("realms", []), str(key))
            r = out["realms"][idx] if idx is not None else None
        if r is not None and isinstance(fields, dict):
            if "government" in fields:
                apply_design(r, fields["government"],
                             source="author_lore_override",
                             named_government=government_implied_by_name(r.get("name", "")))
            for field, value in fields.items():
                if field in (FIELD_STATUS_KEY, "government", "government_design"):
                    continue
                if field == "capital" and moves:
                    from .nations import realm_value_of
                    owner = realm_value_of(r.get("id"), out)
                    if owner is not None and f"C{owner + 1}" in moves:
                        continue
                if field == "name":
                    continue  # a realm is renamed under renames, so its prose and map follow
                if field == "ruler" and isinstance(value, dict) \
                        and isinstance(r.get("ruler"), dict):
                    for ruler_field, ruler_value in value.items():
                        if ruler_field == FIELD_STATUS_KEY:
                            continue
                        r["ruler"][ruler_field] = ruler_value
                        mark_author_fields(r["ruler"], [ruler_field])
                elif field in ("allies", "rivals", "disputes") and isinstance(value, list):
                    r[field] = value
                    mark_author_fields(r, [field])
                else:
                    r[field] = value
                    mark_author_fields(r, [field])
    for key, fields in (ov.get("cultures") or {}).items():
        c = _find(out.get("cultures", []), key)
        if c is not None and isinstance(fields, dict):
            for field, value in fields.items():
                if field == FIELD_STATUS_KEY:
                    continue
                c[field] = value
                mark_author_fields(c, [field])
    for key, fields in (ov.get("religions") or {}).items():
        rel = _find(out.get("religions", []), key)
        if rel is not None and isinstance(fields, dict):
            for field, value in fields.items():
                if field == FIELD_STATUS_KEY:
                    continue
                rel[field] = value
                mark_author_fields(rel, [field])
    trade_fields = ov.get("trade") or {}
    trade = out.setdefault("trade", {})
    if isinstance(trade_fields, dict):
        for field, value in trade_fields.items():
            if field == FIELD_STATUS_KEY:
                continue
            trade[field] = value
            mark_author_fields(trade, [field])
    for key, fields in (ov.get("places_of_power") or {}).items():
        place = _find(out.get("places_of_power", []), key)
        if place is None and str(key).startswith("P"):
            place = _find(out.get("places_of_power", []),
                          "poi_" + str(key)[1:])
        if place is None or not isinstance(fields, dict):
            continue
        for field, value in fields.items():
            if field == FIELD_STATUS_KEY:
                continue
            if field == "map_position":
                from .power_places import apply_position
                apply_position(place, value, power_sheet)
            elif field == "system" and isinstance(value, dict) \
                    and isinstance(place.get("system"), dict):
                for system_field, system_value in value.items():
                    if system_field == FIELD_STATUS_KEY:
                        continue
                    place["system"][system_field] = system_value
                    mark_author_fields(place["system"], [system_field])
            else:
                place[field] = value
                mark_author_fields(place, [field])

    # --- settlements ----------------------------------------------------
    # Written whole rather than merged, because there is no generated entry
    # to merge into. An empty bucket removes the key entirely so nothing
    # downstream has to tell "no descriptions" from "an empty list".
    settlements = _authored_settlements(ov.get("settlements"), names)
    if settlements:
        out["settlements"] = settlements
    else:
        out.pop("settlements", None)

    political_detail = (ov.get("presentation") or {}).get("political_detail")
    if political_detail in ("promoted_only", "all_realms"):
        out["presentation"] = {
            "political_detail": political_detail,
            "source": "author",
        }

    # Renames are authored fields too. Mark their stable targets before the
    # global substitution rewrites the display strings and cross-references.
    if renames.get("world"):
        mark_author_fields(out, ["world_name"])
    for key in (renames.get("realms") or {}):
        index = _index_of_realm(out.get("realms", []), str(key))
        if index is not None:
            mark_author_fields(out["realms"][index], ["name"])
    capital_realms = {city: realm for realm, city in moves.items()}
    for key in (renames.get("cities") or {}):
        realm_key = capital_realms.get(str(key), str(key) if str(key) not in moves else None)
        index = _index_of_realm(out.get("realms", []), realm_key) if realm_key else None
        if index is not None:
            mark_author_fields(out["realms"][index], ["capital"])
    for key in (renames.get("cultures") or {}):
        index = _index_of_culture(out.get("cultures", []), str(key))
        if index is not None:
            mark_author_fields(out["cultures"][index], ["name", "demonym"])
    for key in (renames.get("religions") or {}):
        religion = _find(out.get("religions", []), key)
        if religion is not None:
            mark_author_fields(religion, ["name"])
    for key in (renames.get("powers") or {}):
        place = _find(out.get("places_of_power", []), key)
        if place is None and str(key).startswith("P"):
            place = _find(out.get("places_of_power", []),
                          "poi_" + str(key)[1:])
        if place is not None:
            mark_author_fields(place, ["name"])

    # Reapply paths can supply the immutable generated registry as the source
    # of old geographic labels while still updating the current canonical
    # registry. Without that split, the second save sees only the already-new
    # local town/river name and cannot rewrite pristine generated prose.
    substitution_names = (rename_source_names
                          if rename_source_names is not None else names)
    subs = _apply_renames(out, substitution_names, renames)
    if names is not None and substitution_names is not names:
        _apply_renames(out, names, renames)  # reads the lore, renames ``names``

    # --- timeline ------------------------------------------------------
    timeline = out.setdefault("timeline", [])
    eras = (ov.get("timeline") or {}).get("eras") or {}
    for era_key, edit in eras.items():
        if not isinstance(edit, dict):
            continue
        era = _find(timeline, era_key)
        if era is None:
            era = {"era": str(era_key), "summary": "", "events": []}
            timeline.append(era)
        if "summary" in edit:
            era["summary"] = edit["summary"]
            mark_author_fields(era, ["summary"])
        if "events" in edit:
            era["events"] = list(edit["events"])
            mark_author_fields(era, ["events"])
    for item in (ov.get("timeline") or {}).get("append") or []:
        if not isinstance(item, dict):
            continue
        if item.get("era") and not item.get("year") and not item.get("event"):
            continue
        era_key = item.get("era")
        era = _find(timeline, era_key) if era_key else None
        if era is None and era_key:
            era = {"era": str(era_key), "summary": "Author timeline extension.",
                   "events": []}
            timeline.append(era)
        target_era = era or (timeline[-1] if timeline else None)
        if target_era is None:
            target_era = {"era": "Author history", "summary": "Author timeline extension.",
                          "events": []}
            timeline.append(target_era)
        event = {
                "id": item.get(
                    "id", f"author_event_{len(target_era.get('events', [])) + 1}"),
                "year": item.get("year", "—"),
                "event": item.get("event", ""),
                "participants": list(item.get("participants") or []),
                "location": item.get("location", "Unresolved by author"),
                "cause": item.get("cause", "Author-authored event"),
                "result": item.get("result", "Unresolved by author"),
                "persistent_consequence": item.get(
                    "persistent_consequence", "Unresolved by author"),
                "author_question": item.get("author_question"),
                "measured_evidence": list(item.get("measured_evidence") or []),
                "canon_status": "author_canon",
        }
        mark_author_fields(event, [
            "year", "event", "participants", "location", "cause", "result",
            "persistent_consequence", "author_question", "measured_evidence",
            "canon_status",
        ])
        target_era.setdefault("events", []).append(event)
        mark_author_fields(target_era, ["events"])

    # --- story hooks ---------------------------------------------------
    hooks = out.setdefault("story_hooks", [])
    for h in (ov.get("story_hooks") or {}).get("append") or []:
        if isinstance(h, dict) and h.get("title"):
            hook = copy.deepcopy(h)
            mark_author_fields(hook, [
                field for field in (
                    "title", "category", "synopsis", "factions_involved",
                    "key_location", "causal_chain", "author_question",
                    "canon_status",
                ) if field in hook
            ])
            hooks.append(hook)

    # --- author notes ---------------------------------------------------
    if ov.get("notes"):
        out["author_notes"] = dict(ov["notes"])
        # Only the notes that exist, and only when one is filed somewhere, so
        # a world whose notes are plain notes is written exactly as before.
        from .lore_scope import clean_note_meta
        meta = {slug: row for slug, row in clean_note_meta(ov.get("note_meta")).items()
                if slug in out["author_notes"]}
        if meta:
            out["author_note_meta"] = meta

    # --- follow every rename through cross-references ------------------
    # Choice IDs and provenance are data, not realm-name references. Preserve
    # them while letting the author's origin prose follow place references.
    designs = {index: (copy.deepcopy(realm["government"]),
                       copy.deepcopy(realm.get("government_design") or {}))
               for index, realm in enumerate(out.get("realms") or [])
               if isinstance(realm, dict) and realm.get("government") is not None}
    route_fields = {index: {key: copy.deepcopy(route[key]) for key in
                          ("id", "endpoint_ids", "kind", "evidence", "field_status") if key in route}
                    for index, route in enumerate((out.get("trade") or {}).get("routes") or [])
                    if isinstance(route, dict)}
    literal_route_names = {index: copy.deepcopy(route["name"])
                           for index, route in enumerate((out.get("trade") or {}).get("routes") or [])
                           if isinstance(route, dict) and "name" in route
                           and field_status(route, "name") == "author"}
    realm_fields = {index: {key: copy.deepcopy(realm[key]) for key in
                          ("id", "provenance", "field_status") if key in realm}
                    for index, realm in enumerate(out.get("realms") or [])}
    border_fields = {index: [{key: copy.deepcopy(value) for key, value in border.items() if key != "name"}
                            for border in realm.get("border_evidence") or []]
                     for index, realm in enumerate(out.get("realms") or [])}
    _rewrite_references(out, subs)
    for index, fields in route_fields.items():
        out["trade"]["routes"][index].update(fields)
    for index, name in literal_route_names.items():
        out["trade"]["routes"][index]["name"] = name
    # Measured endpoint labels follow stable city identities, not arbitrary
    # prose substitutions. In particular, renaming Sacria must not rename a
    # distinct city called Sacria's Watch. Legacy descriptions and whole
    # author-owned route lists keep their established text-edit behavior.
    trade = out.get("trade") or {}
    cities = (names or {}).get("cities") or {}
    if trade.get("transport_evidence_version") == 1 and field_status(trade, "routes") != "author":
        from .transport_facts import connection_name
        for route in trade.get("routes") or []:
            pair = route.get("endpoint_ids") or []
            kind = route.get("kind")
            if (len(pair) != 2 or not all(key in cities for key in pair)
                    or kind not in ("road", "sea_lane", "railway")
                    or (route.get("evidence") or {}).get("version") != 1):
                continue
            route["origin"], route["destination"] = (cities[key] for key in pair)
            if field_status(route, "name") != "author":
                route["name"] = connection_name(kind, pair, cities, drawn=bool(route["evidence"].get("edit_id")))
    for index, fields in realm_fields.items():
        out["realms"][index].update(fields)
        for border, saved in zip(out["realms"][index].get("border_evidence") or [], border_fields[index]):
            border.update(saved)
    for index, realm in enumerate(out.get("realms") or []):
        if index not in designs:
            continue
        realm["government"], previous = designs[index]
        realm["government"]["origin_story"] = _replace_text(
            realm["government"].get("origin_story", ""), subs)
        previous = previous if isinstance(previous, dict) else {}
        provenance = previous.get("provenance")
        provenance = provenance if isinstance(provenance, dict) else {}
        scratch = copy.deepcopy(realm)
        apply_design(scratch, realm["government"],
                     roster_realm_id=provenance.get("roster_realm_id"),
                     source=provenance.get("source", "author_lore_override"),
                     named_government=government_implied_by_name(realm.get("name", "")))
        realm["government_design"] = scratch["government_design"]

    # A culture-page lock carries its demonym with it. The global substitution
    # updates prose and wiki references; this updates the separate structured
    # field used by search, exports, and later rebuilds.
    for key, new in (renames.get("cultures") or {}).items():
        rows = out.get("cultures", [])
        index = _index_of_culture(
            rows, locked_culture_targets.get(str(key), str(key)))
        if index is None:
            continue
        demonym = re.sub(r"^the\s+", "", str(new), flags=re.I).strip()
        if demonym:
            rows[index]["demonym"] = demonym

    from .naming import reconcile_culture_names
    culture_result = reconcile_culture_names(
        out.get("cultures", []), locked_culture_ids)
    if culture_result["adjustments"]:
        by_id = {culture.get("id"): culture.get("name")
                 for culture in out.get("cultures", [])}
        for realm in out.get("realms", []):
            if realm.get("culture_id") in by_id:
                realm["culture_name"] = by_id[realm["culture_id"]]
        out["culture_name_adjustments"] = culture_result["adjustments"]
    else:
        out.pop("culture_name_adjustments", None)
    if culture_result["conflicts"]:
        out["culture_name_conflicts"] = culture_result["conflicts"]
    else:
        out.pop("culture_name_conflicts", None)

    # Provinces take their seats' final names, or the author's own, and the
    # armies their stations' and the author's changes.
    from .provinces import apply as apply_provinces
    from .regiments import apply as apply_regiments
    apply_provinces(out, ov.get("provinces"), names)
    if regiment_context is not None:
        from .regiments import regenerate
        regenerate(out, regiment_context, names, overrides=ov.get('regiments'))
    apply_regiments(out, ov.get("regiments"), names)
    # Markets reckon their prices once every market holds the author's goods.
    from .markets import apply as apply_markets
    apply_markets(out, ov.get("markets"), names)

    # Relations between realms go last, once every name is final: the table
    # rewrites each realm's allies and rivals from the stances.
    from .diplomacy import apply as apply_diplomacy
    apply_diplomacy(out, ov.get("diplomacy"))
    from .lineages import apply as apply_lineages
    apply_lineages(out, ov.get("lineages"), names, renames.get("religions"))
    return ensure_lore_field_status(out)


def _planet_radius_km(world_dir: str) -> float:
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    try:
        return float(config.get("radius_km") or 6100.0)
    except (TypeError, ValueError):
        return 6100.0


def _plan_ink(names: Dict[str, Any], lore: Dict[str, Any], hearths: int) -> Tuple[Any, ...]:
    """What the city plans ink (world/city_plans.city_sites): each realm's
    name, capital, government and people, and the names of the capitals and
    seats the plans are drawn for and of their realms and peoples, given
    how many ``hearths`` (cradles) the summary holds. A town without a plan,
    a river or a sea renamed leaves every sheet as it was."""
    from .nations import settlement_roles
    moved = settlement_roles(names or {})
    def planned(bucket: str) -> Dict[str, Any]:
        return {key: value for key, value in ((names or {}).get(bucket) or {}).items()
                if str(key)[:1] in ("C", "s") or (bucket == "cities" and key in moved)}
    cities = planned("cities")
    seats = {str(value) for key, value in cities.items() if str(key).startswith("s") or key in moved}
    realms = []
    for index, realm in enumerate(lore.get("realms") or [], 1):
        if not isinstance(realm, dict):
            realms.append(None)
            continue
        # A plan reads a realm's capital only to name a hearth that has no
        # name of its own, or to tell whether a seat is the realm's capital:
        # a capital in a town without a plan is renamed on no sheet.
        capital = realm.get("capital")
        if (index > hearths or cities.get(f"C{index}")) and not (capital and str(capital) in seats):
            capital = None
        realms.append((realm.get("name"), capital, realm.get("government_type"), realm.get("culture_name")))
    return realms, cities, planned("realms"), planned("cultures")


def _write_summary(world_dir: str, summary: Dict[str, Any]) -> None:
    """Write the world summary if it changed, and tell the ground reading
    what it now holds, so the next save's markets need not parse it."""
    from .goods import summary_written
    from .obsidian_kit import document_written
    path = os.path.join(world_dir, "world_summary.json")
    atomic_write_json_if_changed(path, summary)
    summary_written(world_dir, summary)
    document_written(path, summary)


def _restore_removed_names(names, pristine, lore, previous, current):
    """Undo a Compendium rename in the parallel registry read by the Gazetteer.

    Replaying the remaining overrides on the current registry cannot undo
    a removed key. Resolve both documents against the same immutable inputs
    (including aliases), and release only labels still owned by the old edit.
    Independent name choices and names added since generation must survive.
    """
    if not previous or previous.get("renames") == current.get("renames"):
        return {}
    old = _canonical_renames(lore, previous)
    new = _canonical_renames(lore, current)
    if not any(isinstance(rows, dict) and rows.keys() - (new.get(kind) or {}).keys()
               for kind, rows in old.items() if kind != 'world'):
        return {}
    applied, remaining = _renamable(pristine), _renamable(pristine)
    before = _apply_renames(lore, applied, old)
    after = _apply_renames(lore, remaining, new)
    for kind, rows in applied.items():
        if not isinstance(rows, dict) or not isinstance(names.get(kind), dict):
            continue
        for key, label in rows.items():
            source = pristine[kind].get(key)
            if label == source or remaining[kind].get(key) != source:
                continue
            if names[kind].get(key) == label:
                if source is None:
                    names[kind].pop(key, None)
                else:
                    names[kind][key] = source
    return {label: original for original, label in before.items() if original not in after}


def reapply_to_world(world_dir: str, *, strict: bool = False, refresh_city_plans: bool = False,
                     incomplete: list[str] | None = None,
                     previous_overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Fast path: re-apply overrides to the world's EXISTING lore json and rebuild
    the Obsidian vault. No simulation needed — text edits only.

    Returns the updated lore dict. A later stage that fails (city plans,
    handbooks, name registry, manifest) does not undo the saved canon; unless
    ``strict``, it is described in ``incomplete`` so the author is told
    rather than shown a plain "Saved".

    Run with the cycle collector held off (world/allocator.py
    ``collection_paused``): it parses and writes the summary and the lore.
    """
    from .allocator import collection_paused
    with collection_paused():
        return _reapply_to_world(world_dir, strict=strict, refresh_city_plans=refresh_city_plans,
                                 incomplete=incomplete, previous_overrides=previous_overrides)


def _reapply_to_world(world_dir: str, *, strict: bool, refresh_city_plans: bool,
                      incomplete: list[str] | None, previous_overrides=None) -> Dict[str, Any]:
    def _missed(message: str, error: Exception) -> None:
        print(f"Warning: {message}: {error}")
        if incomplete is not None:
            incomplete.append(message[:1].upper() + message[1:] + ".")
    from .codex import build_codex_vault

    ov = get_lore_overrides(world_dir)
    summary_path = os.path.join(world_dir, "world_summary.json")
    lore_path = os.path.join(world_dir, "world_lore.json")

    summary: Dict[str, Any] = {}
    if os.path.exists(summary_path):
        try:
            with open(summary_path, "r", encoding="utf-8") as f:
                summary = json.load(f)
        except Exception:
            summary = {}

    # Always start from the pristine generated base.  Starting from
    # ``summary['lore']`` reapplied append operations to their own output and
    # duplicated events/hooks every time the Save button was pressed.
    from .name_baseline import inspect as inspect_name_baseline
    baseline = inspect_name_baseline(world_dir)
    # Check before legacy migration: migration writes generated files and would
    # otherwise retire the release overlay before noticing its missing baseline.
    if (os.path.lexists(os.path.join(world_dir, "world_name_reconciliation.json"))
            and baseline['status'] != 'verified'):
        raise RuntimeError("The saved name reconciliation requires a verified generation baseline. Restore its revision or rebuild this copy.")
    lore: Dict[str, Any] = load_generated_lore(world_dir)

    # Capture the old registry before apply_lore_overrides mutates it. Realm
    # and culture names can be recovered from pristine lore, but minor towns,
    # rivers, continents and oceans exist only in this registry. Computing the
    # substitution map afterwards silently lost their old export labels.
    names = summary.get("names") or {}
    previous_names = copy.deepcopy(names)
    # Lore was forged AFTER name choices. Raw generated labels cannot find a
    # chosen minor-town name embedded in that prose. Legacy worlds retain the
    # previous conservative behavior until a fresh generation captures inputs.
    if baseline["status"] == "verified":
        from .name_reconciliation import apply as reconcile_names
        lore, pristine_names = reconcile_names(world_dir, lore, baseline)
    else:
        pristine_names = copy.deepcopy(load_generated_names(world_dir, summary))

    restored = _restore_removed_names(names, pristine_names, lore, previous_overrides, ov)

    # The provinces are the world's division as written beside it (divided
    # again here if the author asked for another size); the armies stand at
    # their seats.
    from .provinces import geometry_for as province_geometry
    from .regiments import stations as regiment_stations
    division = province_geometry(world_dir, lore, ov.get("provinces"))
    lore["provinces"] = division.get("provinces") or []
    # Each province divided further, with two levels as the initial default
    # and the author's own depth thereafter. Written beside the world,
    # not into its lore: a world four levels deep has thousands of them.
    from .divisions import geometry_for as deeper_geometry
    deeper_geometry(world_dir, ov.get("provinces"), division)
    from .population import saved_reference
    population = saved_reference(world_dir, summary, lore)
    if population is not None:
        summary['population_reference'] = population
    else:
        summary.pop('population_reference', None)
    lore["realm_settlements"] = regiment_stations(division.get("realms") or {}, summary,
                                                  summary.get("names") or {})
    from .markets import generated as generated_markets
    # What each place makes is read from the saved world itself (its species
    # ranges and worked deposits), the same reading a build ends with, and
    # counted as the saved text was (world/markets.held_counts).
    lore["market_counts"] = (summary.get("lore") or {}).get("market_counts")
    lore["markets"] = generated_markets(lore, summary, division.get("realms") or {}, summary.get("names") or {},
                                        _planet_radius_km(world_dir), world_dir=world_dir)
    # The renames are resolved against the lore as generated, before the
    # overrides. _canonical_renames and _apply_renames only read a lore (they
    # rename the registry they are handed), and all of it is worked out
    # before apply_lore_overrides changes this lore, so it and the saved one
    # are read as they stand: each copy of them cost a 6 MB deep copy.
    generated_for_subs = lore

    generated_renames = _canonical_renames(generated_for_subs, ov)
    subs = _apply_renames(generated_for_subs, _renamable(pristine_names), generated_renames)
    # Export files already carry the previous edit, unlike immutable lore.
    # Include their current labels so a second rename refreshes them as well.
    current_lore = summary.get("lore") or {}
    # Resolve aliases once against immutable lore. Looking up an old-name
    # alias in already-renamed lore can otherwise match another realm.
    current_subs = _apply_renames(current_lore, _renamable(names), generated_renames)
    from .name_reconciliation import has_transfers
    if has_transfers(world_dir):
        # Reviewed transfers already refreshed exports. Reusing immutable lore
        # substitutions here would rotate a completed swap on every later save.
        subs = current_subs
    else:
        # Realm exports already carry the previous names. Reapplying pristine
        # A→B/B→A substitutions would rotate a completed swap on every save.
        old_realm_subs = _apply_renames(generated_for_subs, _renamable(pristine_names),
                                      {"realms": generated_renames.get("realms") or {}})
        if isinstance(current_lore.get("realms"), list) and current_lore["realms"]:
            for old, new in old_realm_subs.items():
                if subs.get(old) == new:
                    subs.pop(old)
        subs.update(current_subs)
    # A label still referenced by the exports may have been released by
    # Undo. Current edits take precedence if the author swapped two names.
    subs = {**restored, **subs}
    # This lore was read for this save and nothing reads it after: the
    # overrides go on it as it stands rather than on a copy.
    lore = apply_lore_overrides(
        lore, {**ov, "renames": generated_renames}, names=names, rename_source_names=pristine_names,
        regiment_context={'summary': summary, 'realms': division.get('realms') or {},
                          'population': population,
                          'previous': (summary.get('lore') or {}).get('regiments') or []},
        copy_lore=False, power_sheet=power_sheet_for(world_dir, ov))
    # Natural regions live in the physiography report, which the Compendium
    # Lands pages and the region labels read directly.
    region_renames = apply_region_renames(
        world_dir, (ov.get("renames") or {}).get(REGION_RENAME_BUCKET))
    subs.update(region_renames)

    # Reconstruct text/vector derivatives from the same substitution map used
    # for lore.  A map image still needs a later label render, but every
    # immediately downloadable textual export is consistent before Save
    # returns.
    _rewrite_derived_exports(world_dir, subs, names=names)

    # What each name means now: an author's meaning, or none for a name the
    # author chose without one -- never the replaced name's meaning.
    from .lexicon import root_meanings
    from .naming import apply_name_meanings, load_name_choices
    apply_name_meanings(names, load_name_choices(world_dir), root_meanings(world_dir))
    # A renamed sea or lake is also listed as a site, which the gazetteer,
    # the atlas and the map labels read; it kept the old name.
    from .name_continuity import sync_site_names
    sync_site_names(names)
    # Written only when they changed: a save that changed nothing leaves the
    # files, and every reader keyed by their stamps, as they were. The lore
    # is written as the vault writes it (codex._write_lore), so the vault,
    # finding it so, does not write it again.
    from .codex import _write_lore
    _write_lore(lore_path, lore)
    from .obsidian_kit import document_written
    document_written(lore_path, lore)
    summary["lore"] = lore
    summary["names"] = names
    from . import heraldry
    summary["arms"] = heraldry.summary_rows(heraldry.write(world_dir, lore=lore, summary=summary))
    from . import flags
    summary["flags"] = flags.write(world_dir, lore)
    _write_summary(world_dir, summary)

    if names != previous_names:
        # Ground evidence includes named worked deposits. Read those after
        # canonical names and their exports have settled, rather than keeping
        # a fingerprint of the pre-rename inputs beside newly named goods.
        from .markets import apply as apply_markets
        lore["markets"] = generated_markets(
            lore, summary, division.get("realms") or {}, names,
            _planet_radius_km(world_dir), world_dir=world_dir)
        apply_markets(lore, ov.get("markets"), names)
        _write_lore(lore_path, lore)
        document_written(lore_path, lore)
        _write_summary(world_dir, summary)

    # A city plan carries its city's, realm's and people's names in ink. When
    # a rename touches any of them the sheets are drawn again from the same
    # seed and ground, so the plan and the page never disagree.
    # Drawn from the name registry and the realms (render_saved_city_plans);
    # when neither moved since the last save, the sheets already carry them.
    # Only what the plans ink is compared (``_plan_ink``): a new description
    # or a renamed town without a plan drew every sheet again.
    hearths = len(summary.get("cradles") or [])
    plans_inked = _plan_ink(names, lore, hearths) != _plan_ink(previous_names, current_lore, hearths)
    if ((subs and plans_inked) or refresh_city_plans) and summary.get("city_plans"):
        try:
            from .city_plans import render_saved_city_plans
            summary["city_plans"] = render_saved_city_plans(world_dir)["city_plans"]
        except Exception as e:
            if strict: raise RuntimeError("Name transfer stopped: city plans were not redrawn after the rename") from e
            _missed("city plans were not redrawn after the rename", e)

    build_codex_vault(world_dir, lore, summary)
    try:
        from .handbook import build_handbooks
        build_handbooks(world_dir, lore, summary)
    except Exception as e:
        if strict: raise RuntimeError("Name transfer stopped: handbook rebuild failed") from e
        _missed("the realm handbooks were not rebuilt", e)
    try:
        from .naming import write_name_registry
        from .manifest import load_manifest
        reconciled = has_transfers(world_dir)
        registry = write_name_registry(
            world_dir, baseline['generated_names'] if reconciled else names,
            int((load_manifest(world_dir) or {}).get("seed") or 0),
            **({'canonical_names': names} if reconciled else {}))
        summary["name_registry"] = registry
        _write_summary(world_dir, summary)
    except Exception as e:
        if strict: raise RuntimeError("Name transfer stopped: name registry rebuild failed") from e
        _missed("the name registry was not rebuilt", e)
    try:
        from .manifest import update_manifest
        # The Library's name is the author's, and need not be the planet's: a
        # duplicate is "Vessa (copy)" and a kept version "Vessa (1.2)" until
        # they are renamed. Only a save that renames the world renames it.
        world_name = lore.get("world_name") or names.get("world") or "Untitled World"
        manifest_update = {}
        if world_name != current_lore.get("world_name") or not (load_manifest(world_dir) or {}).get("name"):
            manifest_update["name"] = world_name
        labelled_atlas = any(
            str(plate.get("label_mode") or (
                "none" if plate.get("variant") == "unlabelled" else "full"))
            != "none"
            for plate in (summary.get("atlas_plates") or [])
        )
        if (names != previous_names or region_renames) and labelled_atlas:
            from .atlas_freshness import pending_label_refresh
            manifest_update["health"] = pending_label_refresh()
        update_manifest(world_dir, manifest_update)
    except Exception as e:
        if strict: raise RuntimeError("Name transfer stopped: manifest update failed") from e
        _missed("the world's library entry was not updated", e)
    return lore
