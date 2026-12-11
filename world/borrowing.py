"""How a name sounds in another tongue's mouth: loanword adaptation.

A people who meet a name in a neighbour's tongue do not learn new sounds to
say it. They say it with the sounds they have: a tongue with no ``th`` says
``t``, one with no clusters breaks them with a vowel, one whose words all end
in a vowel adds one. That is how Old Norse *Jórvík* became English *York*
and English *Christmas* became Maori *Kirihimete*.

``names.exonym`` wears a name down the same way for every neighbour. This
reads each tongue's own sounds instead, from the roots it builds names with
(or from the author's inventory, for a tongue with its own sounds), so one
place is a different word in every tongue that speaks of it:

* :func:`profile` -- the letters a tongue writes, the longest consonant run it
  allows at a word's start, middle and end, and the vowel it breaks a run
  with;
* :func:`adapt` -- a word said with those sounds: each sound it lacks becomes
  the nearest one it has, and runs it cannot say are broken or closed;
* :func:`borrowed_forms` -- a name in every other tongue a world speaks.

It is read-only: nothing here renames a place or changes a saved world.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

#: Letters written together for one sound, longest first.
DIGRAPHS = ("tch", "th", "dh", "sh", "zh", "kh", "gh", "ch", "ph", "rh", "wh", "ng", "ts", "dz", "qh")
VOWELS = "aeiouy"
#: Digraphs that are just as often two sounds where two roots meet; a
#: tongue with both letters and not the digraph says them one by one.
LOOSE = ("ts", "dz", "ng")

#: The sounds a mouth reaches for when it lacks one, nearest first. A choice
#: may be two sounds (``x`` is ``k`` + ``s``).
NEAREST: Dict[str, Tuple[str, ...]] = {
    "th": ("t", "s", "d", "f", "h"), "dh": ("d", "th", "z", "t"), "sh": ("s", "ch", "h"),
    "zh": ("z", "j", "sh", "s"), "kh": ("k", "h", "g"), "gh": ("g", "h", "k"),
    "ch": ("sh", "ts", "t", "k", "s"), "ph": ("f", "p", "h"), "rh": ("r", "l"),
    "wh": ("w", "f", "h"), "ng": ("n", "g"), "ts": ("s", "ch", "t"), "dz": ("z", "j", "d"),
    "qh": ("k", "q", "h"), "tch": ("ch", "sh", "t"),
    "b": ("p", "v", "m"), "c": ("k", "s"), "d": ("t", "dh", "r"), "f": ("p", "h", "wh", "b", "v"),
    "g": ("k", "gh", "ng"), "h": ("kh", "gh", ""), "j": ("y", "dz", "z", "ch", "g", "h"),
    "k": ("c", "q", "g", "kh", "h"), "l": ("r", "n", "d"), "m": ("n", "b"), "n": ("m", "ng"),
    "p": ("b", "f", "ph"), "q": ("k", "g", "kh"), "r": ("l", "rh", "d"), "s": ("z", "sh", "th", "ts", "h"),
    "t": ("d", "th", "k"), "v": ("b", "w", "f", "p"), "w": ("v", "wh", "b", "u"), "x": ("ks", "kh", "s", "k"),
    "y": ("j", "i"), "z": ("s", "dz", "j", "zh"),
    "a": ("e", "o"), "e": ("i", "a"), "i": ("e", "y"), "o": ("u", "a"), "u": ("o", "i"),
}


def _plain(text: Any) -> str:
    """Lower case, without accents, apostrophes, hyphens or spaces."""
    text = unicodedata.normalize("NFKD", str(text or "").lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"[^a-z]", "", text)


def _is_vowel(token: str, following: str = "") -> bool:
    """``y`` and ``w`` are vowels only where no vowel follows them."""
    if token in ("y", "w"):
        return token == "y" and not (following and following[0] in VOWELS)
    return bool(token) and token[0] in "aeiou"


def tokens(word: str, units: Sequence[str] = ()) -> List[str]:
    """The word cut into sounds, digraphs and a tongue's own letters whole."""
    joined = sorted(set(DIGRAPHS) | {u for u in units if len(u) > 1}, key=len, reverse=True)
    out, at = [], 0
    while at < len(word):
        unit = next((u for u in joined if word.startswith(u, at)), word[at])
        out.append(unit)
        at += len(unit)
    return out


def _shape(parts: Sequence[str]) -> List[bool]:
    """Which of the sounds are vowels."""
    return [_is_vowel(token, parts[i + 1] if i + 1 < len(parts) else "") for i, token in enumerate(parts)]


def _runs(parts: Sequence[str]) -> List[Tuple[bool, List[str]]]:
    """Consecutive consonants and vowels, as ``(is_vowel, sounds)`` runs."""
    out: List[Tuple[bool, List[str]]] = []
    for token, vowel in zip(parts, _shape(parts)):
        if out and out[-1][0] == vowel:
            out[-1][1].append(token)
        else:
            out.append((vowel, [token]))
    return out


def profile(spec: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """What a tongue can say, read off the roots it builds its names from.

    ``consonants`` and ``vowels`` are the sounds its roots are written with
    (and, for a tongue with its own sounds, its inventory); ``onset``,
    ``medial`` and ``coda`` the longest consonant run it puts before a word's
    first vowel, between two vowels and after its last; ``finals`` the
    consonants a word may end on; ``fill`` the vowel it breaks a run with;
    ``doubles`` whether it writes a consonant twice."""
    spec = spec or {}
    sounds = spec.get("sounds") if isinstance(spec.get("sounds"), Mapping) else {}
    units = [_plain(u) for u in list(sounds.get("consonants") or []) + list(sounds.get("vowels") or [])]
    units = [u for u in units if u]
    consonants, vowels, finals = set(), set(), set()
    onset = medial = coda = 0
    doubles = False
    tallies: Dict[str, int] = {}
    for bank in ("prefixes", "stems", "suffixes"):
        for root in spec.get(bank) or ():
            form = _plain(root.get("form") if isinstance(root, Mapping) else root)
            if len(form) < 2:
                continue
            parts = tokens(form, units)
            # A tongue with no authored inventory writes its phonology in
            # its roots. Read the letters inside a cluster-like digraph too:
            # ``thrak`` says it has plain t and h, not only a th sound. A
            # single sound such as ``ng`` or ``wh`` stays whole, so Motu is
            # not credited with g or w it never says alone.
            if not units:
                for token in parts:
                    if len(token) > 1 and token not in ("ng", "wh"):
                        for char in token:
                            if char.isalpha():
                                (vowels if char in VOWELS else consonants).add(char)
            runs = _runs(parts)
            for i, (vowel, run) in enumerate(runs):
                if vowel:
                    vowels.update(run)
                    for token in run:
                        tallies[token] = tallies.get(token, 0) + 1
                    continue
                consonants.update(run)
                doubles = doubles or any(a == b for a, b in zip(run, run[1:]))
                if i == 0:
                    onset = max(onset, len(run))
                elif i == len(runs) - 1:
                    # A suffix's opening run is a middle once it is glued on.
                    coda = max(coda, len(run))
                    finals.add(run[-1])
                else:
                    medial = max(medial, len(run))
    for unit in units:
        (vowels if _is_vowel(unit) else consonants).add(unit)
    if not vowels:
        vowels = set("aeiou")
    fill_vowels = [v for v in (spec.get("fill_vowels") or ()) if v in vowels]
    fill = fill_vowels[0] if fill_vowels else (max(tallies, key=tallies.get) if tallies else "a")
    medial = max(medial, onset, 1)
    if spec.get("open_syllable"):
        coda = min(coda, 1)
    return {"consonants": consonants, "vowels": vowels, "finals": finals,
            "onset": max(onset, 1), "medial": medial, "coda": coda,
            "fill": fill, "doubles": doubles, "units": units}


def _substitute(token: str, have: set) -> List[str]:
    """The nearest sound(s) a mouth with ``have`` says for ``token``."""
    if token in have:
        return [token]
    # Two letters that are also two sounds side by side (Gund + zad).
    if token in LOOSE and all(ch in have for ch in token):
        return list(token)
    for choice in NEAREST.get(token, ()):
        if choice == "":
            return []
        parts = tokens(choice) if len(choice) > 1 and choice not in DIGRAPHS else [choice]
        if all(part in have for part in parts):
            return parts
    # A digraph whose letters the tongue has separately.
    if len(token) > 1 and all(ch in have for ch in token):
        return list(token)
    # Nothing near: the second choice's second choice, then silence.
    for choice in NEAREST.get(token, ()):
        for second in NEAREST.get(choice, ()):
            if second and second in have:
                return [second]
    return []


def adapt(word: Any, prof: Mapping[str, Any]) -> str:
    """``word`` as a tongue with ``prof`` (:func:`profile`) says it.

    Each sound the tongue lacks becomes the nearest one it has; a run of
    consonants longer than it allows at the start, the middle or the end is
    broken with its fill vowel, and a word may only end on a consonant the
    tongue ends words on. Returns the word in title case."""
    plain = _plain(word)
    if not plain:
        return str(word or "")
    have_c, have_v = set(prof["consonants"]), set(prof["vowels"])
    parts = tokens(plain, prof.get("units") or ())
    shape = _shape(parts)
    said: List[str] = []
    for token, vowel in zip(parts, shape):
        if vowel:
            said.extend([token] if token in have_v else (_substitute(token, have_v) or [prof["fill"]]))
        else:
            said.extend(_substitute(token, have_c))
    if not prof.get("doubles"):
        said = [t for i, t in enumerate(said) if i == 0 or t != said[i - 1] or t in have_v]
    runs = _runs(said)
    fill = prof["fill"]
    out: List[str] = []
    for i, (vowel, run) in enumerate(runs):
        if vowel:
            out.extend(run)
            continue
        first, last = i == 0, i == len(runs) - 1
        limit = prof["onset"] if first else prof["coda"] if last else prof["medial"]
        if last and not first:
            # The word's end: keep what the tongue closes words with, give
            # the rest a vowel each.
            keep = 0
            if limit and run[-1] in prof["finals"]:
                keep = min(limit, len(run))
            head, tail = run[:len(run) - keep], run[len(run) - keep:]
            for c in head:
                out.extend([c, fill])
            out.extend(tail)
            continue
        while len(run) > limit:
            # Break the run after its first sound: s-k-j becomes s-u-k-j.
            out.extend([run[0], fill])
            run = run[1:]
        out.extend(run)
    if out and not _is_vowel(out[-1]) and len(runs) == 1:
        out.append(fill)
    text = "".join(out)
    return text[:1].upper() + text[1:] if text else str(word)


def _stem_of(record: Mapping[str, Any], name: str) -> str:
    from .names import _core_of
    stem = str(record.get("stem") or "").strip()
    return stem or _core_of(name)


def borrowed_forms(stem: str, own: Optional[str], specs: Mapping[str, Mapping[str, Any]],
                   spoken: Iterable[str], labels: Optional[Mapping[str, str]] = None,
                   limit: int = 6, profiles: Optional[Dict[str, Dict[str, Any]]] = None
                   ) -> List[Dict[str, str]]:
    """``stem`` as every other tongue in ``spoken`` says it.

    Each row is ``{"tongue", "label", "name"}``; a tongue that says it the
    same way is left out, so an empty list means every neighbour can say the
    name as it is. ``profiles`` is a cache of :func:`profile` by tongue,
    for a caller saying many names."""
    out: List[Dict[str, str]] = []
    cache: Dict[str, Dict[str, Any]] = profiles if profiles is not None else {}
    for key in spoken:
        if key == own or key not in specs:
            continue
        if key not in cache:
            cache[key] = profile(specs[key])
        prof = cache[key]
        said = adapt(stem, prof)
        if _plain(said) == _plain(stem):
            continue
        out.append({"tongue": key, "label": str((labels or {}).get(key) or key.title()), "name": said})
        if len(out) >= limit:
            break
    return out
