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

import hashlib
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



# ---------------------------------------------------------------------------
# Say it in the tongue: any English line, word for word
# ---------------------------------------------------------------------------

#: The word orders a tongue may put a line in: subject, object and verb.
WORD_ORDERS = ("SVO", "SOV", "VSO")
#: The longest line said at once, and the most words in it.
MAX_SAY_CHARS = 280
MAX_SAY_WORDS = 40
#: English a gloss does without: articles, "to be", "to" and "will", as many
#: tongues do.
_SMALL_WORDS = frozenset("a an the of to is are am was were be been being will shall".split())
#: An English word read as the idea the phrasebook already has a word for.
_SAME_IDEA = {"us": "we", "our": "we", "ours": "we", "thank": "thanks", "hi": "hello",
              "goodbye": "farewell", "dangerous": "danger", "friends": "friend", "roads": "road"}
#: Verbs a line's verb is found among, so its words can be put in the
#: tongue's order; a line without one keeps the English order.
_VERBS = frozenset("""
    come comes came go goes went gone need needs needed help helps helped live lives lived
    welcome welcomes have has had give gives gave take takes took make makes made see sees saw
    know knows knew find finds found keep keeps kept hold holds held bring brings brought
    fight fights fought kill kills killed die dies died love loves loved hate hates hated
    fear fears feared want wants wanted seek seeks sought guard guards guarded rule rules ruled
    burn burns burned build builds built break breaks broke speak speaks spoke say says said
    swear swears swore remember remembers remembered forget forgets forgot walk walks walked
    ride rides rode sail sails sailed eat eats ate drink drinks drank sleep sleeps slept
    open opens opened shut shuts close closes closed stand stands stood fall falls fell
    rise rises rose return returns returned wait waits waited watch watches watched
    protect protects protected serve serves served follow follows followed lead leads led
    carry carries carried sing sings sang pray prays prayed bless blesses blessed curse curses
    cursed honour honours honoured praise praises praised call calls called hear hears heard
    leave leaves left run runs ran meet meets met win wins won lose loses lost pay pays paid
""".split())


def word_order(spec: Mapping[str, Any], key: str) -> Tuple[str, bool]:
    """The order a tongue puts a line in, and whether its author chose it.

    An author's tongue keeps the order chosen beside its grammar notes
    (world/tongues.py ``word_order``); any other tongue's is drawn from its
    key, so it is the same every time."""
    chosen = str((spec.get("tongue") or {}).get("word_order") or "").upper()
    if chosen in WORD_ORDERS:
        return chosen, True
    value = int.from_bytes(hashlib.sha256(f"word-order\x1f{key}".encode("utf-8")).digest()[:4], "big")
    return WORD_ORDERS[value % len(WORD_ORDERS)], False


def _ordered(tokens: List[Dict[str, Any]], order: str) -> Tuple[List[Dict[str, Any]], bool]:
    """A clause's words in the tongue's order: subject before the verb,
    object after it, moved as ``order`` says. No verb, no move."""
    at = next((i for i, row in enumerate(tokens) if not row["name"] and row["idea"] in _VERBS), None)
    if at is None:
        return tokens, False
    subject, verb, rest = tokens[:at], [tokens[at]], tokens[at + 1:]
    if order == "SOV":
        return subject + rest + verb, True
    if order == "VSO":
        return verb + subject + rest, True
    return tokens, True


def gloss(spec: Mapping[str, Any], key: str, text: Any,
          specs: Optional[Mapping[str, Mapping[str, Any]]] = None) -> Dict[str, Any]:
    """An English line said in the tongue, word for word.

    Each word the tongue's dictionary holds uses its root, as the
    phrasebook does, so "road" here is the "road" in a place's name; every
    other word is invented in the tongue's own sounds and marked so. A
    capitalised word inside a clause is a name and is kept as written. The
    small words English needs and many tongues do without (the, a, of, to,
    is) are left out. Each clause is put in the tongue's word order. Every
    word is drawn from the tongue and the word alone, so a word reads the
    same in every line. ValueError for an empty or overlong line.
    """
    line = " ".join(str(text or "").split())
    if not line:
        raise ValueError("Type a line to say in the tongue")
    if len(line) > MAX_SAY_CHARS:
        raise ValueError(f"A line to say is at most {MAX_SAY_CHARS} characters")
    from .lexicon import _say
    vocabulary = words(spec, key, specs)
    taken = {row["word"] for row in vocabulary.values()}
    order, chosen = word_order(spec, key)
    said: Dict[str, Dict[str, Any]] = {}

    def word_for(idea: str) -> Dict[str, Any]:
        if idea not in said:
            own = _own_word(spec, idea) or (_own_word(spec, idea[:-1]) if idea.endswith("s") else None)
            if own:
                said[idea] = {"word": own, "root": True}
            elif idea in vocabulary:
                said[idea] = dict(vocabulary[idea])
            else:
                made = invented_word(spec, key, idea, taken)
                taken.add(made)
                said[idea] = {"word": made, "root": False}
        return said[idea]

    clauses: List[Dict[str, Any]] = []
    rows: List[Dict[str, Any]] = []
    moved = False
    count = 0
    for part, mark in re.findall(r"([^.!?;,]*)([.!?;,]?)", line):
        tokens: List[Dict[str, Any]] = []
        for index, raw in enumerate(re.findall(r"[A-Za-z][A-Za-z'’-]*", part)):
            bare = raw.replace("’", "'").split("'")[0]
            idea = _SAME_IDEA.get(bare.lower(), bare.lower())
            if not idea or idea in _SMALL_WORDS or count >= MAX_SAY_WORDS:
                continue
            count += 1
            if index and raw[:1].isupper():
                tokens.append({"english": raw, "idea": idea, "word": raw, "root": False, "name": True})
                continue
            found = word_for(idea)
            tokens.append({"english": raw, "idea": idea, "word": found["word"], "root": found["root"],
                           "name": False})
        if not tokens:
            continue
        tokens, has_verb = _ordered(tokens, order)
        moved = moved or has_verb
        for row in tokens:
            if not row["name"]:
                row["say"] = _say(row["word"], spec)[0]
            rows.append(row)
        clauses.append({"text": " ".join(row["word"] for row in tokens), "mark": mark})
    if not rows:
        raise ValueError("Type a line with at least one word to say")
    out = []
    for index, clause in enumerate(clauses):
        said_clause = clause["text"]
        if index == 0 or clauses[index - 1]["mark"] in ".!?":
            said_clause = said_clause[:1].upper() + said_clause[1:]
        out.append(said_clause + clause["mark"])
    said_line = " ".join(out)
    if said_line[-1:] not in ".!?":
        said_line += "."
    return {"english": line, "line": said_line, "word_order": order, "order_chosen": chosen,
            "ordered": moved, "words": rows,
            "say": " ".join(row.get("say") or row["word"] for row in rows),
            "gloss": " ".join(row["english"] if row["name"] else row["idea"] for row in rows),
            "meaning_scope": "invented"}
