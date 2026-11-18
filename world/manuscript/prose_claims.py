"""What the prose claims about the world, against what the world says.

The farming year, the years between scenes, distances, whose a place is,
what a place is, and names the world has changed. Like the rest of the
Checks these stay quiet rather than guess: only names the world has are read,
as the world writes them, so a place of the book's own is never reported;
and a reading that can be right is reported at low confidence, which the
panel keeps folded until it is asked for.

Farming. Harvest, sowing, lambing and haymaking words against the season the
scene's place is in on its day, away from the tropics, where a farm year has
no winter to be wrong about.

Years. Two scenes whose years differ, the later one not saying in its card,
its opening or its chapter title that time has passed.

Distances. "Forty miles", "200 km", "three leagues" between two places the
sentence names, against the straight line between them: too short (no road
is shorter than the crow's line) or far too long (no road winds to two and
a half times it), each with a cell or two of the world's grid to spare.

Realm and kind. "Eastwatch, a port of the Kingdom of the Vale" where the
world puts Eastwatch in another realm; "the village of Highport" for a
capital, "Lake Stillmere" for a river.

Old names. A name the world was generated with and has since renamed
(``impact.py``), reported where the chapter still uses it.
"""

from __future__ import annotations

import functools
import re
from typing import Any, Iterable, Mapping

from .continuity_checks import OPENING_CHARS, _SENTENCE, _Places, _clean, excerpt, finding, route_between

# --------------------------------------------------------------------------
# The farming year
# --------------------------------------------------------------------------

_CROPS = r"(?:fields?|seed|barley|wheat|oats|rye|corn|crops?|millet|rice)"
# "A harvest of skulls" and "reaped what he sowed" are not farm work: a
# harvest followed by "of" counts only when a crop follows, and reaping
# only as reapers or reaping a crop.
_HARVEST = re.compile(rf"\b(?:harvest(?:s|ing|ed|ers?|time)?(?!\s+of\s+(?!(?:the\s+)?{_CROPS}\b))|reapers|"
                      rf"reaping(?:\s+(?:the\s+)?{_CROPS})|gleaning|gleaners|sheaves)\b", re.I)
_SOWING = re.compile(rf"\b(?:sowing|sow(?:ed|n)?\s+(?:the\s+)?{_CROPS}|plough(?:ing|ed|men|man)|"
                     rf"plow(?:ing|ed|men|man)|seed-?time|planting\s+(?:season|time|(?:the\s+)?{_CROPS}))\b", re.I)
_LAMBING = re.compile(r"\b(?:lambing|calving|new-?born lambs|new lambs)\b", re.I)
_HAYING = re.compile(r"\b(?:haymaking|hay-making|making hay|haying)\b", re.I)
# "the next harvest", "until the harvest": about another season, not this one.
_ANOTHER_SEASON = re.compile(r"(?:\b(?:next|last|previous|coming|another|every|each|years?['’]s?|of\s+the)|"
                             r"\b(?:until|before|after|since|by|for|till|await(?:ing)?|dream(?:ed|t)?\s+of|"
                             r"remember(?:ed)?)(?:\s+(?:the|a))?)\s*$", re.I)
#: Away from the equator's band a farm year has a winter to be wrong about.
FARM_LATITUDE = 23.5


def _this_season(pattern: re.Pattern, text: str) -> re.Match | None:
    for match in pattern.finditer(text):
        if not _ANOTHER_SEASON.search(text[max(0, match.start() - 24):match.start()]):
            return match
    return None


def season_issues(scene: Mapping[str, Any], label: str, text: str, entry: Mapping[str, Any],
                  local_season: str | None, temperature: float | None, day: float) -> list[dict[str, Any]]:
    """Farm work against the season at the scene's place on its day.

    The plain rules: no harvest in winter or spring, no sowing in a frozen
    winter or in summer, no lambing in summer or autumn, no hay in winter.
    A mild winter can still be harvested and a dry-country spring reaped, so
    those readings are low confidence; a frozen winter is not."""
    lat = entry.get("lat")
    if lat is None or abs(float(lat)) < FARM_LATITUDE or local_season not in ("winter", "spring", "summer", "autumn"):
        return []
    frozen = temperature is not None and temperature <= 0
    mild = temperature is not None and temperature >= 8
    said = f"Day {int(day)} is {local_season} at {entry['name']}" + (
        f", averaging {round(temperature)} °C" if temperature is not None else "")
    rules = (
        (_HARVEST, {"winter": "low" if mild else "high", "spring": "low"}),
        (_SOWING, {"winter": "high" if frozen else None, "summer": "low"}),
        (_LAMBING, {"summer": "low", "autumn": "low"}),
        (_HAYING, {"winter": "low" if mild else "high"}),
    )
    out: list[dict[str, Any]] = []
    for pattern, wrong in rules:
        confidence = wrong.get(local_season)
        if not confidence:
            continue
        match = _this_season(pattern, text)
        if match is None:
            continue
        world = said + (": the ground is frozen." if frozen and pattern is _SOWING else ".")
        out.append(finding(
            scene["id"], label, "season", f"mentions “{match.group(0)}” but {world[0].lower()}{world[1:]}",
            quote=match.group(0), excerpt=excerpt(text, match.start(), match.end()), world=world,
            confidence=confidence, subjects=[entry["name"]],
            claims=(match.group(0).split()[0][:5], local_season)))
    return out


# --------------------------------------------------------------------------
# Years between scenes
# --------------------------------------------------------------------------

_GAP_WORDS = re.compile(r"\b(?:years?|winters|summers|springs|autumns|seasons|decades?|later|ago|since|"
                        r"passed|anniversary|earlier|flash-?back|meanwhile|long before|once more)\b", re.I)


def year_change_issues(scenes: list[dict[str, Any]], segments: list[dict[str, Any]],
                       labels: Mapping[str, str], chapter_title: str,
                       previous: Mapping[str, Any] | None, year_days: float, *, previous_scenes=None
                       ) -> tuple[list[dict[str, Any]], Mapping[str, Any] | None]:
    """A scene in another year than the one before it that does not say so.

    Read across the whole book, chapter to chapter. Saying so is a gap word
    (years, winters, later, ago, since...) or the year itself, in the
    scene's card, its opening, or -- for a chapter's first scene -- the
    chapter title. A year turned over by a few weeks (day 360 to day 12) is
    just the calendar. A year earlier than the last may be a flashback the
    author means, so that reading is low confidence."""
    text_of = {segment["id"]: _clean(segment["text"]) for segment in segments}
    issues: list[dict[str, Any]] = []
    for scene in scenes:
        if previous_scenes is not None:
            before = previous_scenes.get(scene['id'])
            previous = ({**before, 'label': f"Scene {before.get('index', 0) + 1}"}
                        if before and before.get('year') is not None else None)
        if scene.get('chronology') in ('flashback', 'parallel'):
            continue
        year = scene.get("year")
        if year is None:
            continue
        if previous is not None and previous["year"] != year:
            days_known = scene.get("day") is not None and previous.get("day") is not None
            elapsed = (year - previous["year"]) * year_days + (
                (scene["day"] - previous["day"]) if days_known else 0)
            turned_over = days_known and 0 < elapsed <= year_days / 4
            said = " ".join([str(scene.get("title") or ""), str(scene.get("when") or ""),
                             text_of.get(scene["id"], "")[:OPENING_CHARS],
                             chapter_title if scene.get("index", 0) == 0 else ""])
            mentioned = _GAP_WORDS.search(said) or re.search(rf"(?<!\d){abs(int(year))}(?!\d)", said)
            if not turned_over and not mentioned:
                back = year < previous["year"]
                where = previous["label"] + (f" of {previous['chapter']}" if previous["chapter"] != chapter_title else "")
                issues.append(finding(
                    scene["id"], labels.get(scene["id"], ""), "year",
                    f"is set in year {int(year)}, {'before' if back else 'after'} the year {int(previous['year'])} "
                    f"of the scene before it, and nothing in its card or opening says so.",
                    world=f"{where} is set in year {int(previous['year'])}.",
                    confidence="low" if back else "high", subjects=[chapter_title]))
        previous = {"year": year, "day": scene.get("day"), "label": labels.get(scene["id"], "The scene"),
                    "chapter": chapter_title}
    return issues, previous


# --------------------------------------------------------------------------
# Distances stated in the prose
# --------------------------------------------------------------------------

_SMALL = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
          "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
          "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
         "eighty": 80, "ninety": 90}
_SCALES = {"hundred": 100, "thousand": 1000, "dozen": 12, "score": 20}
_NUMWORD = "|".join(sorted([*_SMALL, *_TENS, *_SCALES, "a", "an"], key=len, reverse=True))
_WORDNUM = rf"(?:(?:{_NUMWORD})[\s-]+(?:and\s+)?)*(?:{_NUMWORD})"
_DISTANCE = re.compile(
    rf"(?<![\w.,])(?:(?P<digits>\d{{1,3}}(?:,\d{{3}})+|\d+(?:\.\d+)?)\s*|\b(?P<words>{_WORDNUM})\s+)"
    r"(?P<unit>miles?|leagues?|km|kilomet(?:re|er)s?)\b", re.I)
_DISTANCE_UNIT = re.compile(r"(?:miles?|leagues?|km|kilomet(?:re|er)s?)\b", re.I)
_UNIT_KM = {"mile": 1.609, "league": 4.828, "km": 1.0, "kilometre": 1.0, "kilometer": 1.0}
_TOWARD = re.compile(r"\s+(?:away|off|distant|from|to|beyond|past|inland|upriver|downriver|upstream|downstream|"
                     r"(?:north|south|east|west)(?:-?(?:east|west))?(?:wards?)?)\b", re.I)
_MANY = re.compile(r"\b(?:many|several|few)\s+$", re.I)
#: A stated distance shorter than SHORTEST times the straight line, or longer
#: than LONGEST times it, is reported -- each with grid cells to spare.
SHORTEST = 0.6
LONGEST = 2.5


def _number(words: str) -> float | None:
    tokens = [token for token in re.split(r"[\s-]+", words.casefold()) if token and token != "and"]
    total, current = 0.0, 0.0
    for token in tokens:
        if token in ("a", "an"):
            current = max(current, 1.0)
        elif token in _SMALL or token in _TENS:
            current += _SMALL.get(token) or _TENS[token]
        elif token == "thousand":
            total += max(current, 1.0) * 1000
            current = 0.0
        elif token in _SCALES:
            current = max(current, 1.0) * _SCALES[token]
        else:
            return None
    return (total + current) or None


def _unit_km(unit: str) -> tuple[float, str]:
    word = unit.casefold()
    word = word[:-1] if word.endswith("s") and word != "km" else word
    if word.startswith("kilomet"):
        word = "km"
    return _UNIT_KM.get(word, 1.0), word


def distance_claim_issues(scenes: list[dict[str, Any]], segments: list[dict[str, Any]],
                          labels: Mapping[str, str], entries: list[Mapping[str, Any]],
                          radius_km: float, cell_km: float) -> list[dict[str, Any]]:
    """"Forty miles from Highport" against the map, too short or too long.

    The places are the two a sentence names (a sentence naming three is left
    alone: which two the number is between cannot be told), else the one it
    names and the scene's own place when the number is followed by "from",
    "away", "north"... -- that second reading is low confidence."""
    from ..gazetteer import _haversine_km
    places = _Places.of(entries)
    by_id = {str(entry["id"]): entry for entry in entries}
    text_of = {segment["id"]: _clean(segment["text"]) for segment in segments}
    issues: list[dict[str, Any]] = []
    for scene in scenes:
        here = by_id.get(str(scene.get("location_id") or ""))
        if here is not None and here.get("lat") is None:
            here = None
        text = text_of.get(scene["id"], "")
        # No unit of distance in the scene, no distance claim in a sentence.
        for sentence in _SENTENCE.split(text) if _DISTANCE_UNIT.search(text) else ():
            for match in _DISTANCE.finditer(sentence):
                if _MANY.search(sentence[max(0, match.start() - 12):match.start()]):
                    continue
                amount = (float(match.group("digits").replace(",", "")) if match.group("digits")
                          else _number(match.group("words")))
                if not amount:
                    continue
                named = places.named_in(sentence)
                if len(named) == 2:
                    pair, confidence = (named[0], named[1]), "high"
                elif (len(named) == 1 and here is not None and here["id"] != named[0]["id"]
                      and _TOWARD.match(sentence, match.end())):
                    pair, confidence = (here, named[0]), "low"
                else:
                    continue
                per, unit = _unit_km(match.group("unit"))
                claimed = amount * per
                measured = _haversine_km(pair[0]["lat"], pair[0]["lon"], pair[1]["lat"], pair[1]["lon"], radius_km)
                slack = 1.5 * cell_km
                short = claimed < SHORTEST * measured - slack and measured - claimed > 20
                long = claimed > LONGEST * measured + 2 * slack and claimed - measured > 50
                if not (short or long):
                    continue
                said = match.group(0).strip()
                in_unit = "" if unit == "km" else f" ({round(measured / per):,} {unit}s)"
                world = (f"{pair[0]['name']} to {pair[1]['name']} is about {round(measured):,} km{in_unit} "
                         "as the crow flies" + ("." if short else f"; no road winds to {round(claimed):,} km."))
                issues.append(finding(
                    scene["id"], labels.get(scene["id"], ""), "distance-claim",
                    f"says “{said}”, but {world}", quote=said,
                    excerpt=excerpt(sentence, match.start(), match.end()), world=world,
                    confidence=confidence, subjects=[pair[0]["name"], pair[1]["name"]],
                    route=route_between(pair[0], pair[1])))
    return issues


# --------------------------------------------------------------------------
# Where a place is, and what it is
# --------------------------------------------------------------------------

@functools.lru_cache(maxsize=1024)
def _compile(pattern: str) -> "re.Pattern[str]":
    """A claim pattern compiled once in the process. The realm, kind and
    settlement claims hold an alternation of every settlement and three
    patterns a feature, and every run of Checks compiled them again: past
    the ``re`` module's own cache, which they and the rest of the app fill."""
    return re.compile(pattern)


def _alternation(names: Iterable[str]) -> str:
    """Names longest first, so "Vale's End" wins over "Vale"."""
    unique = sorted({str(name) for name in names if name}, key=len, reverse=True)
    return "|".join(re.escape(name).replace(r"\ ", r"\s+") for name in unique)


def _bare_the(name: Any) -> str:
    return re.sub(r"^[Tt]he\s+", "", str(name or "").strip())


_SETTLEMENT_NOUN = r"(?:city|town|port|capital|village|hamlet|fortress|stronghold|harbou?r|seat)"
_NOT_ADJECTIVES = frozenset("from to of in near by beyond past at on with for and or but".split())
_QUALIFIED_CAPITAL = frozenset(("old", "former", "ancient", "provincial", "regional", "summer", "winter",
                                "second", "first", "lost", "fallen", "trading", "market", "river",
                                "rebel", "true", "holy", "sacred", "spiritual", "cultural"))
#: A feature kind and the nouns that name a thing that kind.
_FEATURE_NOUNS = {
    "rivers": ("river", "stream", "brook", "creek"),
    "lakes": ("lake", "loch", "mere", "tarn"),
    "waters": ("sea", "ocean", "bay", "gulf"),
    "ranges": ("mountains", "mount", "range", "peaks"),
    "deserts": ("desert", "wastes"),
}
_NOUN_KIND = {noun: kind for kind, nouns in _FEATURE_NOUNS.items() for noun in nouns}
_NOUNS = sorted(_NOUN_KIND, key=len, reverse=True)
#: Calling a lake a sea, or a sea a lake, is an old usage, not an error.
_NEAR_KINDS = {frozenset(("lakes", "waters"))}
_KIND_WORDS = {"rivers": "a river", "lakes": "a lake", "waters": "a sea or bay",
               "ranges": "a mountain range", "deserts": "a desert"}


def _chronicle_text(world_dir: str) -> str:
    from ..historical_maps import chronicle_eras
    parts = []
    for era in chronicle_eras(world_dir, branch="canon")[1]:
        for event in era.get("events") or []:
            if event.get("canon_status") != "generated_proposal":
                parts.append(" ".join(str(event.get(key) or "") for key in ("title", "summary", "description")))
    return " ".join(parts).casefold()


class PlaceFacts:
    """What the world says each named place is and whose it is."""

    def __init__(self, world_dir: str, entries: list[Mapping[str, Any]]):
        from .. import gazetteer as gz
        world = gz._World(world_dir)
        self.realm_names: dict[str, str] = {
            str(entry["id"]).split(":", 1)[-1]: str(entry["name"])
            for entry in entries if entry.get("kind") == "realms"}
        self.realm_by_name: dict[str, str] = {}
        for fid, name in self.realm_names.items():
            self.realm_by_name.setdefault(name.casefold(), fid)
            self.realm_by_name.setdefault(_bare_the(name).casefold(), fid)
        self.overlord: dict[str, str] = {}
        self.capitals: set[str] = set()
        for lore in world.lore_realms:
            if lore.get("overlord"):
                self.overlord[str(lore.get("name") or "").casefold()] = str(lore["overlord"]).casefold()
            if lore.get("capital"):
                self.capitals.add(str(lore["capital"]).casefold())
        self.settlements: dict[str, dict[str, Any]] = {}
        for entry in entries:
            if entry.get("kind") != "cities":
                continue
            fid = str(entry["id"]).split(":", 1)[-1]
            row = world.settlements_by_id.get(fid) or {}
            data = row.get("data") or {}
            realm = world.settlement_realms.get(fid)
            self.settlements[str(entry["name"]).casefold()] = {
                "name": str(entry["name"]), "tier": str(row.get("tier") or ""),
                "realm": self.realm_names.get(realm) if realm else None,
                "port": bool(data.get("port")), "coast_km": gz._num(data.get("coast_distance_km")),
            }
            if row.get("tier") == "Capital":
                self.capitals.add(str(entry["name"]).casefold())
        # Every kind a name is, so a name a river and a town share is never
        # said to be the wrong one.
        self.kinds_of: dict[str, set[str]] = {}
        for entry in entries:
            kind = entry.get("kind")
            if kind in _FEATURE_NOUNS or kind == "cities":
                for name in (entry["name"], _bare_the(entry["name"])):
                    self.kinds_of.setdefault(str(name).casefold(), set()).add(kind)
        self.features = [entry for entry in entries if entry.get("kind") in _FEATURE_NOUNS]
        self.place_ids = {str(entry['name']).casefold(): str(entry['id']) for entry in entries if entry.get('kind') == 'cities'}
        self.history_states = {}
        self._patterns: dict[str, tuple[Any, Any]] = {}
        try:
            self.chronicle = _chronicle_text(world_dir)
        except Exception:  # noqa: BLE001 - a world without a chronicle changed no hands
            self.chronicle = ""

    def patterns(self, kind: str, make, *, over: Any = None):
        """A claim check's compiled patterns, made once for every chapter of
        a report: each chapter compiled the alternation of all the world's
        settlements and three patterns for every feature again. Made again
        when the places they are made from change (a report adds a dated
        scene's settlements before its first chapter) or for another
        ``over`` (the book's vocabulary)."""
        key = (tuple(self.settlements), tuple(self.realm_names.items()), len(self.features))
        held = self._patterns.get(kind)
        if held is None or held[0] != key or held[1] is not over:
            held = key, over, make()
            self._patterns[kind] = held
        return held[2]


def _realm_patterns(facts: PlaceFacts):
    """realm_issues' claim patterns and the realm names a claim must hold."""
    places = _alternation(row["name"] for row in facts.settlements.values())
    realms = _alternation([*facts.realm_names.values(), *(_bare_the(n) for n in facts.realm_names.values())])
    if not places or not realms:
        return (), None
    noun = rf"(?i:{_SETTLEMENT_NOUN})"
    strong = (r"\s+(?i:belongs?|belonged)\s+to\s+"
              r"|\s+(?i:is|was|lies|lay)\s+(?i:held\s+by|ruled\s+by|governed\s+by|part\s+of)\s+"
              rf"|,\s+(?i:an?|the)\s+(?:[a-z]+\s+){{0,2}}{noun}\s+(?i:of|in)\s+")
    weak = r",?\s+(?i:in|of|within|under)\s+|\s+(?i:is|was|lies|lay)\s+(?i:in|within)\s+"
    patterns = (
        (_compile(rf"(?<![\w'’])(?P<place>{places})(?:{strong})(?i:the\s+)?(?P<realm>{realms})(?!\w)"), "high"),
        (_compile(rf"(?<![\w'’])(?i:the\s+)?(?P<realm>{realms})['’]s\s+(?:[a-z]+\s+)?{noun}\s+(?i:of\s+)?"
                    rf"(?P<place>{places})(?!\w)"), "high"),
        (_compile(rf"(?<![\w'’])(?P<place>{places})(?:{weak})(?i:the\s+)?(?P<realm>{realms})(?!\w)"), "low"),
    )
    named = _compile(rf"(?<![\w'’])(?:{realms})(?!\w)")
    return patterns, named


def realm_issues(scenes: list[dict[str, Any]], segments: list[dict[str, Any]],
                 labels: Mapping[str, str], facts: PlaceFacts) -> list[dict[str, Any]]:
    """A settlement the prose puts in a realm the world does not.

    "X belongs to R", "X, a port of R", "R's city of X" say whose a place is:
    high confidence. "X in R" and "X of R" can be about something else in
    the sentence, and a place the Chronicle mentions may have changed hands
    since the scene's year: both low. A realm's vassal is its overlord's."""
    patterns, named = facts.patterns("realms", lambda: _realm_patterns(facts))
    if not patterns:
        return []
    text_of = {segment["id"]: _clean(segment["text"]) for segment in segments}
    issues: list[dict[str, Any]] = []
    said: set[tuple[str, str]] = set()
    for scene in scenes:
        text = text_of.get(scene["id"], "")
        dated = facts.history_states.get((scene.get('year'), scene.get('history_branch', 'canon')))
        for pattern, confidence in patterns:
            for match in _in_paragraphs(pattern, text, named):
                row = facts.settlements.get(" ".join(match.group("place").split()).casefold())
                claimed_fid = facts.realm_by_name.get(" ".join(match.group("realm").split()).casefold())
                if row is None or claimed_fid is None:
                    continue
                place, claimed, actual = row["name"], facts.realm_names[claimed_fid], row["realm"]
                if scene.get('year') is not None:
                    if dated is None or dated.metadata['status'] == 'unavailable':
                        continue
                    historical = dated.place_facts(facts.place_ids.get(place.casefold(), ''))
                    if not historical.get('realm_known') or str(historical.get('name') or '').casefold() != place.casefold():
                        continue
                    actual = historical.get('realm')
                if actual and (actual == claimed or (scene.get('year') is None
                        and facts.overlord.get(actual.casefold()) == claimed.casefold())):
                    continue
                scope = (scene['id'], place.casefold(), claimed.casefold())
                if scope in said:
                    continue
                said.add(scope)
                level = confidence if dated else "low" if not actual or place.casefold() in facts.chronicle else confidence
                world = f"{place} is in {actual}." if actual else f"{place} lies outside every realm."
                issues.append(finding(
                    scene["id"], labels.get(scene["id"], ""), "realm",
                    f"puts {place} in {claimed}, but {world}",
                    quote=" ".join(match.group(0).split()), excerpt=excerpt(text, match.start(), match.end()),
                    world=world, confidence=level, subjects=[place, claimed], claims=()))
    return issues


def _in_paragraphs(pattern: re.Pattern, text: str, needed: re.Pattern):
    """``pattern``'s matches in the paragraphs of ``text`` where ``needed``
    is found. Every claim pattern runs an alternation of all the world's
    settlements from each letter of the text; a paragraph without the word
    a claim must hold cannot make one, and is passed over. Positions are
    the whole text's."""
    last = -1
    for hit in needed.finditer(text):
        start = text.rfind("\n", 0, hit.start()) + 1
        if start == last:
            continue
        last = start
        end = text.find("\n", hit.end())
        yield from pattern.finditer(text, start, len(text) if end < 0 else end)


#: A word a settlement's kind claim always holds (_settlement_forms).
_SETTLEMENT_WORDS = re.compile(r"(?i:\b(?:city|town|village|hamlet|capital|port)\b)")


def _settlement_forms(facts: PlaceFacts) -> list[re.Pattern]:
    places = _alternation(row["name"] for row in facts.settlements.values())
    if not places:
        return []
    adjectives = r"(?P<adj>(?:[a-z][a-z-]*\s+){0,2})"
    word = r"(?P<word>(?i:city|town|village|hamlet|capital|port))"
    return [_compile(form) for form in (
        rf"(?i:the\s+)(?P<word>(?i:city|town|village|hamlet|port))\s+(?i:of)\s+(?P<place>{places})(?!\w)",
        rf"(?<![\w'’])(?P<place>{places}),\s+(?i:an?|the)\s+{adjectives}{word}\b",
        rf"(?<![\w'’])(?P<place>{places})\s+(?i:is|was)\s+(?i:(?:only|just|but|still|no\s+more\s+than)\s+)?"
        rf"(?i:an?|the)\s+{adjectives}{word}\b",
        rf"(?i:the)\s+{adjectives}(?P<word>(?i:capital)),?\s+(?P<place>{places})(?!\w)",
    )]


def _settlement_kind_issues(scene_id: str, label: str, text: str, facts: PlaceFacts,
                            forms: list[re.Pattern], said: set[tuple[str, str]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for form in forms:
        for match in _in_paragraphs(form, text, _SETTLEMENT_WORDS):
            adjective_words = [w.casefold() for w in (match.groupdict().get("adj") or "").split()]
            called = match.group("word").casefold()
            if any(w in _NOT_ADJECTIVES for w in adjective_words):
                continue
            if called == "capital" and any(w in _QUALIFIED_CAPITAL for w in adjective_words):
                continue
            row = facts.settlements.get(" ".join(match.group("place").split()).casefold())
            if row is None:
                continue
            place, tier = row["name"], row["tier"]
            problem = None
            if called in ("village", "hamlet") and tier == "Capital":
                problem = ("high", f"{place} is a capital, the seat of {row['realm'] or 'its realm'}.")
            elif called in ("village", "hamlet") and tier == "Regional centre":
                problem = ("low", f"{place} is a regional centre.")
            elif called == "city" and tier == "Town":
                problem = ("low", f"{place} is a town.")
            elif called == "capital" and place.casefold() not in facts.capitals:
                problem = ("high", f"{place} is a {tier.casefold() or 'settlement'}; no realm is ruled from it.")
            elif called == "port" and not row["port"] and (row["coast_km"] or 0) > 60:
                problem = ("low", f"{place} is no port: the sea is about {round(row['coast_km'])} km away.")
            if problem is None or (place.casefold(), called) in said:
                continue
            said.add((place.casefold(), called))
            out.append(finding(
                scene_id, label, "kind", f"calls {place} a {called}, but {problem[1]}",
                quote=" ".join(match.group(0).split()), excerpt=excerpt(text, match.start(), match.end()),
                world=problem[1], confidence=problem[0], subjects=[place], claims=(called,)))
    return out


def _feature_patterns(facts: PlaceFacts, vocabulary: Iterable[str] = ()
                      ) -> list[tuple[Mapping[str, Any], str, list[re.Pattern]]]:
    titled = "|".join(noun.title() for noun in _NOUNS)
    lower = "|".join(_NOUNS)
    ordinary = set(vocabulary)
    out = []
    for entry in facts.features:
        name = _bare_the(entry["name"])
        folded = name.casefold()
        # "The Dry" is a desert, but "dry" is a word the book writes: "the
        # Dry Sea" may be the author's own name, not a slip.
        if (len(folded) < 3 or any(word in _NOUN_KIND for word in folded.split())
                or (" " not in folded and folded in ordinary)):
            continue
        escaped = re.escape(name).replace(r"\ ", r"\s+")
        out.append((entry, folded, [
            _compile(rf"(?<![\w'’])(?P<word>{titled})\s+(?:of\s+)?(?:[Tt]he\s+)?{escaped}(?!\w)"),
            _compile(rf"\b(?i:the)\s+(?P<word>{lower})\s+(?:of\s+)?(?:the\s+)?{escaped}(?!\w)"),
            _compile(rf"(?<![\w'’]){escaped}\s+(?P<word>{titled})(?!\w)"),
        ]))
    return out


def kind_issues(scenes: list[dict[str, Any]], segments: list[dict[str, Any]],
                labels: Mapping[str, str], facts: PlaceFacts,
                vocabulary: Iterable[str] = ()) -> list[dict[str, Any]]:
    """A place called what the world says it is not.

    Settlements: "the village of X" for a capital (high), for a regional
    centre (low); "the city of X" for a town (low: towns grow); "the
    capital, X" for a place no realm is ruled from (high, unless it is the
    "old" or "provincial" capital); "the port of X" far from the sea (low).
    Rivers, lakes, seas, ranges and deserts: "Lake X" for a river, "the X
    Mountains" for a desert (high; a lake called a sea, low). Only naming
    forms are read -- "Lake X", "the river X", "X River" -- never "the X
    river", which can be the river at X; "X River" can still be a river
    named for lake X, so that form is low. A name the world gives to two
    kinds of place is never the wrong one, and a one-word name the book
    also writes in lower case is an ordinary word."""
    issues: list[dict[str, Any]] = []
    text_of = {segment["id"]: _clean(segment["text"]) for segment in segments}
    said: set[tuple[str, str]] = set()
    features = facts.patterns("features", lambda: _feature_patterns(facts, vocabulary), over=vocabulary)
    settlement_forms = facts.patterns("settlements", lambda: _settlement_forms(facts))
    for scene in scenes:
        text = text_of.get(scene["id"], "")
        folded_text = text.casefold()
        label = labels.get(scene["id"], "")
        # Present-day settlement tiers and capital titles are undated. Natural
        # feature kinds remain physical facts, but do not project modern titles
        # into a historical scene.
        if scene.get('year') is None:
            issues.extend(_settlement_kind_issues(scene["id"], label, text, facts, settlement_forms, said))
        for entry, folded, forms in features:
            if folded not in folded_text:
                continue
            for suffix, form in enumerate(forms):
                match = form.search(text)
                if match is None:
                    continue
                called = match.group("word").casefold()
                claimed, actual = _NOUN_KIND[called], entry["kind"]
                if claimed == actual or claimed in facts.kinds_of.get(folded, set()):
                    break
                if (folded, called) not in said:
                    said.add((folded, called))
                    detail = f": {entry['subtitle']}." if entry.get("subtitle") else "."
                    issues.append(finding(
                        scene["id"], label, "kind",
                        f"calls {entry['name']} a {called}, but it is {_KIND_WORDS[actual]}.",
                        quote=" ".join(match.group(0).split()), excerpt=excerpt(text, match.start(), match.end()),
                        world=f"{entry['name']} is {_KIND_WORDS[actual]}{detail}",
                        confidence=("low" if suffix == 2 or frozenset((claimed, actual)) in _NEAR_KINDS
                                    else "high"),
                        subjects=[_bare_the(entry["name"])], claims=(called,)))
                break
    return issues


# --------------------------------------------------------------------------
# Names the world has changed (impact.py)
# --------------------------------------------------------------------------

def renamed_issues(segments: list[dict[str, Any]], labels: Mapping[str, str],
                   pairs: list[Mapping[str, str]], current: set[str]) -> list[dict[str, Any]]:
    """A name the world was generated with and has since changed: once per
    name per chapter, at its first scene, with how often the chapter uses it.
    A name some place still has today is left alone."""
    texts = [(segment["id"], _clean(segment["text"])) for segment in segments]
    issues: list[dict[str, Any]] = []
    for pair in pairs:
        if pair["old"].casefold() in current:
            continue
        pattern = re.compile(rf"(?<!\w){re.escape(pair['old'])}(?!\w)")
        first, count = None, 0
        for scene_id, text in texts:
            hits = list(pattern.finditer(text))
            if hits and first is None:
                first = (scene_id, text, hits[0])
            count += len(hits)
        if first is None:
            continue
        scene_id, text, match = first
        times = "" if count == 1 else f" ({count} times in this chapter)"
        issues.append(finding(
            scene_id, labels.get(scene_id, ""), "renamed",
            f"still says {pair['old']}{times}; this world renamed it {pair['new']}.",
            quote=pair["old"], excerpt=excerpt(text, match.start(), match.end()),
            world=f"This world renamed {pair['old']} to {pair['new']}.",
            subjects=[pair["old"]], claims=()))
    return issues
