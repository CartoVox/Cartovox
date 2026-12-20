"""Shipped tongues: real constructed languages an author adds in one click.

A tongue an author defines is a blend of flavours (world/tongues.py). A
*shipped* tongue is a language CartoVox carries whole: its dictionary (every
word with its meaning, part of speech and where it comes from), a sound
flavour learned from those words so new names sound like it, and its own
way of being said. The first is Enochian, the angelic language John Dee and
Edward Kelley recorded in 1583-1585; only public-domain primary text is used
(see assets/tongues/enochian-source.txt for the editions).

The data lives in ``assets/tongues/<id>.json``, written by
``tools/build_shipped_tongues.py`` from the source text beside it. Adding a
tongue to a world writes one ordinary tongue into its World Brief
(``{"id", "name", "flavours": {<id>: 3}, "shipped": <id>}``); the dictionary
is read from the shipped file, never copied into the world, so the Lexicon
lists every word while the world folder only says which tongue it speaks.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .paths import resource_path

#: Every tongue CartoVox ships, in the order the app offers them.
SHIPPED = ("enochian",)

#: The weight a shipped tongue's own flavour carries in its brief entry.
OWN_WEIGHT = 3.0


def is_shipped(tongue_id: Any) -> bool:
    return str(tongue_id or "") in SHIPPED


@lru_cache(maxsize=None)
def _data(tongue_id: str) -> Dict[str, Any]:
    if tongue_id not in SHIPPED:
        raise KeyError(tongue_id)
    path = resource_path("assets", "tongues", f"{tongue_id}.json")
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def data(tongue_id: str) -> Dict[str, Any]:
    """The shipped file, as written by tools/build_shipped_tongues.py."""
    return _data(str(tongue_id))


def roots(tongue_id: str) -> List[Dict[str, Any]]:
    """Every word of the tongue: ``form``, ``meaning``, ``part`` (may be
    empty) and ``cite`` (where in the source it comes from)."""
    return list(_data(str(tongue_id)).get("roots") or [])


def catalog(present: Sequence[str] = ()) -> List[Dict[str, Any]]:
    """The tongues the app offers, each with whether a world has it."""
    out = []
    for tongue_id in SHIPPED:
        meta = _data(tongue_id)
        out.append({"id": tongue_id, "name": meta["name"], "blurb": meta["blurb"],
                    "roots": len(meta.get("roots") or []),
                    "source": meta.get("source", {}).get("short", ""),
                    "added": tongue_id in present})
    return out


def tongue_record(tongue_id: str) -> Dict[str, Any]:
    """The tongue as a World Brief stores it."""
    meta = _data(str(tongue_id))
    return {"id": tongue_id, "name": meta["name"], "flavours": {tongue_id: OWN_WEIGHT},
            "samples": [], "notes": "", "shipped": tongue_id}


def flavour(tongue_id: str) -> Dict[str, Any]:
    """The tongue's sound flavour in the shape world/tongues.FLAVOURS holds."""
    spec = dict(_data(str(tongue_id))["flavour"])
    for key in ("joiners", "fill_vowels"):
        spec[key] = tuple(spec.get(key) or ())
    spec["patterns"] = tuple(tuple(row) for row in spec.get("patterns") or ())
    for bank in ("prefixes", "stems", "suffixes"):
        spec[bank] = "\n".join("|".join([row[0], row[1], ",".join(row[2])])
                               for row in spec.get(bank) or [])
    return spec


# ---------------------------------------------------------------------------
# Saying Enochian
# ---------------------------------------------------------------------------
#
# CartoVox's own reading of Dee's spellings, after the convention the Golden
# Dawn wrote down (public domain): vowels as in Latin, every letter sounded,
# and a consonant that cannot be said beside its neighbour given the vowel
# of its letter name -- "e" for most, "o" for z (zod) -- so "Vorsg" is said
# vor-sej and "Zlida" zod-lee-da. The rules below are written for this app.

_V = "aeiouy"
_DIPHTHONGS = {"ae": ("ay", "ei"), "ai": ("eye", "ai"), "au": ("ow", "au"),
               "ei": ("ay", "ei"), "oi": ("oy", "oi"), "ou": ("oo", "u"),
               "oo": ("oo", "u"), "ee": ("ee", "i"), "ay": ("ay", "ei")}
_DIGRAPHS = {"ch": ("k", "k"), "sh": ("sh", "ʃ"), "th": ("th", "θ"), "ph": ("f", "f"),
             "qu": ("kw", "kw"), "gh": ("g", "g")}
_LETTERS = {"b": ("b", "b"), "c": ("k", "k"), "d": ("d", "d"), "f": ("f", "f"), "g": ("g", "g"),
            "h": ("h", "h"), "j": ("j", "dʒ"), "k": ("k", "k"), "l": ("l", "l"),
            "m": ("m", "m"), "n": ("n", "n"), "p": ("p", "p"), "q": ("k", "k"),
            "r": ("r", "r"), "s": ("s", "s"), "t": ("t", "t"), "v": ("v", "v"),
            "w": ("w", "w"), "x": ("ks", "ks"), "z": ("z", "z")}
#: Consonant pairs a word may begin a syllable with.
_ONSETS = frozenset("""
bl br kl kr dr fl fr gl gr pl pr tr thr shr sk sp st sm sn sl sw kw tw dw
""".split())
#: Consonant pairs a syllable may end in.
_CODAS = frozenset("""
lt ld lk lp lf ls lz lm ln lb lg rt rd rk rp rs rz rm rn rl rg rb rf rv rth rsh
nt nd nk ns nz nj ng nth mp mb ms mz st sk sp ks ts ps ft pt kt ds bz gz vz
""".split())
#: A letter said alone takes its name's vowel before it (el, em) or after (be, de).
_SAID_FIRST = frozenset("flmnrsx")


def _vowel(letter: str, closed: bool) -> Tuple[str, str]:
    if letter in ("i", "y"):
        return ("i", "ɪ") if closed else ("ee", "i")
    if letter == "e":
        return ("e", "ɛ")
    if letter == "o":
        return ("o", "ɔ") if closed else ("o", "o")
    if letter == "u":
        return ("oo", "u")
    return ("a", "a")


def _tokens(word: str) -> List[Dict[str, Any]]:
    """Letters as sounds: consonants with their spelling and IPA, vowels
    with the letter (or diphthong) they are written with."""
    text = re.sub(r"[^a-z]", "", word.lower())
    out: List[Dict[str, Any]] = []
    i = 0
    while i < len(text):
        pair = text[i:i + 2]
        ch = text[i]
        nxt = text[i + 1] if i + 1 < len(text) else ""
        if pair in _DIGRAPHS:
            out.append({"c": True, "say": _DIGRAPHS[pair][0], "ipa": _DIGRAPHS[pair][1]})
            i += 2
            continue
        if ch == "v":
            if nxt and nxt in _V:
                out.append({"c": True, "say": "v", "ipa": "v"})
            else:
                out.append({"c": False, "letter": "u"})
            i += 1
            continue
        if ch == "y" and nxt and nxt in _V and (not out or not out[-1]["c"] or i == 0):
            out.append({"c": True, "say": "y", "ipa": "j"})
            i += 1
            continue
        if pair in _DIPHTHONGS:
            out.append({"c": False, "letter": pair})
            i += 2
            continue
        if ch in _V:
            out.append({"c": False, "letter": ch})
            i += 1
            continue
        if ch == "g" and nxt in ("e", "i", "y"):
            out.append({"c": True, "say": "j", "ipa": "dʒ"})
            i += 1
            continue
        if ch in _LETTERS:
            out.append({"c": True, "say": _LETTERS[ch][0], "ipa": _LETTERS[ch][1]})
        i += 1
    return out


def _epenthetic(letter: str = "e") -> Dict[str, Any]:
    return {"c": False, "letter": letter, "added": True}


def _cons(say: str, ipa: str) -> Dict[str, Any]:
    return {"c": True, "say": say, "ipa": ipa}


def _key(run: Sequence[Mapping]) -> str:
    return "".join(t["say"] for t in run)


def _valid_onset(run: Sequence[Dict[str, Any]]) -> bool:
    return len(run) <= 1 or (len(run) == 2 and _key(run) in _ONSETS)


def _valid_coda(run: Sequence[Dict[str, Any]]) -> bool:
    return len(run) <= 1 or (len(run) == 2 and _key(run) in _CODAS)


def _sounded(tokens: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Every consonant made sayable: z before a consonant is zod, a lone
    consonant takes its letter-name vowel, and a cluster no syllable can
    hold is opened with e."""
    toks: List[Dict[str, Any]] = []
    for index, tok in enumerate(tokens):
        toks.append(tok)
        after = tokens[index + 1] if index + 1 < len(tokens) else None
        if tok["c"] and tok["say"] == "z" and after is not None and after["c"]:
            toks.extend([_epenthetic("o"), _cons("d", "d")])
    if not any(not t["c"] for t in toks):
        if len(toks) == 1:
            tok = toks[0]
            if tok["say"] in _SAID_FIRST:
                return [_epenthetic(), tok]
            return [tok, _epenthetic()]
        # No vowel at all ("Ds", "Crp"): the longest sayable start, then e.
        cut = 2 if _valid_onset(toks[:2]) and len(toks) > 2 else 1
        toks = toks[:cut] + [_epenthetic()] + toks[cut:]
    for _guard in range(12):
        changed = False
        vowels = [i for i, t in enumerate(toks) if not t["c"]]
        first, last = vowels[0], vowels[-1]
        if not _valid_onset(toks[:first]):
            toks.insert(1, _epenthetic())
            continue
        if not _valid_coda(toks[last + 1:]):
            toks.insert(len(toks) - 1, _epenthetic())
            continue
        for left, right in zip(vowels, vowels[1:]):
            run = toks[left + 1:right]
            if len(run) <= 1:
                continue
            if not any(_valid_coda(run[:k]) and _valid_onset(run[k:]) for k in range(len(run) + 1)):
                toks.insert(left + 2, _epenthetic())
                changed = True
                break
        if not changed:
            break
    return toks


def _syllables(toks: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    vowels = [i for i, t in enumerate(toks) if not t["c"]]
    cuts = []
    for left, right in zip(vowels, vowels[1:]):
        run_len = right - left - 1
        # The longest sayable onset goes with the next vowel.
        k = run_len
        for size in range(min(2, run_len), -1, -1):
            onset = toks[right - size:right]
            coda = toks[left + 1:right - size]
            if _valid_onset(onset) and _valid_coda(coda):
                k = size
                break
        cuts.append(right - k)
    out, start = [], 0
    for cut in cuts:
        out.append(toks[start:cut])
        start = cut
    out.append(toks[start:])
    return [syl for syl in out if syl]


def _stress(count: int) -> int:
    return max(0, count - 2)


def say_word(word: str) -> Tuple[str, str, List[str]]:
    """One word: its readable respelling (stressed syllable in capitals),
    its IPA, and its syllables as said."""
    toks = _tokens(word)
    if not toks:
        return "", "", []
    syls = _syllables(_sounded(toks))
    stressed = _stress(len(syls))
    readable, ipa, plain = [], [], []
    for index, syl in enumerate(syls):
        nucleus = next(i for i, t in enumerate(syl) if not t["c"])
        closed = any(t["c"] for t in syl[nucleus + 1:])
        say_parts, ipa_parts = [], []
        for tok in syl:
            if tok["c"]:
                say_parts.append(tok["say"])
                ipa_parts.append(tok["ipa"])
            elif tok["letter"] in _DIPHTHONGS:
                say_parts.append(_DIPHTHONGS[tok["letter"]][0])
                ipa_parts.append(_DIPHTHONGS[tok["letter"]][1])
            else:
                spoken = _vowel(tok["letter"], closed)
                say_parts.append(spoken[0])
                ipa_parts.append(spoken[1])
        text = "".join(say_parts)
        plain.append(text)
        readable.append(text.upper() if index == stressed and len(syls) > 1 else text)
        ipa.append(("ˈ" if index == stressed else "") + "".join(ipa_parts))
    if len(syls) == 1:
        readable = [readable[0].upper()]
    return "-".join(readable), "/" + ".".join(ipa) + "/", plain


def say(text: str) -> Tuple[str, str]:
    """A word or a line (a given and a family name) as Enochian says it."""
    words = [w for w in re.split(r"[\s\-'’]+", str(text or "")) if re.search(r"[A-Za-z]", w)]
    if not words:
        return "", "//"
    said = [say_word(w) for w in words]
    readable = " ".join(s for s, _i, _p in said if s)
    ipa = "/" + " ".join(i.strip("/") for _s, i, _p in said if i.strip("/")) + "/"
    return readable, ipa


def syllables(text: str) -> List[str]:
    out: List[str] = []
    for word in re.split(r"[\s\-'’]+", str(text or "")):
        if re.search(r"[A-Za-z]", word):
            out.extend(say_word(word)[2])
    return out


#: How each shipped tongue is said: ``{id: (say, syllables)}``.
READERS = {"enochian": (say, syllables)}


def reading(spec: Optional[Mapping]) -> Optional[Tuple[Any, Any]]:
    """A family spec's own reader, when it is a shipped tongue's."""
    key = (spec or {}).get("say") if isinstance(spec, Mapping) else None
    return READERS.get(str(key)) if key else None

