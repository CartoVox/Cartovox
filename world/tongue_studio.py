"""The script and grammar studio: what an author adds to a world's tongue.

A tongue's names, roots and sounds come from the generator (world/names.py,
world/tongues.py); its script is drawn from its key (world/tongue_script.py).
This is the author's layer over both, kept with the world in
``codex/tongue_studio.json`` -- a file no build or cache reads, so editing
it never sends a rebuild back -- and nothing in it renames a place:

* **signs** the author redrew, per script (a daughter writes in her eldest
  ancestor's hand, so a redrawn sign is redrawn for the whole line). They
  are installed on the specs by :func:`with_glyphs` wherever the script is
  drawn: the sheet, a line said in the tongue, the map's lettering and the
  font (world/tongue_font.py);
* a **grammar** per tongue: noun cases and declension classes, verb
  conjugation by tense, person and number, and named affixes (a plural, a
  possessive), each written in a small affix notation, with sound changes
  at the joins. :func:`tables` declines and conjugates the tongue's own
  roots through it;
* **imagined daughters** per tongue: ordered sound changes an author tries
  on its roots without making a new tongue, shown beside the real
  daughters in the cognate tree (:func:`etymology`).

The affix notation, one cell at a time::

    -en              a suffix              ka-        a prefix
    <um>             an infix, before the first vowel
    =mena            the whole word is mena (a word that will not follow the rule)
    0                nothing is added
    ka- -an          several at once (a circumfix)
    -n / V#, -en     -n when the word ends in a vowel, otherwise -en

A condition reads like a sound change's: ``V`` a vowel, ``C`` a consonant,
letters as written, ``#`` the word's edge (``V#`` ends in a vowel, ``#k``
starts with k). Choices are tried in order; the first that fits is used.
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import sound_changes
from .manifest import atomic_write_json, read_json
from .ui_text import Text, say

STUDIO_FILE = os.path.join("codex", "tongue_studio.json")
SCHEMA_VERSION = 1
MAX_LABEL_CHARS = 30
MAX_RULE_CHARS = 60
MAX_CASES = 8
MAX_NUMBERS = 3
MAX_TENSES = 5
MAX_PERSONS = 4
MAX_CLASSES = 4
MAX_AFFIXES = 12
MAX_DAUGHTERS = 4
MAX_BOUNDARY_CHARS = 600
#: How many of the tongue's roots the studio offers to decline.
MAX_ROOTS = 80
_AFFIX = re.compile(r"^(?:-(?P<suffix>[^\W\d_][\w']*)|(?P<prefix>[^\W\d_][\w']*)-|<(?P<infix>[^\W\d_][\w']*)>"
                    r"|=(?P<whole>[^\W\d_][\w']*)|(?P<none>0|∅|-))$", re.UNICODE)


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

def load(world_dir: str) -> Dict[str, Any]:
    """The world's studio data, normalised: ``{"scripts": {script key:
    {"glyphs": {unit: strokes}}}, "tongues": {tongue: {"grammar",
    "daughters"}}}``; empty when the author has added nothing."""
    from .tongue_script import clean_strokes
    raw = read_json(os.path.join(world_dir, STUDIO_FILE), None)
    out: Dict[str, Any] = {"schema_version": SCHEMA_VERSION, "scripts": {}, "tongues": {}}
    if not isinstance(raw, Mapping):
        return out
    for key, block in (raw.get("scripts") or {}).items():
        glyphs = (block or {}).get("glyphs") if isinstance(block, Mapping) else None
        kept = {str(unit): strokes for unit, strokes in
                ((unit, clean_strokes(value)) for unit, value in (glyphs or {}).items()) if strokes}
        if kept:
            out["scripts"][str(key)] = {"glyphs": kept}
    for key, block in (raw.get("tongues") or {}).items():
        if not isinstance(block, Mapping):
            continue
        entry: Dict[str, Any] = {}
        if isinstance(block.get("grammar"), Mapping):
            entry["grammar"] = clean_grammar(block["grammar"])
        daughters = clean_daughters(block.get("daughters"))
        if daughters:
            entry["daughters"] = daughters
        if entry:
            out["tongues"][str(key)] = entry
    return out


def save(world_dir: str, data: Mapping[str, Any]) -> None:
    os.makedirs(os.path.join(world_dir, os.path.dirname(STUDIO_FILE)), exist_ok=True)
    atomic_write_json(os.path.join(world_dir, STUDIO_FILE),
                      {"schema_version": SCHEMA_VERSION,
                       "scripts": {key: block for key, block in (data.get("scripts") or {}).items()
                                   if block.get("glyphs")},
                       "tongues": {key: block for key, block in (data.get("tongues") or {}).items() if block}})


def with_glyphs(world_dir: str, specs: Mapping[str, Mapping[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """``specs`` with each tongue's redrawn signs on it as ``glyphs``, read
    from its script's key, so every drawing of the script shows them."""
    from .tongue_script import script_key
    scripts = load(world_dir)["scripts"]
    out = {key: dict(spec) for key, spec in specs.items()}
    if not scripts:
        return out
    for key in list(out):
        block = scripts.get(script_key(key, specs))
        if block:
            out[key]["glyphs"] = dict(block["glyphs"])
    return out


# ---------------------------------------------------------------------------
# Signs
# ---------------------------------------------------------------------------

def set_glyph(world_dir: str, tongue: str, unit: Any, strokes: Any) -> Dict[str, Any]:
    """Keep the author's drawing of one sign of ``tongue``'s script, or
    forget it (``strokes`` empty or None) so the generated sign returns.
    KeyError for a tongue the world does not speak, ValueError for a sound
    the script has no sign for."""
    from .tongue_font import LATIN, MAX_FONT_SIGNS
    from .tongue_script import _world_tongue, alphabet, clean_strokes, script_key
    _names, specs, _meta = _world_tongue(world_dir, tongue)
    spec = specs.get(tongue)
    if not spec:
        raise KeyError(f"No tongue {tongue!r} in this world")
    key = script_key(tongue, specs)
    unit = str(unit or "")
    if unit not in {row["unit"] for row in alphabet(spec, key, LATIN, limit=MAX_FONT_SIGNS)}:
        raise ValueError(Text("The script has no sign for “{unit}”.", unit=unit[:8]))
    data = load(world_dir)
    glyphs = dict((data["scripts"].get(key) or {}).get("glyphs") or {})
    cleaned = clean_strokes(strokes)
    if cleaned:
        glyphs[unit] = cleaned
    else:
        glyphs.pop(unit, None)
    data["scripts"][key] = {"glyphs": glyphs}
    save(world_dir, data)
    return {"unit": unit, "script": key, "edited": bool(cleaned)}


# ---------------------------------------------------------------------------
# Grammar: its shape
# ---------------------------------------------------------------------------

def _label(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:MAX_LABEL_CHARS]


def _labels(raw: Any, limit: int, fallback: Sequence[str]) -> List[str]:
    rows = [_label(item) for item in (raw if isinstance(raw, (list, tuple)) else [])]
    rows = [row for row in rows if row][:limit]
    return rows or list(fallback)


def _rule(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:MAX_RULE_CHARS]


def _grid(raw: Any, *sizes: int) -> Any:
    """A table of rules padded or cut to ``sizes`` (rows, columns, ...)."""
    rows = raw if isinstance(raw, (list, tuple)) else []
    if len(sizes) == 1:
        return [_rule(rows[i]) if i < len(rows) else "" for i in range(sizes[0])]
    return [_grid(rows[i] if i < len(rows) else [], *sizes[1:]) for i in range(sizes[0])]


def clean_grammar(raw: Any) -> Dict[str, Any]:
    """A grammar as it is kept: every table the size its labels say."""
    raw = raw if isinstance(raw, Mapping) else {}
    nouns = raw.get("nouns") if isinstance(raw.get("nouns"), Mapping) else {}
    verbs = raw.get("verbs") if isinstance(raw.get("verbs"), Mapping) else {}
    cases = _labels(nouns.get("cases"), MAX_CASES, ["Nominative"])
    noun_numbers = _labels(nouns.get("numbers"), MAX_NUMBERS, ["Singular", "Plural"])
    tenses = _labels(verbs.get("tenses"), MAX_TENSES, ["Present"])
    persons = _labels(verbs.get("persons"), MAX_PERSONS, ["1st", "2nd", "3rd"])
    verb_numbers = _labels(verbs.get("numbers"), MAX_NUMBERS, ["Singular", "Plural"])

    def classes(raw_classes: Any, sizes: Sequence[int]) -> List[Dict[str, Any]]:
        out = []
        for item in (raw_classes if isinstance(raw_classes, (list, tuple)) else [])[:MAX_CLASSES]:
            if isinstance(item, Mapping):
                out.append({"name": _label(item.get("name")) or str(len(out) + 1),
                            "when": _rule(item.get("when")), "cells": _grid(item.get("cells"), *sizes)})
        return out or [{"name": "1", "when": "", "cells": _grid([], *sizes)}]

    affixes = []
    for item in (raw.get("affixes") if isinstance(raw.get("affixes"), (list, tuple)) else [])[:MAX_AFFIXES]:
        if isinstance(item, Mapping) and _label(item.get("name")):
            affixes.append({"name": _label(item.get("name")), "rule": _rule(item.get("rule"))})
    return {
        "nouns": {"cases": cases, "numbers": noun_numbers,
                  "classes": classes(nouns.get("classes"), (len(cases), len(noun_numbers)))},
        "verbs": {"tenses": tenses, "persons": persons, "numbers": verb_numbers,
                  "classes": classes(verbs.get("classes"), (len(tenses), len(persons), len(verb_numbers)))},
        "affixes": affixes,
        "boundary": sound_changes.clean(str(raw.get("boundary") or "")[:MAX_BOUNDARY_CHARS]),
    }


def clean_daughters(raw: Any) -> List[Dict[str, str]]:
    out = []
    for item in (raw if isinstance(raw, (list, tuple)) else [])[:MAX_DAUGHTERS]:
        if isinstance(item, Mapping) and _label(item.get("name")):
            out.append({"name": _label(item.get("name")),
                        "rules": sound_changes.clean(str(item.get("rules") or "")[:MAX_BOUNDARY_CHARS])})
    return out


# ---------------------------------------------------------------------------
# Grammar: the affix notation
# ---------------------------------------------------------------------------

def _vowels_of(spec: Mapping[str, Any]) -> List[str]:
    return list((spec.get("sounds") or {}).get("vowels") or sound_changes.DEFAULT_VOWELS)


def parse_affix(rule: Any) -> Tuple[List[Dict[str, Any]], bool]:
    """A cell's choices as ``[{"pieces": [(kind, letters)], "when": tokens}]``
    and whether all of it could be read. An empty cell is one choice that
    adds nothing."""
    text = _rule(rule)
    if not text:
        return [{"pieces": [], "when": []}], True
    choices: List[Dict[str, Any]] = []
    readable = True
    for part in text.split(","):
        forms, _slash, where = part.partition("/")
        pieces = []
        for token in forms.split():
            match = _AFFIX.match(token)
            if not match:
                readable = False
                continue
            kind = next(name for name, value in match.groupdict().items() if value is not None)
            if kind != "none":
                pieces.append((kind, match.group(kind).lower()))
        when = sound_changes._side(where.strip()) if where.strip() else []
        if when is None:
            readable = False
            continue
        choices.append({"pieces": pieces, "when": when})
    return choices or [{"pieces": [], "when": []}], readable


def fits(word: str, when: Sequence[str], vowels: Sequence[str]) -> bool:
    """Whether ``word`` fits a condition such as ``V#``, ``#k`` or ``an#``;
    a condition without an edge may fit anywhere in the word."""
    if not when:
        return True
    letters = re.escape("".join(sorted({ch for unit in vowels for ch in unit})))
    body = sound_changes._pattern(when, letters)
    pattern = ("^" if when[0] == "#" else "") + body + ("$" if when[-1] == "#" else "")
    return re.search(pattern, word) is not None


def _infix(word: str, letters: str, vowels: Sequence[str]) -> str:
    """``letters`` set into ``word`` before its first vowel (s<um>ulat)."""
    first = next((i for i, ch in enumerate(word) if any(ch in unit for unit in vowels)), None)
    return letters + word if first is None or first == 0 else word[:first] + letters + word[first:]


def inflect(word: str, rule: Any, vowels: Sequence[str] = sound_changes.DEFAULT_VOWELS,
            boundary: Sequence[Mapping[str, Any]] = ()) -> Dict[str, Any]:
    """``word`` through one cell's rule, then the joins' sound changes:
    ``{"form", "steps", "readable"}``; each step says what changed it."""
    choices, readable = parse_affix(rule)
    choice = next((c for c in choices if fits(word, c["when"], vowels)), None)
    steps: List[str] = []
    form = word
    for kind, letters in (choice or {"pieces": []})["pieces"]:
        before = form
        if kind == "suffix":
            form = form + letters
        elif kind == "prefix":
            form = letters + form
        elif kind == "infix":
            form = _infix(form, letters, vowels)
        else:
            form = letters
        steps.append(f"{before} + {_written(kind, letters)} → {form}")
    if form != word or choice is not None:
        for change in boundary:
            changed = sound_changes.apply(form, [change], vowels)
            if changed != form:
                steps.append(f"{form} → {changed} ({sound_changes.write(change)})")
                form = changed
    return {"form": form, "steps": steps, "readable": readable}


def _written(kind: str, letters: str) -> str:
    return {"suffix": f"-{letters}", "prefix": f"{letters}-", "infix": f"<{letters}>"}.get(kind, f"={letters}")


def _class_of(word: str, classes: Sequence[Mapping[str, Any]], vowels: Sequence[str]) -> int:
    for index, row in enumerate(classes):
        when = sound_changes._side(row.get("when") or "") or []
        if fits(word, when, vowels):
            return index
    return 0


# ---------------------------------------------------------------------------
# Grammar: a starting point drawn from the tongue's sounds
# ---------------------------------------------------------------------------

_CODAS = frozenset(("n", "m", "l", "r", "s", "t", "k", "d", "th", "sh", "z", "v"))


def suggest(spec: Mapping[str, Any], key: str, code: str = "en") -> Dict[str, Any]:
    """A grammar to start from, spelled in the tongue's own sounds: four
    cases over two declensions (words ending in a vowel and the rest),
    three tenses, a plural, a possessive and a diminutive. The same tongue
    always suggests the same grammar; the author changes what they like."""
    from .phrasebook import inventory
    from .tongue_script import _hash
    sounds = inventory(spec)
    # The tongue's commonest sounds (an inventory lists them first), and
    # for an ending of one consonant, the ones endings favour.
    consonants = [c for c in sounds.get("consonants") or [] if c.isalpha()][:7] or ["n", "t", "r", "s"]
    vowels = [v for v in sounds.get("vowels") or [] if v.isalpha()][:4] or ["a", "i", "o"]
    codas = [c for c in consonants if c in _CODAS] or consonants
    used: set = set()

    def pick(seq: Sequence[str], *salt: Any) -> str:
        return seq[_hash("grammar", key, *salt) % len(seq)]

    def syllable(shape: str, *salt: Any) -> str:
        for attempt in range(12):
            form = "".join(pick((codas if i == len(shape) - 1 else consonants) if ch == "C" else vowels,
                                *salt, attempt, i)
                           for i, ch in enumerate(shape))
            if form not in used:
                used.add(form)
                return form
        return form

    plural = syllable("VC", "plural")
    used.add(plural[1:])
    link = syllable("V", "link")
    after_vowel = [syllable("C", "case", n) for n in range(3)]
    after_consonant = [syllable("VC", "case", n) for n in range(3)]
    persons = [syllable("VC", "person", n) for n in range(6)]
    past, future = syllable("V", "past"), syllable("CV", "future")
    cases = [say(Text(name), code) for name in ("Nominative", "Accusative", "Genitive", "Dative")]
    numbers = [say(Text("Singular"), code), say(Text("Plural"), code)]

    def declension(endings: Sequence[str], pl: str) -> List[List[str]]:
        rows = [["0", f"-{pl}"]]
        # A plural before a case ending: a linking vowel keeps two
        # consonants from meeting.
        rows += [[f"-{end}", f"-{pl}{end}" if end[0] in vowels else f"-{pl}{link}{end}"] for end in endings]
        return rows

    def tense(extra: str) -> List[List[str]]:
        return [[f"{extra} -{persons[p]}".strip(), f"{extra} -{persons[p + 3]}".strip()] for p in range(3)]

    return clean_grammar({
        "nouns": {"cases": cases, "numbers": numbers, "classes": [
            {"name": say(Text("Vowel stems"), code), "when": "V#",
             "cells": declension(after_vowel, plural[1:] if plural[0] in vowels else plural)},
            {"name": say(Text("Consonant stems"), code), "when": "",
             "cells": declension(after_consonant, plural)}]},
        "verbs": {"tenses": [say(Text(name), code) for name in ("Present", "Past", "Future")],
                  "persons": [say(Text(name), code) for name in ("1st", "2nd", "3rd")],
                  "numbers": numbers,
                  "classes": [{"name": say(Text("Regular"), code), "when": "",
                               "cells": [tense(""), tense(f"{past}-"), tense(f"{future}-")]}]},
        "affixes": [
            {"name": say(Text("Plural"), code), "rule": f"-{plural[1:]} / V#, -{plural}"},
            {"name": say(Text("Possessive"), code), "rule": f"{syllable('CV', 'possessive')}-"},
            {"name": say(Text("Diminutive"), code), "rule": f"-{syllable('CV', 'small')}"},
            {"name": say(Text("Intensive"), code), "rule": f"<{syllable('VC', 'intensive')}>"},
        ],
        "boundary": "",
    })


# ---------------------------------------------------------------------------
# Grammar: tables of the tongue's own words
# ---------------------------------------------------------------------------

def _plain(form: Any) -> str:
    return re.sub(r"[^\w']+", "", str(form or "").lower())


def roots(spec: Mapping[str, Any]) -> List[Dict[str, str]]:
    """The tongue's own roots, as declension and etymology offer them."""
    out: List[Dict[str, str]] = []
    seen: set = set()
    for bank in ("stems", "prefixes", "suffixes"):
        for morpheme in spec.get(bank) or []:
            form = _plain(morpheme.get("form"))
            if len(form) < 2 or form in seen:
                continue
            seen.add(form)
            out.append({"form": form, "meaning": str(morpheme.get("meaning") or ""), "bank": bank})
            if len(out) >= MAX_ROOTS:
                return out
    return out


def verbs_of(spec: Mapping[str, Any], key: str,
             specs: Optional[Mapping[str, Mapping[str, Any]]] = None) -> List[Dict[str, str]]:
    """The phrasebook's verbs in the tongue (world/phrasebook.py), to
    conjugate: its own roots where it has them, invented words otherwise."""
    from .phrasebook import _VERBS, words
    rows = []
    for idea, row in words(spec, key, specs).items():
        if idea in _VERBS and len(_plain(row["word"])) >= 2:
            rows.append({"form": _plain(row["word"]), "meaning": idea})
    return rows


def tables(spec: Mapping[str, Any], grammar: Mapping[str, Any], noun: str = "",
           verb: str = "", key: str = "") -> Dict[str, Any]:
    """The grammar applied to one noun and one verb of the tongue: the
    declension (cases by number, in the noun's class), the conjugation
    (person by number, a table per tense) and each named affix; with which
    of the tongue's roots fall in each declension class, and any cell that
    could not be read."""
    grammar = clean_grammar(grammar)
    vowels = _vowels_of(spec)
    boundary, notes = sound_changes.parse(grammar["boundary"])
    lexicon = roots(spec)
    noun = _plain(noun) or (lexicon[0]["form"] if lexicon else "tal")
    verb = _plain(verb) or noun
    unread: List[str] = list(notes)

    def cell(word: str, rule: str, where: str) -> Dict[str, Any]:
        result = inflect(word, rule, vowels, boundary)
        if not result["readable"]:
            unread.append(f"{where}: {rule}")
        return result

    nouns = grammar["nouns"]
    chosen = _class_of(noun, nouns["classes"], vowels)
    declension = [[cell(noun, nouns["classes"][chosen]["cells"][c][n], f"{case} {number}")
                   for n, number in enumerate(nouns["numbers"])]
                  for c, case in enumerate(nouns["cases"])]
    members: List[List[str]] = [[] for _row in nouns["classes"]]
    for row in lexicon:
        group = members[_class_of(row["form"], nouns["classes"], vowels)]
        if len(group) < 8:
            group.append(row["form"])
    verbs = grammar["verbs"]
    verb_class = _class_of(verb, verbs["classes"], vowels)
    conjugation = [[[cell(verb, verbs["classes"][verb_class]["cells"][t][p][n], f"{tense} {person} {number}")
                     for n, number in enumerate(verbs["numbers"])]
                    for p, person in enumerate(verbs["persons"])]
                   for t, tense in enumerate(verbs["tenses"])]
    affixes = [{"name": row["name"], "rule": row["rule"], **cell(noun, row["rule"], row["name"])}
               for row in grammar["affixes"]]
    return {"noun": noun, "verb": verb, "noun_class": chosen, "verb_class": verb_class,
            "declension": declension, "conjugation": conjugation, "affixes": affixes,
            "class_members": members, "unread": unread[:12]}


# ---------------------------------------------------------------------------
# Etymology: a root down the family
# ---------------------------------------------------------------------------

def derive(form: str, rules: Sequence[Mapping[str, Any]],
           vowels: Sequence[str] = sound_changes.DEFAULT_VOWELS) -> Tuple[str, List[Dict[str, str]]]:
    """``form`` through ordered sound changes, one at a time: the result
    and each change that did something, ``{"rule", "from", "to"}``."""
    steps: List[Dict[str, str]] = []
    for rule in rules:
        changed = sound_changes.apply(form, [rule], vowels)
        if changed != form:
            steps.append({"rule": sound_changes.write(rule), "from": form, "to": changed})
            form = changed
    return form, steps


def _own_rules(spec: Mapping[str, Any]) -> List[Mapping[str, Any]]:
    """A daughter tongue's own sound changes (not her parent's, which her
    spec also carries when she has none of her own)."""
    tongue = spec.get("tongue") if isinstance(spec.get("tongue"), Mapping) else {}
    return sound_changes.parse(tongue.get("changes"))[0]


def etymology(specs: Mapping[str, Mapping[str, Any]], labels: Mapping[str, str], tongue: str,
              form: str = "", daughters: Sequence[Mapping[str, str]] = ()) -> Dict[str, Any]:
    """One root of ``tongue`` traced to the eldest tongue of its line and
    back down every branch: ``{"root", "meaning", "nodes"}``, each node
    ``{"id", "label", "form", "steps", "depth", "imagined", "focus"}`` in
    tree order. A real daughter's form comes from her own sound changes; an
    imagined daughter's from the rules the author tried in the studio."""
    from .tongue_script import script_key
    spec = specs.get(tongue) or {}
    lexicon = roots(spec)
    form = _plain(form) or (lexicon[0]["form"] if lexicon else "")
    meaning = next((row["meaning"] for row in lexicon if row["form"] == form), "")
    # Back up the line: a changed root remembers its parent's spelling.
    eldest = script_key(tongue, specs)
    line = [tongue]
    while line[-1] != eldest and (parent := (specs.get(line[-1]) or {}).get("parent")) in specs:
        line.append(parent)
    proto = form
    for key in line[:-1]:
        for bank in ("prefixes", "stems", "suffixes"):
            match = next((m for m in (specs[key].get(bank) or []) if _plain(m.get("form")) == proto), None)
            if match is not None:
                proto = _plain(match.get("was") or match.get("form"))
                break
    children: Dict[str, List[str]] = {}
    for key, row in specs.items():
        parent = row.get("parent")
        if parent in specs and parent != key:
            children.setdefault(parent, []).append(key)
    nodes: List[Dict[str, Any]] = []

    def label(key: str) -> str:
        return str(labels.get(key) or (specs.get(key) or {}).get("label") or key.split(":")[-1].title())

    def walk(key: str, word: str, steps: List[Dict[str, str]], depth: int, seen: frozenset) -> None:
        nodes.append({"id": key, "label": label(key), "form": word, "steps": steps, "depth": depth,
                      "imagined": False, "focus": key == tongue})
        if key == tongue:
            vowels = _vowels_of(specs.get(key) or {})
            for row in daughters:
                rules, _notes = sound_changes.parse(row.get("rules"))
                new, made = derive(word, rules, vowels)
                nodes.append({"id": f"imagined:{row['name']}", "label": row["name"], "form": new,
                              "steps": made, "depth": depth + 1, "imagined": True, "focus": False})
        for child in sorted(children.get(key, []), key=label):
            if child in seen or depth >= 8:
                continue
            new, made = derive(word, _own_rules(specs[child]), _vowels_of(specs.get(key) or {}))
            walk(child, new, made, depth + 1, seen | {child})

    if proto:
        walk(eldest, proto, [], 0, frozenset({eldest}))
    return {"root": form, "meaning": meaning, "proto": proto, "nodes": nodes}


# ---------------------------------------------------------------------------
# The studio as one answer, and its changes
# ---------------------------------------------------------------------------

def studio(world_dir: str, tongue: str, code: str = "en", noun: str = "", verb: str = "") -> Dict[str, Any]:
    """Everything the studio panel shows for one tongue: its signs as
    editable strokes, the font weights, its grammar (the author's, or one
    suggested from its sounds) with tables of its roots, and its cognate
    tree. A sub-language (world/culture_tree.py) opens on its parent
    tongue's script and keeps its own grammar. KeyError for a tongue the
    world does not speak."""
    from .culture_tree import language_binding, studio_languages
    from .tongue_font import LATIN, MAX_FONT_SIGNS, WEIGHTS
    from .tongue_script import _sign_path, _world_tongue, alphabet, editable, hand, script_key, sounds_of
    binding = None
    try:
        binding = language_binding(world_dir, tongue)
    except KeyError:
        binding = None
    storage = binding["id"] if binding else tongue
    if binding:
        tongue = binding["tongue"]
    names, specs, meta = _world_tongue(world_dir, tongue)
    spec = specs.get(tongue)
    if not spec:
        raise KeyError(f"No tongue {tongue!r} in this world")
    key = script_key(tongue, specs)
    style = hand(key)
    consonants, vowels = sounds_of(spec)
    own = set(consonants) | set(vowels)
    signs = [{"unit": row["unit"], "vowel": row["vowel"], "own": row["unit"] in own,
              "edited": bool(row.get("custom")), "d": _sign_path(row, style),
              "strokes": editable(row, style)}
             for row in alphabet(spec, key, LATIN, limit=MAX_FONT_SIGNS)]
    spoken = names.get("tongues") if isinstance(names.get("tongues"), Mapping) else {}
    labels = {k: str((v or {}).get("label") or "") for k, v in spoken.items() if isinstance(v, Mapping)}
    script_label = str(meta.get("label") or spec.get("label") or tongue.split(":")[-1].title())
    label = binding["label"] if binding and binding["authored"] else script_label
    shared = sorted(labels.get(k) or k for k in specs if k != tongue and script_key(k, specs) == key
                    and k in spoken)
    saved = load(world_dir)["tongues"].get(storage) or {}
    grammar = saved.get("grammar") or suggest(spec, tongue, code)
    daughters = saved.get("daughters") or []
    return {
        "tongue": tongue, "label": label, "script": key, "shared_with": shared,
        "hand": style, "signs": signs,
        "weights": [{"id": weight, "label": name} for weight, (_w, _c, name) in WEIGHTS.items()],
        "pen": {weight: width for weight, (width, _c, _n) in WEIGHTS.items()},
        "grammar": grammar, "grammar_saved": bool(saved.get("grammar")),
        "roots": roots(spec), "verbs": verbs_of(spec, tongue, specs),
        "tables": tables(spec, grammar, noun, verb, tongue),
        "daughters": daughters,
        "etymology": etymology(specs, labels, tongue, noun, daughters),
        "language": storage, "authored": bool(binding and binding["authored"]),
        "script_label": script_label,
        "languages": studio_languages(world_dir, storage),
    }


ACTIONS = ("glyph", "grammar", "preview", "daughters", "font")


def change(world_dir: str, tongue: str, body: Mapping[str, Any], code: str = "en") -> Dict[str, Any]:
    """One change from the studio panel. ``glyph`` keeps (or with no
    strokes forgets) a redrawn sign; ``grammar`` keeps the grammar (none
    forgets it, and the suggestion returns); ``preview`` answers the tables
    of an unsaved grammar; ``daughters`` keeps the imagined daughters;
    ``font`` adds the tongue's font to the author's own fonts."""
    from .culture_tree import language_binding
    from .tongue_script import _world_tongue
    action = str(body.get("action") or "")
    if action not in ACTIONS:
        raise ValueError(Text("Unknown studio change “{action}”.", action=action[:24]))
    # A sub-language keeps grammar under its own id and draws its parent's script.
    storage, spoken = tongue, tongue
    try:
        binding = language_binding(world_dir, tongue)
    except KeyError:
        binding = None
    if binding:
        storage, spoken = binding["id"], binding["tongue"]
    if action == "glyph":
        return {"glyph": set_glyph(world_dir, spoken, body.get("unit"), body.get("strokes")),
                **studio(world_dir, storage, code)}
    if action == "font":
        from .tongue_font import WEIGHTS, add_to_your_fonts
        weight = str(body.get("weight") or "regular")
        if weight not in WEIGHTS:
            raise ValueError(Text("Choose a weight: light, regular or bold."))
        return add_to_your_fonts(world_dir, spoken, weight)
    _names, specs, _meta = _world_tongue(world_dir, spoken)
    spec = specs.get(spoken)
    if not spec:
        raise KeyError(f"No tongue {spoken!r} in this world")
    if action == "preview":
        return {"tables": tables(spec, body.get("grammar") or {}, str(body.get("noun") or ""),
                                 str(body.get("verb") or ""), spoken)}
    data = load(world_dir)
    entry = dict(data["tongues"].get(storage) or {})
    if action == "grammar":
        if body.get("grammar"):
            entry["grammar"] = clean_grammar(body["grammar"])
        else:
            entry.pop("grammar", None)
    else:
        daughters = clean_daughters(body.get("daughters"))
        if daughters:
            entry["daughters"] = daughters
        else:
            entry.pop("daughters", None)
    data["tongues"][storage] = entry
    save(world_dir, data)
    return studio(world_dir, storage, code, str(body.get("noun") or ""), str(body.get("verb") or ""))


# ---------------------------------------------------------------------------
# The World Bible's tongue chapter
# ---------------------------------------------------------------------------

def bible_text(world_dir: str, tongue: str, code: str = "en") -> str:
    """The author's grammar and imagined daughters for a tongue as plain
    text for the World Bible: the declension and conjugation of one of its
    roots, its affixes and each daughter's derivation. Empty when the
    author saved neither."""
    saved = load(world_dir)["tongues"].get(tongue) or {}
    if not saved.get("grammar") and not saved.get("daughters"):
        return ""
    try:
        view = studio(world_dir, tongue, code)
    except (KeyError, OSError, ValueError):
        return ""
    lines: List[str] = []
    if saved.get("grammar"):
        grammar, made = view["grammar"], view["tables"]
        nouns, verbs = grammar["nouns"], grammar["verbs"]
        lines += ["", say(Text("Grammar"), code), "",
                  say(Text("{word}, declined ({group})", word=made["noun"],
                           group=nouns["classes"][made["noun_class"]]["name"]), code)]
        for c, case in enumerate(nouns["cases"]):
            forms = " · ".join(f"{number} {made['declension'][c][n]['form']}"
                               for n, number in enumerate(nouns["numbers"]))
            lines.append(f"{case}: {forms}")
        for t, tense in enumerate(verbs["tenses"]):
            lines += ["", say(Text("{word}, {tense}", word=made["verb"], tense=tense), code)]
            for p, person in enumerate(verbs["persons"]):
                forms = " · ".join(f"{number} {made['conjugation'][t][p][n]['form']}"
                                   for n, number in enumerate(verbs["numbers"]))
                lines.append(f"{person}: {forms}")
        if made["affixes"]:
            lines += ["", say(Text("Affixes"), code)]
            lines += [f"{row['name']} ({row['rule']}): {row['form']}" for row in made["affixes"]]
        if grammar["boundary"]:
            lines += ["", say(Text("Sound changes at the joins"), code), grammar["boundary"]]
    family = view["etymology"]
    if saved.get("daughters") and family["nodes"]:
        lines += ["", say(Text("{root} down the family", root=family["root"]), code)]
        for node in family["nodes"]:
            path = " → ".join([step["from"] for step in node["steps"][:1]] + [step["to"] for step in node["steps"]])
            lines.append(f"{'  ' * node['depth']}{node['label']}: {node['form']}" + (f" ({path})" if path else ""))
    return "\n".join(lines).strip()
