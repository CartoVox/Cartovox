"""The prose against the world: names as the world spells them, and the
journeys a book says it takes; and the one shape every finding takes.

The scene checks in ``links.py`` read what a scene card states -- its place,
day, hour and year. These read the prose itself, so a book whose scenes carry
no cards still gets them. Both are suggestions: nothing here writes to a
chapter, and each check is built to stay quiet rather than guess, because one
false finding on a character's name makes an author stop reading the list.

Spelling. A capitalised word the world does not know, one or two letters from
a name it does ("Kernhold" beside "Kernholt"), written once in the whole
book. A name the author means is written the same way again -- a figure of
history mentioned in two chapters is spelt alike both times -- and a slip
almost never is. Words the book or the vault also writes in lower case
are ordinary words, never names, on either side of the comparison.

Journeys. "A week's ride", "three days' march", "two weeks on the road":
the stated time against the distance between the places it is about. The
places are the ones named in the same sentence, else the scene's own place
and the one named, else -- near a scene's opening -- the previous scene's
place and this one's. Only a claim far too short is reported: the distance
is a straight line with the gazetteer's overland detour, so a longer stated
time may be a slow road and is not an error.

The farming year, years between scenes, stated distances, whose a place is
and what it is, and the world's renamed names are in ``prose_claims.py``.

One finding shape. Every check here and in ``links.py`` returns
:func:`finding` rows: kind and its label, the scene, the words quoted and the
sentence they are in, what the world says, high or low confidence, and the
places or people it is about with the words a line of canon would use about
it (``canon.py``). Low confidence is for a reading that can be right: a
claim whose places were inferred from the scene card, a town called a city.
"""

from __future__ import annotations

import functools
import os
import re
import threading
from collections import Counter, OrderedDict
from typing import Any, Iterable, Mapping

#: Words the namer and the gazetteer use around a proper name. They are
#: English, not names, so a book word one letter from "River" is not a slip.
GEO_TERMS = frozenset("""
bay bays basin beach bight bluff bog brook cape capes cave caves channel cliff cliffs
coast coasts cove creek crossing dale delta desert deserts downs dune dunes east eastern
estuary falls fell fells fen fens field fields firth fjord ford forest forests gap gate
glacier glen gorge great greater gulf harbour harbor haven heath heights highland
highlands hill hills hollow island islands isle isles lake lakes land lands lesser
little loch lower march marches marsh marshes meadow mere mesa moor moors mount mountain
mountains mouth narrows north northern ocean old pass peak peaks plain plains plateau
point pool range ranges reach reef ridge river rivers road rock rocks run saint salt sand
sands sea seas shallows shoal shore shores sound south southern spring springs steppe
steppes strait straits stream summit swamp tarn teeth the tower vale valley valleys
waste wastes water waters weald west western wild wilds wood woods world upper
""".split())

_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*")
_POSSESSIVE = re.compile(r"['’]s$", re.I)
_LINK = re.compile(r"!?\[\[[^\]]*\]\]")
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_SENTENCE = re.compile(r"(?<=[.!?…])[\"'”’)]*\s+")
MIN_NAME_LETTERS = 5
#: A slip is rare; a word written more often than this is meant. Measured on a
#: 41-chapter book: at 2, a historical figure named twice, one letter from a
#: city, was reported beside the one real slip.
MAX_SLIP_USES = 1


#: What each kind of finding is called in the panel.
KIND_LABELS = {
    "order": "Out of order", "travel": "Impossible travel", "year": "Unstated year change",
    "climate": "Weather", "season": "Farming season", "daylight": "Daylight", "moon": "Moon",
    "name": "Name and tongue", "birth": "Before a birth", "death": "After a death",
    "gone": "After its end", "later-name": "Name before its time", "spelling": "Spelling",
    "distance": "Journey time", "distance-claim": "Distance", "realm": "Wrong realm",
    "kind": "Wrong kind", "renamed": "Old name", "removed-place": "Removed place",
    "festival": "Festival day", "fact": "Character fact", "variant": "Spelling variant",
    "thread": "Setup and payoff", "lookalike": "Look-alike names",
    "lookalike-place": "Look-alike place names", "arc": "Character arc",
}
#: The words a line of canon uses about a kind of finding (see ``canon.py``);
#: kinds not listed are settled by a line saying the words the book quotes.
TRAVEL_WORDS = ("day", "week", "month", "fortnight", "mile", "league", "km", "kilomet",
                "ride", "road", "journey", "march", "sail", "travel", "far", "near", "close",
                "distance", "route", "short cut", "shortcut", "hour")
CLAIM_WORDS = {
    "travel": TRAVEL_WORDS, "distance": TRAVEL_WORDS, "distance-claim": TRAVEL_WORDS,
    "order": ("flashback", "flash-back", "earlier", "before", "order", "out of sequence"),
    "year": ("flashback", "flash-back", "year", "gap", "later", "earlier", "time"),
    "birth": ("born", "birth", "year", "age", "older", "younger"),
    "death": ("died", "death", "dead", "alive", "ghost", "survive", "year"),
    "gone": ("ruin", "destroy", "rebuilt", "survive", "still", "year", "fall", "fell", "end"),
    "name": ("name", "tongue", "spell", "spelt", "apostrophe"),
    "festival": ("festival", "feast", "holiday", "holy day"),
    "later-name": ("name", "called", "year"),
}
_BOUNDARY = re.compile(r"[.!?…][\"'”’)]*\s+|\n")
MAX_EXCERPT = 220


def finding(scene: str, label: str, kind: str, message: str, *, quote: str = "",
            excerpt: str = "", world: str = "", confidence: str = "high",
            subjects: Iterable[str] = (), claims: Iterable[str] | None = None,
            route: Mapping[str, Any] | None = None,
            add_days: int | None = None) -> dict[str, Any]:
    """The one shape every check reports in."""
    if claims is None:
        claims = CLAIM_WORDS.get(kind, (quote,) if quote else ())
    row: dict[str, Any] = {
        "scene": scene, "label": label, "kind": kind, "kind_label": KIND_LABELS.get(kind, kind.title()),
        "message": message, "quote": quote, "excerpt": excerpt, "world": world,
        "confidence": "low" if confidence == "low" else "high",
        "subjects": [str(name) for name in subjects if str(name or "").strip()],
        "claims": [str(word) for word in claims if str(word or "").strip()],
    }
    if route:
        row["route"] = dict(route)
    if add_days:
        row["add_days"] = int(add_days)
    return row


def excerpt(text: str, start: int, end: int, limit: int = MAX_EXCERPT) -> str:
    """The sentence holding ``text[start:end]``, trimmed around it."""
    text = str(text or "")
    left = 0
    for match in _BOUNDARY.finditer(text, 0, max(0, start)):
        left = match.end()
    after = _BOUNDARY.search(text, end)
    right = (after.start() + 1 if text[after.start()] != "\n" else after.start()) if after else len(text)
    if right - left > limit:
        half = max(0, (limit - (end - start)) // 2)
        lo, hi = max(left, start - half), min(right, end + half)
        return ("…" if lo > left else "") + " ".join(text[lo:hi].split()) + ("…" if hi < right else "")
    return " ".join(text[left:right].split())


def route_between(a: Mapping[str, Any], b: Mapping[str, Any], mode: str = "horse", *,
                  drawn: Any = None) -> dict[str, Any] | None:
    """A Travel route for two settlements; other places have no route. One
    along ``drawn``, the author's own line, may come back to where it left."""
    if a.get("kind") != "cities" or b.get("kind") != "cities" or (a.get("id") == b.get("id") and not drawn):
        return None
    return {**({"drawn": drawn} if drawn else {}),
            "from": str(a["id"]).split(":", 1)[-1], "to": str(b["id"]).split(":", 1)[-1],
            "from_name": a.get("name"), "to_name": b.get("name"), "mode": mode}


def _clean(markdown: str) -> str:
    """Prose without links (their own check covers them) or markers."""
    return _LINK.sub(" ", _COMMENT.sub(" ", str(markdown or "")))


def _bare(word: str) -> str:
    """A word without its possessive 's (_POSSESSIVE, read without a regex:
    every word of a book passes through here, a million on a long one)."""
    if len(word) >= 2 and word[-1] in "sS" and word[-2] in "'’":
        return word[:-2]
    return word


def lower_vocabulary(texts: Iterable[str]) -> set[str]:
    """Every word these texts write in lower case: ordinary words, not names."""
    spellings = set()
    for text in texts:
        for match in _WORD.finditer(text):
            word = match.group(0)
            if word[0].islower():
                spellings.add(word)
    return {_bare(word).casefold() for word in spellings}


def edit_distance(a: str, b: str, limit: int) -> int:
    """Optimal-string-alignment distance, or ``limit + 1`` once it is exceeded.

    Transposition counts as one edit, as it does when a hand types it."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    previous2: list[int] = []
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        row = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            row[j] = min(previous[j] + 1, row[j - 1] + 1, previous[j - 1] + cost)
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                row[j] = min(row[j], previous2[j - 2] + 1)
        if min(row) > limit:
            return limit + 1
        previous2, previous = previous, row
    return previous[-1]


def _allowed(length: int) -> int:
    return 1 if length < 8 else 2


def _deletes(word: str, depth: int) -> set[str]:
    out = {word}
    frontier = {word}
    for _ in range(depth):
        frontier = {item[:i] + item[i + 1:] for item in frontier for i in range(len(item))}
        out |= frontier
    return out


@functools.lru_cache(maxsize=8)
def _deletion_index(names: frozenset) -> dict[str, frozenset]:
    """Each name under every form of it with a letter or two dropped, for
    :meth:`WorldNames.nearest`; made once for the same names, where each
    run of Checks made the index of the world's names and the book's
    again. Read only."""
    index: dict[str, set[str]] = {}
    for folded in names:
        for key in _deletes(folded, _allowed(len(folded))):
            index.setdefault(key, set()).add(folded)
    return {key: frozenset(found) for key, found in index.items()}


class WorldNames:
    """What the world calls things, for telling a slip from a new name."""

    def __init__(self, names: Iterable[str], vocabulary: set[str],
                 also_known: Iterable[str] = ()):
        self.known: set[str] = set()
        for name in also_known:  # known, never suggested: a book may still use them
            self.known.add(str(name or "").strip().casefold())
            self.known.update(_bare(m.group(0)).casefold() for m in _WORD.finditer(str(name or "")))
        self.display: dict[str, str] = {}
        self._nearest: dict[str, str | None] = {}
        for name in names:
            name = str(name or "").strip()
            if not name:
                continue
            self.known.add(name.casefold())
            for match in _WORD.finditer(name):
                token = _bare(match.group(0))
                folded = token.casefold()
                self.known.add(folded)
                if (len(folded) < MIN_NAME_LETTERS or not token[:1].isupper()
                        or folded in GEO_TERMS or folded in vocabulary):
                    continue
                if folded not in self.display:
                    self.display[folded] = token
        self._index = _deletion_index(frozenset(self.display))

    def nearest(self, word: str) -> str | None:
        """The one world name ``word`` looks like a slip for, if exactly one."""
        folded = word.casefold()
        if folded in self.known:
            return None
        if folded in self._nearest:
            return self._nearest[folded]
        found: set[str] = set()
        for key in _deletes(folded, 2):
            for name in self._index.get(key, ()):
                limit = _allowed(max(len(name), len(folded)))
                if limit == 2 and name[0] != folded[0]:
                    limit = 1  # two slips and a wrong first letter is a different word
                if edit_distance(folded, name, limit) <= limit:
                    found.add(name)
        nearest = self.display[found.pop()] if len(found) == 1 else None
        # The index belongs to this report's exact names and vocabulary.
        # Repeated words across spelling/variant checks need no new search.
        if len(self._nearest) < 4096:
            self._nearest[folded] = nearest
        return nearest


def book_word_counts(texts: Iterable[str]) -> Counter:
    counts: Counter = Counter()
    for text in texts:
        counts.update(_bare(m.group(0)).casefold() for m in _WORD.finditer(_clean(text)))
    return counts


#: A name the book writes at least this often, and several times as often as
#: a look-alike, is the book's own spelling of it.
MIN_BOOK_NAME_USES = 3
VARIANT_RATIO = 3


def book_name_counts(texts: Iterable[str], vocabulary: set[str]) -> tuple[Counter, dict[str, str]]:
    """The book's own names -- capitalised words never written in lower
    case -- with how often each is written, and the form it is written in."""
    counts: Counter = Counter()
    display: dict[str, str] = {}
    for text in texts:
        for match in _WORD.finditer(_clean(text)):
            word = _bare(match.group(0))
            folded = word.casefold()
            if (len(folded) < MIN_NAME_LETTERS or not word[:1].isupper()
                    or folded in vocabulary or folded in GEO_TERMS):
                continue
            counts[folded] += 1
            display.setdefault(folded, word)
    return counts, display


def variant_issues(segments: list[dict[str, Any]], labels: Mapping[str, str],
                   world: WorldNames, book: WorldNames, counts: Counter) -> list[dict[str, Any]]:
    """A name the book writes once or twice, one slip from a name it writes
    far more often ("Kaeleth" twice, "Kaelith" thirty times): the rare one
    is most likely the slip. Names the world knows are left to the
    world-name spelling check; two real names that look alike stay quiet."""
    issues: list[dict[str, Any]] = []
    said: set[str] = set()
    for segment in segments:
        text = _clean(segment["text"])
        for match in _WORD.finditer(text):
            word = _bare(match.group(0))
            folded = word.casefold()
            uses = counts.get(folded, 0)
            if not uses or folded in said or uses >= MIN_BOOK_NAME_USES or folded in world.known:
                continue
            meant = book.nearest(word)
            if not meant or world.nearest(word):
                continue
            common = counts.get(meant.casefold(), 0)
            if common < max(MIN_BOOK_NAME_USES, VARIANT_RATIO * uses):
                continue
            said.add(folded)
            times = f"{common} times"
            issues.append(finding(
                segment["id"], labels.get(segment["id"], ""), "variant",
                f"writes “{word}”; everywhere else this book writes {meant} ({times}).",
                quote=word, excerpt=excerpt(text, match.start(), match.end()),
                world=f"The book writes {meant} {times}.",
                confidence="high" if uses == 1 and common >= 5 else "low",
                subjects=[word, meant], claims=()))
    return issues


#: Titles a character page may put before a given name ("Lady Kaela Vane"),
#: in English and the other languages a book may be written in.
_TITLES = frozenset("""
lord lady sir dame king queen prince princess duke duchess count countess baron baroness
master mistress captain father mother brother sister saint high
herr frau fräulein graf gräfin könig königin fürst fürstin vater mutter bruder schwester
monsieur madame mademoiselle sieur messire roi reine comte comtesse duc duchesse père mère frère sœur
don doña señor señora rey reina conde condesa padre madre hermano hermana
dom dona senhor senhora rei rainha
pan pani król królowa książę hrabia ojciec matka brat siostra
""".split())
#: Given names shorter than this are left alone: "Ana" and "Ava" are short
#: enough for a reader to tell apart by sight.
MIN_LOOKALIKE_LETTERS = 4
_LINK_TEXT = re.compile(r"!?\[\[([^\]|#]*)(?:#[^\]|]*)?(?:\|([^\]]*))?\]\]")
#: Greek and Cyrillic letters in the Latin letters a reader of the other
#: script hears in them, so a name written in either compares with its
#: romanised spelling.
_ROMANISE = {
    **dict(zip("αβγδεζηθικλμνξοπρσςτυφχψω",
               "a b g d e z e th i k l m n x o p r s s t u f ch ps o".split())),
    **dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюяіїєґ",
               "a b v g d e e zh z i i k l m n o p r s t u f kh ts ch sh shch _ y _ e yu ya i i ye g".split())),
    "ß": "ss", "æ": "ae", "œ": "oe", "ø": "o", "ð": "d", "þ": "th", "ł": "l", "đ": "d", "ı": "i",
}
#: Spellings of one sound, folded to one letter: Kaela and Caelin open on
#: the same sound, Philla and Filla are one name to the ear.
_SOUND_CLASSES = tuple((re.compile(pattern), sound) for pattern, sound in (
    ("ph", "f"), ("ck", "k"), ("qu", "kw"), ("q", "k"),
    ("c(?=[eiy])", "s"), ("c", "k"), ("(?<=[^aeiou])y(?=[^aeiou]|$)", "i")))


@functools.lru_cache(maxsize=8192)
def romanised(name: str) -> str:
    """A name in lower-case Latin letters without marks: Élise is elise and
    Кайла is kaila. Letters of other scripts are kept as they are."""
    import unicodedata
    out = []
    for ch in unicodedata.normalize("NFKD", str(name or "").casefold()):
        if unicodedata.combining(ch):
            continue
        out.append(_ROMANISE.get(ch, ch).replace("_", ""))
    return "".join(out)


def given_name(name: str) -> str:
    """The first word of a character's name past any title: what the
    prose calls them most and what a reader confuses."""
    for word in _WORD.findall(str(name or "")):
        if word.casefold() not in _TITLES:
            return _bare(word)
    return ""


class NameReader:
    """How a reader of this world's names hears them: in the world's own
    letters, and knowing the endings its tongues give a given name.

    A tongue with its own sounds writes some letters with several
    characters ("th", "ei", "str"), and each is one letter here, so a slip
    is a slip of the tongue's letters rather than of English ones. A tongue
    that marks a given name's form (Corvan, Corva: world/given_forms.py)
    makes the two the same name in two forms -- a family's way of naming,
    which an author means -- and such a pair is not a look-alike."""

    def __init__(self, specs: Mapping[str, Mapping[str, Any]] | None = None,
                 spoken: Iterable[str] = (), family_forms: Mapping[str, Any] | None = None):
        specs = specs or {}
        units: set[str] = set()
        for spec in specs.values():
            sounds = spec.get("sounds") if isinstance(spec, Mapping) else None
            if not isinstance(sounds, Mapping):
                continue
            groups = [sounds.get("consonants"), sounds.get("vowels"), *(sounds.get("groups") or {}).values()]
            for group in groups:
                units.update(romanised(unit) for unit in group or () if len(romanised(unit)) > 1)
        self.units = sorted(units, key=len, reverse=True)
        self.specs = specs
        self.family_forms = dict(family_forms or {})
        self.spoken = [key for key in dict.fromkeys(spoken) if key in specs]
        self._forms: dict[str, Mapping[str, Any]] = {}
        self._letters: dict[str, tuple[str, ...]] = {}

    def letters(self, name: str) -> tuple[str, ...]:
        """The name as the letters a reader hears, one spelling per sound;
        each name read once, as every pair of a cast compares it again."""
        if name not in self._letters:
            self._letters[name] = self._read_letters(name)
        return self._letters[name]

    def _read_letters(self, name: str) -> tuple[str, ...]:
        text = romanised(name)
        out: list[str] = []
        index = 0
        while index < len(text):
            unit = next((u for u in self.units if text.startswith(u, index)), "")
            if unit:
                out.append(unit)
                index += len(unit)
                continue
            for pattern, sound in _SOUND_CLASSES:
                match = pattern.match(text, index)
                if match:
                    out.extend(sound)
                    index = match.end()
                    break
            else:
                if text[index].isalpha():
                    out.append(text[index])
                index += 1
        return tuple(out)

    def forms(self, key: str) -> Mapping[str, Any]:
        if key not in self._forms:
            from ..given_forms import forms_of
            try:
                self._forms[key] = forms_of(key, self.specs.get(key), self.family_forms.get(key))
            except Exception:  # noqa: BLE001 - a tongue that cannot say its forms has none
                self._forms[key] = {"marks": False}
        return self._forms[key]

    def inflected(self, a: str, b: str, keys: Iterable[str] = ()) -> bool:
        """Whether one of ``keys``' tongues (else the tongues the world's
        realms speak) makes ``a`` and ``b`` one given name in two forms."""
        from ..given_forms import FORMS, classify
        for key in [key for key in keys if key in self.specs] or self.spoken:
            forms = self.forms(key)
            if not forms.get("marks"):
                continue
            stems = []
            for name in (a, b):
                word = romanised(name)
                endings = [romanised(ending) for form in FORMS for ending in forms.get(form) or ()]
                cut = max((len(ending) for ending in endings
                           if ending and word.endswith(ending) and len(word) - len(ending) >= 2), default=0)
                stem = word[:len(word) - cut]
                stems.append(stem.rstrip("aeiouy") or stem)
            if stems[0] == stems[1] and classify(a, forms) != classify(b, forms):
                return True
        return False


_PLAIN_READER = NameReader()


def _single(letters: tuple[str, ...]) -> tuple[str, ...]:
    """Letters with a doubled one written once: Anna and Ana sound alike."""
    return tuple(unit for index, unit in enumerate(letters) if not index or letters[index - 1] != unit)


def names_look_alike(a: str, b: str, reader: NameReader | None = None) -> bool:
    """Two given names a reader may take for one another: the same first
    sound and either a long shared opening ("Kaela", "Kaelin"), one slip
    apart ("Arin", "Aron"), or a shared opening and ending ("Maren",
    "Marten"). The advice every writing forum gives: give the cast
    different first letters and shapes.

    Names are read by sound in the world's own letters (:class:`NameReader`):
    Élise and Elise are one name, Caelin opens like Kaela, and a tongue's
    "th" is one letter. Two spellings of one sound always look alike."""
    if a.casefold() == b.casefold():
        return False
    reader = reader or _PLAIN_READER
    if min(len(romanised(a)), len(romanised(b))) < MIN_LOOKALIKE_LETTERS:
        return False
    left, right = reader.letters(a), reader.letters(b)
    if not left or not right:
        return False
    if _single(left) == _single(right):
        return True
    if left[0] != right[0]:
        return False
    prefix = 0
    for one, other in zip(left, right):
        if one != other:
            break
        prefix += 1
    if prefix >= 4:
        return True
    if prefix >= 3 and left[-2:] == right[-2:]:
        return True
    limit = _allowed(min(len(left), len(right)))
    return edit_distance(left, right, limit) <= limit


def _lookalike_candidates(names: Iterable[str], reader: NameReader):
    """Only names with the same first sound can pass names_look_alike.

    Keep the original sorted pair order, including across phonetic groups,
    so the order of findings does not depend on the grouping.
    """
    groups: dict[str, list[str]] = {}
    for name in sorted(names):
        if len(romanised(name)) < MIN_LOOKALIKE_LETTERS:
            continue
        letters = reader.letters(name)
        if letters:
            groups.setdefault(letters[0], []).append(name)
    positions = {name: (group, index) for group in groups.values()
                 for index, name in enumerate(group)}
    for a in sorted(positions):
        group, index = positions[a]
        for b in group[index + 1:]:
            yield a, b


def cast_lookalikes(people: Mapping[str, Mapping[str, Any]], others: Iterable[str],
                    reader: NameReader | None = None,
                    tongue_of: Any = None) -> list[tuple[str, str]]:
    """Pairs of the book's characters whose given names look alike.

    ``people`` are the character pages by folded name and alias (each alias
    maps to the same row, so one person's names never pair with each
    other); ``others`` are the scenes' viewpoints and characters, which
    may have no page. ``tongue_of`` gives a page's tongue, when it says
    one; two names its tongue makes one name in two forms do not pair."""
    owners: dict[str, set[Any]] = {}
    shown: dict[str, str] = {}
    tongues: dict[str, set[str]] = {}
    for alias, row in people.items():
        key = tongue_of(row) if tongue_of else None
        for name in (row.get("name"), alias):
            given = given_name(str(name or ""))
            if given:
                owners.setdefault(given.casefold(), set()).add(id(row))
                shown.setdefault(given.casefold(), given if given[:1].isupper() else given.title())
                if key:
                    tongues.setdefault(given.casefold(), set()).add(key)
    for name in others:
        given = given_name(name)
        if given and given.casefold() not in owners:
            owners[given.casefold()] = {("scene", given.casefold())}
            shown[given.casefold()] = given
    reader = reader or _PLAIN_READER
    pairs = []
    for a, b in _lookalike_candidates(owners, reader):
        if owners[a] & owners[b] or not names_look_alike(a, b, reader):
            continue
        if reader.inflected(a, b, tongues.get(a, set()) | tongues.get(b, set())):
            continue
        pairs.append((shown[a], shown[b]))
    return pairs


#: Words a place name carries beside the one a reader holds on to.
_PLACE_FILLERS = frozenset("of on in at by upon under over and le la de del du von van".split())


def place_core(name: str) -> str:
    """The word of a place's name a reader remembers it by: the first
    that is not a geographic term ("Kaelmor" in "The Kaelmor Pass")."""
    for word in _WORD.findall(str(name or "")):
        word = _bare(word)
        if word.casefold() not in GEO_TERMS and word.casefold() not in _PLACE_FILLERS and word[:1].isupper():
            return word
    return ""


def place_lookalikes(places: Iterable[tuple[Any, Iterable[str]]], texts: Iterable[str],
                     others: Iterable[str] = (), reader: NameReader | None = None) -> list[tuple[str, str]]:
    """Pairs of places the book names whose names look alike.

    ``places`` are the world's places, each an owner (its id) with its name
    and aliases, so one place's own names never pair; only places whose
    name the book writes count. ``others`` are the scenes' locations, which
    count whether or not the world has them. Names are compared by the
    word a reader remembers (``place_core``) with the character rule."""
    written: set[str] = set()
    for text in texts:
        plain = _LINK_TEXT.sub(lambda m: m.group(2) or m.group(1), _COMMENT.sub(" ", str(text or "")))
        written.update(_bare(word).casefold() for word in _WORD.findall(plain) if word[:1].isupper())
    owners: dict[str, set[Any]] = {}
    shown: dict[str, str] = {}
    for owner, names in places:
        for name in names:
            core = place_core(str(name or ""))
            if len(core) >= MIN_LOOKALIKE_LETTERS and core.casefold() in written:
                owners.setdefault(core.casefold(), set()).add(owner)
                shown.setdefault(core.casefold(), core)
    for name in others:
        core = place_core(str(name or ""))
        if len(core) >= MIN_LOOKALIKE_LETTERS and core.casefold() not in owners:
            owners[core.casefold()] = {("scene", core.casefold())}
            shown[core.casefold()] = core
    reader = reader or _PLAIN_READER
    pairs = []
    for a, b in _lookalike_candidates(owners, reader):
        if not owners[a] & owners[b] and names_look_alike(a, b, reader):
            pairs.append((shown[a], shown[b]))
    return pairs


@functools.lru_cache(maxsize=8192)
def _whole_name(name: str) -> "re.Pattern[str]":
    """``name`` as a whole word or words, compiled once: each chapter
    compiled every look-alike name again, past the ``re`` module's cache."""
    return re.compile(rf"(?<![^\W\d_]){re.escape(name)}(?![^\W\d_])")


def lookalike_issues(segments: list[dict[str, Any]], labels: Mapping[str, str], chapter: str,
                     pairs: list[tuple[str, str]], seen: dict[str, str],
                     said: set[tuple[str, str]], kind: str = "lookalike") -> list[dict[str, Any]]:
    """Each look-alike pair once in the book, at the scene where the
    second of the two names first appears. ``seen`` (name to the chapter
    it first appears in) and ``said`` carry over from chapter to chapter;
    linked names count, as the reader sees them. ``kind`` is "lookalike"
    for characters and "lookalike-place" for places."""
    issues: list[dict[str, Any]] = []
    if not pairs:
        return issues
    partners: dict[str, list[str]] = {}
    for a, b in pairs:
        partners.setdefault(a, []).append(b)
        partners.setdefault(b, []).append(a)
    for segment in segments:
        text = _LINK_TEXT.sub(lambda m: m.group(2) or m.group(1), _COMMENT.sub(" ", str(segment["text"] or "")))
        # A name not written in the text at all is not searched for: on a
        # book naming every town each chapter searched for hundreds.
        found = sorted((match.start(), match.end(), name) for name in partners
                       if name not in seen and name in text
                       for match in [_whole_name(name).search(text)] if match)
        for start, end, name in found:
            for other in partners[name]:
                key = tuple(sorted((name, other)))
                if other not in seen or key in said:
                    continue
                said.add(key)
                issues.append(finding(
                    segment["id"], labels.get(segment["id"], ""), kind,
                    (f"brings in {name} while {other} is already in the story; the two names look alike "
                     "and a reader may mix them up." if kind == "lookalike" else
                     f"takes the story to {name} while {other} is already in it; the two place names "
                     "look alike and a reader may take one for the other."),
                    quote=name, excerpt=excerpt(text, start, end),
                    world=f"{other} first appears in {seen[other]}.", confidence="low",
                    subjects=[name, other], claims=()))
            seen[name] = chapter
    return issues


def spelling_issues(segments: list[dict[str, Any]], labels: Mapping[str, str],
                    names: WorldNames, vocabulary: set[str], counts: Counter) -> list[dict[str, Any]]:
    """A capitalised word one slip from a world name, once per word per chapter."""
    issues: list[dict[str, Any]] = []
    said: set[str] = set()
    for segment in segments:
        text = _clean(segment["text"])
        for match in _WORD.finditer(text):
            word = _bare(match.group(0))
            folded = word.casefold()
            if (len(folded) < MIN_NAME_LETTERS or not word[:1].isupper() or folded in said
                    or folded in vocabulary or folded in GEO_TERMS
                    or counts.get(folded, 0) > MAX_SLIP_USES):
                continue
            meant = names.nearest(word)
            if not meant:
                continue
            said.add(folded)
            issues.append(finding(
                segment["id"], labels.get(segment["id"], ""), "spelling",
                f"writes “{word}”; this world spells it {meant}.",
                quote=word, excerpt=excerpt(text, match.start(), match.end()),
                world=f"This world spells it {meant}.", subjects=[word], claims=()))
    return issues


def nearest_titles(target: str, titles: Iterable[str], limit: int = 2) -> list[str]:
    """Vault pages a broken ``[[link]]`` was probably meant for, closest first."""
    folded = str(target or "").strip().casefold()
    if len(folded) < 3:
        return []
    allowed = _allowed(len(folded))
    scored = []
    for title in titles:
        distance = edit_distance(folded, str(title).casefold(), allowed)
        if distance <= allowed:
            scored.append((distance, str(title)))
    return [title for _distance, title in sorted(scored)[:limit]]


# --------------------------------------------------------------------------
# Journeys
# --------------------------------------------------------------------------

_NUMBER_WORDS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "half a": 0.5,
}
_UNITS = {"day": 1.0, "week": 7.0, "fortnight": 14.0, "month": 30.0}
_NUMBER = "|".join(sorted((re.escape(word) for word in _NUMBER_WORDS), key=len, reverse=True))
_CLAIM = re.compile(
    rf"\b(?P<n>\d{{1,3}}|{_NUMBER})\s+(?P<unit>day|week|fortnight|month)s?['’]?s?\s+"
    r"(?:(?P<mode>ride|march|walk|sail|journey|travel|trek)\b"
    r"|of\s+(?:hard\s+)?(?P<gerund>riding|marching|walking|sailing|travel(?:l?ing)?)\b"
    r"|on\s+(?P<on>foot|horseback|the\s+road)\b"
    r"|in\s+the\s+(?P<saddle>saddle)\b)",
    re.I)
#: Which pace a word means, from world/travel.py's modes.
_MODE_OF = {
    "ride": "horse", "riding": "horse", "horseback": "horse", "saddle": "horse",
    "march": "march", "marching": "march", "walk": "foot", "walking": "foot",
    "foot": "foot", "trek": "foot", "sail": "ship", "sailing": "ship",
}
#: A stated time this much shorter than the fastest pace allows is reported.
TOO_SHORT = 0.6
#: How far into a scene an unattributed claim is read as the journey just made.
OPENING_CHARS = 600
POINT_KINDS = ("cities", "powers")


def _claimed_days(match: re.Match, month_days: float) -> float:
    raw = match.group("n").casefold()
    number = float(raw) if raw.isdigit() else float(_NUMBER_WORDS.get(raw, 0))
    unit = match.group("unit").casefold()
    return number * (month_days if unit == "month" else _UNITS[unit])


def _pace(match: re.Match) -> str:
    word = next((match.group(group) for group in ("mode", "gerund", "on", "saddle")
                 if match.group(group)), "")
    return _MODE_OF.get(word.casefold().split()[0], "")


#: The last report's places (_Places.of): one report reads at a time per list.
_PLACES_HELD: dict[str, tuple[Any, int, Any]] = {}


class _Places:
    """Point places by name, for spotting them in a sentence."""

    @classmethod
    def of(cls, entries: list[Mapping[str, Any]]) -> "_Places":
        """The places of ``entries``, read once for a report's every chapter
        and both the journey and distance checks (the list is the report's
        own, so it is the same list each time)."""
        held = _PLACES_HELD.get("places")
        if held is not None and held[0] is entries and held[1] == len(entries):
            return held[2]
        places = cls(entries)
        _PLACES_HELD["places"] = (entries, len(entries), places)
        return places

    def __init__(self, entries: Iterable[Mapping[str, Any]]):
        self.by_name: dict[str, Mapping[str, Any]] = {}
        self.longest = 1
        for entry in entries:
            if entry.get("kind") not in POINT_KINDS or entry.get("lat") is None:
                continue
            for name in [entry.get("name"), *(entry.get("aliases") or [])]:
                tokens = [_bare(m.group(0)).casefold() for m in _WORD.finditer(str(name or ""))]
                if tokens:
                    self.by_name.setdefault(" ".join(tokens), entry)
                    self.longest = max(self.longest, len(tokens))

    def named_in(self, sentence: str) -> list[Mapping[str, Any]]:
        tokens = [_bare(m.group(0)).casefold() for m in _WORD.finditer(sentence)]
        found: list[Mapping[str, Any]] = []
        i = 0
        while i < len(tokens):
            for width in range(min(self.longest, len(tokens) - i), 0, -1):
                entry = self.by_name.get(" ".join(tokens[i:i + width]))
                if entry is not None:
                    if all(entry["id"] != seen["id"] for seen in found):
                        found.append(entry)
                    i += width
                    break
            else:
                i += 1
        return found


def journey_issues(scenes: list[dict[str, Any]], segments: list[dict[str, Any]],
                   labels: Mapping[str, str], entries: list[Mapping[str, Any]],
                   radius_km: float, month_days: float = 30.0,
                   previous_place: Mapping[str, Any] | None = None, *, reader=None,
                   previous_scenes=None) -> tuple[list[dict[str, Any]], Mapping[str, Any] | None]:
    """Stated journey times against the map. Returns the issues and the last
    scene place, so the next chapter's opening can read from it."""
    places = _Places.of(entries)
    by_id = {str(entry["id"]): entry for entry in entries}
    text_of = {segment["id"]: _clean(segment["text"]) for segment in segments}
    issues: list[dict[str, Any]] = []
    for scene in scenes:
        before = (previous_scenes or {}).get(scene['id'])
        previous_place = by_id.get(str((before or {}).get('location_id') or ''))
        here = by_id.get(str(scene.get("location_id") or ""))
        if here is not None and here.get("lat") is None:
            here = None
        text = text_of.get(scene["id"], "")
        offset = 0
        # A scene that states no journey time anywhere states none in a sentence.
        for sentence in _SENTENCE.split(text) if _CLAIM.search(text) else ():
            start = text.find(sentence, offset)
            offset = max(offset, start + len(sentence)) if start >= 0 else offset
            for match in _CLAIM.finditer(sentence):
                named = places.named_in(sentence)
                if len(named) >= 2:
                    pair = (named[0], named[1])
                elif len(named) == 1 and here is not None and here["id"] != named[0]["id"]:
                    pair = (here, named[0])
                elif (not named and here is not None and previous_place is not None
                      and previous_place["id"] != here["id"] and 0 <= start < OPENING_CHARS):
                    pair = (previous_place, here)
                else:
                    continue
                pace = _pace(match) or scene.get('travel_mode') or ''
                departure_day = ((before or {}).get('day') if pair[0]['id'] == (before or {}).get('location_id') else None)
                from .scenes import journey_settings
                measured = reader.read(*pair, pace, departure_day if departure_day is not None else scene.get('day'),
                                       year=(before or {}).get('year') if pair[0]['id'] == (before or {}).get('location_id')
                                            and (before or {}).get('year') is not None else scene.get('year'),
                                       history_branch=scene.get('history_branch', 'canon'),
                                       **journey_settings(scene)) if reader else {
                    'status': 'unavailable', 'reason': 'The saved world is needed to solve this journey.'}
                if measured['status'] != 'available':
                    # Unselected modes and missing routes are uncertainty, never
                    # a zero-day trip or an invented horseback journey.
                    issues.append(finding(scene['id'], labels.get(scene['id'], ''), 'journey-context',
                        measured.get('reason', 'This journey could not be measured.'),
                        quote=match.group(0).strip(), excerpt=excerpt(sentence, match.start(), match.end()),
                        confidence='low', route=measured.get('params')))
                    issues[-1]['journey_status'] = measured['status']
                    continue
                solved = measured['result']
                distance = solved['distance_km']
                needed = solved['travel_days']
                claimed = _claimed_days(match, month_days)
                if claimed <= 0 or claimed >= needed * TOO_SHORT or needed - claimed < 1:
                    continue
                how = solved['mode_label'].lower()
                said = match.group(0).strip()
                world = (f"{pair[0]['name']} to {pair[1]['name']} is about {round(distance):,} km: "
                         f"some {round(needed):,} days {how}.")
                issues.append(finding(
                    scene["id"], labels.get(scene["id"], ""), "distance",
                    f"says “{said}”, but {world}", quote=said,
                    excerpt=excerpt(sentence, match.start(), match.end()), world=world,
                    # Places the sentence names are the journey; places read
                    # from the scene cards may be another one.
                    confidence="high" if len(named) >= 2 else "low",
                    subjects=[pair[0]["name"], pair[1]["name"]],
                    route=measured['params']))
        if here is not None:
            previous_place = here
    return issues, previous_place


def book_context(world_dir: str, texts: list[str], entries: list[Mapping[str, Any]],
                 link_titles: Iterable[str]) -> dict[str, Any]:
    """What every chapter's prose checks share, read once per report."""
    from ..manifest import read_json
    from .characters import list_characters
    names: list[str] = []
    for entry in entries:
        names.append(str(entry.get("name") or ""))
        names.extend(str(alias) for alias in entry.get("aliases") or [])
    try:
        for person in list_characters(world_dir):
            names.append(str(person.get("name") or ""))
            names.extend(str(alias) for alias in person.get("aliases") or [])
    except Exception:  # noqa: BLE001 - character pages are optional
        pass
    names.extend(str(title) for title in link_titles)
    registry = read_json(os.path.join(world_dir, "name_registry.json"), {}) or {}
    generated = [str(row.get("generated") or "") for row in registry.get("records") or []
                 if isinstance(row, dict)]
    names.extend(str(row.get("canonical") or "") for row in registry.get("records") or []
                 if isinstance(row, dict))
    readings = [_text_words(text) for text in texts]
    vocabulary = set().union(*(reading[0] for reading in readings)) | vault_vocabulary(world_dir)
    # The book's own names, written often enough to be its spelling of them:
    # as book_name_counts and book_word_counts count them, chapter by chapter.
    name_counts: Counter = Counter()
    display: dict[str, str] = {}
    counts: Counter = Counter()
    for _lower, words, capitalised, forms in readings:
        for folded, uses in capitalised.items():
            if folded not in vocabulary:
                name_counts[folded] += uses
                display.setdefault(folded, forms[folded])
        counts.update(words)
    frequent = [display[name] for name, uses in name_counts.items() if uses >= MIN_BOOK_NAME_USES]
    return {"names": WorldNames(names, vocabulary, also_known=generated),
            "vocabulary": vocabulary, "counts": counts,
            "book_names": WorldNames(frequent, vocabulary), "name_counts": name_counts}


#: Each chapter's words as book_context counts them, by its text: a run of
#: Checks read every word of the book three times over, and an edit changes
#: one chapter. Bounded by the characters held.
_TEXT_WORDS: "OrderedDict[str, tuple]" = OrderedDict()
_TEXT_WORDS_CHARS = 32 * 1024 * 1024
_TEXT_WORDS_LOCK = threading.Lock()
_text_chars = [0]


def _text_words(text: str) -> tuple:
    """One text's lower-case words (lower_vocabulary), its words by count
    (book_word_counts) and its capitalised name candidates by count with
    the form each is first written in (book_name_counts, before the book's
    vocabulary is taken away). Callers only read them."""
    with _TEXT_WORDS_LOCK:
        kept = _TEXT_WORDS.get(text)
        if kept is not None:
            _TEXT_WORDS.move_to_end(text)
            return kept
    lower = lower_vocabulary([text])
    words: Counter = Counter()
    capitalised: Counter = Counter()
    forms: dict[str, str] = {}
    for match in _WORD.finditer(_clean(text)):
        word = _bare(match.group(0))
        folded = word.casefold()
        words[folded] += 1
        if len(folded) >= MIN_NAME_LETTERS and word[:1].isupper() and folded not in GEO_TERMS:
            capitalised[folded] += 1
            forms.setdefault(folded, word)
    reading = (frozenset(lower), words, capitalised, forms)
    with _TEXT_WORDS_LOCK:
        if text not in _TEXT_WORDS:
            _TEXT_WORDS[text] = reading
            _text_chars[0] += len(text)
        while _text_chars[0] > _TEXT_WORDS_CHARS and len(_TEXT_WORDS) > 1:
            gone, _reading = _TEXT_WORDS.popitem(last=False)
            _text_chars[0] -= len(gone)
    return reading


_VAULT_WORDS: dict[str, tuple[Any, set[str]]] = {}


def _vault_page_paths(root: str):
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(name for name in dirs if not name.startswith("."))
        for name in sorted(files):
            if name.endswith(".md"):
                yield os.path.join(folder, name)


@functools.lru_cache(maxsize=1)
def _vocabulary_code() -> tuple | None:
    import hashlib
    import sys

    try:
        with open(sys.executable if getattr(sys, "frozen", False) else __file__, "rb") as handle:
            return sys.version_info[:3], hashlib.file_digest(handle, "sha256").hexdigest()
    except OSError:
        return None


def vault_vocabulary(world_dir: str, limit_bytes: int = 24 * 1024 * 1024) -> set[str]:
    """Lower-case words of the generated vault, keyed by every page read."""
    from ..freshness import digest, stat_stamp
    from ..manifest import atomic_write_json, read_json
    from ..paths import data_root

    world = os.path.realpath(world_dir)
    root = os.path.join(world, "codex", "_generated")
    pages = list(_vault_page_paths(root))
    if not pages:
        return set()
    records = [(path[len(root) + 1:], stat_stamp(path)) for path in pages]
    # The code identity includes the tokenizer and the Unicode properties are
    # tied to the interpreter. A version or source edit requires a new scan.
    # Only this module defines the vocabulary reader and tokenizer.
    code = _vocabulary_code()
    key = digest((1, code, limit_bytes, records))
    qualified = code is not None and all(len(stamp) == 4 for _, stamp in records)
    # Checks are read-only with respect to the world. Keep the last
    # vocabulary per bucket in app storage, outside drafts and revisions.
    # Collisions can only displace a cached entry: its input key is checked.
    saved = data_root() / ".cartovox" / "checks" / f"vocabulary-{digest(world)[0]}.json"
    held = _VAULT_WORDS.get(world)
    if qualified and held and held[0] == key:
        return set(held[1])
    words = None
    if qualified:
        try:
            if os.path.getsize(saved) <= 4 * 1024 * 1024:
                row = read_json(saved, {})
                cached = row.get("words") if isinstance(row, dict) else None
                if (isinstance(cached, list) and all(isinstance(word, str) for word in cached)
                        and row.get("key") == key and row.get("digest") == digest((key, cached))):
                    words = set(cached)
        except (OSError, ValueError, RecursionError):
            pass
    if words is None:
        words = _read_vault_vocabulary(world_dir, limit_bytes, pages)
        if qualified:
            try:
                ordered = sorted(words)
                if sum(len(word) for word in ordered) <= 1024 * 1024:
                    os.makedirs(os.path.dirname(saved), exist_ok=True)
                    atomic_write_json(saved, {"key": key, "words": ordered, "digest": digest((key, ordered))})
            except OSError:
                pass
    if qualified:
        if len(_VAULT_WORDS) >= 4:
            _VAULT_WORDS.pop(next(iter(_VAULT_WORDS)), None)
        _VAULT_WORDS[world] = (key, words)
    return set(words)


def _read_vault_vocabulary(world_dir: str, limit_bytes: int, pages=None) -> set[str]:
    texts: list[str] = []
    total = 0
    if pages is None:
        pages = _vault_page_paths(os.path.join(world_dir, "codex", "_generated"))
    for path in pages:
        try:
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
        except OSError:
            # A transient failure cannot be recorded as a complete vocabulary.
            if os.path.exists(path):
                raise
            continue
        total += len(text)
        texts.append(text)
        if total > limit_bytes:
            break
    return lower_vocabulary(texts)
