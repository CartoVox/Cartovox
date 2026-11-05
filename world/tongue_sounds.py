"""A tongue's own sounds: the letters it uses and how its syllables are built.

Flavours give a tongue its meanings and customs -- which things places are
named after, how two roots are put together, what the scaffolding around a
name says. What they cannot give is an author's own phonology: "my language
uses k, t, str and sh, the vowels a, e, i, o and ei, and its syllables are
CV or CVC". A letter here may be several characters -- ``str`` is one
consonant and ``ei`` one vowel -- because that is how conlangers write their
inventories, and splitting ``str`` into three letters would let it be broken
apart at a syllable seam.

A tongue with sounds keeps its dictionary of meanings, but every root in it
is respelled from the author's letters and syllable shapes, so each name on
the map is a string of the author's own syllables. Roots with the same
meaning share one spelling, so the "wolf" in two names is the same word.

A syllable shape is written in group letters: ``C`` is a consonant, ``V`` a
vowel, and any other capital is a group the author defines (``N = m n``).
A part in brackets is optional: ``(C)V(N)`` covers ``V``, ``CV``, ``VN`` and
``CVN``. Letters listed first are used more often, the way a real language
leans on its commonest sounds.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

MAX_UNITS = 48
MAX_GROUP_UNITS = 32
MAX_GROUPS = 6
MAX_PATTERNS = 16
MAX_PATTERN_SYMBOLS = 12
MAX_OPTIONAL = 4
MAX_UNIT_CHARS = 4
MAX_ROOT_SYLLABLES = 4
DEFAULT_PATTERNS = ("CV", "CVC")
DEFAULT_ROOTS = (1, 2)
#: The stress rules an author can choose, in the order the card lists them
#: (world/names.py stress_index says what each does).
STRESS = ("initial", "second", "penultimate", "antepenultimate", "final", "weight", "free")
#: Each rule in a few plain words, for the Compendium and the gazetteer.
STRESS_LABELS = {
    "initial": "first syllable",
    "second": "second syllable",
    "penultimate": "second-to-last syllable",
    "antepenultimate": "third-to-last syllable",
    "final": "last syllable",
    "weight": "second-to-last syllable when it is heavy, else third-to-last",
    "free": "its own syllable in each word",
}
#: How steeply use falls off down a list: the first letter is used about
#: three times as often as the tenth.
DROPOFF = 0.5
_GROUP_NAME = re.compile(r"^[A-Z]$")
_RESERVED = {"C", "V"}


def _clean_unit(raw: Any) -> Optional[str]:
    """One letter as the author wrote it, lower-cased, or None."""
    text = unicodedata.normalize("NFC", str(raw or "")).strip().lower()
    if not text or len(text) > MAX_UNIT_CHARS:
        return None
    if not all(ch.isalpha() or ch == "'" for ch in text) or not any(ch.isalpha() for ch in text):
        return None
    return text


def _units(raw: Any, limit: int, what: str, notes: List[str]) -> List[str]:
    if isinstance(raw, str):
        items = re.split(r"[\s,;/]+", raw)
    elif isinstance(raw, (list, tuple)):
        items = list(raw)
    else:
        items = []
    out: List[str] = []
    skipped: List[str] = []
    for item in items:
        if str(item or "").strip() == "":
            continue
        unit = _clean_unit(item)
        if unit is None:
            skipped.append(str(item).strip()[:12])
            continue
        if unit not in out:
            out.append(unit)
    if skipped:
        notes.append(f"Left out of the {what}: {', '.join(skipped[:6])} "
                     f"(a letter is 1 to {MAX_UNIT_CHARS} letters).")
    if len(out) > limit:
        notes.append(f"Only the first {limit} {what} are used.")
        out = out[:limit]
    return out


def _groups(raw: Any, notes: List[str]) -> Dict[str, List[str]]:
    """Extra groups, from ``{"N": "m n"}`` or lines like ``N = m n``."""
    pairs: List[Tuple[str, Any]] = []
    if isinstance(raw, Mapping):
        pairs = [(str(k).strip(), v) for k, v in raw.items()]
    elif isinstance(raw, str):
        for line in re.split(r"[\n;]+", raw):
            if not line.strip():
                continue
            name, sep, members = line.partition("=")
            if not sep:
                name, sep, members = line.partition(":")
            if not sep:
                notes.append(f"A group is written like N = m n; “{line.strip()[:20]}” is not.")
                continue
            pairs.append((name.strip(), members))
    out: Dict[str, List[str]] = {}
    for name, members in pairs:
        if not _GROUP_NAME.match(name) or name in _RESERVED:
            notes.append(f"A group's name is one capital letter other than C and V; “{name[:16]}” is not.")
            continue
        units = _units(members, MAX_GROUP_UNITS, f"group {name}", notes)
        if units:
            out[name] = units
        if len(out) >= MAX_GROUPS:
            break
    return out


def _parse_pattern(text: str) -> Optional[List[Tuple[str, bool]]]:
    """``(C)V(N)`` as [(C, optional), (V, required), (N, optional)]."""
    symbols: List[Tuple[str, bool]] = []
    optional = False
    for ch in text:
        if ch == "(":
            if optional:
                return None
            optional = True
        elif ch == ")":
            if not optional:
                return None
            optional = False
        elif _GROUP_NAME.match(ch):
            symbols.append((ch, optional))
        else:
            return None
    if optional or not symbols or len(symbols) > MAX_PATTERN_SYMBOLS:
        return None
    if sum(1 for _s, opt in symbols if opt) > MAX_OPTIONAL * 2:
        return None
    return symbols


def _patterns(raw: Any, notes: List[str]) -> List[str]:
    """Syllable shapes as written, upper-cased; ones that cannot be read are
    reported and left out."""
    if isinstance(raw, str):
        items = re.split(r"[\s,;/]+", raw)
    elif isinstance(raw, (list, tuple)):
        items = [str(item) for item in raw]
    else:
        items = []
    out: List[str] = []
    for item in items:
        text = str(item or "").strip().upper()
        if not text:
            continue
        parsed = _parse_pattern(text)
        if parsed is None:
            notes.append(f"“{text[:16]}” is not a syllable shape: write group letters "
                         "like CV or (C)V(C), brackets for optional parts.")
            continue
        if not any(name == "V" and not opt for name, opt in parsed):
            notes.append(f"“{text}” needs a vowel that is always there (a V outside brackets).")
            continue
        if text not in out:
            out.append(text)
        if len(out) >= MAX_PATTERNS:
            break
    return out


def _roots(raw: Any) -> Tuple[int, int]:
    values: List[int] = []
    if isinstance(raw, (list, tuple)):
        values = [int(v) for v in raw if isinstance(v, (int, float)) and not isinstance(v, bool)]
    elif isinstance(raw, str):
        values = [int(v) for v in re.findall(r"\d+", raw)]
    elif isinstance(raw, (int, float)) and not isinstance(raw, bool):
        values = [int(raw)]
    if not values:
        return DEFAULT_ROOTS
    low = max(1, min(MAX_ROOT_SYLLABLES, min(values)))
    high = max(low, min(MAX_ROOT_SYLLABLES, max(values)))
    return low, high


def normalise_sounds(raw: Any) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """The sounds as stored, and notes on anything that was left out.

    A half-finished inventory is kept -- an author typing vowels before
    syllable shapes must not lose them on save -- and :func:`ready` says
    whether it can spell a word yet. ``None`` means nothing was given.
    """
    notes: List[str] = []
    if not isinstance(raw, Mapping):
        return None, notes
    consonants = _units(raw.get("consonants"), MAX_UNITS, "consonants", notes)
    vowels = _units(raw.get("vowels"), MAX_UNITS, "vowels", notes)
    groups = _groups(raw.get("groups"), notes)
    patterns = _patterns(raw.get("syllables"), notes)
    stress = str(raw.get("stress") or "").strip().lower()
    stress = stress if stress in STRESS else ""
    accent = raw.get("accent") is True
    # Stress and its accent mark apply to a tongue spelled by its flavours
    # too, so either alone is worth keeping.
    if not any((consonants, vowels, groups, patterns, stress, accent)):
        return None, notes
    out = {
        "consonants": consonants,
        "vowels": vowels,
        "groups": groups,
        "syllables": patterns,
        "roots": list(_roots(raw.get("roots"))),
        "stress": stress,
    }
    if accent:
        out["accent"] = True
    return out, notes


def has_letters(sounds: Optional[Mapping[str, Any]]) -> bool:
    """Whether the author has given any letters or shapes, not only a stress."""
    return bool(sounds and any(sounds.get(field) for field in
                               ("consonants", "vowels", "groups", "syllables")))


def writes_acute(sounds: Optional[Mapping[str, Any]]) -> bool:
    """Whether the author's own letters already carry an acute accent, in
    which case a stress mark could not be told from a letter."""
    units = [unit for group in _members(sounds or {}).values() for unit in group]
    return any("\u0301" in unicodedata.normalize("NFD", unit) for unit in units)


def usable_patterns(sounds: Optional[Mapping[str, Any]]) -> List[str]:
    """The shapes every letter group of which has letters; CV and CVC when
    the author has given letters but no shapes."""
    if not sounds:
        return []
    members = _members(sounds)
    defined = {name for name, units in members.items() if units}
    written = list(sounds.get("syllables") or []) or list(DEFAULT_PATTERNS)
    return [pattern for pattern in written
            if all(name in defined for name, _opt in _parse_pattern(pattern) or [("?", False)])]


def ready(sounds: Optional[Mapping[str, Any]]) -> bool:
    return bool(sounds and sounds.get("vowels") and usable_patterns(sounds))


def readiness_notes(sounds: Optional[Mapping[str, Any]]) -> List[str]:
    """Why these sounds cannot spell a word yet, in the author's terms."""
    if not has_letters(sounds):
        return []
    notes: List[str] = []
    if not sounds.get("vowels"):
        notes.append("Add vowels to spell words in these sounds.")
    members = _members(sounds)
    defined = {name for name, units in members.items() if units}
    for pattern in sounds.get("syllables") or []:
        missing = sorted({name for name, _opt in _parse_pattern(pattern) or []} - defined)
        if missing:
            notes.append(f"“{pattern}” uses {', '.join(missing)}, which "
                         f"{'has' if len(missing) == 1 else 'have'} no letters yet.")
    if sounds.get("vowels") and not usable_patterns(sounds):
        notes.append("No syllable shape can be spelled yet; until one can, "
                     "the flavours spell the words.")
    return notes


# ---------------------------------------------------------------------------
# Spelling words
# ---------------------------------------------------------------------------

def _weights(count: int) -> np.ndarray:
    raw = 1.0 / np.power(np.arange(1, count + 1, dtype=np.float64), DROPOFF)
    return raw / raw.sum()


def _members(sounds: Mapping[str, Any]) -> Dict[str, List[str]]:
    return {"C": list(sounds.get("consonants") or []),
            "V": list(sounds.get("vowels") or []),
            **{k: list(v) for k, v in (sounds.get("groups") or {}).items()}}


def syllable(rng: np.random.Generator, sounds: Mapping[str, Any]) -> str:
    patterns = usable_patterns(sounds)
    members = _members(sounds)
    pattern = patterns[int(rng.choice(len(patterns), p=_weights(len(patterns))))]
    out = []
    for name, optional in _parse_pattern(pattern) or []:
        if optional and rng.random() < 0.5:
            continue
        units = members.get(name) or []
        if units:
            out.append(units[int(rng.choice(len(units), p=_weights(len(units))))])
    return "".join(out)


def seed_for(*parts: Any) -> int:
    digest = hashlib.sha256("\x1f".join(str(p) for p in parts).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "little") % (2 ** 63)


def spell(sounds: Mapping[str, Any], syllables: int, *key: Any) -> str:
    """One word of ``syllables`` syllables, the same every time for ``key``."""
    rng = np.random.default_rng(seed_for(*key))
    return "".join(syllable(rng, sounds) for _ in range(max(1, int(syllables))))


def respell(bank: Sequence[Mapping[str, Any]], sounds: Mapping[str, Any], tongue_id: str,
            bank_name: str, taken: Dict[str, str]) -> List[Dict[str, Any]]:
    """A bank of morphemes with every form spelled in the tongue's sounds.

    ``taken`` maps each spelling already used to the meaning that owns it,
    across all three banks, so two meanings never share a word and one
    meaning keeps its word wherever it appears.
    """
    low, high = (int(v) for v in sounds.get("roots") or DEFAULT_ROOTS)
    out: List[Dict[str, Any]] = []
    for morpheme in bank:
        meaning = str(morpheme.get("meaning") or morpheme.get("form"))
        form = None
        for attempt in range(24):
            rng = np.random.default_rng(seed_for(tongue_id, bank_name, meaning, attempt))
            count = 1 if bank_name == "suffixes" else int(rng.integers(low, high + 1))
            candidate = spell(sounds, count, tongue_id, meaning, count, attempt)
            owner = taken.get(candidate)
            if len(candidate) >= 2 and (owner is None or owner == meaning):
                form = candidate
                break
        if form is None:
            continue
        taken[form] = meaning
        out.append({**morpheme, "form": form})
    return out


# ---------------------------------------------------------------------------
# Reading a spelled word back
# ---------------------------------------------------------------------------

def _tokens(word: str, sounds: Mapping[str, Any]) -> List[Tuple[str, bool]]:
    """The word as the tongue's letters, longest first; (letter, is_vowel)."""
    members = _members(sounds)
    vowels = set(members["V"])
    units = sorted({u for group in members.values() for u in group}, key=len, reverse=True)
    text = unicodedata.normalize("NFC", word).lower()
    out: List[Tuple[str, bool]] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if not (ch.isalpha() or ch == "'"):
            i += 1
            continue
        unit = next((u for u in units if text.startswith(u, i)), ch)
        out.append((unit, unit in vowels))
        i += len(unit)
    return out


def _max_onset(sounds: Mapping[str, Any]) -> int:
    best = 0
    for pattern in usable_patterns(sounds):
        count = 0
        for name, _opt in _parse_pattern(pattern) or []:
            if name == "V":
                break
            count += 1
        best = max(best, count)
    return best


def split_syllables(word: str, sounds: Mapping[str, Any]) -> List[str]:
    """Syllables by the tongue's own letters: each vowel letter is a nucleus,
    and the consonants between two give the next syllable as long an onset as
    its shapes allow."""
    tokens = _tokens(word, sounds)
    if not tokens:
        return [word.lower()] if word else []
    onset = _max_onset(sounds)
    nuclei = [i for i, (_u, vowel) in enumerate(tokens) if vowel]
    if not nuclei:
        return ["".join(u for u, _v in tokens)]
    cuts = []
    for left, right in zip(nuclei, nuclei[1:]):
        between = right - left - 1
        cuts.append(right - min(between, onset))
    out, start = [], 0
    for cut in cuts:
        out.append("".join(u for u, _v in tokens[start:cut]))
        start = cut
    out.append("".join(u for u, _v in tokens[start:]))
    return [part for part in out if part]


def describe(sounds: Optional[Mapping[str, Any]]) -> str:
    """One line for the Compendium."""
    if not sounds:
        return ""
    parts = []
    if sounds.get("consonants"):
        parts.append("consonants " + " ".join(sounds["consonants"]))
    parts.append("vowels " + " ".join(sounds.get("vowels") or []))
    for name, units in (sounds.get("groups") or {}).items():
        parts.append(f"{name} = " + " ".join(units))
    parts.append("syllables " + ", ".join(usable_patterns(sounds)))
    low, high = sounds.get("roots") or DEFAULT_ROOTS
    parts.append(f"roots of {low}" + (f" to {high}" if high != low else "")
                 + f" syllable{'' if high == 1 else 's'}")
    return "; ".join(parts)
