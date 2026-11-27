"""The name forge: batches of names from a world's own tongues.

A tongue already names every place on the map and eight given names on its
dossier; the forge is the same engine (world/names.py ``Language``) asked for
more, and for kinds the map never names: a family or noble house, an inn's
sign, a ship. Every name is built from the tongue's own roots, so it carries
its meaning and how it is said (a coin too, for world/coinage.py), and the same world, tongue, kind and batch
always give the same names. Names the world already holds (its places and
its character pages) are passed over, as are any the caller says it has.

An inn's sign is read from its roots' meanings in English ("The Wolf and
Raven"), with the tongue's own word beside it, the way a sign shows a
picture and the locals say the word. Nothing here is saved.
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

#: kind -> (label, the naming domain its roots are drawn from)
KINDS: Dict[str, tuple] = {
    "person": ("Given name", "person"),
    "family": ("Family or house", "realm"),
    "town": ("Town or village", "city"),
    "river": ("River", "river"),
    "inn": ("Inn or tavern", "city"),
    "ship": ("Ship", "sea"),
    "coin": ("Coin", "realm"),
}
DEFAULT_COUNT = 20
MAX_COUNT = 60
#: How many drafts a batch may spend per name it keeps, before giving up on
#: filters nothing in the tongue can meet.
DRAFTS_PER_NAME = 30
#: Keeps the draw of a name's form ending apart from the draw of the name.
FORM_DRAW = 31

#: Words a root's tags lend an inn sign when it has one meaning to show.
_SIGN_ADJECTIVES = {
    "ice": "White", "white": "White", "dark": "Black", "death": "Black", "war": "Red", "blood": "Red",
    "sacred": "Holy", "sky": "Blue", "water": "Drowned", "fire": "Burning", "sun": "Golden",
    "power": "Crowned", "plant": "Green", "stone": "Grey", "craft": "Iron", "trade": "Silver",
    "time": "Old",
}
_SIGN_FALLBACK = ("Golden", "Silver", "Laughing", "Sleeping", "Old", "Painted", "Lucky", "Crooked")


def _title_words(text: str) -> str:
    return " ".join(word[:1].upper() + word[1:] for word in str(text).split())


def _sense(part: Mapping[str, Any]) -> str:
    from .names import _first_sense, _strip_grammar
    sense = _strip_grammar(_first_sense(part.get("meaning") or ""))
    sense = re.sub(r"^(of|the|that which)\s+", "", sense).strip()
    return sense


def _read(world_dir: str, name: str) -> Dict[str, Any]:
    from .manifest import read_json
    return read_json(os.path.join(world_dir, name), {}) or {}


def realm_tongues(world_dir: str, summary: Optional[Mapping[str, Any]] = None,
                  lore: Optional[Mapping[str, Any]] = None) -> List[Dict[str, str]]:
    """Each realm with the tongue its people speak: ``{id, key, name, tongue}``.

    The realm map's key (``C<n>``) is read from the realm's provenance, as the
    arms are (world/heraldry.py), and its tongue from the names the world
    gave that key."""
    summary = summary if summary is not None else _read(world_dir, "world_summary.json")
    lore = lore if lore is not None else _read(world_dir, "world_lore.json")
    languages = (summary.get("names") or {}).get("languages") or {}
    rows = []
    for realm in lore.get("realms") or []:
        if not isinstance(realm, Mapping) or not realm.get("id"):
            continue
        owner = (realm.get("provenance") or {}).get("realm_owner_id")
        if not isinstance(owner, int):
            number = str(realm["id"]).rsplit("_", 1)[-1]
            owner = int(number) - 1 if number.isdigit() else None
        key = f"C{owner + 1}" if isinstance(owner, int) and owner >= 0 else ""
        tongue = str(languages.get(key) or "")
        rows.append({"id": str(realm["id"]), "key": key, "name": str(realm.get("name") or realm["id"]),
                     "tongue": tongue})
    return rows


def world_tongues(world_dir: str, summary: Optional[Mapping[str, Any]] = None,
                  lore: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """The tongues this world speaks, each with the realms that speak it."""
    from .names import family_label, installed_tongues
    from .tongues import specs_from_world_dir
    summary = summary if summary is not None else _read(world_dir, "world_summary.json")
    realms = realm_tongues(world_dir, summary=summary, lore=lore)
    spoken = (summary.get("names") or {}).get("tongues") or {}
    order: List[str] = list(spoken)
    for row in realms:
        if row["tongue"] and row["tongue"] not in order:
            order.append(row["tongue"])
    with installed_tongues(specs_from_world_dir(world_dir)):
        if not order:
            # A world that recorded no tongues (an import, a hand-made
            # fixture) still names with the built-in families.
            from .names import default_family_order
            order = list(default_family_order())
        return [{"id": key, "label": str((spoken.get(key) or {}).get("label") or family_label(key)),
                 "realms": [{"id": row["id"], "name": row["name"]} for row in realms if row["tongue"] == key]}
                for key in order]


def taken_names(world_dir: str, summary: Optional[Mapping[str, Any]] = None) -> set:
    """Every name the world already holds, folded: its places and characters."""
    summary = summary if summary is not None else _read(world_dir, "world_summary.json")
    names = summary.get("names") or {}
    taken = {str(value).casefold() for bucket in names.values() if isinstance(bucket, Mapping)
             for value in bucket.values() if isinstance(value, str)}
    # The bare word under a label: "Confederacy of Maraariki" holds Maraariki.
    for bucket in (names.get("etymology") or {}).values():
        for record in (bucket or {}).values() if isinstance(bucket, Mapping) else ():
            if isinstance(record, Mapping) and record.get("stem"):
                taken.add(str(record["stem"]).casefold())
    try:
        from .manuscript.characters import list_characters
        for row in list_characters(world_dir):
            taken.add(str(row.get("name") or "").casefold())
            taken.update(str(alias).casefold() for alias in row.get("aliases") or [])
    except (OSError, ValueError):
        pass
    taken.discard("")
    return taken


def _inn(speaker, rng, record: Mapping[str, Any], parts: Sequence[Mapping[str, Any]]) -> Dict[str, str]:
    """An inn's sign in English from its roots, with the tongue's word."""
    from .names import _pick
    senses = [_sense(part) for part in parts]
    senses = [sense for sense in senses if sense and len(sense.split()) <= 2]
    single = [sense for sense in senses if " " not in sense and "-" not in sense]
    if len(single) >= 2 and single[0] != single[-1] and float(rng.random()) < 0.5:
        senses = single
        sign = f"The {_title_words(senses[0])} and {_title_words(senses[-1])}"
    elif senses:
        # The word in front qualifies the head, so its tags lend the colour.
        tags = [tag for part in parts[:-1] for tag in (part.get("tags") or ())]
        adjective = next((_SIGN_ADJECTIVES[tag] for tag in tags if tag in _SIGN_ADJECTIVES), None)
        sign = f"The {adjective or _pick(rng, _SIGN_FALLBACK)} {_title_words(senses[-1])}"
    else:
        sign = f"The {_pick(rng, _SIGN_FALLBACK)} {record['stem']}"
    return {"name": sign, "native": record["stem"]}


def _localized_gloss(record, words):
    """Read the two roots in their grammatical roles, preserving authored words."""
    if not words:
        return record.get("gloss", "")
    from .names import _first_sense, _strip_grammar
    senses = [_strip_grammar(_first_sense(root["meaning"])) for root in record.get("roots", ())]
    senses = [sense for sense in senses if sense and sense != "the"]
    if not senses:
        return record.get("gloss", "")
    first, last = senses[0], senses[-1]
    head = words.get(last + "|forge-root", last)
    if first == last:
        return head
    modifier = words.get(first + "|forge-modifier", first)
    return f"{head} {modifier}"


def forge(world_dir: str, *, tongue: str = "", realm: str = "", kind: str = "person",
          count: int = DEFAULT_COUNT, batch: int = 0, starts: str = "", contains: str = "",
          max_letters: int = 0, meaning: str = "", exclude: Iterable[str] = (),
          seed: Optional[int] = None, salt: str = "", summary: Optional[Mapping[str, Any]] = None,
          lore: Optional[Mapping[str, Any]] = None, taken: Optional[set] = None,
          gender: str = "", language: str = "en") -> Dict[str, Any]:
    """A batch of ``count`` names of ``kind`` in a tongue.

    ``realm`` (a lore realm id) gives its people's tongue when ``tongue`` is
    empty. Filters: ``starts`` (the name's first letters), ``contains`` (any
    letters in it), ``max_letters`` and ``meaning`` (a word its meaning holds).
    ``batch`` is the reroll: batch 1 is a new set, batch 0 again the first.
    ``salt`` keeps one caller's names apart from another's (a town's
    townsfolk are its own); ``summary``, ``lore`` and ``taken`` spare a caller
    that forges many batches reading the world each time. ``gender``
    (feminine, masculine or neutral; world/given_forms.py) asks for given
    names in that form; "" is any form, the tongue's names as they always
    were, and so is any form in a tongue that makes no distinction."""
    import numpy as np
    from .given_forms import clean_form, family_forms, forms_of, in_form
    from .names import Language, _stable_hash, family_label, installed_tongues
    from .tongues import specs_from_world_dir
    if kind not in KINDS:
        raise ValueError(f"A name is one of: {', '.join(KINDS)}")
    gender = clean_form(gender) if kind == "person" else ""
    count = max(1, min(MAX_COUNT, int(count or DEFAULT_COUNT)))
    summary = summary if summary is not None else _read(world_dir, "world_summary.json")
    realms = realm_tongues(world_dir, summary=summary, lore=lore)
    if not tongue and realm:
        tongue = next((row["tongue"] for row in realms if row["id"] == realm), "")
    if not tongue:
        tongue = next((row["id"] for row in world_tongues(world_dir, summary, lore)), "")
    if not tongue:
        raise LookupError("This world speaks no tongue to name with")
    if seed is None:
        config = _read(world_dir, "world_config.json")
        seed = int(config.get("seed") or summary.get("seed") or 0)
    taken = (taken if taken is not None else taken_names(world_dir, summary)) | {
        str(name).casefold() for name in exclude}
    starts_fold = str(starts or "").strip().casefold()
    contains_fold = str(contains or "").strip().casefold()
    from .names import _strip_grammar
    from .ui_text import catalog as interface_words
    words = interface_words(language)
    meaning_fold = str(meaning or "").strip().casefold()
    max_letters = max(0, int(max_letters or 0))
    label, domain = KINDS[kind]
    base = _stable_hash(("name-forge", tongue, kind, str(seed), int(batch))
                        + ((str(salt),) if salt else ())) % (2 ** 31)
    rows: List[Dict[str, Any]] = []
    with installed_tongues(specs_from_world_dir(world_dir)):
        try:
            speaker = Language(tongue, base)
        except KeyError as exc:
            raise LookupError(f"This world has no tongue {tongue!r}") from exc
        tongue_label = str(family_label(tongue))
        forms = forms_of(tongue, speaker.spec, family_forms(world_dir).get(tongue))
        if not forms.get("marks"):
            gender = ""
        for index in range(count * DRAFTS_PER_NAME):
            rng = np.random.default_rng(base + index * 7919)
            if gender:
                # The ending is drawn apart from the name, so a name in a
                # form is the same name with its form's ending.
                made = in_form(speaker, np.random.default_rng([base, index, FORM_DRAW]),
                               speaker.draft(rng, "person"), gender, forms)
                if not made:
                    continue
                record = speaker.record("person", made)
                parts = None
            elif kind in ("person", "town", "river"):
                record = speaker.compose(rng, {"town": "city"}.get(kind, kind))
                parts = None
            else:
                stem, parts = speaker.stem(rng, domain)
                if speaker.accent:
                    stem = speaker.mark(stem)
                from .names import _compose_gloss
                record = speaker.record(kind, (stem, stem, parts, _compose_gloss(parts) if parts else ""))
            stem = str(record.get("stem") or record.get("name") or "")
            word = str(record.get("name") or "")
            if not word or stem.casefold() in taken or word.casefold() in taken:
                continue
            letters = re.sub(r"[^\w]", "", stem, flags=re.UNICODE)
            if starts_fold and not stem.casefold().startswith(starts_fold):
                continue
            if contains_fold and contains_fold not in stem.casefold():
                continue
            if max_letters and len(letters) > max_letters:
                continue
            gloss = re.sub(r"\bof of\b", "of", str(_localized_gloss(record, words) or ""))
            if meaning_fold and meaning_fold not in gloss.casefold():
                continue
            taken.add(stem.casefold())
            row = {"name": word, "stem": stem, "say": record.get("say") or "", "ipa": record.get("ipa") or "",
                   "meaning": gloss,
                   "roots": [{"form": root.get("form"), "meaning": words.get(_strip_grammar(root.get("meaning") or "") + "|forge-root", root.get("meaning"))}
                             for root in record.get("roots") or []]}
            if kind == "family":
                row["house"] = f"House {stem}"
            elif kind == "inn":
                row.update(_inn(speaker, rng, record, parts or []))
                # Two inns may share a word but never a sign.
                if row["name"].casefold() in taken:
                    continue
                taken.add(row["name"].casefold())
            elif kind in ("ship", "coin"):
                row["name"] = stem
            if record.get("meaning_scope") == "invented":
                row["meaning_scope"] = "invented"
            if gender:
                row["form"] = gender
            rows.append(row)
            if len(rows) >= count:
                break
    return {"schema_version": 1, "tongue": tongue, "tongue_label": tongue_label, "kind": kind,
            "kind_label": label, "batch": int(batch), "names": rows, "gender": gender,
            "marks_gender": bool(forms.get("marks")),
            "short": len(rows) < count,
            "realms": [row for row in realms if row["tongue"] == tongue]}


def catalog(world_dir: str, summary: Optional[Mapping[str, Any]] = None,
            lore: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """What the forge can be asked for in this world."""
    from .given_forms import FORMS, cast_on, family_forms, forms_of
    from .names import family_specs, installed_tongues
    from .tongues import specs_from_world_dir
    summary = summary if summary is not None else _read(world_dir, "world_summary.json")
    lore = lore if lore is not None else _read(world_dir, "world_lore.json")
    tongues = world_tongues(world_dir, summary, lore)
    # Which tongues tell a feminine, masculine and neutral given name apart.
    with installed_tongues(specs_from_world_dir(world_dir)):
        specs = family_specs()
        written = family_forms(world_dir)
        for row in tongues:
            row["marks_gender"] = bool(forms_of(row["id"], specs.get(row["id"]),
                                              written.get(row["id"])).get("marks"))
    return {"kinds": [{"id": key, "label": value[0]} for key, value in KINDS.items()],
            "tongues": tongues,
            "realms": realm_tongues(world_dir, summary, lore), "max_count": MAX_COUNT,
            "forms": list(FORMS), "cast_forms": cast_on(world_dir)}


def names_csv(result: Mapping[str, Any]) -> str:
    """A batch as a CSV table: name, how it is said, what it means, and the
    form of a given name asked for in one (blank for any form)."""
    import csv
    import io
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["name", "native", "say", "ipa", "meaning", "tongue", "kind", "form"])
    for row in result.get("names") or []:
        writer.writerow([row.get("name"), row.get("native") or row.get("stem"), row.get("say"), row.get("ipa"),
                         row.get("meaning"), result.get("tongue_label"), result.get("kind_label"),
                         row.get("form") or ""])
    return out.getvalue()
