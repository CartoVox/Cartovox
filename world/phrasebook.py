"""A phrasebook for each tongue: the handful of things a game master says.

A table meets a tongue at a gate or a well, not in a gazetteer: a greeting,
a warning, "where is the road?", "we come in peace". Conlang tools offer a
phrasebook beside the dictionary for exactly that. Here each phrase is a run
of words of the tongue, one word per idea, in the phrase's English order --
a word-for-word gloss, not a grammar -- so a game master can say it aloud and
the players hear the language the map is named in.

Ideas the tongue's dictionary already holds (water, road, gold, home, peace)
use its own root, so "water" in a phrase is the "water" in a river's name.
Every other idea is a word invented in the tongue's own sounds: a tongue
with an inventory spells it from its letters and syllables; one blended from
flavours spells it from the letters and syllables its roots use most. Every
word is drawn from the tongue and the idea alone, so a phrasebook reads the
same every time it is made, and its invented meanings say so.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import sound_changes
from .tongue_sounds import natural, spell, word_ok

#: (English, the ideas in it, its closing mark). ``{place}`` is a place of
#: the world the game master can name.
PHRASES: Tuple[Tuple[str, Tuple[str, ...], str], ...] = (
    ("Hello", ("hello",), "."),
    ("Farewell", ("farewell",), "."),
    ("Thank you", ("thanks",), "."),
    ("Yes", ("yes",), "."),
    ("No", ("no",), "."),
    ("Friend", ("friend",), "."),
    ("Stranger", ("stranger",), "."),
    ("Peace, friend", ("peace", "friend"), "."),
    ("We come in peace", ("we", "come", "peace"), "."),
    ("Where is the road?", ("where", "road"), "?"),
    ("We need water", ("we", "need", "water"), "."),
    ("Help us!", ("help", "we"), "!"),
    ("Beware!", ("danger",), "!"),
    ("How much gold?", ("how-much", "gold"), "?"),
    ("Go home", ("go", "home"), "."),
    ("Welcome to {place}", ("welcome", "{place}"), "."),
    ("Long live the lord of {place}!", ("live", "lord", "{place}"), "!"),
)
_VOWELS = "aeiouy"
_DIGRAPHS = ("th", "kh", "gh", "zh", "sh", "ch", "ph", "ng", "dh")


def _own_word(spec: Mapping[str, Any], idea: str) -> Optional[str]:
    """The tongue's own root for an idea, when its dictionary has one."""
    for bank in ("stems", "prefixes"):
        for morpheme in spec.get(bank) or []:
            sense = re.split(r"[,;(]", str(morpheme.get("meaning") or "").lower())[0].strip()
            sense = re.sub(r"^(the|a|an)\s+", "", sense)
            if sense == idea:
                return str(morpheme["form"]).lower()
    return None


def _units(form: str) -> List[str]:
    out, i = [], 0
    while i < len(form):
        two = form[i:i + 2]
        if two in _DIGRAPHS:
            out.append(two)
            i += 2
        elif form[i].isalpha():
            out.append(form[i])
            i += 1
        else:
            i += 1
    return out


def inventory(spec: Mapping[str, Any]) -> Dict[str, Any]:
    """The sounds a phrase word is spelled in: the tongue's own inventory, or
    one read off its roots -- the letters they use most, in CV and CVC
    syllables (CV alone for a tongue whose syllables are all open)."""
    if spec.get("sounds"):
        return dict(spec["sounds"])
    consonants: Counter = Counter()
    vowels: Counter = Counter()
    for bank in ("prefixes", "stems", "suffixes"):
        for morpheme in spec.get(bank) or []:
            for unit in _units(str(morpheme.get("form") or "").lower()):
                (vowels if unit in _VOWELS else consonants)[unit] += 1
    ordered = lambda counts, n: [unit for unit, _count in counts.most_common(n)]  # noqa: E731
    return {"consonants": ordered(consonants, 12) or ["t", "n", "r"],
            "vowels": ordered(vowels, 5) or ["a", "i", "o"],
            "groups": {}, "syllables": ["CV"] if spec.get("open_syllable") else ["CV", "CVC"],
            "roots": [1, 2], "stress": ""}


def invented_word(spec: Mapping[str, Any], key: str, idea: str,
                  taken: Optional[set] = None) -> str:
    """A word for an idea the dictionary lacks, spelled in the tongue's
    sounds: one no other idea of the phrasebook has, with no letter doubled."""
    sounds = inventory(spec)
    taken = taken if taken is not None else set()
    word = ""
    for attempt in range(24):
        syllables = 1 if len(idea) <= 3 else 2
        word = spell(sounds, syllables, "phrase", key, idea, attempt)
        if (len(word) >= 2 and word not in taken and not re.search(r"(.)\1", word)
                and (not natural(sounds) or word_ok(word, sounds))):
            break
    return word


def words(spec: Mapping[str, Any], key: str,
          specs: Optional[Mapping[str, Mapping[str, Any]]] = None) -> Dict[str, Dict[str, Any]]:
    """Every idea the phrasebook uses, with its word and whether it is one
    of the tongue's roots or invented for the phrasebook.

    A daughter tongue (``specs`` holding its parent) says an invented word
    as its parent's word worn by its own sound changes, so the two
    phrasebooks are cognate the way their dictionaries are."""
    out: Dict[str, Dict[str, Any]] = {}
    taken = set()
    ideas = [idea for _english, row, _mark in PHRASES for idea in row if not idea.startswith("{")]
    inherited: Dict[str, Dict[str, Any]] = {}
    parent = spec.get("parent")
    if specs and parent in specs and parent != key and spec.get("changes"):
        inherited = words(specs[parent], parent, specs)
    # The tongue's own roots first, so an invented word never takes one's spelling.
    for idea in ideas:
        own = _own_word(spec, idea)
        if own and idea not in out:
            out[idea] = {"word": own, "root": True}
            taken.add(own)
    vowels = list((spec.get("sounds") or {}).get("vowels") or sound_changes.DEFAULT_VOWELS)
    for idea in ideas:
        if idea in out:
            continue
        word = ""
        if idea in inherited:
            word = sound_changes.apply(inherited[idea]["word"], spec["changes"], vowels)
        if len(word) < 2 or word in taken:
            word = invented_word(spec, key, idea, taken)
        out[idea] = {"word": word, "root": False}
        taken.add(word)
    order = list(dict.fromkeys(ideas))
    return {idea: out[idea] for idea in order}


def phrasebook(spec: Mapping[str, Any], key: str, place: str = "",
               specs: Optional[Mapping[str, Mapping[str, Any]]] = None) -> Dict[str, Any]:
    """The tongue's phrases and the words they are made of.

    ``place`` stands in for ``{place}`` (a capital, say); without one, those
    phrases are left out.
    """
    vocabulary = words(spec, key, specs)
    rows: List[Dict[str, Any]] = []
    for english, ideas, mark in PHRASES:
        if "{place}" in ideas and not place:
            continue
        said = [place if idea == "{place}" else vocabulary[idea]["word"] for idea in ideas]
        text = " ".join(said)
        # The English as a message (tools/localisation/messages.tsv), so a
        # page can say it in the reader's language with the place filled in.
        key = english + ("" if english.endswith(("?", "!")) else ".")
        rows.append({"english": key.format(place=place), "key": key,
                     "phrase": text[:1].upper() + text[1:] + mark,
                     "gloss": " ".join(place if idea == "{place}" else idea for idea in ideas)})
    return {"phrases": rows,
            "words": [{"idea": idea, **row} for idea, row in vocabulary.items()],
            "meaning_scope": "invented"}


def markdown(spec: Mapping[str, Any], key: str, label: str, place: str = "",
             specs: Optional[Mapping[str, Mapping[str, Any]]] = None) -> List[str]:
    """The phrasebook as Markdown lines, for the dictionary export."""
    book = phrasebook(spec, key, place, specs)
    lines = [f"### Phrases in {label}", "",
             "Word for word, in English order: a sound of the tongue for the table, "
             "not its grammar. Words marked * are the tongue's own roots.", "",
             "| English | Said | Word for word |", "| --- | --- | --- |"]
    for row in book["phrases"]:
        lines.append(f"| {row['english']} | **{row['phrase']}** | {row['gloss']} |")
    lines += ["", "Words: " + ", ".join(
        f"**{row['word']}**{'*' if row['root'] else ''} {row['idea']}" for row in book["words"]), ""]
    return lines

