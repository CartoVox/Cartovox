"""Given-name forms: feminine, masculine and neutral given names per tongue.

Many languages mark a given name's gender with its ending (Latin Julia and
Julius, Slavic -a and a consonant), and many do not mark it at all. A tongue
here does one or the other. When it marks it, each form owns a few endings
drawn from the tongue's own sounds -- its vowels, and the consonants its
words may close on -- seeded by the tongue's key, so a tongue always gives
the same endings, and two tongues give different ones. An author can write
their own endings on the tongue's card in the World Brief (beside its
Sounds), or say the tongue makes no distinction, and then every form is one
pool of names.

A daughter tongue (one an author made descend from another, world/tongues.py)
does not draw endings of its own: it inherits its parent's, worn by its own
sound changes the way its roots are, so the parent's feminine "-a" may be
the daughter's "-o" -- unless the author wrote the daughter its own.

A name in a form is the tongue's ordinary given name with its ending taken
off and the form's put on: the roots and their meaning stay, so "Corvan"
(raven + kin) may be the feminine "Corva" or the neutral "Corve". Family
names and place names never take a form.

The forms are read on request: the name forge, Suggest a name, the Quick
NPC and the tongue's page. The people the world generates for the author
(an inn's keeper and regulars, a town's notables, a starter set's
characters) are given a form when the world's switch is on
(:func:`cast_on`). A new world is made with it on (:func:`begin_world`);
a world made before the switch existed has no switch file, so it is off
there and every name those people had stays until the author turns it on.
Nothing here changes what a build saves.
"""
from __future__ import annotations

import os
import re
import unicodedata
from typing import Any, Dict, List, Mapping, Optional, Sequence

FORMS = ("feminine", "masculine", "neutral")
#: How the pages and menus call each form.
FORM_LABELS = {"feminine": "Feminine", "masculine": "Masculine", "neutral": "Neutral"}
#: The pronouns a character page made in a form opens with.
PRONOUNS = {"feminine": "she/her", "masculine": "he/him", "neutral": "they/them"}
MAX_ENDINGS = 6
MAX_ENDING_CHARS = 5
#: How far back a daughter's line is followed for its endings, at most.
MAX_GENERATIONS = 8
#: How the people a world generates are shared among the forms, when the
#: author has turned that on: mostly feminine and masculine, a few neutral.
CAST_SHARES = (("feminine", 0.45), ("masculine", 0.45), ("neutral", 0.10))
#: Where the world switch is kept: an author file under codex/, which
#: travels with the world and is read by nothing a build makes.
CAST_FILE = os.path.join("codex", "given_names.json")

_VOWELS = "aeiouy"
_PRONOUN_WORDS = {
    "feminine": {"she", "her", "hers", "herself", "woman", "female", "f"},
    "masculine": {"he", "him", "his", "himself", "man", "male", "m"},
    "neutral": {"they", "them", "their", "theirs", "themself", "ze", "zir", "xe", "xem", "it", "neutral",
                "nonbinary", "enby"},
}


def clean_form(value: Any) -> str:
    """One of FORMS, or "" for any form."""
    text = str(value or "").strip().lower()
    return text if text in FORMS else ""


def form_from_pronouns(text: Any) -> str:
    """The form a character's pronouns ask for ("she/her" is feminine), or
    "" when they say none or more than one."""
    words = set(re.findall(r"[^\W\d_]+", str(text or "").lower()))
    found = [form for form in FORMS if words & _PRONOUN_WORDS[form]]
    return found[0] if len(found) == 1 else ""


def _clean_ending(raw: Any) -> str:
    text = unicodedata.normalize("NFC", str(raw or "")).strip().lower().lstrip("-")
    if not text or len(text) > MAX_ENDING_CHARS or not all(ch.isalpha() for ch in text):
        return ""
    return text


def _endings(raw: Any) -> List[str]:
    items = re.split(r"[\s,;/]+", raw) if isinstance(raw, str) else list(raw or []) \
        if isinstance(raw, (list, tuple)) else []
    out: List[str] = []
    for item in items:
        ending = _clean_ending(item)
        if ending and ending not in out:
            out.append(ending)
        if len(out) >= MAX_ENDINGS:
            break
    return out


def normalise(raw: Any) -> Optional[Dict[str, Any]]:
    """A tongue's given-name forms as the brief stores them, or None when the
    author has said nothing (the tongue then derives its own).

    ``{"marks": False}`` is a tongue that makes no distinction; otherwise
    ``{"marks": True, "feminine": [...], ...}``, a form the author left empty
    taking the derived endings."""
    if not isinstance(raw, Mapping):
        return None
    if raw.get("marks") is False:
        return {"marks": False}
    out: Dict[str, Any] = {"marks": True}
    for form in FORMS:
        endings = _endings(raw.get(form))
        if endings:
            out[form] = endings
    return out if len(out) > 1 or raw.get("marks") is True else None


# ---------------------------------------------------------------------------
# Endings from a tongue's sounds
# ---------------------------------------------------------------------------

def _inventory(spec: Mapping[str, Any]) -> tuple:
    """The tongue's vowels and the consonants its words may end on, the
    commonest first."""
    from .tongue_sounds import _edges, _members, coda_ok, ready
    sounds = spec.get("sounds")
    if sounds and ready(sounds):
        members = _members(sounds)
        _opens, closes, _bare = _edges(sounds)
        codas = [unit for unit in members["C"] if closes and coda_ok([unit])]
        return list(members["V"]), codas
    vowels: Dict[str, int] = {}
    codas: Dict[str, int] = {}
    for bank in ("prefixes", "stems", "suffixes"):
        for morpheme in spec.get(bank) or []:
            form = _plain(str(morpheme.get("form") or ""))
            for ch in form:
                if ch in _VOWELS and ch != "y":
                    vowels[ch] = vowels.get(ch, 0) + 1
            if len(form) >= 2 and form[-1].isalpha() and form[-1] not in _VOWELS and form[-2] in _VOWELS:
                codas[form[-1]] = codas.get(form[-1], 0) + 1
    rank = lambda tally: [key for key, _n in sorted(tally.items(), key=lambda kv: (-kv[1], kv[0]))]
    return rank(vowels), rank(codas)


def _plain(text: str) -> str:
    """Lower case without accents: the letters endings are read in."""
    from .names import _unaccent
    return _unaccent(text).lower()


def derive(key: str, spec: Mapping[str, Any]) -> Dict[str, Any]:
    """The endings a tongue gives each form, from its own sounds.

    Each form owns a vowel of the tongue's commonest few, picked by a draw
    seeded on the tongue's key; the feminine ends open on it, the masculine
    mostly closes it on one of the consonants the tongue's words end on, the
    neutral does a little of both. Owning a vowel each keeps every ending
    of one form from being the end of another's, so a name says its form.
    A tongue with too few sounds to tell three forms apart makes no
    distinction."""
    import numpy as np
    from .names import _stable_hash
    vowels, codas = _inventory(spec)
    rng = np.random.default_rng(_stable_hash(("given-forms", str(key))) % (2 ** 31))
    common = vowels[:4]
    if len(common) < 2 or (len(common) < 3 and not codas):
        return {"marks": False, "derived": True}
    order = [common[int(i)] for i in rng.permutation(len(common))]
    closing = [codas[int(i)] for i in rng.permutation(min(4, len(codas)))] if codas else []
    feminine_v, masculine_v = order[0], order[1]
    out: Dict[str, Any] = {"marks": True, "derived": True,
                           "feminine": [feminine_v], "masculine": [], "neutral": []}
    if closing:
        out["masculine"] = [masculine_v + coda for coda in closing[:2]]
        if len(closing) > 2:
            out["feminine"].append(feminine_v + closing[-1])
    else:
        out["masculine"] = [masculine_v]
    if len(order) > 2:
        neutral_v = order[2]
        out["neutral"] = [neutral_v] + ([neutral_v + closing[0]] if closing else [])
    else:
        # Two vowels: the neutral closes the feminine's vowel on a consonant
        # the masculine does not use.
        spare = [coda for coda in closing if feminine_v + coda not in out["feminine"]]
        out["neutral"] = [feminine_v + spare[0]]
    return out


def _apart(forms: Mapping[str, Sequence[str]]) -> bool:
    """Whether no ending of one form is the end of another form's."""
    return not any(a.endswith(b) or b.endswith(a)
                   for form in FORMS for other in FORMS if form < other
                   for a in forms.get(form) or [] for b in forms.get(other) or [])


def inherited(spec: Mapping[str, Any], _depth: int = 0) -> Optional[Dict[str, Any]]:
    """A daughter tongue's endings: its parent's, run through the daughter's
    sound changes, or None for a tongue with no parent among the installed
    tongues (``names.family_specs``).

    An ending closes a name, so a change at the end of a root reaches it and
    one at the start of a root does not. A change that would wear an ending
    away, or make it sound like another form's, leaves that ending as the
    parent had it, so the daughter's names still say their form."""
    from . import sound_changes
    from .names import family_specs
    parent_key = str(spec.get("parent") or "")
    tongue = spec.get("tongue") if isinstance(spec.get("tongue"), Mapping) else None
    if not parent_key or tongue is None or _depth >= MAX_GENERATIONS:
        return None
    parent_spec = family_specs().get(parent_key)
    if not parent_spec:
        return None
    parent = forms_of(parent_key, parent_spec, _depth=_depth + 1)
    if not parent.get("marks"):
        return {"marks": False, "inherited": parent_key}
    rules, _notes = sound_changes.parse(tongue.get("changes"))
    rules = [rule for rule in rules if rule["before"][:1] != ["#"]]
    vowels = list((parent_spec.get("sounds") or {}).get("vowels") or sound_changes.DEFAULT_VOWELS)
    old = {form: list(parent.get(form) or []) for form in FORMS}
    worn = {form: [_clean_ending(sound_changes.apply(ending, rules, vowels)) or ending for ending in endings]
            for form, endings in old.items()}
    if not _apart(worn):
        for form in FORMS:
            others = {other: worn[other] for other in FORMS if other != form}
            worn[form] = [new if _apart({form: [new], **others}) else was
                          for new, was in zip(worn[form], old[form])]
    if not _apart(worn):
        worn = old
    out: Dict[str, Any] = {"marks": True, "inherited": parent_key}
    for form in FORMS:
        out[form] = list(dict.fromkeys(worn[form]))
    return out


def forms_of(key: str, spec: Optional[Mapping[str, Any]],
             override: Optional[Mapping[str, Any]] = None, _depth: int = 0) -> Dict[str, Any]:
    """The forms a tongue gives: the author's, where they wrote any, over
    its own -- a daughter's inherited ones (:func:`inherited`), any other
    tongue's derived ones. ``authored`` says whether the author said anything.

    A tongue the author defined keeps its endings on its card in the World
    Brief; ``override`` is what they wrote for a built-in family in the
    Lexicon (:func:`family_forms`), and is read for built-in families only."""
    spec = spec or {}
    derived = inherited(spec, _depth) or derive(key, spec)
    tongue = spec.get("tongue") if isinstance(spec.get("tongue"), Mapping) else {}
    authored = normalise(tongue.get("given_forms"))
    if authored is None and not str(key).startswith("tongue:"):
        authored = normalise(override)
    if authored is None:
        return {**derived, "authored": False}
    if not authored["marks"]:
        return {"marks": False, "authored": True}
    out: Dict[str, Any] = {"marks": True, "authored": True}
    for form in FORMS:
        out[form] = list(authored.get(form) or derived.get(form) or [])
    return out


def classify(word: str, forms: Mapping[str, Any]) -> str:
    """The form a name's ending says, by the longest ending it closes on;
    "" when it closes on none."""
    if not forms.get("marks"):
        return ""
    low = _plain(word)
    best, size = "", 0
    for form in FORMS:
        for ending in forms.get(form) or []:
            plain = _plain(ending)
            if len(plain) > size and low.endswith(plain) and len(low) > len(plain):
                best, size = form, len(plain)
    return best


def shape(stem: str, ending: str, forms: Mapping[str, Any]) -> str:
    """The stem with the ending it closes on taken off and ``ending`` put
    on. A vowel ending takes the place of the stem's last vowels, so Corvan
    and -a give Corva, not Corvana."""
    from .names import _title, _unaccent
    word = _unaccent(str(stem))
    low = word.lower()
    cut = 0
    for form in FORMS:
        for other in forms.get(form) or []:
            plain = _plain(other)
            if len(plain) > cut and low.endswith(plain) and len(low) - len(plain) >= 2:
                cut = len(plain)
    if cut:
        word = word[:-cut]
    if ending and _plain(ending)[0] in _VOWELS:
        while len(word) > 2 and _plain(word[-1]) in _VOWELS:
            word = word[:-1]
    return _title(word + ending)


def in_form(language: Any, rng: Any, draft: Sequence[Any], form: str,
            forms: Mapping[str, Any]) -> Optional[tuple]:
    """A drafted given name (``Language.draft``) in ``form``, as a draft, or
    None when the tongue cannot say it in that form. A tongue that makes no
    distinction gives the draft as it was."""
    from .names import _is_ugly
    if not form or not forms.get("marks"):
        return tuple(draft)
    _name, stem, parts, gloss = draft
    endings = list(forms.get(form) or [])
    if endings:
        word = shape(stem, endings[int(rng.integers(0, len(endings)))], forms)
    else:
        # A form with no endings of its own is the names that close on
        # none of the others'.
        from .names import _unaccent
        word = _unaccent(str(stem))
    if classify(word, forms) != (form if endings else ""):
        return None
    if _is_ugly(word, language.spec):
        return None
    if language.accent:
        word = language.mark(word)
    return word, word, parts, gloss


def samples(key: str, spec: Mapping[str, Any], seed: int = 0, count: int = 4,
            taken: Optional[set] = None, override: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """A few given names in each form, for a tongue's card and its page:
    ``{"forms": {...}, "names": {form: [{name, say, meaning}]}}``; one pool
    under "" for a tongue that makes no distinction."""
    import numpy as np
    from .names import Language, _stable_hash, installed_tongues
    forms = forms_of(key, spec, override)
    taken = set(taken or ())
    out: Dict[str, List[Dict[str, Any]]] = {}
    wanted = FORMS if forms.get("marks") else ("",)
    base = _stable_hash(("given-form-samples", str(key), int(seed))) % (2 ** 31)
    with installed_tongues({key: spec}):
        language = Language(key, base)
        for slot, form in enumerate(wanted):
            rows: List[Dict[str, Any]] = []
            for index in range(count * 12):
                rng = np.random.default_rng([base, slot, index])
                made = in_form(language, rng, language.draft(rng, "person"), form, forms)
                if not made or made[1].casefold() in taken:
                    continue
                taken.add(made[1].casefold())
                record = language.record("person", made)
                rows.append({"name": record["name"], "say": record.get("say") or "",
                             "meaning": str(record.get("gloss") or "")})
                if len(rows) >= count:
                    break
            out[form] = rows
    return {"forms": forms, "names": out}


# ---------------------------------------------------------------------------
# The world switch for the people a world generates
# ---------------------------------------------------------------------------

def _read_file(world_dir: str) -> Dict[str, Any]:
    from .manifest import read_json
    data = read_json(os.path.join(world_dir, CAST_FILE), {}) or {}
    return dict(data) if isinstance(data, Mapping) else {}


def _write_file(world_dir: str, data: Mapping[str, Any]) -> None:
    from .manifest import atomic_write_json
    path = os.path.join(world_dir, CAST_FILE)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    atomic_write_json(path, {**data, "schema_version": 1})


def cast_on(world_dir: str) -> bool:
    """Whether the people this world generates are given a form: on for a
    world made with the switch (:func:`begin_world`) or turned on, off for
    one with no switch file, which was made before it existed."""
    return _read_file(world_dir).get("on") is True


def set_cast(world_dir: str, on: Any) -> Dict[str, Any]:
    if not isinstance(on, bool):
        raise ValueError("on must be true or false")
    _write_file(world_dir, {**_read_file(world_dir), "on": on})
    return {"on": on}


def family_forms(world_dir: str) -> Dict[str, Dict[str, Any]]:
    """The endings the author wrote for built-in families in the Lexicon,
    ``{family: normalised forms}``; kept beside the switch."""
    raw = _read_file(world_dir).get("families")
    out: Dict[str, Dict[str, Any]] = {}
    for key, value in (raw.items() if isinstance(raw, Mapping) else ()):
        forms = normalise(value)
        if forms and not str(key).startswith("tongue:"):
            out[str(key)] = forms
    return out


def set_family_forms(world_dir: str, family: str, raw: Any) -> Dict[str, Any]:
    """Write a built-in family's endings, or ``{"marks": False}`` for no
    distinction; None (or no ending at all) gives it back its own."""
    from .names import FAMILIES
    family = str(family or "")
    if family.startswith("tongue:"):
        raise ValueError("Write the endings of a tongue you made on its card in the World Brief")
    if family not in FAMILIES:
        raise KeyError(f"This world has no tongue {family!r}")
    data = _read_file(world_dir)
    families = family_forms(world_dir)
    forms = normalise(raw) if raw is not None else None
    if forms is not None and forms["marks"] and len(forms) == 1:
        forms = None
    if forms is None:
        families.pop(family, None)
    else:
        families[family] = forms
    data["families"] = families
    _write_file(world_dir, data)
    return forms or {}


def begin_world(world_dir: str) -> None:
    """Turn the switch on for a world being made (world/job_runners.py
    ``run_generation``), unless its folder already has a switch. The file's
    absence is what marks a world made before the switch, so it is written
    here and nowhere else."""
    if not os.path.exists(os.path.join(world_dir, CAST_FILE)):
        set_cast(world_dir, True)


def cast_forms(salt: str, count: int) -> List[str]:
    """The forms of ``count`` generated people, the same every time for one
    ``salt`` (a town, an inn, a starter set)."""
    import numpy as np
    from .names import _stable_hash
    rng = np.random.default_rng(_stable_hash(("cast-forms", str(salt))) % (2 ** 31))
    shares = np.array([share for _form, share in CAST_SHARES])
    picks = rng.choice(len(CAST_SHARES), size=max(0, int(count)), p=shares / shares.sum())
    return [CAST_SHARES[int(i)][0] for i in picks]
