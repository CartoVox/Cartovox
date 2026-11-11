"""Character facts against the prose: a value used where it does not hold.

A character fact (planning.py) holds from the chapter that sets it until a
later chapter changes it: Ilse is seventeen, then from "The Crowning" she is
Queen and eighteen. A scene that calls her "Queen Ilse" in chapter two, or
"Princess Ilse" after the crowning, says something the book's own facts
say is not so yet, or no longer.

The check reads the words close to each mention of a character's name: a
value the fact takes at some other point in the book (or the series), and
not the one standing here, within a few words of the name. Right beside
the name ("Queen Ilse", "Ilse, eighteen,") is a high-confidence finding;
a little further off it is low, since "Ilse walked eighteen miles" uses the
number for something else.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

from .continuity_checks import excerpt, finding
from .planning import _standing

#: How many words may stand between a name and the value it is given.
NEAR_WORDS = 3

#: Each book language's numbers 0-19 (alternatives split by "/": a
#: feminine form, a regional spelling) and its tens 20-90.
_UNITS = {
    "en": "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
          "fifteen sixteen seventeen eighteen nineteen",
    "de": "null eins/ein/eine zwei drei vier fünf sechs sieben acht neun zehn elf zwölf dreizehn vierzehn "
          "fünfzehn sechzehn siebzehn achtzehn neunzehn",
    "fr": "zéro un/une deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze "
          "seize dix-sept dix-huit dix-neuf",
    "es": "cero uno/una/un dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince "
          "dieciséis diecisiete dieciocho diecinueve",
    "pt": "zero um/uma dois/duas três quatro cinco seis sete oito nove dez onze doze treze catorze/quatorze "
          "quinze dezesseis/dezasseis dezessete/dezassete dezoito dezenove/dezanove",
    "pl": "zero jeden/jedna/jedno dwa/dwie trzy cztery pięć sześć siedem osiem dziewięć dziesięć jedenaście "
          "dwanaście trzynaście czternaście piętnaście szesnaście siedemnaście osiemnaście dziewiętnaście",
}
_TENS = {
    "en": "twenty thirty forty fifty sixty seventy eighty ninety",
    "de": "zwanzig dreißig/dreissig vierzig fünfzig sechzig siebzig achtzig neunzig",
    "fr": "vingt trente quarante cinquante soixante soixante-dix quatre-vingts quatre-vingt-dix",
    "es": "veinte treinta cuarenta cincuenta sesenta setenta ochenta noventa",
    "pt": "vinte trinta quarenta cinquenta sessenta setenta oitenta noventa",
    "pl": "dwadzieścia trzydzieści czterdzieści pięćdziesiąt sześćdziesiąt siedemdziesiąt "
          "osiemdziesiąt dziewięćdziesiąt",
}
_UNIT_FORMS = {code: [forms.split("/") for forms in row.split()] for code, row in _UNITS.items()}
_TEN_FORMS = {code: [forms.split("/") for forms in row.split()] for code, row in _TENS.items()}
#: Spanish writes 21-29 as one word.
_ES_TWENTIES = ("veinte veintiuno/veintiuna/veintiún veintidós veintitrés veinticuatro veinticinco "
                "veintiséis veintisiete veintiocho veintinueve").split()


#: "One" on its own, without the forms that are also the language's
#: article ("ein", "un", "uma"): "a queen" is not "one queen".
_ONE = {"en": ["one"], "de": ["eins"], "fr": [], "es": ["uno"], "pt": [], "pl": ["jeden", "jedna", "jedno"]}
#: A few of each language's commonest words, to tell which one a chapter is
#: written in when the book follows the app's language.
_COMMON = {
    "en": {"the", "and", "of", "to", "was", "he", "she", "it", "with", "that"},
    "de": {"der", "die", "und", "nicht", "ist", "das", "sie", "er", "mit", "ein"},
    "fr": {"le", "la", "les", "et", "des", "est", "une", "dans", "pas", "il"},
    "es": {"el", "los", "y", "que", "del", "las", "una", "por", "con", "no"},
    "pt": {"o", "os", "e", "não", "do", "da", "uma", "com", "ele", "ela"},
    "pl": {"i", "nie", "się", "w", "na", "że", "jest", "to", "z", "jak"},
}


def _spelled(number: int, code: str) -> list[str]:
    """``number`` (0-99) written out in book language ``code``, every
    common form of it."""
    units, tens = _UNIT_FORMS[code], _TEN_FORMS[code]
    if number == 1:
        return _ONE[code]
    if number < 20:
        return units[number]
    ten, one = divmod(number, 10)
    if code == "es" and ten == 2:
        return _ES_TWENTIES[one].split("/")
    if code == "fr" and ten in (7, 9):
        # 70-79 and 90-99 count on from sixty and eighty: soixante-douze.
        base = "soixante" if ten == 7 else "quatre-vingt"
        rest = units[10 + one][0]
        joined = [f"{base}-{rest}"]
        if ten == 7 and one == 1:
            joined = ["soixante et onze", "soixante-et-onze"]
        return joined
    if not one:
        return tens[ten - 2]
    if code == "en":
        return [f"{tens[ten - 2][0]}-{form}" for form in units[one]] + [f"{tens[ten - 2][0]} {units[one][0]}"]
    if code == "de":
        first = "ein" if one == 1 else units[one][0]
        return [f"{first}und{form}" for form in tens[ten - 2]]
    if code == "fr":
        base = "quatre-vingt" if ten == 8 else tens[ten - 2][0]
        if one == 1 and ten != 8:
            return [f"{base} et {form}" for form in units[1]] + [f"{base}-et-{form}" for form in units[1]]
        return [f"{base}-{form}" for form in units[one]]
    if code in ("es", "pt"):
        return [f"{tens[ten - 2][0]} {'y' if code == 'es' else 'e'} {form}" for form in units[one]]
    return [f"{tens[ten - 2][0]} {form}" for form in units[one]]
_WORD = re.compile(r"[^\W_]+(?:[-'’][^\W_]+)*")
_SENTENCE_END = re.compile(r"[.!?\n]")
_CLEAN = re.compile(r"<!--.*?-->|!?\[\[([^\]|]*)(?:\|([^\]]*))?\]\]|[*_`#>]", re.S)


def _number_words(value: str, codes: Iterable[str] = ("en",)) -> list[str]:
    """A whole number as the prose may write it: "18" and "eighteen" (or
    "achtzehn", "dix-huit"…, in each of the book languages ``codes``)."""
    if not value.isdigit() or int(value) > 99:
        return [value]
    forms = [value]
    for code in codes:
        forms += [form for form in _spelled(int(value), code) if form not in forms]
    return forms


def prose_language(style: Mapping[str, Any], texts: Iterable[str]) -> str:
    """The language a chapter's prose writes its numbers in: the book's own
    language, or -- when the book follows the app's -- the one whose
    commonest words the text uses most (English on a tie)."""
    chosen = str(style.get("language") or "auto")
    if chosen in _UNITS:
        return chosen
    counts = dict.fromkeys(_COMMON, 0)
    for text in texts:
        for word in _WORD.findall(text[:20_000].lower()):
            for code, common in _COMMON.items():
                if word in common:
                    counts[code] += 1
    return max(counts, key=lambda code: (counts[code], code == "en"))


def _plain(text: str) -> str:
    """The prose without markup, a wiki link read as the words it shows,
    at the same length so positions stay put."""
    def keep(match: re.Match) -> str:
        if match[0].startswith(("[[", "![[")) and not match[0].startswith("!"):
            shown = (match[2] or match[1] or "").rsplit("/", 1)[-1]
            return shown.ljust(len(match[0]))[:len(match[0])]
        return " " * len(match[0])
    return _CLEAN.sub(keep, text)


def _name_pattern(character: str) -> re.Pattern[str]:
    """The character's full name, or the first part of it on its own."""
    names = {character.strip()}
    first = character.split()[0] if character.split() else ""
    if len(first) >= 3:
        names.add(first)
    alternatives = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    return re.compile(rf"(?<![\w'’])(?:{alternatives})(?:['’]s)?(?![\w])")


def fact_issues(manifest: Mapping[str, Any], chapter: str, segments: list[dict[str, Any]],
                labels: Mapping[str, str], inherited: Iterable[Mapping[str, Any]] = ()) -> list[dict[str, Any]]:
    """Findings for one chapter: a character's fact given a value near
    their name that the book's facts say does not hold at this chapter."""
    inherited = list(inherited)
    facts = manifest.get("character_facts") or []
    if not facts and not inherited:
        return []
    chapters = manifest.get("chapters") or []
    titles = {row["file"]: row.get("title") or row["file"] for row in chapters}
    place = {row["file"]: index for index, row in enumerate(chapters)}
    standing = {(row["character"].casefold(), row["fact"].casefold()): row
                for row in _standing(manifest, chapter, inherited) or []}
    # Every value each character's fact takes anywhere: where it is set.
    values: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
    for row in [*inherited, *facts]:
        if row["value"]:
            values.setdefault((row["character"].casefold(), row["fact"].casefold()), {}).setdefault(
                row["value"].casefold(), dict(row))
    issues: list[dict[str, Any]] = []
    by_character: dict[str, list[tuple[str, dict[str, Any], dict[str, Any] | None]]] = {}
    for (who, what), taken in values.items():
        now = standing.get((who, what))
        held = (now or {}).get("value", "").casefold()
        for value, row in taken.items():
            if value != held:
                by_character.setdefault(row["character"], []).append((value, row, now))
    codes = ("en",) if not segments else (prose_language(manifest.get("style") or {},
                                                        (segment["text"] for segment in segments)),)
    for character, wrong in by_character.items():
        name = _name_pattern(character)
        patterns = [(re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(form) for form in sorted(
                        _number_words(value, codes), key=len, reverse=True))
                                + r")(?![\w-])", re.I), value, row, now) for value, row, now in wrong]
        for segment in segments:
            text = _plain(segment["text"])
            reported: set[str] = set()
            for mention in name.finditer(text):
                lo, hi = _near(text, mention.start(), mention.end())
                for pattern, value, row, now in patterns:
                    hit = None if value in reported else pattern.search(text, lo, hi)
                    if not hit:
                        continue
                    reported.add(value)
                    first, last = sorted([(mention.start(), mention.end()), (hit.start(), hit.end())])
                    adjacent = not _WORD.search(text[first[1]:last[0]])
                    since = titles.get(row.get("from", ""), row.get("book") or "")
                    holds = f"here it is {now['value']}" if now and now.get("value") else "here it is not set yet"
                    if place.get(row.get("from"), -1) > place.get(chapter, -1):
                        said = f"which holds only from “{since}”"
                    else:
                        said = f"which held from “{since}” but has changed since" if since else "which has changed since"
                    issues.append(finding(
                        segment["id"], labels.get(segment["id"], ""), "fact",
                        f"calls {character}’s {row['fact']} {hit[0]}, {said}; {holds}.",
                        quote=hit[0], excerpt=excerpt(text, mention.start(), mention.end()),
                        world=f"{row['fact']}: {now['value']}" if now and now.get("value") else "",
                        confidence="high" if adjacent else "low", subjects=[character],
                        claims=(row["fact"], hit[0])))
    return issues


def _near(text: str, start: int, end: int) -> tuple[int, int]:
    """The span a few words either side of ``text[start:end]``, never
    reaching past the sentence it is in."""
    left = max(text.rfind(mark, 0, start) for mark in (".", "!", "?", "\n")) + 1
    words = [match.start() for match in _WORD.finditer(text, left, start)]
    lo = words[-(NEAR_WORDS + 1)] if len(words) > NEAR_WORDS else left
    stop = _SENTENCE_END.search(text, end)
    right = stop.start() if stop else len(text)
    words = [match.end() for match in _WORD.finditer(text, end, right)]
    hi = words[NEAR_WORDS] if len(words) > NEAR_WORDS else right
    return lo, hi
