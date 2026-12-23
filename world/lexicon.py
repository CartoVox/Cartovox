"""The Lexicon: a world's roots, what they mean, and the names built on them.

Every generated name is two or three roots of one tongue glued together
(world/names.py: ``Manu`` 'bird' + ``para`` 'of the dry flat' is Manupara).
The dictionaries those roots come from were the generator's alone; an author
could read a name's roots in its dossier and ask for a name by meaning, but
could not see a tongue's whole dictionary, say which of its roots their world
uses, or change one. This is that dictionary, per world:

* a root's **meaning** is metadata and changes at once: the next name asked
  for by meaning, the tongue's page and every later build read the new word,
  and a generated name already built on the root means what its roots mean
  now (naming.apply_name_meanings); a meaning the author wrote for a name
  stays theirs;
* **respelling** a root re-derives every name built on it. The renames are
  previewed name by name, then applied through the ordinary locked name
  choice (the same one Rename everything uses), so labels, lore, the
  gazetteer and the books' old-name review follow; a name the author renamed
  themselves, or one whose root the glue wore past recognition, is left and
  says why;
* an **added** root joins the tongue's dictionary for every later name;
* **renaming every generated name** in a tongue redraws them from its current
  roots, including added and imported ones, and applies the whole preview as
  one change; names the author chose or locked are left alone;
* a **locked** root is in every dialect of its tongue on every rebuild, and
  cannot be respelled, re-glossed or removed until it is unlocked;
* a built-in tongue's **given-name forms** -- the endings its feminine,
  masculine and neutral given names take, or that it makes no distinction --
  can be written over the ones it derives (world/given_forms.py). They are
  kept with the world's given-name switch in ``codex/given_names.json``, a
  file no build or cache reads, since no build gives a name a form.

The author's changes live in ``lexicon.json`` in the world folder, keyed by
the root as the generator spells it, and are installed with the world's
tongues (``tongues.specs_from_world_dir``), so a rebuild speaks the author's
words. Nothing here is read by the simulation; a lexicon change never sends a
rebuild back past the names.
"""
from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
import os
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from .manifest import atomic_write_json, read_json
from .ui_text import Text

LEXICON_FILE = "lexicon.json"
SCHEMA_VERSION = 1
#: The three banks a tongue's dictionary is kept in, and what each does.
BANKS = (("prefixes", "prefix"), ("stems", "stem"), ("suffixes", "suffix"))
ROLES = tuple(role for _bank, role in BANKS)
ROLE_WORDS = {"prefix": "begins names", "stem": "begins or ends names",
              "suffix": "ends names"}
MAX_FORM_CHARS = 48
MAX_MEANING_CHARS = 240
MAX_PART_CHARS = 24
MAX_NOTES_CHARS = 320
MAX_ADDED = 10000
MAX_IMPORT_ROWS = 10000
ACTIONS = ("meaning", "restore", "lock", "unlock", "add", "remove", "respell", "forms", "import")
IMPORT_FORMATS = ("auto", "csv", "tsv", "json", "kv")
DUPLICATE_MODES = ("update", "skip", "merge")
#: Name buckets a respelling renames through the locked name choice; natural
#: regions go through the region renames instead.
REGION_BUCKET = "physiography"
REGION_RENAME_BUCKET = "regions"
#: Bulk-redraw preview statuses (the UI translates these codes itself).
RENAME_STATUSES = ("ok", "unchanged", "skipped:author-chosen", "skipped:locked", "collision")
#: How many fresh draws a generated name may try before it is reported as a collision.
MAX_RENAME_DRAWS = 40
_RENAME_STATE_FILES = ("lexicon.json", "name_choices.json", "lore_overrides.json",
                       "world_summary.json", "physiography.json", "name_registry.json",
                       "world.json", "world_config.json")


class Conflict(ValueError):
    """A preview is out of date; the caller must preview again."""


_VOWELS = "aeiouy"
_JOINERS = "'- "
#: Meanings that describe rather than name: the adjectives of a dictionary.
#: A root's meaning is a short English gloss ("high", "the old one", "golden"),
#: so a word list and a few endings sort nearly every root the families hold.
_DESCRIBING = frozenset("""
old new great high low little small big long short broad narrow wide deep shallow
fair bright dark black white red green blue grey gray golden silver holy sacred wild
cold hot warm dry wet still quiet loud first last royal noble true good bad hidden
lost far near upper lower beautiful strong proud free blessed cursed dead living
eastern western northern southern east west north south green-gold pale swift slow
""".split())
_DESCRIBING_ENDINGS = ("ern", "ful", "ous", "less")
#: Parts of speech as a dictionary abbreviates them.
PARTS = {
    "noun": "n.",
    "adjective": "adj.",
    "ending": "suffix",
    "verb": "v.",
    "adverb": "adv.",
    "pronoun": "pron.",
    "preposition": "prep.",
    "conjunction": "conj.",
    "interjection": "interj.",
    "particle": "part.",
    "numeral": "num.",
    "prefix": "prefix",
    "phrase": "phr.",
}
PART_ALIASES = {
    "n": "noun", "n.": "noun", "noun": "noun",
    "adj": "adjective", "adj.": "adjective", "adjective": "adjective",
    "v": "verb", "v.": "verb", "vb": "verb", "vb.": "verb", "verb": "verb",
    "adv": "adverb", "adv.": "adverb", "adverb": "adverb",
    "pron": "pronoun", "pron.": "pronoun", "pronoun": "pronoun",
    "prep": "preposition", "prep.": "preposition", "preposition": "preposition",
    "conj": "conjunction", "conj.": "conjunction", "conjunction": "conjunction",
    "interj": "interjection", "interj.": "interjection", "interjection": "interjection",
    "part": "particle", "part.": "particle", "particle": "particle",
    "num": "numeral", "num.": "numeral", "numeral": "numeral",
    "suffix": "ending", "suf": "ending", "suf.": "ending", "ending": "ending",
    "prefix": "prefix", "pref": "prefix", "pref.": "prefix",
    "phrase": "phrase", "phr": "phrase", "phr.": "phrase", "expr": "phrase", "expression": "phrase",
}

_WORD_TOKEN = re.compile(r"^[^\W\d_](?:[^\W\d_]|['\-])*[^\W\d_]$|^[^\W\d_]$", re.UNICODE)


#: The longest root the name forge glues into a name.
MAX_MORPHEME_CHARS = 24


def _is_compoundable_morpheme(form: str) -> bool:
    """Whether the name forge may glue ``form`` into a name: one word of 2 to
    24 letters. A phrase, a single letter or a long word is still a word of
    the tongue (the Lexicon lists it, a name's meaning can read it) but no
    name is built on it."""
    return bool(form) and (" " not in form) and (2 <= len(form) <= MAX_MORPHEME_CHARS)


# ---------------------------------------------------------------------------
# The file
# ---------------------------------------------------------------------------

def clean_form(value: Any) -> str:
    raw = str(value or "").replace("’", "'").replace("‘", "'")
    form = " ".join(raw.split()).lower()
    if (len(form) < 1 or len(form) > MAX_FORM_CHARS
            or not all(_WORD_TOKEN.match(tok) for tok in form.split(" "))):
        raise ValueError(Text("A root is 1 to {count} letters (spaces, apostrophes or hyphens "
                              "inside it are fine)", count=MAX_FORM_CHARS))
    return form


def clean_meaning(value: Any) -> str:
    return " ".join(str(value or "").split())[:MAX_MEANING_CHARS]


def clean_part(value: Any) -> str:
    part = " ".join(str(value or "").split()).lower()
    if not part:
        return ""
    part = PART_ALIASES.get(part, part)
    return part[:MAX_PART_CHARS]


def clean_notes(value: Any) -> str:
    return " ".join(str(value or "").split())[:MAX_NOTES_CHARS]


def clean_tags(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        items = re.split(r"[,;/]+", value)
    elif isinstance(value, Iterable) and not isinstance(value, (bytes, bytearray, Mapping)):
        items = list(value)
    else:
        return []
    out: List[str] = []
    for item in items:
        tag = " ".join(str(item or "").split()).lower()
        if tag and tag not in out:
            out.append(tag[:24])
            if len(out) >= 6:
                break
    return out


def _entry(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return None
    entry: Dict[str, Any] = {}
    try:
        if raw.get("form"):
            entry["form"] = clean_form(raw["form"])
    except ValueError:
        pass
    if "meaning" in raw:
        entry["meaning"] = clean_meaning(raw.get("meaning"))
    part = clean_part(raw.get("part"))
    if part:
        entry["part"] = part
    notes = clean_notes(raw.get("notes"))
    if notes:
        entry["notes"] = notes
    was = [str(item).lower() for item in (raw.get("was") or []) if str(item or "").strip()]
    if was:
        entry["was"] = list(dict.fromkeys(was))[:12]
    if raw.get("locked"):
        entry["locked"] = True
    if raw.get("added"):
        role = str(raw.get("role") or "stem")
        entry.update(added=True, role=role if role in ROLES else "stem",
                     tags=[str(tag) for tag in (raw.get("tags") or []) if str(tag)][:6] or ["land"])
        entry.setdefault("meaning", "")
    return entry or None


def load(world_dir: str) -> Dict[str, Any]:
    """The world's lexicon changes, normalised; an empty one if none."""
    raw = read_json(os.path.join(world_dir, LEXICON_FILE), None)
    out: Dict[str, Any] = {"schema_version": SCHEMA_VERSION, "families": {}, "names": {}}
    if not isinstance(raw, Mapping):
        return out
    for family, block in (raw.get("families") or {}).items():
        roots = (block or {}).get("roots") if isinstance(block, Mapping) else None
        if not isinstance(roots, Mapping):
            continue
        kept = {str(key).lower(): entry for key, entry in
                ((key, _entry(value)) for key, value in roots.items()) if entry}
        if kept:
            out["families"][str(family)] = {"roots": kept}
    # The names a respelling wrote, with the stem it wrote into each, so the
    # next respelling of the same root finds it again (and a name the author
    # has since changed by hand is theirs).
    for entity, row in (raw.get("names") or {}).items():
        if isinstance(row, Mapping) and row.get("name") and row.get("stem"):
            out["names"][str(entity)] = {"name": str(row["name"]), "stem": str(row["stem"])}
    redrawn = {}
    for family, block in (raw.get("redrawn") or {}).items():
        if not isinstance(block, Mapping):
            continue
        names = {str(entity): str(row["name"]) for entity, row in (block.get("names") or {}).items()
                 if isinstance(row, Mapping) and row.get("name")}
        if names:
            redrawn[str(family)] = {"signature": str(block.get("signature") or ""), "names": names}
    if redrawn:
        out["redrawn"] = redrawn
    return out


def save(world_dir: str, data: Mapping[str, Any]) -> None:
    families_out = {family: {"roots": dict(block.get("roots") or {})}
                    for family, block in (data.get("families") or {}).items()
                    if (block or {}).get("roots")}
    payload: Dict[str, Any] = {"schema_version": SCHEMA_VERSION, "families": families_out,
                               "names": dict(data.get("names") or {})}
    redrawn = {family: {"signature": str(block.get("signature") or ""),
                        "names": {str(entity): {"name": str(name)}
                                  for entity, name in (block.get("names") or {}).items() if name}}
               for family, block in (data.get("redrawn") or {}).items()
               if isinstance(block, Mapping) and block.get("names")}
    if redrawn:
        payload["redrawn"] = redrawn
    atomic_write_json(os.path.join(world_dir, LEXICON_FILE), payload)


def families(world_dir: str) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """``{family: {root key: change}}`` for the families the author changed."""
    return {family: dict(block["roots"])
            for family, block in load(world_dir)["families"].items()}


def root_meanings(world_dir: str) -> Dict[str, Dict[str, str]]:
    """``{family: {spelling: meaning}}`` for every root the author gave a
    meaning, under both the generator's spelling and the author's respelling,
    so a name built on the root reads it (naming.apply_name_meanings)."""
    out: Dict[str, Dict[str, str]] = {}
    for family, entries in families(world_dir).items():
        meanings = {}
        for key, entry in entries.items():
            meaning = str(entry.get("meaning") or "").strip() if "meaning" in entry else ""
            if not meaning:
                continue
            meanings[str(key).lower()] = meaning
            if entry.get("form"):
                meanings[str(entry["form"]).lower()] = meaning
        if meanings:
            out[family] = meanings
    return out


# ---------------------------------------------------------------------------
# The tongue with the author's words in it
# ---------------------------------------------------------------------------

def overlay_spec(spec: Mapping[str, Any], entries: Mapping[str, Mapping[str, Any]]) -> Dict[str, Any]:
    """One family's spec with the author's respellings, meanings, locks and roots."""
    out = dict(spec)
    for bank, role in BANKS:
        rows = []
        for root in spec.get(bank) or []:
            entry = entries.get(str(root.get("form") or "").lower())
            if entry and not entry.get("added"):
                root = dict(root)
                if entry.get("form") and _is_compoundable_morpheme(entry["form"]):
                    root["form"] = entry["form"]
                if "meaning" in entry:
                    root["meaning"] = entry["meaning"]
                if entry.get("locked"):
                    root["locked"] = True
            rows.append(root)
        for key, entry in entries.items():
            if entry.get("added") and entry.get("role", "stem") == role:
                morpheme_form = entry.get("form") or key
                if not _is_compoundable_morpheme(morpheme_form):
                    continue
                rows.append({"form": morpheme_form,
                             "meaning": entry.get("meaning") or "",
                             "tags": tuple(entry.get("tags") or ("land",)),
                             "added": True, "locked": bool(entry.get("locked"))})
        out[bank] = rows
    return out


def overlay_specs(specs: Mapping[str, Mapping[str, Any]],
                  lexicon: Mapping[str, Mapping[str, Mapping[str, Any]]]) -> Dict[str, Dict[str, Any]]:
    return {family: overlay_spec(specs[family], entries)
            for family, entries in (lexicon or {}).items()
            if family in specs and entries}


def _tags_for(meaning: str) -> List[str]:
    """What an added root is about, read from its meaning the way a name asked
    for by meaning is (world/name_by_meaning.CONCEPTS)."""
    from .name_by_meaning import CONCEPTS
    tags: List[str] = []
    for word in re.findall(r"[a-z]+", meaning.lower()):
        for tag in CONCEPTS.get(word, ()) + CONCEPTS.get(word.rstrip("s"), ()):
            if tag not in tags:
                tags.append(tag)
    return tags[:6] or ["land"]


# ---------------------------------------------------------------------------
# Reading a world
# ---------------------------------------------------------------------------

def _names(world_dir: str) -> Dict[str, Any]:
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    names = summary.get("names") if isinstance(summary, Mapping) else None
    if not isinstance(names, Mapping):
        names = read_json(os.path.join(world_dir, "world_names.generated.json"), {}) or {}
    return dict(names) if isinstance(names, Mapping) else {}


def spoken_families(names: Mapping[str, Any]) -> List[str]:
    """The tongues this world names in: its hearths', its old tongue's, and
    any a name is recorded in, in catalogue order."""
    from .names import family_order
    found = set((names.get("languages") or {}).values())
    found |= set((names.get("tongues") or {}).keys())
    ancient = (names.get("language_intent") or {}).get("ancient_family")
    if ancient:
        found.add(ancient)
    for records in (names.get("etymology") or {}).values():
        if isinstance(records, Mapping):
            for record in records.values():
                if isinstance(record, Mapping) and record.get("lang"):
                    found.add(record["lang"])
    order = family_order()
    return [key for key in order if key in found] + sorted(k for k in found if k not in order)


def _region_names(world_dir: str) -> Dict[str, str]:
    report = read_json(os.path.join(world_dir, "physiography.json"), {}) or {}
    return {str(row.get("id")): str(row.get("name") or "")
            for row in (report.get("regions") or []) if isinstance(row, Mapping) and row.get("id")}


def _entity(bucket: str, key: str) -> str:
    if bucket == REGION_BUCKET:
        return f"lands:{key}"
    if bucket == "world":
        return "world:world"
    return f"{bucket}:{key}"


def name_records(world_dir: str, names: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """Every name with its roots: bucket, id, current name, tongue, stem."""
    names = names if names is not None else _names(world_dir)
    regions = None
    # What each place is called now is the registry's canonical name: a
    # locked choice lands there (and in the lore) without rewriting the
    # summary's generated lists.
    registry = read_json(os.path.join(world_dir, "name_registry.json"), {}) or {}
    canonical = {str(row.get("id")): str(row.get("canonical"))
                 for row in (registry.get("records") or [])
                 if isinstance(row, Mapping) and row.get("canonical")}
    # A generated name means what its roots mean now (naming.follow_root_meanings),
    # so a respelling locks the meaning the dossier shows, not the one it was built with.
    from .naming import follow_root_meanings
    meanings = root_meanings(world_dir)
    out = []
    for bucket, records in (names.get("etymology") or {}).items():
        if not isinstance(records, Mapping):
            continue
        current_bucket = names.get(bucket)
        for key, record in records.items():
            if not isinstance(record, Mapping) or not record.get("roots"):
                continue
            if bucket == "world":
                current = names.get("world")
            elif bucket == REGION_BUCKET:
                if regions is None:
                    regions = _region_names(world_dir)
                current = regions.get(str(key)) or record.get("name")
            else:
                current = canonical.get(_entity(bucket, str(key))) or (
                    current_bucket.get(key) if isinstance(current_bucket, Mapping) else None)
            if not isinstance(current, str) or not current:
                continue
            if meanings.get(str(record.get("lang") or "")):
                record = copy.deepcopy(dict(record))
                record["gloss"] = follow_root_meanings(record, record.get("gloss"),
                                                       meanings[str(record.get("lang"))])
            out.append({"bucket": bucket, "key": str(key), "id": _entity(bucket, str(key)),
                        "name": current, "generated": str(record.get("name") or ""),
                        "stem": str(record.get("stem") or record.get("name") or ""),
                        "lang": record.get("lang"), "kind": record.get("kind") or bucket,
                        "gloss": str(record.get("gloss") or ""),
                        "renamed": bool(record.get("renamed")),
                        "roots": [{"form": str(root.get("form") or ""),
                                   "meaning": str(root.get("meaning") or "")}
                                  for root in record["roots"] if isinstance(root, Mapping)]})
    return out


def _base_specs(world_dir: str) -> Tuple[Dict[str, Dict[str, Any]], Any]:
    """Every family as the generator spells it (no lexicon), and the world's specs."""
    from .names import FAMILIES
    from .tongues import specs_from_world_dir
    world = specs_from_world_dir(world_dir)
    base = dict(FAMILIES)
    base.update(dict(world))
    return base, world


def _aliases(entries: Mapping[str, Mapping[str, Any]]) -> Dict[str, str]:
    """Every spelling a root has had, to the key it is filed under."""
    out: Dict[str, str] = {}
    for key, entry in entries.items():
        out[key] = key
        if entry.get("form"):
            out[entry["form"]] = key
        for old in entry.get("was") or []:
            out.setdefault(old, key)
    return out


def _dictionary(spec: Mapping[str, Any], entries: Mapping[str, Mapping[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """One tongue's roots by key, with the author's changes read in."""
    roots: Dict[str, Dict[str, Any]] = {}
    for bank, role in BANKS:
        for root in spec.get(bank) or []:
            key = str(root.get("form") or "").lower()
            if not key:
                continue
            row = roots.get(key)
            if row is None:
                entry = entries.get(key) or {}
                row = roots[key] = {
                    "key": key, "form": entry.get("form") or key,
                    "generated_form": key,
                    "meaning": entry["meaning"] if "meaning" in entry else str(root.get("meaning") or ""),
                    "generated_meaning": str(root.get("meaning") or ""),
                    "roles": [], "tags": list(root.get("tags") or ()),
                    "locked": bool(entry.get("locked")), "added": False,
                    "respelled": bool(entry.get("form")) and entry.get("form") != key,
                    "reglossed": "meaning" in entry,
                    "part_authored": bool(entry.get("part")),
                    "custom_part": entry.get("part") or "",
                    "notes": entry.get("notes") or "",
                    "was": list(entry.get("was") or []),
                }
                # A root a one-voice tongue took from a lesser flavour (tongues._speak_in_one_voice).
                if isinstance(root.get("borrowed"), Mapping) and root["borrowed"].get("form"):
                    row["borrowed"] = {"from": str(root["borrowed"].get("from") or ""),
                                       "form": str(root["borrowed"]["form"])}
            if role not in row["roles"]:
                row["roles"].append(role)
    if spec.get("shipped"):
        _shipped_words(spec["shipped"], roots, entries)
    for key, entry in entries.items():
        if entry.get("added") and key not in roots:
            roots[key] = {"key": key, "form": entry.get("form") or key, "generated_form": None,
                          "meaning": entry.get("meaning") or "", "generated_meaning": None,
                          "roles": [entry.get("role") or "stem"], "tags": list(entry.get("tags") or []),
                          "locked": bool(entry.get("locked")), "added": True,
                          "respelled": False, "reglossed": False,
                          "part_authored": bool(entry.get("part")),
                          "custom_part": entry.get("part") or "",
                          "notes": entry.get("notes") or "",
                          "was": list(entry.get("was") or [])}
    return roots


def _shipped_words(shipped: str, roots: Dict[str, Dict[str, Any]],
                   entries: Mapping[str, Mapping[str, Any]]) -> None:
    """A shipped tongue's whole dictionary (world/shipped_tongues.py): every
    word with its source's own English, part of speech (blank where the
    source does not make it plain) and where it comes from. A word no name
    is built on has no role; the author's own added word of the same
    spelling stays theirs."""
    from .shipped_tongues import roots as shipped_roots
    for word in shipped_roots(shipped):
        key = word["form"]
        entry = entries.get(key) or {}
        row = roots.get(key)
        if row is None:
            if entry.get("added"):
                continue
            row = roots[key] = {
                "key": key, "form": entry.get("form") or key, "generated_form": key,
                "meaning": "", "generated_meaning": "", "roles": [], "tags": [],
                "locked": bool(entry.get("locked")), "added": False,
                "respelled": bool(entry.get("form")) and entry.get("form") != key,
                "reglossed": "meaning" in entry,
                "part_authored": bool(entry.get("part")),
                "custom_part": entry.get("part") or "",
                "notes": entry.get("notes") or "",
                "was": list(entry.get("was") or []),
            }
        # The dictionary gives the source's whole English ("of justice"),
        # where a name part reads its head ("justice").
        row["generated_meaning"] = word["meaning"]
        if "meaning" not in entry:
            row["meaning"] = word["meaning"]
        row["shipped"] = {"part": word.get("part") or "", "cite": word.get("cite") or ""}


def part_of_speech(meaning: str, roles: Iterable[str], form: str = "") -> str:
    """A root's part of speech, read off its gloss and where it goes in a
    name: an ending, a phrase, an adjective ("high", "golden", "northern") or a noun."""
    roles = list(roles)
    if roles == ["suffix"]:
        return "ending"
    if " " in str(form or "").strip():
        return "phrase"
    sense = re.split(r"[,;(]", str(meaning or "").lower())[0].strip()
    sense = re.sub(r"^(the|a|an)\s+", "", sense)
    first = sense.split(" ")[0] if sense else ""
    if sense in _DESCRIBING or (" " not in sense and first.endswith(_DESCRIBING_ENDINGS)) \
            or (sense.endswith("-") and sense[:-1] in _DESCRIBING) \
            or (sense.endswith(" one") and first in _DESCRIBING):
        return "adjective"
    return "noun"


def _say_single(form: str, spec: Mapping[str, Any]) -> Tuple[str, str]:
    from .names import pronounce
    from .shipped_tongues import reading
    reader = reading(spec)
    if reader:
        return reader[0](form)
    stress = spec.get("stress", "penultimate")
    sounds = spec.get("sounds")
    if sounds:
        from .tongue_sounds import split_syllables
        return pronounce(form, stress, syllables=split_syllables(form, sounds))
    return pronounce(form, stress)


def _say(form: str, spec: Mapping[str, Any]) -> Tuple[str, str]:
    """How a root is said, by its tongue's stress and, for a tongue with its
    own sounds, its own syllables."""
    text = str(form or "").strip()
    if " " in text:
        parts = [_say_single(tok, spec) for tok in text.split() if tok]
        says = [s for s, _ip in parts]
        ipas = [ip.strip("/") for _s, ip in parts if ip.strip("/")]
        return " ".join(says), "/" + " ".join(ipas) + "/"
    return _say_single(text, spec)


def naming_rules(world_dir: str) -> Dict[str, Any]:
    """Which families this saved world may name in, as its settings hold them."""
    from .names import family_catalog, installed_tongues
    from .tongues import specs_from_world_dir
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    with installed_tongues(specs_from_world_dir(world_dir)):
        catalog = family_catalog()
    keys = {row["id"] for row in catalog}
    allowed = [str(key) for key in (config.get("name_allowed_families") or []) if str(key) in keys]
    forbidden = [str(key) for key in (config.get("name_forbidden_families") or []) if str(key) in keys]
    return {"allowed": allowed, "forbidden": forbidden, "catalog": catalog,
            "available": bool(config)}


def lexicon_view(world_dir: str) -> Dict[str, Any]:
    """Each tongue this world speaks: its roots, what they mean, what uses
    them, and the endings its given names take in each form."""
    from .given_forms import family_forms, forms_of
    from .names import family_label, family_specs, installed_tongues
    names = _names(world_dir)
    written = family_forms(world_dir)
    changes = families(world_dir)
    base, world_specs = _base_specs(world_dir)
    records = name_records(world_dir, names)
    tongues_meta = names.get("tongues") or {}
    out = []
    spoken = spoken_families(names)
    # A shipped tongue the author added, and one they defined, read as a
    # dictionary before any place is named in them.
    shipped_keys = [key for key, spec in world_specs.items()
                    if (spec.get("shipped") or key.startswith("tongue:")) and key not in spoken]
    with installed_tongues(world_specs):
        for family in spoken + shipped_keys:
            spec = base.get(family)
            if not spec:
                continue
            entries = changes.get(family) or {}
            roots = _dictionary(spec, entries)
            aliases = _aliases(entries)
            for row in roots.values():
                row["uses"] = []
            for record in records:
                # A name the author changed is not built on the roots of the
                # name it had.
                if record["lang"] != family or record["renamed"]:
                    continue
                seen = set()
                for root in record["roots"]:
                    form = root["form"].lower()
                    key = aliases.get(form, form)
                    if key in roots and key not in seen:
                        seen.add(key)
                        roots[key]["uses"].append({"id": record["id"], "name": record["name"],
                                                   "kind": record["kind"], "bucket": record["bucket"]})
            meta = tongues_meta.get(family) if isinstance(tongues_meta, Mapping) else None
            meta = meta if isinstance(meta, Mapping) else {}
            for row in roots.values():
                row["say"], row["ipa"] = _say(row["form"], spec)
                custom_part = row.pop("custom_part", "")
                if custom_part:
                    row["part"] = custom_part
                elif "shipped" in row:
                    row["part"] = row["shipped"]["part"]
                else:
                    row["part"] = part_of_speech(row["meaning"], row["roles"], row["form"])
            rows = sorted(roots.values(), key=lambda row: (-len(row["uses"]), row["form"]))
            # The forms as the forge gives them, and as the tongue gives
            # them itself, for the endings fields' placeholders.
            live = family_specs().get(family) or spec
            given = {"forms": forms_of(family, live, written.get(family)), "own": forms_of(family, live),
                     "editable": not family.startswith("tongue:")}
            out.append({"id": family, "label": family_label(family),
                        "blurb": str(meta.get("blurb") or spec.get("blurb") or ""),
                        "custom": family.startswith("tongue:"),
                        "hearths": list(meta.get("hearth_names") or []),
                        "dossier": f"tongues:{family}" if family in tongues_meta else None,
                        "roots": rows, "given_forms": given,
                        "counts": {"roots": len(rows),
                                   "used": sum(1 for row in rows if row["uses"]),
                                   "names": sum(1 for record in records if record["lang"] == family),
                                   "changed": sum(1 for row in rows if row["added"] or row["respelled"]
                                                  or row["reglossed"] or row["locked"]
                                                  or row["notes"] or row["part_authored"])}})
    from .shipped_tongues import catalog as shipped_catalog
    present = [str(spec.get("shipped")) for spec in world_specs.values() if spec.get("shipped")]
    return {"families": out, "rules": naming_rules(world_dir),
            "shipped": shipped_catalog(present),
            "roles": ROLE_WORDS,
            "limits": {"form": MAX_FORM_CHARS, "meaning": MAX_MEANING_CHARS,
                       "part": MAX_PART_CHARS, "notes": MAX_NOTES_CHARS}}


# ---------------------------------------------------------------------------
# Changing a root
# ---------------------------------------------------------------------------

def add_shipped_tongue(world_dir: str, tongue_id: Any) -> Dict[str, Any]:
    """Give the world a tongue CartoVox ships (world/shipped_tongues.py), in
    one step: the tongue joins the World Brief's tongues, so realms can
    speak it and the next names built in it sound like it, and its whole
    dictionary reads in the Lexicon at once. Adding it twice changes nothing."""
    from .manifest import load_world_brief, save_world_brief
    from .shipped_tongues import data as shipped_data, is_shipped, tongue_record
    from .tongues import MAX_TONGUES, key_for, slug
    tongue_id = str(tongue_id or "").strip().lower()
    if not is_shipped(tongue_id):
        raise KeyError(Text("CartoVox does not ship a tongue called {tongue}", tongue=tongue_id))
    brief = load_world_brief(world_dir) or {}
    naming = brief.get("naming") if isinstance(brief.get("naming"), dict) else {}
    tongues = [row for row in (naming.get("tongues") or []) if isinstance(row, Mapping)]
    meta = shipped_data(tongue_id)
    result = {"family": key_for(tongue_id), "label": meta["name"], "roots": len(meta["roots"])}
    for row in tongues:
        if row.get("shipped") == tongue_id:
            return {**result, "family": key_for(slug(row.get("id") or row.get("name"))),
                    "added": False}
    if len(tongues) >= MAX_TONGUES:
        raise ValueError(Text("A world has at most {count} tongues; remove one to add {tongue}",
                              count=MAX_TONGUES, tongue=meta["name"]))
    record = tongue_record(tongue_id)
    taken = {slug(row.get("id") or row.get("name")) for row in tongues}
    if record["id"] in taken:
        record["id"] = next(f"{tongue_id}-{n}" for n in range(2, 99) if f"{tongue_id}-{n}" not in taken)
    naming = {**naming, "tongues": [*tongues, record]}
    save_world_brief(world_dir, {**brief, "naming": naming})
    return {**result, "family": key_for(record["id"]), "added": True}


def _described_tongue(raw: Any) -> Dict[str, Any]:
    """The tongue an author describes in the Lexicon: a name, the languages it
    sounds like in a sentence, and words they like."""
    from .tongues import flavours_from_text, normalise_tongue
    raw = raw if isinstance(raw, Mapping) else {}
    if not str(raw.get("name") or "").strip():
        raise ValueError("Give the tongue a name.")
    record = normalise_tongue({"name": raw.get("name"), "notes": raw.get("notes"),
                               "samples": raw.get("samples"),
                               "flavours": flavours_from_text(raw.get("notes"))})
    if not record:
        raise ValueError("Give the tongue a name with letters A to Z in it.")
    if not record["flavours"]:
        raise ValueError("Name at least one language it sounds like, such as Welsh or Arabic.")
    return record


def tongue_names(world_dir: str, raw: Any) -> List[Dict[str, Any]]:
    """Names in the tongue described, before it joins the world."""
    from .manifest import load_world_brief
    from .tongues import preview
    naming = (load_world_brief(world_dir) or {}).get("naming")
    limit = naming.get("max_syllables") if isinstance(naming, Mapping) else None
    return preview(_described_tongue(raw), count=12, max_syllables=limit)["names"]


def define_tongue(world_dir: str, raw: Any) -> Dict[str, Any]:
    """Give a built world a tongue of the author's own. The World Brief holds
    it from then on, so realms and places can speak it and its roots read in
    the Lexicon at once."""
    from .manifest import load_world_brief, save_world_brief
    from .tongues import MAX_TONGUES, key_for, slug
    record = _described_tongue(raw)
    brief = load_world_brief(world_dir) or {}
    naming = brief.get("naming") if isinstance(brief.get("naming"), dict) else {}
    tongues = [row for row in (naming.get("tongues") or []) if isinstance(row, Mapping)]
    if any(slug(row.get("id") or row.get("name")) == record["id"] for row in tongues):
        raise ValueError(Text("This world already has a tongue called {tongue}.", tongue=record["name"]))
    if len(tongues) >= MAX_TONGUES:
        raise ValueError(Text("A world has at most {count} tongues; remove one to add {tongue}",
                              count=MAX_TONGUES, tongue=record["name"]))
    save_world_brief(world_dir, {**brief, "naming": {**naming, "tongues": [*tongues, record]}})
    return {"family": key_for(record["id"]), "label": record["name"]}


def _family_spec(world_dir: str, family: str) -> Dict[str, Any]:
    base, _world = _base_specs(world_dir)
    if family not in base:
        raise KeyError(Text("This world has no tongue called {tongue}", tongue=family))
    return base[family]


def edit(world_dir: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    """One change to one root that is metadata only: meaning, lock, add,
    remove; or ``forms``, a built-in tongue's given-name endings (``forms``
    in the body; null gives the tongue back its own)."""
    action = str(body.get("action") or "").strip().lower()
    if action not in ACTIONS or action in ("respell", "import"):
        raise ValueError("action must be meaning, restore, lock, unlock, add, remove or forms")
    family = str(body.get("family") or "")
    if action == "forms":
        from .given_forms import set_family_forms
        forms = body.get("forms")
        if forms is not None and not isinstance(forms, Mapping):
            raise ValueError("forms must be an object or null")
        return {"family": family, "action": action, "forms": set_family_forms(world_dir, family, forms)}
    spec = _family_spec(world_dir, family)
    data = load(world_dir)
    entries = data["families"].setdefault(family, {"roots": {}})["roots"]
    dictionary = _dictionary(spec, entries)
    if action == "add":
        form = clean_form(body.get("form"))
        if form in dictionary or form in _aliases(entries):
            raise ValueError(f"{form.title()} is already a root of this tongue")
        if sum(1 for entry in entries.values() if entry.get("added")) >= MAX_ADDED:
            raise ValueError(Text("A tongue takes at most {count} added roots", count=MAX_ADDED))
        meaning = clean_meaning(body.get("meaning"))
        if not meaning:
            raise ValueError("Say what the new root means")
        role = str(body.get("role") or "stem")
        if role not in ROLES:
            raise ValueError("role must be prefix, stem or suffix")
        entries[form] = {"added": True, "form": form, "meaning": meaning, "role": role,
                         "tags": _tags_for(meaning)}
        key = form
    else:
        key = str(body.get("root") or "").lower()
        if key not in dictionary:
            raise KeyError(f"This tongue has no root {key!r}")
        entry = entries.setdefault(key, {})
        if action in ("meaning", "restore", "remove") and entry.get("locked"):
            raise ValueError(f"{dictionary[key]['form'].title()} is locked; unlock it first")
        if action == "meaning":
            meaning = clean_meaning(body.get("meaning"))
            if not meaning:
                raise ValueError("A root needs a meaning; restore it instead of emptying it")
            if not entry.get("added") and meaning == dictionary[key]["generated_meaning"]:
                entry.pop("meaning", None)
            else:
                entry["meaning"] = meaning
        elif action == "restore":
            if entry.get("added"):
                raise ValueError("An added root has no generated meaning to restore")
            entry.pop("meaning", None)
        elif action == "lock":
            entry["locked"] = True
        elif action == "unlock":
            entry.pop("locked", None)
        elif action == "remove":
            if not entry.get("added"):
                raise ValueError("Only a root you added can be removed; lock or respell this one")
            del entries[key]
        if key in entries and not entries[key]:
            del entries[key]
    save(world_dir, data)
    return {"family": family, "root": key, "action": action}


def _find_root(low: str, form: str, start: int) -> Optional[Tuple[int, int, int, int]]:
    """Where one root sits in a name, from ``start``: (begin, end, head, tail).

    The glue that joins roots (world/names._glue) may drop the vowel where
    two meet, from the end of one or the start of the next, and may put a
    linking vowel, a hyphen or an apostrophe between them; ``head`` and
    ``tail`` say which letters of the root the name lost.
    """
    form = form.lower().strip("'-")
    if not form:
        return None
    variants = [(form, 0, 0)]
    if len(form) > 2 and form[-1] in _VOWELS:
        variants.append((form[:-1], 0, 1))
    if len(form) > 2 and form[0] in _VOWELS:
        variants.append((form[1:], 1, 0))
    for skip in range(3):
        if skip and not all(ch in _VOWELS + _JOINERS for ch in low[start:start + skip]):
            break
        at = start + skip
        for text, head, tail in variants:
            if low.startswith(text, at):
                return at, at + len(text), head, tail
    return None


def respelled_stem(stem: str, roots: List[Mapping[str, Any]], index: int, form: str) -> Optional[str]:
    """``stem`` with its ``index``-th root spelled ``form``, or None when the
    glue wore the root past finding."""
    low, cursor = stem.lower(), 0
    for position, root in enumerate(roots):
        hit = _find_root(low, str(root.get("form") or ""), cursor)
        if hit is None:
            if position == index:
                return None
            continue
        begin, end, head, tail = hit
        cursor = end
        if position != index:
            continue
        chunk = form.lower()
        if head and chunk[:1] in _VOWELS and len(chunk) > 2:
            chunk = chunk[1:]
        if tail and chunk[-1:] in _VOWELS and len(chunk) > 2:
            chunk = chunk[:-1]
        if stem[begin:begin + 1].isupper():
            chunk = chunk[:1].upper() + chunk[1:]
        return stem[:begin] + chunk + stem[end:]
    return None


def respell_plan(world_dir: str, family: str, key: str, form: Any) -> Dict[str, Any]:
    """What respelling one root would rename, name by name. Writes nothing."""
    from .naming import load_name_choices
    spec = _family_spec(world_dir, family)
    data = load(world_dir)
    entries = data["families"].get(family, {}).get("roots", {})
    dictionary = _dictionary(spec, entries)
    key = str(key or "").lower()
    if key not in dictionary:
        raise KeyError(f"This tongue has no root {key!r}")
    root = dictionary[key]
    if root["locked"]:
        raise ValueError(f"{root['form'].title()} is locked; unlock it first")
    new_form = clean_form(form)
    if new_form == root["form"]:
        raise ValueError("That is how the root is spelled already")
    # Names are built on a generated root, and on an added one unless it is
    # a phrase; a respelling they would be renamed through must still glue.
    if not _is_compoundable_morpheme(new_form) and (
            not root["added"] or _is_compoundable_morpheme(root["form"])):
        raise ValueError(Text("Names are built on this root, so its spelling must be one word of "
                              "2 to {count} letters; add a phrase as a root of its own",
                              count=MAX_MORPHEME_CHARS))
    aliases = _aliases(entries)
    taken = aliases.get(new_form, new_form)
    if taken in dictionary and taken != key:
        raise ValueError(f"{new_form.title()} is already a root of this tongue")
    spellings = {key, root["form"], *root["was"]}
    names = _names(world_dir)
    records = name_records(world_dir, names)
    choices = (load_name_choices(world_dir).get("entities") or {})
    existing = {record["name"].casefold() for record in records}
    registry = read_json(os.path.join(world_dir, "name_registry.json"), {}) or {}
    existing |= {str(row.get("canonical")).casefold() for row in (registry.get("records") or [])
                 if isinstance(row, Mapping) and row.get("canonical")}
    renames, planned = [], set()
    for record in records:
        if record["lang"] != family:
            continue
        index = next((i for i, part in enumerate(record["roots"])
                      if part["form"].lower() in spellings), None)
        if index is None:
            continue
        row = {"id": record["id"], "bucket": record["bucket"], "key": record["key"],
               "name": record["name"], "kind": record["kind"], "gloss": record["gloss"],
               "to": None, "status": "ok", "note": ""}
        renames.append(row)
        if record["bucket"] == "world":
            row.update(status="world", note="the world's own name; rename it on its dashboard")
            continue
        stem = record["stem"]
        written = data["names"].get(record["id"])
        # A name an earlier respelling wrote carries the stem it wrote; any
        # other name that is not the generated one is the author's own.
        chosen = (choices.get(record["id"]) or {}).get("selected")
        if written and written["name"] == record["name"]:
            stem = written["stem"]
        elif record["renamed"] or (chosen and chosen != record["generated"]) \
                or record["name"] != record["generated"]:
            row.update(status="yours", note="you renamed it; your name is left as it is")
            continue
        if not stem or stem not in record["name"]:
            row.update(status="yours", note="you renamed it; your name is left as it is")
            continue
        index_roots = [dict(part, form=(root["form"] if part["form"].lower() in spellings
                                        else part["form"])) for part in record["roots"]]
        # The stem is spelled with the root's current form; find that.
        new_stem = respelled_stem(stem, index_roots, index, new_form)
        if new_stem is None:
            new_stem = respelled_stem(stem, record["roots"], index, new_form)
        if new_stem is None:
            row.update(status="worn", note="the root is worn down in this name; rename it by hand")
            continue
        if new_stem == stem:
            row.update(status="same", note="the name drops the letters that change, so it reads the same")
            continue
        new_name = record["name"].replace(stem, new_stem, 1)
        row["to"], row["stem"] = new_name, new_stem
        if new_name.casefold() in existing or new_name.casefold() in planned:
            row.update(status="clash", note=f"{new_name} is already a name in this world")
            continue
        planned.add(new_name.casefold())
    plan = {"family": family, "root": key, "from": root["form"], "to": new_form,
            "renames": renames,
            "counts": {status: sum(1 for row in renames if row["status"] == status)
                       for status in ("ok", "same", "yours", "worn", "clash", "world")}}
    plan["plan_token"] = _state_digest(world_dir, {
        "action": "respell", "family": family, "root": key, "from": root["form"],
        "to": new_form,
        "renames": [[row["id"], row["name"], row["to"], row["status"]] for row in renames],
    })
    return plan


def respell(world_dir: str, family: str, key: str, form: Any,
            skip: Iterable[str] = (), plan_token: Any = None) -> Dict[str, Any]:
    """Respell a root and say which names to rename; the caller applies them.

    Returns the plan, the name choices to lock (``selections``, each with
    the name's meaning so it keeps it) and the natural-region renames.
    """
    from .naming import load_name_choices
    plan = respell_plan(world_dir, family, key, form)
    if plan_token is not None and plan_token != plan.get("plan_token"):
        raise Conflict(Text("The tongue or its names changed since this preview. "
                            "Preview the renames again."))
    choices = (load_name_choices(world_dir).get("entities") or {})
    data = load(world_dir)
    entries = data["families"].setdefault(family, {"roots": {}})["roots"]
    entry = entries.setdefault(plan["root"], {})
    previous = entry.get("form") or plan["root"]
    if previous != plan["to"]:
        entry["was"] = list(dict.fromkeys([*(entry.get("was") or []), previous]))[:12]
    if plan["to"] == plan["root"] and not entry.get("added"):
        entry.pop("form", None)
    else:
        entry["form"] = plan["to"]
    skipped = set(skip or ())
    selections, regions = [], {}
    for row in plan["renames"]:
        if row["status"] != "ok" or row["id"] in skipped:
            continue
        if row["bucket"] == REGION_BUCKET:
            regions[row["key"]] = row["to"]
        else:
            # A respelling is still a generated name: its meaning must keep
            # following the roots. Only a meaning the author typed is carried
            # across as an author's meaning.
            choice = choices.get(row["id"]) or {}
            authored = (choice.get("meaning") if "meaning" in choice
                        and choice.get("meaning_from") != "generated" else None)
            selection = {"entity_id": row["id"], "selected": row["to"]}
            if authored is not None:
                selection["meaning"] = authored
            else:
                selection["respelled_generated"] = True
            selections.append(selection)
        data["names"][row["id"]] = {"name": row["to"], "stem": row["stem"]}
    save(world_dir, data)
    return {**plan, "selections": selections, "regions": regions}


# ---------------------------------------------------------------------------
# Renaming every generated name in one tongue
# ---------------------------------------------------------------------------

def _state_digest(world_dir: str, payload: Any) -> str:
    digest = hashlib.sha256()
    digest.update(json.dumps(payload, sort_keys=True, ensure_ascii=False,
                             default=str).encode("utf-8"))
    for name in _RENAME_STATE_FILES:
        digest.update(b"\0" + name.encode("utf-8") + b"\0")
        try:
            with open(os.path.join(world_dir, name), "rb") as handle:
                while True:
                    block = handle.read(1 << 20)
                    if not block:
                        break
                    digest.update(block)
        except FileNotFoundError:
            digest.update(b"missing")
    return digest.hexdigest()


def _rename_state_digest(world_dir: str, family: str, rows: List[Mapping[str, Any]]) -> str:
    return _state_digest(world_dir, {
        "action": "rename",
        "family": family,
        "rows": [[row.get("id"), row.get("bucket"), row.get("key"), row.get("kind"),
                  row.get("status"), row.get("name"), row.get("to")] for row in rows],
    })


def _rename_skip_status(record: Mapping[str, Any], choices: Mapping[str, Any],
                        renames: Mapping[str, Any]) -> str:
    bucket, key = str(record.get("bucket") or ""), str(record.get("key") or "")
    current = str(record.get("name") or "")
    generated = str(record.get("generated") or "")
    choice = choices.get(str(record.get("id") or "")) or {}
    if not isinstance(choice, Mapping):
        choice = {}
    respelled = bool(choice.get("respelled_generated"))
    if bucket == "world":
        override = renames.get("world")
    elif bucket == REGION_BUCKET:
        override = (renames.get(REGION_RENAME_BUCKET) or {}).get(key) \
            if isinstance(renames.get(REGION_RENAME_BUCKET), Mapping) else None
    else:
        override = (renames.get(bucket) or {}).get(key) \
            if isinstance(renames.get(bucket), Mapping) else None
    override = str(override or "")
    selected = str(choice.get("selected") or "")
    authored = bool(record.get("renamed")) or (
        not respelled and (
            (selected and selected != generated)
            or (generated and current != generated)
            or (override and override != generated)
        )
    )
    if authored:
        return "skipped:author-chosen"
    if choice.get("locked"):
        return "skipped:locked"
    return ""


def _rename_existing_names(world_dir: str, records: Iterable[Mapping[str, Any]]) -> set:
    taken: set = set()

    def add(value: Any) -> None:
        if isinstance(value, str) and value.strip():
            taken.add(value.casefold())

    for record in records:
        add(record.get("name"))
    registry = read_json(os.path.join(world_dir, "name_registry.json"), {}) or {}
    for row in registry.get("records") or []:
        if isinstance(row, Mapping):
            add(row.get("canonical"))
    names = _names(world_dir)
    for bucket in ("world", "continents", "oceans", "waters", "ranges", "rivers",
                   "rivers_far", "lakes", "deserts", "cities", "realms", "powers",
                   "cultures", "demonyms", "peoples", "built", "peaks"):
        value = names.get(bucket)
        if isinstance(value, Mapping):
            for item in value.values():
                add(item)
        else:
            add(value)
    report = read_json(os.path.join(world_dir, "physiography.json"), {}) or {}
    for row in report.get("regions") or []:
        if isinstance(row, Mapping):
            add(row.get("name"))
    return taken


def _rename_family_signature(world_dir: str, family: str) -> str:
    base, _world = _base_specs(world_dir)
    entries = families(world_dir).get(family, {})
    payload = json.dumps({"family": family, "entries": entries,
                          "spec": base.get(family, {})},
                         sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _redraw_plan(world_dir: str, family: str) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]:
    from .manifest import load_manifest
    from .naming import load_name_choices
    family = str(family or "").strip()
    if not family:
        raise ValueError(Text("Choose a tongue to rename names with"))
    _family_spec(world_dir, family)
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    names = summary.get("names") if isinstance(summary, Mapping) else None
    records = name_records(world_dir, names if isinstance(names, Mapping) else None)
    family_records = [record for record in records if record.get("lang") == family]
    choices = load_name_choices(world_dir).get("entities") or {}
    overrides = read_json(os.path.join(world_dir, "lore_overrides.json"), {}) or {}
    renames = overrides.get("renames") if isinstance(overrides, Mapping) else {}
    renames = renames if isinstance(renames, Mapping) else {}
    skip_status: Dict[str, str] = {}
    active: List[Dict[str, Any]] = []
    for record in family_records:
        status = _rename_skip_status(record, choices, renames)
        skip_status[record["id"]] = status
        if not status:
            active.append(record)
    data = load(world_dir)
    stored = (data.get("redrawn") or {}).get(family) or {}
    stored_names = stored.get("names") if isinstance(stored, Mapping) else {}
    stored_names = stored_names if isinstance(stored_names, Mapping) else {}
    stored_current = bool(stored_names) and stored.get("signature") == _rename_family_signature(world_dir, family)
    outcomes: Dict[str, Dict[str, Any]] = {}
    redraw_active: List[Dict[str, Any]] = []
    for record in active:
        if stored_current and str(stored_names.get(record["id"]) or "") == record["name"]:
            outcomes[record["id"]] = {
                "status": "unchanged", "to": record["name"], "new_record": None,
                "note": Text("The new name is the same as the current name."),
            }
        else:
            redraw_active.append(record)
    taken = _rename_existing_names(world_dir, records)
    fresh: Dict[str, Dict[str, Any]] = {}
    claimed = set()
    seed = (load_manifest(world_dir) or {}).get("seed")
    if seed is None:
        seed = (read_json(os.path.join(world_dir, "world_config.json"), {}) or {}).get("seed")
    try:
        seed = int(seed or 0)
    except (TypeError, ValueError):
        seed = 0
    from .names import Language, _stable_hash, installed_tongues
    from .tongues import specs_from_world_dir
    import numpy as np
    with installed_tongues(specs_from_world_dir(world_dir)):
        try:
            language = Language(family, seed)
        except KeyError as exc:
            raise KeyError(Text("This world has no tongue called {tongue}", tongue=family)) from exc
        ordered = sorted(redraw_active, key=lambda row: (str(row.get("bucket") or ""),
                                                         str(row.get("key") or ""), str(row.get("id") or "")))
        for record in ordered:
            kind = str(record.get("kind") or record.get("bucket") or "continent")
            rng = np.random.default_rng(_stable_hash(("lexicon-rename", family, record["id"])) % (2 ** 63))
            chosen = None
            rejected: List[str] = []
            own = record["name"].casefold()
            for _attempt in range(MAX_RENAME_DRAWS):
                draft = language.draft(rng, kind)
                candidate = str(draft[0] or "")
                if not candidate:
                    continue
                folded = candidate.casefold()
                if folded == own and own not in claimed:
                    chosen = ("unchanged", candidate, draft)
                    claimed.add(own)
                    break
                if folded in taken or folded in claimed:
                    rejected.append(candidate)
                    continue
                chosen = ("ok", candidate, draft)
                taken.add(folded)
                break
            if chosen is None:
                proposal = rejected[-1] if rejected else None
                outcomes[record["id"]] = {
                    "status": "collision", "to": proposal, "new_record": None,
                    "note": Text("Every new name tried is already used in this world."),
                }
                continue
            status, candidate, draft = chosen
            made = language.record(kind, draft)
            if status == "unchanged":
                to = record["name"]
            else:
                to = candidate
            fresh[record["id"]] = made
            outcomes[record["id"]] = {
                "status": status, "to": to, "new_record": made,
                "note": Text("The new name is the same as the current name.") if status == "unchanged" else "",
            }

    rows: List[Dict[str, Any]] = []
    for record in family_records:
        ident = record["id"]
        skipped = skip_status.get(ident) or ""
        if skipped:
            status = skipped
            to = None
            made = None
            note = (Text("You chose this name; it is left as it is.")
                    if skipped == "skipped:author-chosen"
                    else Text("This name is locked; it is left as it is."))
        else:
            outcome = outcomes[ident]
            status = outcome["status"]
            to = outcome["to"]
            made = outcome.get("new_record")
            note = outcome.get("note") or ""
        rows.append({
            "id": ident, "bucket": record["bucket"], "key": record["key"],
            "kind": record.get("kind") or record["bucket"],
            "name": record["name"], "to": to,
            "old_name": record["name"], "new_name": to,
            "old": record["name"], "new": to,
            "status": status,
            "gloss": record.get("gloss") or "",
            "new_gloss": (made.get("gloss") if isinstance(made, Mapping)
                          else (record.get("gloss") or "")),
            "stem": (made.get("stem") if isinstance(made, Mapping)
                     else record.get("stem")),
            "note": note,
        })
    counts = {status: sum(1 for row in rows if row["status"] == status)
              for status in RENAME_STATUSES}
    plan: Dict[str, Any] = {
        "family": family,
        "rows": rows,
        "renames": rows,
        "counts": counts,
    }
    plan["plan_token"] = _rename_state_digest(world_dir, family, rows)
    return plan, fresh


def rename_plan(world_dir: str, family: str) -> Dict[str, Any]:
    """Preview redrawing every generated name in one tongue with its current roots."""
    plan, _fresh = _redraw_plan(world_dir, family)
    return plan


def rename_apply(world_dir: str, family: str, plan_token: Any) -> Dict[str, Any]:
    """Apply a previewed bulk rename as one recorded change."""
    plan, fresh = _redraw_plan(world_dir, family)
    if not isinstance(plan_token, str) or not plan_token or plan_token != plan["plan_token"]:
        raise Conflict(Text("The tongue or its names changed since this preview. "
                            "Preview the renames again."))
    ok_rows = [row for row in plan["rows"] if row["status"] == "ok"]
    if not ok_rows:
        return {"family": plan["family"], "plan": plan, "renamed": 0, "applied": [],
                "counts": plan["counts"], "lore_changes": {}, "incomplete": []}

    summary_path = os.path.join(world_dir, "world_summary.json")
    summary = read_json(summary_path, {}) or {}
    if not isinstance(summary, dict):
        summary = {}
    names = summary.get("names")
    names = copy.deepcopy(names) if isinstance(names, dict) else copy.deepcopy(_names(world_dir))
    etymologies = names.setdefault("etymology", {})
    for row in ok_rows:
        made = fresh.get(row["id"])
        if not isinstance(made, Mapping):
            continue
        etymologies.setdefault(row["bucket"], {})[row["key"]] = copy.deepcopy(dict(made))
    summary["names"] = names
    atomic_write_json(summary_path, summary)

    from .lore_override import get_lore_overrides, reapply_to_world, save_lore_overrides
    overrides = get_lore_overrides(world_dir)
    renames = overrides.setdefault("renames", {})
    for row in ok_rows:
        bucket, key, to = row["bucket"], row["key"], row["to"]
        if bucket == "world":
            renames["world"] = to
        elif bucket == REGION_BUCKET:
            renames.setdefault(REGION_RENAME_BUCKET, {})[key] = to
        else:
            renames.setdefault(bucket, {})[key] = to
    save_lore_overrides(world_dir, overrides)

    try:
        from .nations import follow_rename
        for row in ok_rows:
            if row["id"].startswith(("realms:C", "cities:C")):
                follow_rename(world_dir, row["id"], row["to"])
    except (OSError, TypeError, ValueError) as exc:
        print(f"Warning: the realm roster did not follow a rename: {exc}")

    from .manager import invalidate_search_index, lore_changes
    before = read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}
    incomplete: List[str] = []
    lore = reapply_to_world(world_dir, incomplete=incomplete)
    changes = lore_changes(before, lore)
    data = load(world_dir)
    redrawn = data.setdefault("redrawn", {})
    redrawn[plan["family"]] = {
        "signature": _rename_family_signature(world_dir, plan["family"]),
        "names": {row["id"]: (row["to"] if row["status"] == "ok" else row["name"])
                  for row in plan["rows"]
                  if row["status"] in ("ok", "unchanged")},
    }
    save(world_dir, data)
    from .manifest import record_revision
    from .names import family_label, installed_tongues
    from .tongues import specs_from_world_dir
    with installed_tongues(specs_from_world_dir(world_dir)):
        label = family_label(plan["family"])
    count = len(ok_rows)
    record_revision(
        world_dir, kind="name_choice",
        label=Text("Renamed {count} generated names with {tongue}", count=count, tongue=label),
        resolved_config=read_json(os.path.join(world_dir, "world_config.json"), {}),
        extra={"name_count": count},
    )
    invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
    return {
        "family": plan["family"], "plan": plan, "renamed": count,
        "applied": [{"id": row["id"], "to": row["to"]} for row in ok_rows],
        "counts": plan["counts"], "lore_changes": changes, "incomplete": incomplete,
    }


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------

_HEADWORD_COLUMNS = frozenset({
    "headword", "root", "word", "form", "term", "entry", "lemma", "lexeme", "stem",
})
_MEANING_COLUMNS = frozenset({
    "meaning", "gloss", "definition", "def", "translation", "english", "sense",
})
_PART_COLUMNS = frozenset({
    "part_of_speech", "part", "pos", "speech", "category", "word_class", "class", "grammar",
})
_NOTES_COLUMNS = frozenset({
    "notes", "note", "comment", "comments", "remarks", "remark", "usage", "etymology", "description",
})
_ROLE_COLUMNS = frozenset({"role", "roles", "position", "goes", "slot"})
_TONGUE_COLUMNS = frozenset({"tongue", "family", "language", "lang"})
_TAGS_COLUMNS = frozenset({"tags", "tag", "topics", "topic"})
_VARIANT_COLUMNS = frozenset({"variants", "variant", "alternates", "aliases", "spellings"})
_JSON_LIST_KEYS = ("entries", "words", "roots", "lexicon", "dictionary", "items")
_KV_LINE = re.compile(r"^([^=\t\r\n]{1,80}?)\s*=\s*(.+)$")


def _norm_header(name: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(name or "").strip().lower()).strip("_")


def _merge_variants_note(headword: str, variants: Any, notes: Optional[str]) -> Optional[str]:
    if variants is None:
        return notes
    if isinstance(variants, str):
        raw_items = re.split(r"\s*/\s*|[;,]+", variants)
    elif isinstance(variants, Iterable) and not isinstance(variants, (bytes, bytearray, Mapping)):
        raw_items = [str(item) for item in variants]
    else:
        return notes
    hw_cf = str(headword or "").strip().casefold()
    distinct: List[str] = []
    seen = {hw_cf} if hw_cf else set()
    for item in raw_items:
        cand = " ".join(str(item or "").split())
        if not cand:
            continue
        cf = cand.casefold()
        if cf not in seen:
            seen.add(cf)
            distinct.append(cand)
    if not distinct:
        return notes
    v_note = "Variants: " + ", ".join(distinct)
    base = str(notes or "").strip()
    if base:
        return f"{base}; {v_note}"
    return v_note


def _split_imported_headword(raw_headword: str) -> Tuple[str, str]:
    cleaned = str(raw_headword or "").strip().strip(",;:")
    paren = ""
    match = re.match(r"^([^(]+?)\s*\((.*)$", cleaned)
    if match:
        cleaned = match.group(1).strip().rstrip(",;:")
        paren = match.group(2).strip().rstrip(")").strip()
    cleaned = re.sub(r"\s*-\s*", "-", cleaned)
    return cleaned, paren


def _merge_text_semi(a: str, b: str, cleaner) -> str:
    if not b:
        return a
    if not a:
        return cleaner(b)
    parts_cf = {p.strip().casefold() for p in a.split(";") if p.strip()}
    b_cf = b.casefold()
    if b_cf in parts_cf:
        return a
    return cleaner(f"{a}; {b}")


def _clean_role(value: Any) -> str:
    if isinstance(value, Iterable) and not isinstance(value, (str, bytes, bytearray, Mapping)):
        parts = [str(item or "").strip().lower() for item in value]
    else:
        parts = re.split(r"[/,;\s]+", str(value or "").strip().lower())
    valid = [item for item in parts if item in ROLES]
    if "stem" in valid:
        return "stem"
    return valid[0] if valid else ""


def _detect_format(text: str, fmt: str, filename: str) -> str:
    fmt = str(fmt or "auto").strip().lower()
    if fmt not in IMPORT_FORMATS:
        raise ValueError("format must be auto, csv, tsv, json or kv")
    if fmt != "auto":
        return fmt
    lower_name = str(filename or "").strip().lower()
    if lower_name.endswith(".json"):
        return "json"
    if lower_name.endswith((".tsv", ".tab")):
        return "tsv"
    if lower_name.endswith(".csv"):
        return "csv"
    stripped = text.lstrip()
    if stripped.startswith(("{", "[")):
        return "json"
    sample = [line.strip() for line in stripped.splitlines()
              if line.strip() and not line.lstrip().startswith("#")][:12]
    if sample and not any("\t" in line for line in sample):
        # A comma before the "=" is a CSV row whose meaning holds an "=".
        kv_hits = sum(1 for line in sample
                      if (match := _KV_LINE.match(line)) and "," not in match.group(1))
        if kv_hits >= max(1, (len(sample) + 1) // 2):
            return "kv"
    for line in sample:
        return "tsv" if "\t" in line else "csv"
    return "csv"


def _pick_key(mapping: Mapping[str, Any], aliases: Iterable[str]) -> Tuple[bool, Any]:
    lowered = {_norm_header(k): v for k, v in mapping.items()}
    for key in aliases:
        if key in lowered:
            return True, lowered[key]
    return False, None


def _row_from_mapping(item: Mapping[str, Any], row_number: int,
                      default_tongue: Optional[str] = None) -> Dict[str, Any]:
    _has_hw, headword = _pick_key(item, _HEADWORD_COLUMNS)
    _has_m, meaning = _pick_key(item, _MEANING_COLUMNS)
    has_part, part = _pick_key(item, _PART_COLUMNS)
    has_notes, notes = _pick_key(item, _NOTES_COLUMNS)
    has_role, role = _pick_key(item, _ROLE_COLUMNS)
    has_tags, tags = _pick_key(item, _TAGS_COLUMNS)
    has_tongue, tongue = _pick_key(item, _TONGUE_COLUMNS)
    has_variants, variants = _pick_key(item, _VARIANT_COLUMNS)
    hw_str = "" if headword is None else str(headword)
    notes_val = ("" if notes is None else str(notes)) if has_notes else None
    if has_variants:
        notes_val = _merge_variants_note(hw_str, variants, notes_val)
    return {
        "row_number": row_number,
        "headword": hw_str,
        "meaning": "" if meaning is None else str(meaning),
        "part": ("" if part is None else str(part)) if has_part else None,
        "notes": notes_val,
        "role": role if has_role else None,
        "tags": tags if has_tags else None,
        "tongue": (str(tongue).strip() if tongue is not None else "") if has_tongue else default_tongue,
    }


def _parse_json_entries(text: str) -> List[Dict[str, Any]]:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"The word list is not valid JSON: {exc.msg}") from exc
    rows: List[Dict[str, Any]] = []

    def append_item(item: Any, default_tongue: Optional[str] = None) -> None:
        idx = len(rows) + 1
        if isinstance(item, Mapping):
            rows.append(_row_from_mapping(item, idx, default_tongue=default_tongue))
        elif isinstance(item, list) and item:
            rows.append({
                "row_number": idx,
                "headword": "" if item[0] is None else str(item[0]),
                "meaning": "" if len(item) < 2 or item[1] is None else str(item[1]),
                "part": ("" if item[2] is None else str(item[2])) if len(item) >= 3 else None,
                "notes": ("" if item[3] is None else str(item[3])) if len(item) >= 4 else None,
                "role": None, "tags": None, "tongue": default_tongue,
            })
        else:
            raise ValueError("Each JSON entry must be an object or a list of fields")

    if isinstance(payload, list):
        for item in payload:
            append_item(item)
    elif isinstance(payload, Mapping):
        if isinstance(payload.get("families"), list):
            for fam in payload["families"]:
                if not isinstance(fam, Mapping):
                    continue
                tongue_tag = str(fam.get("id") or fam.get("label") or "").strip() or None
                items = fam.get("entries")
                if not isinstance(items, list):
                    items = fam.get("roots")
                if isinstance(items, list):
                    for item in items:
                        append_item(item, default_tongue=tongue_tag)
        else:
            list_items = None
            for key in _JSON_LIST_KEYS:
                if isinstance(payload.get(key), list):
                    list_items = payload[key]
                    break
            if list_items is not None:
                default_tongue = str(payload.get("tongue") or payload.get("family") or "").strip() or None
                for item in list_items:
                    append_item(item, default_tongue=default_tongue)
            else:
                for idx, (headword, value) in enumerate(payload.items(), start=1):
                    if isinstance(value, Mapping):
                        row = _row_from_mapping(value, idx)
                        if not row["headword"]:
                            row["headword"] = str(headword)
                        rows.append(row)
                    elif isinstance(value, str):
                        rows.append({
                            "row_number": idx, "headword": str(headword), "meaning": value,
                            "part": None, "notes": None, "role": None, "tags": None, "tongue": None,
                        })
                    else:
                        raise ValueError("JSON word list entries must be strings or objects")
    else:
        raise ValueError("JSON word list must be a list or an object")
    return rows


def _parse_delimited_entries(text: str, delimiter: str) -> List[Dict[str, Any]]:
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    raw_rows: List[Tuple[int, List[str]]] = []
    for line_no, cells in enumerate(reader, start=1):
        if not any(str(cell).strip() for cell in cells):
            continue
        raw_rows.append((line_no, cells))
    if not raw_rows:
        return []
    first_cells = [_norm_header(cell) for cell in raw_rows[0][1]]
    has_header = any(col in _HEADWORD_COLUMNS or col in _MEANING_COLUMNS for col in first_cells)
    col_map: Dict[str, int] = {}
    data_rows = raw_rows
    if has_header:
        alias_groups = (
            ("headword", _HEADWORD_COLUMNS),
            ("meaning", _MEANING_COLUMNS),
            ("part", _PART_COLUMNS),
            ("notes", _NOTES_COLUMNS),
            ("role", _ROLE_COLUMNS),
            ("tags", _TAGS_COLUMNS),
            ("tongue", _TONGUE_COLUMNS),
            ("variants", _VARIANT_COLUMNS),
        )
        for field, aliases in alias_groups:
            for idx, col in enumerate(first_cells):
                if col in aliases and field not in col_map:
                    col_map[field] = idx
                    break
        data_rows = raw_rows[1:]
    else:
        col_map = {"headword": 0, "meaning": 1}
        width = max(len(cells) for _line_no, cells in raw_rows)
        if width >= 3:
            col_map["part"] = 2
        if width >= 4:
            col_map["notes"] = 3

    def cell_at(cells: List[str], field: str) -> Optional[str]:
        idx = col_map.get(field)
        if idx is None:
            return None
        return cells[idx] if idx < len(cells) else ""

    out: List[Dict[str, Any]] = []
    for line_no, cells in data_rows:
        tongue = cell_at(cells, "tongue")
        headword = cell_at(cells, "headword") or ""
        notes_val = cell_at(cells, "notes")
        variants_val = cell_at(cells, "variants")
        if variants_val is not None:
            notes_val = _merge_variants_note(headword, variants_val, notes_val)
        out.append({
            "row_number": line_no,
            "headword": headword,
            "meaning": cell_at(cells, "meaning") or "",
            "part": cell_at(cells, "part"),
            "notes": notes_val,
            "role": cell_at(cells, "role"),
            "tags": cell_at(cells, "tags"),
            "tongue": tongue.strip() if tongue is not None else None,
        })
    return out


def _parse_kv_entries(text: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = _KV_LINE.match(line)
        if match:
            left, right = match.group(1).strip(), match.group(2).strip()
            parts = [p.strip() for p in left.split("/") if p.strip()]
            headword = parts[0] if parts else left
            notes_val = _merge_variants_note(headword, left, None) if len(parts) > 1 else None
            out.append({
                "row_number": line_no,
                "headword": headword,
                "meaning": right,
                "part": None,
                "notes": notes_val,
                "role": None,
                "tags": None,
                "tongue": None,
            })
        else:
            out.append({
                "row_number": line_no,
                "headword": line,
                "meaning": "",
                "part": None,
                "notes": None,
                "role": None,
                "tags": None,
                "tongue": None,
            })
    return out


def parse_word_list(text: str, *, fmt: str = "auto",
                    filename: str = "") -> Tuple[str, List[Dict[str, Any]]]:
    """Parse a CSV, TSV, JSON or ``word = meaning`` word list into normalised raw rows."""
    if not isinstance(text, str):
        raise ValueError("Word list text is required")
    cleaned = text.lstrip("\ufeff")
    if not cleaned.strip():
        raise ValueError("Choose a file or paste a word list to import")
    detected = _detect_format(cleaned, fmt, filename)
    if detected == "json":
        rows = _parse_json_entries(cleaned)
    elif detected == "kv":
        rows = _parse_kv_entries(cleaned)
    else:
        rows = _parse_delimited_entries(cleaned, "\t" if detected == "tsv" else ",")
    if not rows:
        raise ValueError("The word list has no entries")
    if len(rows) > MAX_IMPORT_ROWS:
        raise ValueError(Text("Import at most {count} rows at a time", count=MAX_IMPORT_ROWS))
    return detected, rows


def _filter_target_tongue(rows: List[Dict[str, Any]], family: str,
                          label: str) -> Tuple[List[Dict[str, Any]], int]:
    """When a multi-tongue export is imported into one tongue, keep only
    the matching tongue's rows; a single-tongue export imports into whichever
    tongue the author chose."""
    targets = {family.casefold(), label.casefold()}
    tongues = {str(r["tongue"]).strip().casefold() for r in rows if str(r.get("tongue") or "").strip()}
    if len(tongues) > 1 and tongues & targets:
        kept = [r for r in rows if str(r.get("tongue") or "").strip().casefold() in targets]
        return kept, len(rows) - len(kept)
    return rows, 0


def import_plan(world_dir: str, family: str, text: str, *, fmt: str = "auto",
                filename: str = "", on_duplicate: str = "update") -> Dict[str, Any]:
    """Preview importing a CSV, TSV, JSON or ``word = meaning`` dictionary into one tongue. Writes nothing."""
    from .names import family_label, installed_tongues
    on_duplicate = str(on_duplicate or "update").strip().lower()
    if on_duplicate not in DUPLICATE_MODES:
        raise ValueError("on_duplicate must be update, skip or merge")
    spec = _family_spec(world_dir, family)
    _base, world_specs = _base_specs(world_dir)
    with installed_tongues(world_specs):
        label = family_label(family)
    detected, raw_rows = parse_word_list(text, fmt=fmt, filename=filename)
    scoped_rows, ignored_other = _filter_target_tongue(raw_rows, family, label)

    data = load(world_dir)
    entries = data["families"].get(family, {}).get("roots", {})
    dictionary = _dictionary(spec, entries)
    aliases = _aliases(entries)
    existing_added = sum(1 for entry in entries.values() if entry.get("added"))

    # Pass 1: clean every row and resolve duplicate headwords inside the file.
    prepared: List[Dict[str, Any]] = []
    seen_index: Dict[str, int] = {}
    for raw in scoped_rows:
        raw_headword = str(raw.get("headword") or "").strip()
        cleaned_headword, paren_note = _split_imported_headword(raw_headword)
        raw_notes = raw.get("notes")
        combined_notes = clean_notes(raw_notes) if raw_notes is not None else ""
        if paren_note:
            combined_notes = _merge_text_semi(combined_notes, paren_note, clean_notes)
        row: Dict[str, Any] = {
            "row_number": int(raw["row_number"]),
            "headword": raw_headword,
            "form": "",
            "meaning": clean_meaning(raw.get("meaning")),
            "part": clean_part(raw.get("part")) if raw.get("part") is not None else "",
            "notes": combined_notes,
            "role": _clean_role(raw.get("role")) if raw.get("role") is not None else "",
            "tags": clean_tags(raw.get("tags")) if raw.get("tags") is not None else [],
            "action": "pending",
            "reason": "",
            "changes": {},
            "duplicate": False,
        }
        try:
            form = clean_form(cleaned_headword)
        except ValueError:
            row["action"] = "skip"
            row["reason"] = "invalid_headword"
            prepared.append(row)
            continue
        row["form"] = form
        existing_key = aliases.get(form, form)
        in_tongue = existing_key in dictionary
        dedupe_key = existing_key if in_tongue else form
        row["root_key"] = existing_key if in_tongue else form
        row["in_tongue"] = in_tongue

        if dedupe_key in seen_index:
            prior_idx = seen_index[dedupe_key]
            if on_duplicate == "skip":
                row["action"] = "skip"
                row["reason"] = "duplicate_in_file"
                row["duplicate"] = True
                row["duplicate_of"] = prepared[prior_idx]["row_number"]
            elif on_duplicate == "merge":
                prior = prepared[prior_idx]
                row["meaning"] = _merge_text_semi(prior["meaning"], row["meaning"], clean_meaning)
                row["notes"] = _merge_text_semi(prior["notes"], row["notes"], clean_notes)
                if not row["part"] and prior["part"]:
                    row["part"] = prior["part"]
                if not row["role"] and prior["role"]:
                    row["role"] = prior["role"]
                if prior["tags"]:
                    row["tags"] = clean_tags([*prior["tags"], *row["tags"]])
                prior["action"] = "skip"
                prior["reason"] = "merged_in_file"
                prior["duplicate"] = True
                prior["superseded_by"] = row["row_number"]
                seen_index[dedupe_key] = len(prepared)
            else:
                prepared[prior_idx]["action"] = "skip"
                prepared[prior_idx]["reason"] = "superseded_in_file"
                prepared[prior_idx]["duplicate"] = True
                prepared[prior_idx]["superseded_by"] = row["row_number"]
                seen_index[dedupe_key] = len(prepared)
        else:
            seen_index[dedupe_key] = len(prepared)
        prepared.append(row)

    # Pass 2: decide add / update / skip for every active row.
    planned_adds = 0
    for row in prepared:
        if row["action"] == "skip":
            continue
        if row["in_tongue"]:
            row["duplicate"] = True
            current = dictionary[row["root_key"]]
            current_part = current.get("custom_part") or part_of_speech(current["meaning"], current["roles"], current["form"])
            current_notes = current.get("notes") or ""
            if on_duplicate == "skip":
                row["action"] = "skip"
                row["reason"] = "duplicate"
                continue
            if current["locked"]:
                row["action"] = "skip"
                row["reason"] = "locked"
                continue
            if on_duplicate == "merge":
                next_meaning = _merge_text_semi(current["meaning"], row["meaning"], clean_meaning)
                next_notes = _merge_text_semi(current_notes, row["notes"], clean_notes)
            else:
                next_meaning = row["meaning"] or current["meaning"]
                next_notes = row["notes"] if row["notes"] else current_notes
            next_part = row["part"] or current_part
            changes: Dict[str, Dict[str, str]] = {}
            if next_meaning != current["meaning"]:
                changes["meaning"] = {"from": current["meaning"], "to": next_meaning}
            if next_part != current_part:
                changes["part"] = {"from": current_part, "to": next_part}
            if next_notes != current_notes:
                changes["notes"] = {"from": current_notes, "to": next_notes}
            if changes:
                row["action"] = "update"
                row["changes"] = changes
            else:
                row["action"] = "skip"
                row["reason"] = "unchanged"
        else:
            if not row["meaning"]:
                row["action"] = "skip"
                row["reason"] = "missing_meaning"
                continue
            if existing_added + planned_adds >= MAX_ADDED:
                row["action"] = "skip"
                row["reason"] = "limit_reached"
                continue
            planned_adds += 1
            role = row["role"] or (
                "suffix" if row["part"] == "ending" else
                "prefix" if row["part"] == "prefix" else "stem"
            )
            row["role"] = role
            row["part_explicit"] = bool(row["part"])
            if not row["part"]:
                row["part"] = part_of_speech(row["meaning"], [role], row["form"])
            row["action"] = "add"

    counts = {
        "total": len(prepared),
        "add": sum(1 for r in prepared if r["action"] == "add"),
        "update": sum(1 for r in prepared if r["action"] == "update"),
        "skip": sum(1 for r in prepared if r["action"] == "skip"),
        "duplicates": sum(1 for r in prepared if r["duplicate"]),
    }
    return {
        "family": family,
        "label": label,
        "format": detected,
        "on_duplicate": on_duplicate,
        "ignored_other_tongues": ignored_other,
        "counts": counts,
        "rows": prepared,
    }


def apply_import(world_dir: str, family: str, text: str, *, fmt: str = "auto",
                 filename: str = "", on_duplicate: str = "update") -> Dict[str, Any]:
    """Apply a previewed dictionary import to one tongue."""
    plan = import_plan(world_dir, family, text, fmt=fmt, filename=filename,
                       on_duplicate=on_duplicate)
    add_count = plan["counts"]["add"]
    update_count = plan["counts"]["update"]
    skip_count = plan["counts"]["skip"]
    if add_count == 0 and update_count == 0:
        return {**plan, "applied": {"add": 0, "update": 0, "skip": skip_count}}
    spec = _family_spec(world_dir, family)
    data = load(world_dir)
    entries = data["families"].setdefault(family, {"roots": {}})["roots"]
    dictionary = _dictionary(spec, entries)
    for row in plan["rows"]:
        if row["action"] == "add":
            entry: Dict[str, Any] = {
                "added": True,
                "form": row["form"],
                "meaning": row["meaning"],
                "role": row["role"],
                "tags": row["tags"] or _tags_for(row["meaning"]),
            }
            if row.get("part_explicit") and row.get("part"):
                entry["part"] = row["part"]
            if row.get("notes"):
                entry["notes"] = row["notes"]
            entries[row["form"]] = entry
        elif row["action"] == "update":
            key = row["root_key"]
            entry = entries.setdefault(key, {})
            current = dictionary[key]
            changes = row["changes"]
            if "meaning" in changes:
                new_meaning = changes["meaning"]["to"]
                if not entry.get("added") and new_meaning == current["generated_meaning"]:
                    entry.pop("meaning", None)
                else:
                    entry["meaning"] = new_meaning
            if "part" in changes:
                new_part = changes["part"]["to"]
                eff_meaning = entry.get("meaning", current["meaning"])
                default_part = part_of_speech(eff_meaning, current["roles"], current["form"])
                if not entry.get("added") and new_part == default_part:
                    entry.pop("part", None)
                else:
                    entry["part"] = new_part
            if "notes" in changes:
                new_notes = changes["notes"]["to"]
                if new_notes:
                    entry["notes"] = new_notes
                else:
                    entry.pop("notes", None)
            if key in entries and not entries[key]:
                del entries[key]
    save(world_dir, data)
    return {**plan, "applied": {"add": add_count, "update": update_count, "skip": skip_count}}


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

def _dictionary_page(view: Mapping[str, Any],
                     specs: Optional[Mapping[str, Mapping[str, Any]]] = None) -> str:
    """Each tongue as a dictionary: its words in alphabetical order, each
    with how it is said, its part of speech and its meaning, then an English
    index from meaning back to word and a phrasebook for the table
    (world/phrasebook.py)."""
    from .phrasebook import markdown as phrasebook_lines
    lines = ["# Dictionary", ""]
    for family in view["families"]:
        rows = sorted(family["roots"], key=lambda row: row["form"].lower())
        if not rows:
            continue
        lines += [f"## {family['label']}", ""]
        if family["blurb"]:
            lines += [f"*{family['blurb']}*", ""]
        letter = ""
        for row in rows:
            initial = row["form"][:1].upper()
            if initial != letter:
                letter = initial
                lines += ([""] if lines[-1] else []) + [f"### {letter}", ""]
            used = ""
            if row["uses"]:
                used = " — in " + ", ".join(use["name"] for use in row["uses"][:6])
                if len(row["uses"]) > 6:
                    used += f" and {len(row['uses']) - 6} more"
            part_abbr = PARTS.get(row["part"], row["part"])
            note_tail = f" ({row['notes']})" if row.get("notes") else ""
            if row.get("shipped", {}).get("cite"):
                note_tail += f" [{row['shipped']['cite']}]"
            part_tail = f"*{part_abbr}* " if part_abbr else ""
            lines.append(f"- **{row['form']}** {row['ipa']} {part_tail}"
                         f"{row['meaning'] or '—'}{note_tail}{used}")
        lines += ["", f"### {family['label']} by meaning", ""]
        index: Dict[str, List[str]] = {}
        for row in rows:
            sense = re.sub(r"^(the|a|an)\s+", "", str(row["meaning"] or "").lower()).strip()
            if sense:
                index.setdefault(sense, []).append(row["form"])
        for sense in sorted(index):
            lines.append(f"- {sense}: " + ", ".join(f"**{form}**" for form in index[sense]))
        lines.append("")
        spec = (specs or {}).get(family["id"])
        grammar = ((spec or {}).get("tongue") or {}).get("grammar")
        if grammar:
            lines += [f"### Grammar notes for {family['label']}", "", str(grammar), ""]
        if spec:
            hearths = family.get("hearths") or []
            lines += phrasebook_lines(spec, family["id"], family["label"],
                                      str(hearths[0]) if hearths else "", specs)
    return "\n".join(lines).rstrip() + "\n"


def _delimited_export(families_list: List[Mapping[str, Any]], delimiter: str) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=delimiter)
    writer.writerow(["tongue", "root", "said", "ipa", "part_of_speech", "meaning", "role", "tags",
                     "names", "used_by", "added", "respelled_from", "meaning_changed", "locked",
                     "notes"])
    for family in families_list:
        for row in family["roots"]:
            writer.writerow([family["label"], row["form"], row["say"], row["ipa"], row["part"],
                             row["meaning"], "/".join(row["roles"]),
                             ",".join(row["tags"]), len(row["uses"]),
                             "; ".join(use["name"] for use in row["uses"]),
                             "yes" if row["added"] else "",
                             row["generated_form"] if row["respelled"] else "",
                             "yes" if row["reglossed"] else "", "yes" if row["locked"] else "",
                             row.get("notes") or ""])
    return buffer.getvalue()


def export(world_dir: str, fmt: str = "csv",
           family: Optional[str] = None) -> Tuple[str, str]:
    """The lexicon as CSV, TSV, JSON, a Markdown table or a Markdown dictionary:
    (text, file extension)."""
    view = lexicon_view(world_dir)
    families_list = view["families"]
    if family:
        families_list = [row for row in families_list if row["id"] == family]
        if not families_list:
            raise KeyError(f"This world has no tongue called {family!r}")
        view = {**view, "families": families_list}
    fmt = str(fmt or "csv").lower()
    if fmt == "dictionary":
        from .names import family_specs, installed_tongues
        _base, world_specs = _base_specs(world_dir)
        with installed_tongues(world_specs):
            specs = family_specs()
        return _dictionary_page(view, specs), "md"
    if fmt in ("md", "markdown"):
        lines = ["# Lexicon", ""]
        for fam in families_list:
            lines += [f"## {fam['label']}", ""]
            if fam["blurb"]:
                lines += [fam["blurb"], ""]
            lines += ["| Root | Said | Part | Meaning | Role | Names built on it | Notes |",
                      "| --- | --- | --- | --- | --- | --- | --- |"]
            for row in fam["roots"]:
                if not row["uses"] and not (row["added"] or row["respelled"] or row["reglossed"]
                                            or row["locked"] or row.get("notes") or row.get("part_authored")):
                    continue
                flags_text = [word for word, flag in (
                    ("added", row["added"]), ("respelled", row["respelled"]),
                    ("meaning changed", row["reglossed"]), ("locked", row["locked"])) if flag]
                if row.get("notes"):
                    flags_text.append(row["notes"])
                notes = ", ".join(flags_text)
                used = ", ".join(use["name"] for use in row["uses"][:12])
                if len(row["uses"]) > 12:
                    used += f" and {len(row['uses']) - 12} more"
                part_abbr = PARTS.get(row["part"], row["part"])
                cells = [row["form"].title(), row["say"], part_abbr, row["meaning"],
                         " / ".join(row["roles"]), used, notes]
                lines.append("| " + " | ".join(str(cell).replace("|", "/") for cell in cells) + " |")
            lines.append("")
        return "\n".join(lines).rstrip() + "\n", "md"
    if fmt == "json":
        payload = {
            "schema_version": SCHEMA_VERSION,
            "format": "cartovox-lexicon",
            "families": [
                {
                    "id": fam["id"],
                    "label": fam["label"],
                    "entries": [
                        {
                            "headword": row["form"],
                            "root": row["form"],
                            "meaning": row["meaning"],
                            "part_of_speech": row["part"],
                            "role": "/".join(row["roles"]),
                            "roles": list(row["roles"]),
                            "notes": row.get("notes") or "",
                            "said": row["say"],
                            "ipa": row["ipa"],
                            "tags": list(row["tags"]),
                            "added": bool(row["added"]),
                            "locked": bool(row["locked"]),
                        }
                        for row in fam["roots"]
                    ],
                }
                for fam in families_list
            ],
        }
        return json.dumps(payload, ensure_ascii=False, indent=2) + "\n", "json"
    if fmt == "tsv":
        return _delimited_export(families_list, "\t"), "tsv"
    return _delimited_export(families_list, ","), "csv"
