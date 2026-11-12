"""The Lexicon: a world's roots, what they mean, and the names built on them.

Every generated name is two or three roots of one tongue glued together
(world/names.py: ``Manu`` 'bird' + ``para`` 'of the dry flat' is Manupara).
The dictionaries those roots come from were the generator's alone; an author
could read a name's roots in its dossier and ask for a name by meaning, but
could not see a tongue's whole dictionary, say which of its roots their world
uses, or change one. This is that dictionary, per world:

* a root's **meaning** is metadata and changes at once: the next name asked
  for by meaning, the tongue's page and every later build read the new word;
  names already built on the root keep the gloss they were given;
* **respelling** a root re-derives every name built on it. The renames are
  previewed name by name, then applied through the ordinary locked name
  choice (the same one Rename everything uses), so labels, lore, the
  gazetteer and the books' old-name review follow; a name the author renamed
  themselves, or one whose root the glue wore past recognition, is left and
  says why;
* an **added** root joins the tongue's dictionary for every later name;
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

import csv
import io
import os
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from .manifest import atomic_write_json, read_json

LEXICON_FILE = "lexicon.json"
SCHEMA_VERSION = 1
#: The three banks a tongue's dictionary is kept in, and what each does.
BANKS = (("prefixes", "prefix"), ("stems", "stem"), ("suffixes", "suffix"))
ROLES = tuple(role for _bank, role in BANKS)
ROLE_WORDS = {"prefix": "begins names", "stem": "begins or ends names",
              "suffix": "ends names"}
MAX_FORM_CHARS = 24
MAX_MEANING_CHARS = 80
MAX_ADDED = 200
ACTIONS = ("meaning", "restore", "lock", "unlock", "add", "remove", "respell", "forms")
#: Name buckets a respelling renames through the locked name choice; natural
#: regions go through the region renames instead.
REGION_BUCKET = "physiography"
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
PARTS = {"noun": "n.", "adjective": "adj.", "ending": "suffix"}

_FORM = re.compile(r"^[^\W\d_](?:[^\W\d_]|['\-])*[^\W\d_]$|^[^\W\d_]$", re.UNICODE)


# ---------------------------------------------------------------------------
# The file
# ---------------------------------------------------------------------------

def clean_form(value: Any) -> str:
    form = " ".join(str(value or "").split()).lower()
    if len(form) < 2 or len(form) > MAX_FORM_CHARS or not _FORM.match(form):
        raise ValueError(f"A root is 2 to {MAX_FORM_CHARS} letters "
                         "(an apostrophe or hyphen inside it is fine)")
    return form


def clean_meaning(value: Any) -> str:
    return " ".join(str(value or "").split())[:MAX_MEANING_CHARS]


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
    return out


def save(world_dir: str, data: Mapping[str, Any]) -> None:
    families_out = {family: {"roots": dict(block.get("roots") or {})}
                    for family, block in (data.get("families") or {}).items()
                    if (block or {}).get("roots")}
    atomic_write_json(os.path.join(world_dir, LEXICON_FILE),
                      {"schema_version": SCHEMA_VERSION, "families": families_out,
                       "names": dict(data.get("names") or {})})


def families(world_dir: str) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """``{family: {root key: change}}`` for the families the author changed."""
    return {family: dict(block["roots"])
            for family, block in load(world_dir)["families"].items()}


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
                if entry.get("form"):
                    root["form"] = entry["form"]
                if "meaning" in entry:
                    root["meaning"] = entry["meaning"]
                if entry.get("locked"):
                    root["locked"] = True
            rows.append(root)
        for key, entry in entries.items():
            if entry.get("added") and entry.get("role", "stem") == role:
                rows.append({"form": entry.get("form") or key,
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
                    "was": list(entry.get("was") or []),
                }
            if role not in row["roles"]:
                row["roles"].append(role)
    for key, entry in entries.items():
        if entry.get("added") and key not in roots:
            roots[key] = {"key": key, "form": entry.get("form") or key, "generated_form": None,
                          "meaning": entry.get("meaning") or "", "generated_meaning": None,
                          "roles": [entry.get("role") or "stem"], "tags": list(entry.get("tags") or []),
                          "locked": bool(entry.get("locked")), "added": True,
                          "respelled": False, "reglossed": False, "was": list(entry.get("was") or [])}
    return roots


def part_of_speech(meaning: str, roles: Iterable[str]) -> str:
    """A root's part of speech, read off its gloss and where it goes in a
    name: an ending, an adjective ("high", "golden", "northern") or a noun."""
    roles = list(roles)
    if roles == ["suffix"]:
        return "ending"
    sense = re.split(r"[,;(]", str(meaning or "").lower())[0].strip()
    sense = re.sub(r"^(the|a|an)\s+", "", sense)
    first = sense.split(" ")[0] if sense else ""
    if sense in _DESCRIBING or (" " not in sense and first.endswith(_DESCRIBING_ENDINGS)) \
            or (sense.endswith("-") and sense[:-1] in _DESCRIBING) \
            or (sense.endswith(" one") and first in _DESCRIBING):
        return "adjective"
    return "noun"


def _say(form: str, spec: Mapping[str, Any]) -> Tuple[str, str]:
    """How a root is said, by its tongue's stress and, for a tongue with its
    own sounds, its own syllables."""
    from .names import pronounce
    stress = spec.get("stress", "penultimate")
    sounds = spec.get("sounds")
    if sounds:
        from .tongue_sounds import split_syllables
        return pronounce(form, stress, syllables=split_syllables(form, sounds))
    return pronounce(form, stress)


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
    with installed_tongues(world_specs):
        for family in spoken_families(names):
            spec = base.get(family)
            if not spec:
                continue
            entries = changes.get(family) or {}
            roots = _dictionary(spec, entries)
            aliases = _aliases(entries)
            for row in roots.values():
                row["uses"] = []
            for record in records:
                if record["lang"] != family:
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
                row["part"] = part_of_speech(row["meaning"], row["roles"])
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
                                                  or row["reglossed"] or row["locked"])}})
    return {"families": out, "rules": naming_rules(world_dir),
            "roles": ROLE_WORDS, "limits": {"form": MAX_FORM_CHARS, "meaning": MAX_MEANING_CHARS}}


# ---------------------------------------------------------------------------
# Changing a root
# ---------------------------------------------------------------------------

def _family_spec(world_dir: str, family: str) -> Dict[str, Any]:
    base, _world = _base_specs(world_dir)
    if family not in base:
        raise KeyError(f"This world has no tongue called {family!r}")
    return base[family]


def edit(world_dir: str, body: Mapping[str, Any]) -> Dict[str, Any]:
    """One change to one root that is metadata only: meaning, lock, add,
    remove; or ``forms``, a built-in tongue's given-name endings (``forms``
    in the body; null gives the tongue back its own)."""
    action = str(body.get("action") or "").strip().lower()
    if action not in ACTIONS or action == "respell":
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
            raise ValueError(f"A tongue takes at most {MAX_ADDED} added roots")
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
    return {"family": family, "root": key, "from": root["form"], "to": new_form,
            "renames": renames,
            "counts": {status: sum(1 for row in renames if row["status"] == status)
                       for status in ("ok", "same", "yours", "worn", "clash", "world")}}


def respell(world_dir: str, family: str, key: str, form: Any,
            skip: Iterable[str] = ()) -> Dict[str, Any]:
    """Respell a root and say which names to rename; the caller applies them.

    Returns the plan, the name choices to lock (``selections``, each with
    the name's meaning so it keeps it) and the natural-region renames.
    """
    plan = respell_plan(world_dir, family, key, form)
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
            selections.append({"entity_id": row["id"], "selected": row["to"],
                               "meaning": row["gloss"]})
        data["names"][row["id"]] = {"name": row["to"], "stem": row["stem"]}
    save(world_dir, data)
    return {**plan, "selections": selections, "regions": regions}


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
            lines.append(f"- **{row['form']}** {row['ipa']} *{PARTS[row['part']]}* "
                         f"{row['meaning'] or '—'}{used}")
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


def export(world_dir: str, fmt: str = "csv") -> Tuple[str, str]:
    """The lexicon as CSV, a Markdown table or a Markdown dictionary:
    (text, file extension)."""
    view = lexicon_view(world_dir)
    fmt = str(fmt or "csv").lower()
    if fmt == "dictionary":
        from .names import family_specs, installed_tongues
        _base, world_specs = _base_specs(world_dir)
        with installed_tongues(world_specs):
            specs = family_specs()
        return _dictionary_page(view, specs), "md"
    if fmt in ("md", "markdown"):
        lines = ["# Lexicon", ""]
        for family in view["families"]:
            lines += [f"## {family['label']}", ""]
            if family["blurb"]:
                lines += [family["blurb"], ""]
            lines += ["| Root | Said | Part | Meaning | Role | Names built on it | Notes |",
                      "| --- | --- | --- | --- | --- | --- | --- |"]
            for row in family["roots"]:
                if not row["uses"] and not (row["added"] or row["respelled"] or row["reglossed"] or row["locked"]):
                    continue
                notes = ", ".join(word for word, flag in (
                    ("added", row["added"]), ("respelled", row["respelled"]),
                    ("meaning changed", row["reglossed"]), ("locked", row["locked"])) if flag)
                used = ", ".join(use["name"] for use in row["uses"][:12])
                if len(row["uses"]) > 12:
                    used += f" and {len(row['uses']) - 12} more"
                cells = [row["form"].title(), row["say"], PARTS[row["part"]], row["meaning"],
                         " / ".join(row["roles"]), used, notes]
                lines.append("| " + " | ".join(str(cell).replace("|", "/") for cell in cells) + " |")
            lines.append("")
        return "\n".join(lines).rstrip() + "\n", "md"
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["tongue", "root", "said", "ipa", "part_of_speech", "meaning", "role", "tags",
                     "names", "used_by", "added", "respelled_from", "meaning_changed", "locked"])
    for family in view["families"]:
        for row in family["roots"]:
            writer.writerow([family["label"], row["form"], row["say"], row["ipa"], row["part"],
                             row["meaning"], "/".join(row["roles"]),
                             ",".join(row["tags"]), len(row["uses"]),
                             "; ".join(use["name"] for use in row["uses"]),
                             "yes" if row["added"] else "",
                             row["generated_form"] if row["respelled"] else "",
                             "yes" if row["reglossed"] else "", "yes" if row["locked"] else ""])
    return buffer.getvalue(), "csv"
