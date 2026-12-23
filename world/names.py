"""
Toponymy — the layer that turns a terrain diagram into a setting.

Names are generated per *language family*, not from one global pool. Each
civilisation hearth speaks something, neighbouring hearths that grew from the
same stock share a lexicon, and a continent away it sounds different. That is
the whole trick: the moment a river and the city standing on it are recognisably
in the same language, the map starts reading as a place somebody lives in
rather than as a list of features.

The second trick is that names here *mean* something. A family is not a bag of
phonemes but a small dictionary: every morpheme carries a gloss and a set of
semantic tags, and every feature kind declares which tags it wants. A glacier
is built from roots that mean ice; a desert from roots that mean sand, sun or
dryness; a port from water, trade and craft. A candidate whose roots say nothing
about the thing being named is thrown away and redrawn.

That constraint is what the old syllable-assembler could not express. It could
produce `Sketmark Waste` — a noise with an English word bolted on, where the
stem was as likely to mean "greenwood" as anything — and it could produce `Naar`
twice in four draws. Now the stem has to earn the generic term, the etymology
falls out of the construction for free, and the worldbook can print it.

Every feature is named deterministically from the world seed plus its own
identity, so a name never moves between runs of the same world, and a feature
takes its language from whichever hearth is nearest — which means a river
crossing a frontier can be named twice, exactly as real border rivers are.
"""

import hashlib
import json
import contextlib
import contextvars
import re
import unicodedata
from typing import Any, Dict, Optional

import numpy as np

from .sound_changes import write as _write_change
from .tongue_sounds import describe as _describe_sounds, rule_lines as _sound_rule_lines


#: A hearth's feature id: a cradle (``C``), or a secondary centre (``s``) or
#: town (``t``) that seats a tongue of its own (NameForge below).
_HEARTH_ID = re.compile(r"^[Cst](\d+)$")


def resolve_hearth_display_names(named, tongue_meta, name_registry=None):
    """Resolve tongue hearth references without exposing internal hearth IDs.

    Current worlds store stable feature IDs and a display-name snapshot in
    separate fields. Older worlds stored IDs directly in ``hearths``. The
    saved registry is authoritative when present because its canonical value
    includes author-selected and locked names; the current city dictionary is
    the next-best source, followed by the stored display snapshot.

    Unknown legacy IDs receive a neutral reader-facing fallback while the
    original ID remains untouched in structured metadata for provenance.
    """
    named = named if isinstance(named, dict) else {}
    tongue_meta = tongue_meta if isinstance(tongue_meta, dict) else {}

    city_names = {
        str(key): str(value)
        for key, value in (named.get("cities") or {}).items()
        if value
    }
    registry_names = {}
    if isinstance(name_registry, dict):
        for record in name_registry.get("records") or []:
            if not isinstance(record, dict) or record.get("type") != "cities":
                continue
            feature_id = str(record.get("feature_id") or "")
            canonical = str(record.get("canonical") or "").strip()
            if feature_id and canonical and not _HEARTH_ID.fullmatch(canonical):
                registry_names[feature_id] = canonical

    def _items(value):
        if value is None:
            return []
        if isinstance(value, (list, tuple)):
            return list(value)
        return [value]

    ids = _items(tongue_meta.get("hearth_ids"))
    stored_names = _items(tongue_meta.get("hearth_names"))
    legacy = _items(tongue_meta.get("hearths"))
    refs = ids or legacy
    if not refs:
        refs = stored_names

    resolved = []
    for index, reference in enumerate(refs):
        ref = str(reference or "").strip()
        match = _HEARTH_ID.fullmatch(ref)
        if match:
            stored = (str(stored_names[index]).strip()
                      if index < len(stored_names) and stored_names[index]
                      else "")
            if _HEARTH_ID.fullmatch(stored):
                stored = ""
            display = (registry_names.get(ref) or city_names.get(ref) or stored
                       or f"Hearth {int(match.group(1))}")
        else:
            display = ref
        if display and display not in resolved:
            resolved.append(display)
    return resolved


def _stable_hash(obj) -> int:
    """
    A cross-process deterministic hash. Python's builtin hash() salts strings
    per interpreter run, which would rename the whole world on every launch;
    this one hashes the same value to the same int forever.
    """
    payload = json.dumps(obj, sort_keys=True, default=str).encode("utf-8")
    return int.from_bytes(hashlib.sha256(payload).digest()[:8], "big")


# ---------------------------------------------------------------------------
# Deterministic picking
# ---------------------------------------------------------------------------
# Everything random in this module goes through these three, and every one of
# them takes the generator explicitly. Nothing reads a global source of
# randomness, because the world has to rebuild byte-identically in a fresh
# process.


def _pick(rng, seq):
    seq = list(seq)
    if not seq:
        return None
    return seq[int(rng.integers(0, len(seq)))]


def _chance(rng, p):
    return bool(p) and float(rng.random()) < float(p)


def _pick_weighted(rng, items, weight):
    """Weighted choice with a floor, so a zero-weight item is unlikely, not impossible."""
    items = list(items)
    if not items:
        return None
    w = [max(0.15, float(weight(it))) for it in items]
    # Whole-number weights (most banks' are) add up exactly in any order, so
    # the plain sum is NumPy's pairwise one; anything else takes NumPy's.
    if len(w) < 2 ** 20 and all(wi.is_integer() and wi < 2.0 ** 32 for wi in w):
        total = float(sum(w))
    else:
        total = float(np.array(w).sum())
    if total <= 0:
        return items[0]
    r = float(rng.random()) * total
    acc = 0.0
    for it, wi in zip(items, w):
        acc += wi
        if r <= acc:
            return it
    return items[-1]


# A bank longer than this (a tongue holding an author's imported dictionary)
# picks by bisection (Language._take_large); a built-in bank is a few hundred.
_LARGE_BANK = 200


# ---------------------------------------------------------------------------
# Morphemes
# ---------------------------------------------------------------------------
# A lexicon line is `form|gloss|tags`. Keeping it as text rather than as nested
# dicts is deliberate: these files are edited by a person adding words, and a
# dictionary should read like a dictionary.


def _parse_lex(block):
    out = []
    for line in block.strip().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        form = parts[0]
        gloss = parts[1] if len(parts) > 1 else ""
        tags = [t.strip() for t in (parts[2] if len(parts) > 2 else "").split(",")]
        out.append({"form": form, "meaning": gloss,
                    "tags": tuple(t for t in tags if t)})
    return out


# ---------------------------------------------------------------------------
# Semantics
# ---------------------------------------------------------------------------
# The tag vocabulary. Every morpheme in every family draws from this list and
# nothing else, which is what lets a Skaldic root and a Kemetic root compete for
# the same slot on the same terms.
#
#   land water sky sun night dark ice white fire stone sand dry depths
#   plant air sacred void death blood war craft trade power time
#
# PRIMARY is what a kind is *about*; a name has to touch it or it is redrawn.
# BROAD is the wider field the name may also draw on, used to weight the pick
# and as the fallback when a family has nothing primary to offer.

#: A range whose summit stands this high has its summit named (name_world).
PEAK_NAME_FLOOR_M = 1500.0

PRIMARY_DOMAINS = {
    "world":     ["land", "sky", "time"],
    "continent": ["land", "sky"],
    "range":     ["stone", "sky"],
    "river":     ["water"],
    "sea":       ["water"],
    # A gulf's primary domain is water and only water. Admitting `land` here let
    # a bay be named "place of the desert" on the strength of its land root,
    # which is the exact failure the type-fit gate exists to stop.
    "gulf":      ["water"],
    "bay":       ["water"],
    "strait":    ["water"],
    "forest":    ["plant"],
    "desert":    ["sand", "dry", "sun"],
    "lake":      ["water"],
    "bog":       ["water", "plant"],
    "marsh":     ["water", "plant"],
    "swamp":     ["water", "plant"],
    "realm":     ["power"],
    "city":      ["land", "craft", "trade"],
    "person":    ["blood", "power", "sacred"],
}

BROAD_DOMAINS = {
    "world":     ["land", "sky", "time", "sacred", "power"],
    "continent": ["land", "sky", "power", "time"],
    "range":     ["stone", "sky", "ice", "land"],
    "river":     ["water", "land", "plant"],
    "sea":       ["water", "sky", "void", "air"],
    "gulf":      ["water", "land", "air"],
    "bay":       ["water", "land", "trade"],
    "strait":    ["water", "land", "war"],
    "forest":    ["plant", "dark", "sacred", "land"],
    "desert":    ["sand", "sun", "dry", "land", "fire"],
    "lake":      ["water", "sacred", "ice"],
    "bog":       ["water", "plant", "dark", "land", "time"],
    "marsh":     ["water", "plant", "land", "air"],
    "swamp":     ["water", "plant", "dark", "land"],
    "realm":     ["power", "land", "war", "blood"],
    "city":      ["land", "craft", "trade", "water"],
    "person":    ["blood", "power", "sacred", "war"],
}

# Glosses that already say what the feature is. `Duin` means "running water",
# so "The Duin River" is a stutter and "The Duin" is what a map would print.
# This is the check that stops the generic term being decoration.
KIND_NOUNS = {
    "river":     ("river", "water", "stream", "current", "flow", "brook"),
    "sea":       ("sea", "ocean", "deep", "tide", "surf"),
    "gulf":      ("sea", "bay", "gulf", "inlet"),
    "bay":       ("bay", "inlet", "harbour", "harbor", "cove", "creek"),
    "strait":    ("strait", "channel", "narrows", "passage"),
    "lake":      ("lake", "mere", "pool", "spring", "water"),
    "forest":    ("forest", "wood", "woods", "grove", "timber", "greenwood"),
    "desert":    ("desert", "sand", "sands", "waste", "wastes", "dune", "dunes"),
    "bog":       ("bog", "mire", "moss", "moor", "fen", "peat", "flow"),
    "marsh":     ("marsh", "marshes", "fen", "fens", "reed", "reeds", "levels"),
    "swamp":     ("swamp", "bayou", "mire", "drowned wood"),
    "range":     ("mountain", "mount", "peak", "height", "ridge", "summit"),
    "city":      ("city", "town", "village", "home", "house", "hall",
                  "settlement", "stead", "market"),
    "realm":     ("realm", "kingdom", "empire", "rule", "reign", "dominion"),
    "continent": ("land", "country", "continent", "world"),
}

#: Words that name water by the coast around it, which an open ocean has
#: none of: kept out of an ocean's name whatever the tongue's sea words.
COAST_SHAPED_SEA_WORDS = frozenset(("Gulf", "Bay", "Straits", "Strait", "Sound",
                                    "Passage", "Narrows", "Harbour", "Roads", "Neck"))

#: What a wetland region is called when a language family has no word of its
#: own for it. English wetland vocabulary is regional and specific, and each
#: word here names the kind it is listed under: a "moss" and a "flow" are
#: northern English and Scottish raised and blanket bog (Chat Moss, the Flow
#: Country), "levels" and "fens" are drained marsh (the Somerset Levels, the
#: Fens), a bayou is a slow swamp channel.
WETLAND_GENERICS = {
    "bog": ["Moss", "Mire", "Flow", "Bog", "Moor"],
    "marsh": ["Marshes", "Fens", "Levels", "Reeds"],
    "swamp": ["Swamp", "Bayou", "Sunken Wood", "Drownwood"],
}

# Some translated roots name a generic by describing its physical meaning
# rather than using its modern English category word. These phrases are kept
# narrow on purpose: ``morning dew`` is watery but is not itself a river,
# while a ``drowned valley`` is literally the landform behind a gulf or bay.
TRANSLATED_GENERIC_CONCEPTS = {
    "drowned valley": ("gulf", "bay", "sea"),
    "deep inlet": ("gulf", "bay"),
    "hidden water road": ("river", "strait"),
    "river province": ("river",),
    "bare mountain": ("range",),
    "mountain hold": ("range",),
    "date grove": ("forest",),
    "strangling wood": ("forest",),
}

_ARTICLE_RE = re.compile(r"^(the|a|an|of the|of|from|to|that which is|that which)\s+", re.I)


def _overlap(tags, domains):
    d = set(domains or ())
    return sum(1 for t in (tags or ()) if t in d)


def _preferred_pool(bank, kind):
    """
    Narrow a morpheme bank to what the kind is actually about, widening only
    when the family has nothing on point. Doing this before the weighted pick
    rather than only inside it is what makes a glacier reliably icy: weighting
    alone still lets the long tail through often enough to notice.
    """
    primary = PRIMARY_DOMAINS.get(kind, ())
    tagged = [m for m in bank if _overlap(m["tags"], primary)]
    if tagged:
        return tagged
    broad = BROAD_DOMAINS.get(kind, ())
    related = [m for m in bank if _overlap(m["tags"], broad)]
    return related or list(bank)


def _has_type_fit(parts, kind, strict=True):
    """
    At least one morpheme has to mean something the kind is about.

    `strict` asks for the primary domain, which is what most candidates are
    judged on. It has to be relaxable, because a family can simply lack the
    words: khorash has no morpheme meaning anything green, so a khorash forest
    judged strictly would fail every draw and fall back to whatever came out
    first — which is how `Cthenedhurumbralmor` reached the map.
    """
    primary = PRIMARY_DOMAINS.get(kind, ())
    broad = BROAD_DOMAINS.get(kind, ())
    if primary and any(_overlap(p["tags"], primary) for p in parts):
        return True
    if strict and primary:
        return False
    return any(_overlap(p["tags"], broad) for p in parts)


def _first_sense(gloss):
    """`beautiful, complete` -> `beautiful`. A name uses one sense, not all of them."""
    chunks = [c.strip() for c in re.split(r"[;/]", str(gloss)) if c.strip()]
    if not chunks:
        return ""
    bits = [b.strip() for b in chunks[0].split(",") if b.strip()]
    return bits[0] if bits else chunks[0]


def _strip_grammar(sense):
    s = _ARTICLE_RE.sub("", str(sense).lower())
    s = re.sub(r"\s+(itself|own)$", "", s)
    return re.sub(r"\s+", " ", s).strip()


#: A short adjective list for reading a gloss. It mirrors the Lexicon's
#: describing words (world/lexicon.py) without importing that module here.
_DESCRIBING = frozenset("""
old new great high low little small big long short broad narrow wide deep shallow
fair bright dark black white red green blue grey gray golden silver holy sacred wild
cold hot warm dry wet still quiet loud first last royal noble true good bad hidden
lost far near upper lower beautiful strong proud free blessed cursed dead living
eastern western northern southern east west north south green-gold pale swift slow
""".split())
_DESCRIBING_ENDINGS = ("ern", "ful", "ous", "less", "ed", "ing", "en")
#: Nouns that happen to end in a describing suffix; they must not turn an
#: ordinary head into an adjective ("peace-offering", "dwelling").
_NOUN_LIKE = frozenset("""
peace-offering offering dwelling building meeting morning evening wedding clothing landing crossing
spring thing king ring wing string ending beginning blessing warning gathering greeting saying being
painting carving writing reading binding setting evening-tide
maiden garden raven queen token oven wren linen
""".split())


def kept_noun(generated_meaning, meaning) -> bool:
    """Whether a root the author re-glossed in the Lexicon is still a noun.

    A root the generator built as a noun ("lord of the march") keeps that
    reading when its new meaning only looks like a describing word by its
    ending ("warden", "heaven", "linden"): otherwise "Rhunehir" went from
    "lord of the march of the sunrise" to "warden sunrise". A real describing
    word ("high") is read as one."""
    before, after = _sense_of({"meaning": generated_meaning}), _sense_of({"meaning": meaning})
    if not before or not after or before == after:
        return False
    was_noun = not _is_verb(generated_meaning, before) and not _is_adjective(before)
    return was_noun and _is_adjective(after) and after not in _DESCRIBING


def _sense_of(part):
    """The readable sense of one root, without an article or a leading
    relation word ("of the sky" -> "sky")."""
    sense = _strip_grammar(_first_sense(part.get("meaning") if isinstance(part, dict) else part))
    sense = re.sub(r"^(of|from|to)\s+(the\s+)?", "", sense).strip()
    return sense


def _is_adjective(sense):
    """Whether a sense describes something rather than naming it."""
    if not sense:
        return False
    if sense in _DESCRIBING:
        return True
    if sense in _NOUN_LIKE:
        return False
    words = sense.split()
    # A phrase is a noun phrase ("holy mere", "excavated hall"); its first
    # word may describe the noun, but the phrase itself is not an adjective.
    return len(words) == 1 and words[0].endswith(_DESCRIBING_ENDINGS)


def _is_verb(raw, sense):
    """Tell a verb root from a noun phrase. The generator's verb roots are
    glossed as "that which dreams wetly", "rises" or "to dream"; the old
    "head of the modifier" order turned those into nonsense."""
    low = str(raw or "").strip().lower()
    if low.startswith(("that which ", "to ")):
        return True
    words = sense.split()
    if len(words) > 1 and words[-1].endswith("ly") and " that " not in f" {sense} ":
        return True
    # A bare word ending in -s is far more often a plural noun ("sands",
    # "reeds") than a verb; leave it to the noun reading.
    return False


def _split_head(sense):
    """A noun phrase as (modifier, head): "holy mere" -> ("holy", "mere")."""
    words = sense.split()
    if len(words) > 1 and _is_adjective(words[0]) and not words[1].startswith(("of", "the")):
        return words[0], " ".join(words[1:])
    return "", sense


def _legacy_compose_gloss(parts):
    """The old composition, kept for recognising meanings saved by it.
    Names used this text for their doubled-generic check; see
    :func:`_name_gloss` below."""
    senses = [_sense_of(p) for p in parts]
    senses = [s for s in senses if s and s != "the"]
    if not senses:
        return "the unnamed"
    if len(senses) == 1:
        return senses[0]
    head, mod = senses[-1], senses[0]
    if head == mod:
        return head
    if head.endswith(" of"):
        return f"{head} the {mod}"
    return f"{head} of the {mod}"


def _name_gloss(parts):
    """The gloss naming uses to decide whether a generic would repeat the
    stem ("Lake Lake"). It must stay the old reading: the nicer display
    wording below must never move a generated name."""
    return _legacy_compose_gloss(parts)


def _join_nouns(senses):
    if not senses:
        return ""
    if len(senses) == 1:
        return senses[0]
    return " and ".join(senses)


def _base_gloss(senses):
    """Compose noun and adjective roots; verbs are left to the caller."""
    if not senses:
        return ""
    nouns = [i for i, (sense, kind) in enumerate(senses) if kind == "noun"]
    adjectives = [sense for sense, kind in senses if kind == "adjective"]
    if not nouns:
        return " ".join(adjectives)
    head_index = nouns[-1]
    head_modifier, head = _split_head(senses[head_index][0])
    head_adjectives = ([head_modifier] if head_modifier else [])
    prefixes = adjectives + head_adjectives
    modifiers = [re.sub(r"\s+of$", "", sense) for i, (sense, kind) in enumerate(senses)
                 if i != head_index and kind == "noun"]
    phrase = " ".join([p for p in prefixes if p] + [head])
    if not modifiers:
        return phrase
    # A relation head already supplies its "of": "way of the life".
    if head.endswith(" of"):
        return f"{phrase} the {_join_nouns(modifiers)}"
    return f"{phrase} of the {_join_nouns(modifiers)}"


def _compose_gloss(parts):
    """Read a compound name as natural English.

    The last noun is the head. Describing words go before it ("cold lake");
    another noun becomes its place ("home of the broken interval"); a verb
    becomes a relative place clause ("home where something dreams wetly"),
    so every root is heard and no meaning says "dreams wetly of".
    """
    senses = [_sense_of(p) for p in parts]
    sensed = [(sense, (p.get("as") if isinstance(p, dict) and p.get("as") in ("noun", "adjective", "verb")
                       else "verb" if _is_verb(p.get("meaning") if isinstance(p, dict) else p, sense)
                       else "adjective" if _is_adjective(sense) else "noun"))
              for p, sense in zip(parts, senses) if sense and sense != "the"]
    if not sensed:
        return "the unnamed"
    if len(sensed) == 1:
        sense, kind = sensed[0]
        if kind == "verb":
            return f"where something {sense}"
        return sense
    verbs = [sense for sense, kind in sensed if kind == "verb"]
    nonverbs = [(sense, kind) for sense, kind in sensed if kind != "verb"]
    base = _base_gloss(nonverbs)
    if not verbs:
        return base
    clause = " and ".join(verbs)
    if base and any(kind == "noun" for sense, kind in nonverbs):
        return f"{base} where something {clause}"
    # Only describing words beside the verb: read it as a place where they do
    # the thing ("where the almost-named dreams wetly").
    adjectives = [sense for sense, kind in sensed if kind == "adjective"]
    subject = ("the " + " ".join(adjectives)) if adjectives else "something"
    return f"where {subject} {clause}"


def _meaning_concepts(value):
    """Return feature concepts named by an English translation.

    Morpheme forms are invented or borrowed, so comparing their spelling with
    an English map generic cannot catch semantic doubling. Their stored gloss
    is the translation. Normalising both that translation and display terms to
    concepts catches ``drowned water + Black Water`` and ``mere + Lake`` just
    as reliably as the literal ``river + River`` case.
    """
    normalised = " ".join(re.findall(r"[a-z]+", str(value).lower()))
    words = set(normalised.split())
    concepts = {feature_kind for feature_kind, nouns in KIND_NOUNS.items()
                if words & set(nouns)}
    for phrase, feature_kinds in TRANSLATED_GENERIC_CONCEPTS.items():
        if phrase in normalised:
            concepts.update(feature_kinds)
    return concepts


def _generic_doubles_translation(gloss, generic, kind):
    stem_concepts = _meaning_concepts(gloss)
    generic_concepts = _meaning_concepts(generic)
    # A family generic comes from the feature-kind bank even when its poetic
    # English label ("Race", "Vein", "Maw") is not in the noun lexicon.
    generic_concepts.add(kind)
    return kind in stem_concepts and kind in generic_concepts


# ---------------------------------------------------------------------------
# Phonotactics
# ---------------------------------------------------------------------------

_VOWELS = set("aeiouy'")
_CONS = "bcdfghjklmnpqrstvwxz"
_BANNED = {
    "stay", "laa", "yian", "the", "and", "sea", "run", "hold", "mark",
    "vale", "ford", "gate", "pass", "city", "town", "land", "wood",
    "mere", "holt", "burg", "wick", "home", "hall", "star", "moon",
}


#: Letters a tongue may be written with instead of a digraph or a doubled
#: vowel (its sound changes can write sh as š, aa as ā). Read as the plain
#: spelling wherever a name is split or compared, so Šora is said like Shora
#: and looks like Shora to the look-alike check.
MARKED_LETTERS = {"š": "sh", "ž": "zh", "č": "ch", "þ": "th", "ð": "dh", "ŋ": "ng",
                  "ā": "aa", "ē": "ee", "ī": "ii", "ō": "oo", "ū": "uu"}
_PLAIN = str.maketrans(MARKED_LETTERS)


def _letters(w):
    s = _unaccent(w).lower().translate(_PLAIN)
    if s.startswith("al-") or s.startswith("el-"):
        s = s[3:]
    return "".join(ch for ch in s if ch.isalpha())


def _coda(s):
    m = re.search(rf"[{_CONS}]+$", s, re.I)
    return m.group(0) if m else ""


def _onset(s):
    m = re.match(rf"^[{_CONS}]+", s, re.I)
    return m.group(0) if m else ""


def _ends_vowel(s):
    return bool(re.search(r"[aeiouy]$", s, re.I))


def _starts_vowel(s):
    return bool(re.match(r"^[aeiouy]", s, re.I))


# Real and famous-invented places the lexicons can assemble by accident.
#
# This risk went *up* when the families stopped being phoneme bags: the
# morphemes are now drawn from real language stock, so `stan` + `ford` is
# Stanford and `kawa` + `saki` is Kawasaki. A real capital — or Tolkien's — in
# an invented world breaks the fiction on sight. This is not a gazetteer and is
# not meant to be: it is the short list of names recognisable enough that a
# reader would stop at them, drawn from the words these six families actually
# hold. It is deliberately a review list, not a universal blacklist: the same
# spelling may be intentional or coincidental in an author's setting, so the
# generated name remains available and the Naming Studio asks for a decision.
_REAL_PLACES = frozenset("""
beijing nanjing shanghai tianjin chongqing chengdu wuhan xian shenzhen harbin
qingdao kunming lhasa hunan hubei henan hebei shandong shanxi sichuan yunnan
taipei tokyo kyoto osaka nagoya sendai sapporo seoul busan hanoi saigon
kawasaki yamato yokohama kagoshima hiroshima nagasaki kanazawa matsuyama
okayama toyama shirakawa ishikawa yamagata morioka kumamoto fujiyama fujisan
baghdad basra mosul riyadh medina mecca jeddah aden amman damascus aleppo
beirut cairo alexandria khartoum rabat fez tunis tripoli algiers tehran shiraz
isfahan kabul kandahar lahore karachi delhi mumbai chennai kolkata dhaka
samarkand bukhara khiva nishapur merv memphis karnak luxor abydos giza aswan
waziristan baluchistan hindustan turkestan kurdistan dagestan rajasthan
nubia kemet sinai faiyum saqqara amarna tanis bubastis dahshur
bergen oslo trondheim stavanger uppsala malmo gothenburg helsinki turku
reykjavik copenhagen aarhus hamburg bremen lubeck danzig riga tallinn
london dublin bristol norwich york durham lincoln exeter cardiff belfast
stanford burnham oxford cambridge winchester nottingham birmingham sheffield
manchester liverpool newcastle edinburgh glasgow aberdeen dundee hastings
paris lyon marseille bordeaux toulouse rouen nantes calais rennes
madrid barcelona valencia seville granada toledo lisbon porto braga
rome milan naples turin venice florence genoa palermo verona siena
athens sparta corinth thebes delphi rhodes crete cyprus malta
hawaii honolulu maui kauai oahu samoa tonga fiji rotorua waikato molokai
auckland wellington otago taranaki rangitoto aotearoa tahiti moorea whanganui
tongariro ruapehu rarotonga savaii upolu hawaiki motutapu waiheke
vienna prague krakow warsaw budapest belgrade sofia bucharest kiev odessa
moscow kazan samara omsk tomsk irkutsk vladivostok novgorod
moria erebor gondor mordor rivendell lothlorien khazaddum valinor numenor
anduin mithrandir celebrant gondolin nargothrond doriath beleriand imladris
minastirith edoras rohan isengard orthanc osgiliath belegost nogrod angband
utumno rlyeh yuggoth kadath arkham innsmouth dunwich
""".split())


def _famous_name_warnings(stem, parts=()):
    """Author-review warnings for recognisable assembled names or roots."""
    matches = []
    stem_key = _letters(stem)
    if stem_key in _REAL_PLACES:
        matches.append(stem_key)
    for part in parts or ():
        root = _letters(part.get("form", ""))
        if root in _REAL_PLACES and root not in matches:
            matches.append(root)
    if not matches:
        return []
    return [{
        "code": "famous_root_match",
        "severity": "review",
        "matches": matches,
        "message": ("This invented form matches a famous real or fictional "
                    "place. Keep it only after author review."),
        "resolution": "author_action_required",
    }]


def _tidy(w):
    """Squeeze the artefacts of concatenation: triples, vowel pileups, doubled marks."""
    out = []
    for ch in w:
        if len(out) >= 2 and ch == out[-1] == out[-2]:
            continue
        out.append(ch)
    w = "".join(out)
    res, run = [], 0
    for ch in w:
        if ch in _VOWELS and ch != "'":
            run += 1
            if run > 3:
                continue
        else:
            run = 0
        res.append(ch)
    w = "".join(res)
    for bad, good in (("''", "'"), ("qq", "q"), ("hh", "h"), ("jj", "j"), ("--", "-")):
        w = w.replace(bad, good)
    return w.strip("'-")


def _glue(rng, forms, spec):
    """
    Join morphemes the way the family joins them.

    Concatenation alone gives `Khazdhurdum` and `Aeaqiaa`. Every family declares
    how it resolves the seam: how long a consonant cluster it tolerates, which
    vowel it drops when two meet, whether it inserts a linking vowel instead,
    and whether it ever reaches for an apostrophe.
    """
    apos_budget = 1 if _chance(rng, spec.get("apostrophe", 0.0)) else 0
    forms = [f for f in forms if f]
    if not forms:
        return ""
    out = forms[0]
    joiners = [j for j in spec.get("joiners", ("", "")) if j != "'"]
    max_cluster = int(spec.get("max_cluster", 2))
    open_syllable = bool(spec.get("open_syllable"))
    fill = list(spec.get("fill_vowels", ("a", "e", "i")))

    for raw in forms[1:]:
        piece = str(raw).strip("'-")
        if not piece:
            continue
        # `mor` + `mor` is not a name, it is a stutter.
        if out.lower().endswith(piece.lower()):
            continue
        if spec.get("sounds"):
            # A tongue spelled in the author's own sounds joins whole
            # syllables to whole syllables; a linking vowel or an elided
            # letter would put a sound in the name that is not theirs.
            out += piece
            continue
        if apos_budget > 0 and (spec.get("apostrophe", 0.0) >= 0.3 or _chance(rng, 0.85)):
            out += ("" if out.endswith("'") else "'") + piece
            apos_budget -= 1
            continue
        joiner = _pick(rng, joiners) if joiners else ""
        if joiner == "-":
            out += "-" + piece
            continue
        if _ends_vowel(out) and _starts_vowel(piece):
            if re.search(r"q[aeiouy]$", out, re.I):
                out += piece
            elif len(piece) <= 5 and len(out) >= 4:
                out = out[:-1] + piece      # elide the first of the two vowels
            elif len(piece) > 1:
                out += piece[1:]
            else:
                out += piece
            continue
        # A linking vowel is for a seam that is genuinely hard to say: a coda
        # running straight into an onset. Testing the combined length alone
        # counted a bare onset as a cluster, so `yama` + `kumo` came out
        # `Yamaakumo` — a vowel inserted between a vowel and a consonant, which
        # is the one place it can never help.
        coda, onset = _coda(out), _onset(piece)
        if coda and onset and (open_syllable or len(coda + onset) >= max_cluster):
            out += _pick(rng, fill)
        out += piece
    return out


def _cluster_score(letters, spec):
    """How many consonant runs are longer than this family is willing to say."""
    hard = int(spec.get("hard_cluster", 4))
    return sum(1 for m in re.findall(rf"[{_CONS}]{{3,}}", letters, re.I) if len(m) >= hard)


def _core_of(name):
    """The name without the English scaffolding a place name gets wrapped in."""
    s = re.sub(r"^(the|of the|of)\s+", "", str(name), flags=re.I)
    return s.strip()


def collision_signature(value):
    """Return the exact, consonant-spine, and opening keys used by the forge.

    Culture names and demonyms use this public form of the place-name policy so
    a derived name cannot escape the same reader-confusion checks merely
    because it is written to prose instead of a map.
    """
    letters = _letters(_core_of(value))
    return letters, re.sub(r"[aeiouy]", "", letters)[:4], letters[:5]


def _is_ugly(name, spec):
    """
    The gate between the lexicon and the map.

    Legal morphemes still concatenate into things no reader will attempt twice.
    Each test here corresponds to a shape that actually came out of this
    generator and had to be thrown away.
    """
    core = _core_of(name)
    letters = _letters(core)
    if not (int(spec.get("min_len", 5)) <= len(letters) <= int(spec.get("max_len", 12))):
        return True
    if spec.get("sounds"):
        # The author's letters and syllable shapes already decide what can
        # be said; the vowel and cluster tests below are English ones and
        # would throw away the very clusters the author asked for.
        # Where two roots meet, their consonants may still pile up past
        # what the tongue's own clusters allow (z + str).
        from .tongue_sounds import word_ok
        return bool(re.search(r"(.)\1\1", core, re.I) or core.count("-") > 1
                    or re.search(r"(.{3,})\1", letters) or letters in _BANNED
                    or not word_ok(_unaccent(core), spec["sounds"]))
    if re.search(r"[aeiouy]{4,}", letters):
        return True
    if re.search(r"(.)\1\1", core, re.I):
        return True
    allow_apos = spec.get("apostrophe", 0.0) > 0.2
    if core.count("'") > (1 if allow_apos else 0):
        return True
    if re.match(r"^['\-]", core) or re.search(r"['\-]$", core):
        return True
    # One hyphen is a bound article or a linked compound; two is a filing code.
    if core.count("-") > 1:
        return True
    if _cluster_score(letters, spec):
        return True
    if len(re.findall(r"[aeiouy]", letters)) < 2:
        return True
    # A repeated three-letter run reads as a typo even when both halves are real
    # morphemes: `Vorvorath`, `Ranarana`.
    if re.search(r"(.{3,})\1", letters):
        return True
    if letters in _BANNED:
        return True
    return False


def _title(raw):
    """
    Capitalise across spaces, hyphens and apostrophes, then put the Arabic-style
    article back in lower case — `al-Qanat`, not `Al-Qanat`, which is how the
    world already prints it.
    """
    parts = re.split(r"([\s\-']+)", str(raw))
    out = "".join(p if re.fullmatch(r"[\s\-']+", p or "") or not p
                  else p[0].upper() + p[1:] for p in parts)
    return re.sub(r"^(Al|El)-", lambda m: m.group(1).lower() + "-", out)


# ---------------------------------------------------------------------------
# Pronunciation
# ---------------------------------------------------------------------------
# A gazetteer entry that cannot be read aloud is half an entry. The syllabifier
# is crude by linguistics standards and exactly good enough for a reader who
# wants to know where the stress falls.

_DIGRAPHS = ("th", "kh", "gh", "zh", "sh", "ch", "ph", "ng", "qu", "dh", "rh", "wh")

_READABLE = {
    "aa": "ah", "ae": "ay", "ai": "y", "ao": "ow", "au": "ow", "ea": "ee",
    "ee": "ee", "ei": "ay", "eu": "yoo", "ia": "ya", "ie": "ee", "io": "yo",
    "oa": "oh", "oe": "oh", "oi": "oy", "oo": "oo", "ou": "oo", "ua": "wa",
    "ue": "weh", "ui": "wee",
    "th": "th", "kh": "kh", "gh": "gh", "zh": "zh", "sh": "sh", "ch": "ch",
    "ph": "f", "ng": "ng", "qu": "kw", "dh": "dh", "rh": "r", "wh": "f",
}

_IPA = [
    ("aa", "ɑː"), ("ae", "aɪ"), ("ai", "aɪ"), ("ao", "aʊ"), ("au", "aʊ"),
    ("ea", "iː"), ("ee", "iː"), ("ei", "eɪ"), ("eu", "ju"), ("ia", "iə"),
    ("ie", "iː"), ("io", "io"), ("oa", "oʊ"), ("oe", "oʊ"), ("oi", "ɔɪ"),
    ("oo", "uː"), ("ou", "uː"), ("ua", "uə"), ("ue", "ue"), ("ui", "ui"),
    ("th", "θ"), ("kh", "x"), ("gh", "ɣ"), ("zh", "ʒ"), ("sh", "ʃ"),
    ("ch", "tʃ"), ("ph", "f"), ("ng", "ŋ"), ("qu", "kw"), ("dh", "ð"),
    ("rh", "r"), ("wh", "f"), ("oy", "ɔɪ"), ("ay", "eɪ"), ("q", "ʔ"), ("x", "ks"), ("c", "k"), ("j", "j"),
    ("a", "ɑ"), ("e", "ɛ"), ("i", "ɪ"), ("o", "ɔ"), ("u", "ʊ"), ("y", "i"),
    ("š", "ʃ"), ("ž", "ʒ"), ("č", "tʃ"), ("þ", "θ"), ("ð", "ð"), ("ŋ", "ŋ"),
    ("ā", "ɑː"), ("ē", "eː"), ("ī", "iː"), ("ō", "oː"), ("ū", "uː"),
]


def _unaccent(text):
    """The text without the acute accents a tongue writes its stress with.

    Only the acute is taken off, so the author's own lettered vowels (an
    ``ö``, an ``ā``) keep their marks. Plain ASCII, which every name not
    written with stress marks is, comes back as it went in.
    """
    text = str(text)
    if text.isascii():
        return text
    decomposed = unicodedata.normalize("NFD", text).replace("\u0301", "")
    return unicodedata.normalize("NFC", decomposed)


def _is_vowel_char(ch, prev, nxt=""):
    if ch in "aeiou":
        return True
    if ch == "y":
        # A y leading into a vowel is the glide of yes: Ya-ma, Ryu, Mi-ya.
        if nxt and nxt in "aeiou":
            return False
        return not prev or prev not in "aeiou"
    return False


# Consonant pairs a mouth can start a syllable with, so `li-brith` beats
# `lib-rith`. Without this the split falls where the letters happen to sit
# rather than where the syllable does.
_ONSETS = frozenset("""
br bl cl cr dr fl fr gl gr kl kr pl pr sc sk sl sm sn sp st sw tr tw
thr str spr shr chr phl phr wr
""".split())

# ...and the one digraph that cannot: `ng` is a single sound no syllable starts
# with, so it belongs to the coda even between two vowels. Without this,
# `Thingewald` syllabifies as `thi-nge-wald`.
_NO_ONSET = frozenset(("ng",))


def _syllables(name):
    """
    Split a name into syllables, roughly.

    Two rules carry it: a single consonant between vowels belongs to the
    following syllable (the maximal-onset principle), and a vowel on its own is
    a syllable. Requiring a syllable to be two letters before it could close —
    which is what this did first — glued the consonant onto the wrong side and
    turned `Ikakohatu` into `ik-ak-oh-at-u`.
    """
    out = []
    for part in re.split(r"[\s\-]+", str(name)):
        if not part:
            continue
        for chunk in [c for c in part.split("'") if c]:
            s = re.sub(r"[^a-z]", "", _unaccent(chunk).lower().translate(_PLAIN))
            toks, i = [], 0
            while i < len(s):
                two = s[i:i + 2]
                if two in _DIGRAPHS:
                    toks.append((two, "c"))
                    i += 2
                    continue
                toks.append((s[i], "v" if _is_vowel_char(s[i], s[i - 1] if i else "",
                                                     s[i + 1:i + 2]) else "c"))
                i += 1
            cur, had_v, diph = "", False, False
            for i, (raw, kind) in enumerate(toks):
                if kind == "v":
                    # Two vowels are one nucleus only if they spell a diphthong
                    # this world actually uses; a third always starts over.
                    if had_v and not (not diph and (cur[-1:] + raw) in _READABLE):
                        out.append(cur)
                        cur, had_v, diph = "", False, False
                    elif had_v:
                        diph = True
                    cur += raw
                    had_v = True
                elif had_v and raw not in _NO_ONSET:
                    nxt = toks[i + 1] if i + 1 < len(toks) else None
                    nxt2 = toks[i + 2] if i + 2 < len(toks) else None
                    if nxt and nxt[1] == "v":
                        out.append(cur)                    # V . C V
                        cur, had_v, diph = raw, False, False
                    elif (nxt and nxt2 and nxt2[1] == "v"
                          and (raw + nxt[0]) in _ONSETS):
                        out.append(cur)                    # V . C C V
                        cur, had_v, diph = raw, False, False
                    else:
                        cur += raw                         # V C . C V
                else:
                    cur += raw
            if cur:
                out.append(cur)
    return out or [str(name).lower()]


def _map_chunk(s, table):
    out, i = "", 0
    s = s.lower()
    while i < len(s):
        two = s[i:i + 2]
        if two in table:
            out += table[two]
            i += 2
        elif s[i] in table:
            out += table[s[i]]
            i += 1
        else:
            out += s[i]
            i += 1
    return out


# _IPA lists every two-letter spelling before every one-letter one, so its
# first match at a position is the two-letter spelling there if there is one,
# else the letter's own. Looking both up is the same reading without walking
# the whole list at every letter.
_IPA_TWO = {k: v for k, v in _IPA if len(k) == 2}
_IPA_ONE = {k: v for k, v in _IPA if len(k) == 1}
assert len(_IPA_TWO) + len(_IPA_ONE) == len(_IPA)
assert max(i for i, (k, _v) in enumerate(_IPA) if len(k) == 2) < min(
    i for i, (k, _v) in enumerate(_IPA) if len(k) == 1)


def _to_ipa(syl):
    s, out, i = syl.lower(), "", 0
    while i < len(s):
        two = _IPA_TWO.get(s[i:i + 2]) if i + 1 < len(s) else None
        if two is not None:
            out += two
            i += 2
            continue
        ch = s[i]
        if ch == "y" and s[i + 1:i + 2] in tuple("aeiou"):
            out += "j"
        elif ch == s[i - 1:i] and ch not in "aeiouy" and out:
            pass                    # a doubled letter is one sound: Brokk
        else:
            out += _IPA_ONE.get(ch, ch)
        i += 1
    return out


#: Where a tongue puts a word's stress. The first five count from one end of
#: the word; ``weight`` is Latin's rule and ``free`` is a stress each word
#: keeps as its own, the way English has REcord and reCORD.
STRESS_RULES = ("initial", "second", "penultimate", "antepenultimate", "final",
                "weight", "free")


def _heavy(syllable):
    """A heavy syllable has a long vowel or diphthong, or ends in a consonant."""
    s = _unaccent(syllable).lower()
    if not s:
        return False
    return s[-1] not in "aeiouy" or bool(re.search(r"[aeiouy]{2}", s))


def stress_index(syllables, stress="penultimate"):
    """Which of a word's syllables carries the stress.

    A word too short for its rule takes the stress as far towards the rule as
    it reaches: the third syllable from the end of a two-syllable word is the
    first. Anything unknown is the second-to-last, as it always was.
    """
    n = len(syllables)
    if n <= 1:
        return 0
    if stress == "initial":
        return 0
    if stress == "second":
        return 1
    if stress == "final":
        return n - 1
    if stress == "antepenultimate":
        return max(0, n - 3)
    if stress == "weight":
        return n - 2 if n == 2 or _heavy(syllables[-2]) else n - 3
    if stress == "free":
        # Seeded by the word, so one word is always said the same way.
        return _stable_hash(("stress", "".join(syllables).lower())) % n
    return n - 2


_ACUTE = {"a": "á", "e": "é", "i": "í", "o": "ó", "u": "ú", "y": "ý"}


def mark_stress(word, stress="penultimate", syllables=None, vowels=None):
    """The word with an acute accent on the vowel of its stressed syllable.

    ``syllables`` is the word already split, as for :func:`pronounce`, and
    ``vowels`` the letters that can carry the mark when a tongue's own
    letters say which they are. A word of one syllable, or one whose stressed
    vowel is not a plain a, e, i, o, u or y, comes back unmarked.
    """
    word = _unaccent(word)
    syls = list(syllables) if syllables else _syllables(word)
    if len(syls) < 2:
        return word
    idx = stress_index(syls, stress)
    start = sum(len(part) for part in syls[:idx])
    end = start + len(syls[idx])
    flat = "".join(syls)
    chars = list(word)
    at = 0
    for i, ch in enumerate(chars):
        if at >= len(flat):
            break
        low = ch.lower()
        if low != flat[at]:
            continue            # a space, hyphen or apostrophe
        if start <= at < end and low in _ACUTE and (
                low in vowels if vowels is not None
                else _is_vowel_char(low, flat[at - 1] if at else "")):
            # An i or u before another vowel is a glide, and the mark goes
            # on the vowel it leads into: Viána, not Víana.
            nxt = i + 1
            if (low in "iu" and at + 1 < end and nxt < len(chars)
                    and chars[nxt].lower() == flat[at + 1]
                    and flat[at + 1] in _ACUTE and flat[at + 1] not in ("y", low)):
                i, ch, low = nxt, chars[nxt], flat[at + 1]
            chars[i] = _ACUTE[low].upper() if ch.isupper() else _ACUTE[low]
            return "".join(chars)
        at += 1
    return word


def pronounce(name, stress="penultimate", syllables=None):
    """Readable stress plus IPA. The stressed syllable is upper-cased.

    ``syllables`` is the name already split, for a tongue whose own letters
    say where its syllables fall (world/tongue_sounds.split_syllables).
    """
    syls = list(syllables) if syllables else _syllables(name)
    idx = stress_index(syls, stress)
    readable = "-".join((_map_chunk(s, _READABLE).upper() if i == idx
                         else _map_chunk(s, _READABLE).lower())
                        for i, s in enumerate(syls))
    ipa = ".".join(("ˈ" if i == idx else "") + _to_ipa(s) for i, s in enumerate(syls))
    return readable, f"/{ipa}/"


# Regular sound shifts, applied to get the shape a neighbouring people would
# reach for. This is how exonyms actually happen: not a different word, the same
# word worn down by a mouth that has no /x/ in it.
_SOUND_SHIFTS = (
    (r"kh", "k"), (r"gh", "g"), (r"zh", "z"), (r"dh", "d"), (r"q(?!u)", "k"),
    (r"ae", "ay"), (r"x([aeiou])", r"z\1"), (r"ph", "f"), (r"([aeiou])\1", r"\1"),
)


def exonym(name):
    """
    What the neighbours call it, after their mouths have had it a while.

    Only the sound shifts: `Vaelaear` becomes `Vaylayar`, `Khazdum` becomes
    `Kazdum`. A long name is not also shortened, because shortening it removes
    the head — the part that carries the meaning — and `Sandviknes` worn down
    to `Sandvikn` is not an exonym, it is a truncated string. A name a
    neighbour can already say comes back unchanged, and the callers that print
    this suppress it when it does.
    """
    s = re.sub(r"['’]", "", _core_of(_unaccent(name)))
    for pat, rep in _SOUND_SHIFTS:
        s = re.sub(pat, rep, s, flags=re.I)
    return _title(_tidy(s))


# ---------------------------------------------------------------------------
# Language families
# ---------------------------------------------------------------------------
# Six dictionaries and six mouths. `prefixes` lead, `suffixes` close, `stems`
# do either; `patterns` say which shapes the family builds; `generic` is the
# English word a map prints beside the name, per feature kind.
#
# The lexicons are drawn from the tongues in the Onomasticon, mapped onto this
# world's existing six families so a saved world keeps its geography of sound:
# vahlen stays northern, aeloria stays liquid, qadir stays arid, shen stays
# eastern, khorash stays old and harsh. Motu has no counterpart there and is
# written here.

FAMILIES = {
    "vahlen": {            # northern, consonant-heavy, hard endings
        "blurb": "Northern. Compound roots, hard weather, kennings hammered flat.",
        "stress": "initial",
        "apostrophe": 0.0,
        "joiners": ("", ""),
        "max_cluster": 3,
        "hard_cluster": 4,
        "fill_vowels": ("a", "e", "o"),
        "min_len": 5,
        "max_len": 13,
        "patterns": (("prefix", "stem"), ("stem", "stem"), ("stem", "suffix"),
                     ("prefix", "suffix"), ("prefix", "stem", "suffix")),
        "prefixes": _parse_lex("""
isk|ice-born|ice,white
varg|wolf|war,blood,dark
hrafn|raven|death,sky,sacred
jarn|iron|craft,war,stone
skjold|shield|war
stein|stone|stone,land
fjall|mountain|stone,sky,land
hav|the open sea|water
eldr|fire|fire
storm|tempest|air,sky,water
run|secret mark|sacred,craft
knarr|trading hull|water,trade,craft
ulf|wolf-kin|war,blood
bjorn|bear|war,land
orm|wyrm|void,water,war
gull|gold|craft,sun
ask|ash-tree|plant,sacred
natt|night|night,dark
frost|rime|ice,air
aethel|noble blood|power,blood
beor|bright warrior|war,sun
burn|stream|water
holt|wood|plant
north|the cold quarter|ice,land
gar|spear|war
here|the host|war,power
sandr|drift-sand|sand,dry
skir|the bright waste|dry,sun,land
"""),
        "stems": _parse_lex("""
heimr|home-world|land
gardr|enclosure|land,war
fjordr|deep inlet|water,land
vetr|winter|ice,time
blod|blood|blood,war
bein|bone|death,stone
skald|the reciter|sacred,air
thing|the assembly|power,land
jarl|chieftain|power,war
norn|fate-weaver|sacred,time,void
hild|battle|war
sig|victory|war,power
fimbul|the mighty one|power,ice,time
thrym|uproar|war,stone,air
ljos|light|sun,sacred
skugg|shadow|dark
brim|surf|water
jokul|glacier|ice,land,stone
wic|trading place|trade,land
ford|the crossing|water,land
burg|fortified town|war,stone
wald|forest power|plant,power
frith|peace-pact|sacred,power
mearh|the horse|land,war
eofor|boar|war,land
sumar|high summer|sun,plant
thurs|the thirsting giant|dry,void,war
brenn|the burnt ground|fire,dry,land
sandvik|the sand-reach|sand,dry,water
"""),
        "suffixes": _parse_lex("""
heim|world, home|land
gard|yard, hold|land,war
fjord|the drowned valley|water
vik|bay, creek|water,land
dal|dale|land
fell|bare mountain|stone,land
lund|sacred grove|plant,sacred
stad|stead, place|land
rik|realm|power,land
nes|nose of land|land,water
borg|fortified place|war,stone
holt|wood|plant
oy|island|land,water
ham|home|land
mere|mere|water
wold|high open ground|land,plant
sand|the sands|sand,dry
scaer|the bare shelf|dry,stone,land
"""),
        "generic": {
            "range": ["Spine", "Teeth", "Wall", "Horns", "Rime", "Bulwark"],
            "river": ["Water", "Race", "Run", "Flood"],
            "sea": ["Sea", "Deep", "Reach", "Sound"],
            "gulf": ["Bight", "Firth", "Bay"],
            "bay": ["Cove", "Wick", "Haven"],
            "strait": ["Sound", "Narrows", "Gate"],
            "forest": ["Wood", "Weald", "Holt"],
            "desert": ["Waste", "Barrens", "Scour"],
            "lake": ["Mere", "Water", "Tarn"],
            "realm": ["March", "Reach", "Hold", "Dominion"],
        },
    },
    "aeloria": {           # liquid, open, many vowels
        "blurb": "Liquid and open. Long vowels, soft codas, a court cadence.",
        "stress": "penultimate",
        "apostrophe": 0.0,
        "joiners": ("", ""),
        "max_cluster": 2,
        "hard_cluster": 4,
        "fill_vowels": ("a", "e", "i"),
        "min_len": 5,
        "max_len": 12,
        "patterns": (("prefix", "stem"), ("prefix", "stem", "suffix"),
                     ("stem", "stem"), ("stem", "suffix"), ("prefix", "suffix")),
        "prefixes": _parse_lex("""
ael|starlight|sky,sacred,sun
vael|veil of mist|sky,water,air
lir|sung tone|sacred,air
sela|still water|water,sacred
thel|morning dew|water,plant
iaen|dusk-gold|sky,sun,time
orel|old root|plant,land
vyn|west-wind|air,sky
sael|grace|sacred
nara|kept memory|sacred,time
elen|radiance|sky,sun
calen|greenwood|plant,land
ithil|moon-silver|sky,night,ice
fael|leaf-fall|plant,time
cael|heaven-vault|sky,sacred
sil|silver sheen|craft,sky,ice
lor|dreaming|sacred,night
gwen|blessed white|sacred,ice,white
mith|pale grey|sky,ice
thal|the crossing|water,land
yen|long age|time
nim|white purity|ice,sacred,white
rhun|sunrise|sun,land
galad|gleam-tree|plant,sun,sacred
arn|high-throned|power,sacred
parth|bare sunlit ground|dry,sand,land
"""),
        "stems": _parse_lex("""
anor|the sun|sun,sky,sacred
loth|blossom|plant,sacred
van|a winding way|land,water
oren|living tree|plant,land
thil|beaded dew|water,plant
dolen|the hidden place|dark,sacred,land
duin|running water|water
eryn|deep forest|plant,land,dark
aear|open sea|water,sky
lass|a single leaf|plant
tath|willow-shade|plant,water
menel|the firmament|sky,sacred
celeb|worked silver|craft,ice
gland|a holy mere|water,sacred
rhos|whispered spray|water,air
nell|a bell of water|water,sacred
brith|pebbled shore|land,water,stone
gwael|the soaring|air,sky
harad|the warm south|sun,sand,land
forod|the cold north|ice,air,land
peleth|the waning|time,death
cuil|breath of life|sacred,plant
talan|a high flet|plant,land
siril|bright rivulet|water,sun
lhun|blue deep|water,sky
niphred|pale frost-flower|ice,plant,white
amroth|the high climb|land,plant,sky
aran|the king|power,blood
hir|lord of the march|power,war
lith|ash and grit|sand,dry,death
"""),
        "suffixes": _parse_lex("""
an|land, country|land
iel|daughter|blood,sacred
ion|descendant|blood,land
ath|host|power
en|place|land
as|realm|land
ond|stone|stone
uil|ever-flowing|water,time
eth|name-spell|sacred
ar|high noble|power,sacred
il|star-mark|sky,sacred
wen|maiden|sacred
las|leaf-realm|plant
dor|dwelling|land
rim|great host|power,war
lyn|mere|water
iath|fenced realm|land,power
aur|the sunlit ground|sun,dry
"""),
        "generic": {
            "range": ["Crown", "Spires", "Heights", "Silverpeaks"],
            "river": ["Flow", "Silver", "Course", "Rill"],
            "sea": ["Sea", "Waters", "Bay", "Gulf"],
            "gulf": ["Gulf", "Bay", "Embrace"],
            "bay": ["Bay", "Shallows", "Anchorage"],
            "strait": ["Strait", "Channel", "Narrows"],
            "forest": ["Wood", "Grove", "Greenwood"],
            "desert": ["Wastes", "Dust", "Emptiness"],
            "lake": ["Mirror", "Lake", "Pool"],
            "realm": ["Realm", "Court", "Domain", "Principality"],
        },
    },
    "qadir": {             # arid south, emphatic consonants, article prefix
        "blurb": "Arid and courtly. Emphatic consonants, an article that binds, "
                 "river-throne formality.",
        "stress": "final",
        "apostrophe": 0.0,
        # The linking hyphen is the family's signature (`al-Qanat`, `Per-Maat`)
        # and stops being a signature the moment a third of every name has one.
        "joiners": ("", "", "", "-"),
        "max_cluster": 2,
        "hard_cluster": 4,
        "fill_vowels": ("a", "i", "u"),
        "min_len": 5,
        "max_len": 13,
        "article": ("al-", "el-"),
        "article_chance": 0.26,
        "patterns": (("prefix", "stem"), ("prefix", "stem", "suffix"),
                     ("stem", "suffix"), ("prefix", "suffix"), ("stem", "stem")),
        "prefixes": _parse_lex("""
dar|house of|land,sacred
shah|king|power
nur|light|sun,sacred
zar|gold|craft,sun
qasr|palace-fort|stone,power
bab|gate|land,war
ras|headland|land,water
jann|garden, paradise|plant,sacred
sahra|desert|sand,dry,land
kavir|salt-waste|sand,dry
magh|the west|land,sun
neb|lord|power
amun|the hidden|sacred,dark
per|house of|land,sacred
ankh|life|sacred,blood
djet|eternity|time,sacred
nub|gold|craft,sun
khem|black land|land,dark
tah|earth|land,stone
sett|the storm-other|air,war,void
men|established|power,stone
mer|beloved|sacred,blood
haj|the crossing-road|land,sacred,trade
sam|the high sky|sky,air
bustan|walled orchard|plant,land,water
"""),
        "stems": _parse_lex("""
qafila|the long file|trade,land
wahat|water-island|water,land,plant
amir|commander|power,war
wazir|the counsellor|power,craft
jinn|smokeless fire|fire,void,sacred
sirok|the burning wind|air,sand,fire
mihrab|prayer-niche|sacred,stone
suq|covered market|trade
qanat|hidden water-road|water,craft
attar|flower-oil|plant,craft
lazur|blue stone|craft,sky
murr|funeral gum|death,sacred,craft
magus|star-reader|sacred,sky
hotep|peace-offering|sacred
nefer|the completed thing|sacred,craft
maat|rightness|sacred,power
duat|the night-road|death,night,void
akhet|horizon of stone|stone,sacred,sky
tekhen|sun-needle|stone,sun,sacred
shesep|the asker|stone,sacred,void
sepat|river-province|land,water
seshen|that which rises|plant,water,sacred
rimal|the moving sand|sand,dry
bahr|the great water|water
nakhla|the date-grove|plant,water,land
sidr|the thorn-tree|plant,dry
"""),
        "suffixes": _parse_lex("""
abad|settled place|land
istan|the land of|land,power
shahr|city|land,power
iyya|the way of|sacred,power
un|plural host|power
id|of the line|blood
dar|house|land
iyah|feminine realm|land,blood
ahr|river|water
ur|the great one|power
akhet|horizon|sky,sun,land
ka|soul|sacred
ra|the sun's aspect|sun,sacred
is|of the place|land
"""),
        "generic": {
            "range": ["Ridge", "Fangs", "Anvil", "Ramparts"],
            "river": ["Vein", "Water", "Life"],
            "sea": ["Sea", "Gulf", "Straits"],
            "gulf": ["Gulf", "Bay", "Basin"],
            "bay": ["Bay", "Harbour", "Roads"],
            "strait": ["Strait", "Neck", "Passage"],
            "forest": ["Thicket", "Shade", "Oasis Wood"],
            "desert": ["Sands", "Empty Quarter", "Furnace", "Wastes"],
            "lake": ["Basin", "Water", "Pan"],
            "realm": ["Caliphate", "Sultanate", "Emirate", "Dominion"],
        },
    },
    "shen": {              # eastern, simple open syllables
        "blurb": "Eastern. Open syllables, seal-like compounds, court diction.",
        "stress": "initial",
        "apostrophe": 0.0,
        "joiners": ("", ""),
        "max_cluster": 1,
        "hard_cluster": 3,
        "open_syllable": True,
        "fill_vowels": ("a", "o", "u", "i"),
        "min_len": 5,
        "max_len": 12,
        "patterns": (("prefix", "stem"), ("stem", "suffix"),
                     ("prefix", "suffix"), ("stem", "stem"),
                     ("prefix", "stem", "suffix")),
        "prefixes": _parse_lex("""
ama|heaven|sky,sacred
kami|spirit|sacred
yama|mountain|stone,land,sky
kawa|river|water
sora|sky|sky,air
hana|flower|plant,sacred
kaze|wind|air
tsuki|moon|night,sky,ice
nami|wave|water
mori|forest|plant,land
take|bamboo, warrior|plant,war
shiro|castle, white|stone,war,white
kuro|the black|dark
yuki|snow|ice,white
umi|sea|water
ishi|stone|stone
akai|red-dawn|sun,fire
suna|sand|sand,dry
kare|the withered thing|dry,plant
dai|the great one|power
hi|sun, day|sun,time
"""),
        "stems": _parse_lex("""
miya|shrine-house|sacred,land
tono|lord|power
bushi|those who serve|war,blood
torii|gate between|sacred,land
oni|the other face|void,war,dark
ryu|dragon|sky,water,power
kitsu|fox-change|sacred,night
hotaru|firefly|night,fire,plant
kagura|god-dance|sacred,air
michi|the road|land,sacred
taisho|great general|war,power
nushi|name-holder|power,land
sato|village|land
hanae|brief blossom|plant,time
tsukimi|moon-viewing|night,sacred
kumo|cloud|sky,air,water
tanbo|the flooded field|plant,water,land
kura|the storehouse|trade,craft
hideri|the long drought|dry,sun,death
sabaku|the sand country|sand,dry,land
mikado|the honoured gate|power,sacred
"""),
        "suffixes": _parse_lex("""
gawa|river|water
yama|mount|stone,land
jima|island|land,water
hara|plain|land
misaki|cape|land,water
mori|grove|plant
shima|island|land,water
dera|temple|sacred
bashi|bridge|land,water,craft
numa|marsh|water,plant
oka|low hill|land
machi|the town|land,trade
koku|the country|land,power
no|the open plain|land,dry
"""),
        "generic": {
            "range": ["Mountains", "Cloudwall", "Nine Peaks"],
            "river": ["River", "Long Water", "Jade Water"],
            "sea": ["Sea", "Eastern Waters", "Gulf"],
            "gulf": ["Gulf", "Bay", "Bowl"],
            "bay": ["Bay", "Inlet", "Landing"],
            "strait": ["Strait", "Throat", "Passage"],
            "forest": ["Forest", "Bamboo Sea", "Green Vault"],
            "desert": ["Desert", "Dry Sea", "Stone Waste"],
            "lake": ["Lake", "Still Water"],
            "realm": ["Empire", "Kingdom", "Province", "Domain"],
        },
    },
    "motu": {              # island south, open syllables, doubled vowels
        "blurb": "Island south. Every syllable open, the sea as the first noun.",
        "stress": "penultimate",
        "apostrophe": 0.0,
        "joiners": ("", ""),
        "max_cluster": 1,
        "hard_cluster": 3,
        "open_syllable": True,
        "fill_vowels": ("a", "e", "i", "o", "u"),
        "min_len": 5,
        "max_len": 13,
        "patterns": (("prefix", "stem"), ("stem", "suffix"),
                     ("prefix", "suffix"), ("stem", "stem"),
                     ("prefix", "stem", "suffix")),
        "prefixes": _parse_lex("""
moana|deep ocean|water
rangi|sky|sky,sacred
maunga|mountain|stone,land
awa|channel|water,land
mata|face, eye|sacred,land
tapu|forbidden, holy|sacred,void
ika|fish|water,plant
hau|wind|air
ao|the daylight world|sun,sky
po|the long night|night,dark,void
kai|food, eating|plant,trade
wai|fresh water|water
one|sand|sand,land
toa|warrior, ironwood|war,plant
whenua|the land that bore us|land,blood
uru|the entering-in|land,water
ra|the sun|sun,sacred
kohu|dry mist|dry,air
"""),
        "stems": _parse_lex("""
motu|severed island|land,water
tangata|the people|blood
waka|the hull|water,craft,trade
marae|the meeting ground|sacred,land
atua|the elder powers|sacred,void
mana|inherited weight|power,sacred
puna|the spring|water,sacred
uira|lightning|sky,fire
kupe|the first navigator|water,time,sacred
tohunga|keeper of rites|sacred,craft
manu|bird|sky,air
rakau|standing timber|plant
korero|the spoken record|sacred,time
ahi|fire-keeping|fire
tai|the tide|water,time
kohatu|black stone|stone,dark
karanga|the calling-in|sacred,air
ngaro|the lost thing|void,death,time
pakihi|the sun-baked flat|dry,sand,land
werawera|the standing heat|fire,sun,dry
rangatira|the chief line|power,blood
"""),
        "suffixes": _parse_lex("""
nui|the great one|power
roa|the long reach|land,time
iti|the lesser place|land
tapu|the set-apart ground|sacred
moana|of the ocean|water
rangi|of the sky|sky
vai|of the water|water
one|of the sand|sand,land
uta|the inland side|land
tai|the seaward side|water
ariki|of the high line|power,blood
ora|the living thing|sacred,plant
kura|of the red rank|power,sacred
para|of the dry flat|dry,sand,land
"""),
        "generic": {
            "range": ["Backbone", "Smoking Hills", "High Places"],
            "river": ["Water", "Running Water"],
            "sea": ["Ocean", "Great Water", "Passage"],
            "gulf": ["Great Bay", "Lagoon", "Basin"],
            "bay": ["Bay", "Lagoon", "Shelter"],
            "strait": ["Passage", "Narrows", "Channel"],
            "forest": ["Forest", "Deep Green"],
            "desert": ["Burnt Land", "Dry Country"],
            "lake": ["Still Water", "Lake"],
            "realm": ["Isles", "Confederacy", "Reach"],
        },
    },
    "khorash": {           # old, harsh, for ancient and ruined things
        "blurb": "The old tongue. Delvings, void-words, and names older than "
                 "whoever lives near them now.",
        "stress": "final",
        "apostrophe": 0.24,
        "joiners": ("'", "", ""),
        "max_cluster": 4,
        "hard_cluster": 5,
        "fill_vowels": ("u", "a", "o"),
        "min_len": 5,
        "max_len": 14,
        "patterns": (("prefix", "stem"), ("stem", "suffix"), ("stem", "stem"),
                     ("prefix", "suffix"), ("prefix", "stem", "suffix")),
        "prefixes": _parse_lex("""
khaz|stone-born|stone,land
dhur|the deep|depths,dark,stone
thrak|forge-fire|fire,craft,war
baraz|red-gold|craft,sun
grim|helm-visor|war,stone
uld|ancient hall|land,power,time
kolg|coal-heart|fire,dark
mohr|dark ore|dark,stone
skar|jagged edge|stone,war
dul|a delve|depths,stone
narag|black fire|fire,dark
zhar|molten flow|fire,craft,water
xal|the uncounted|void,time
zoth|black milk|void,water,dark
qel|the angle|void,stone
ghul|hungering echo|death,void
uln|below-time|time,depths,void
vor|the turning|void,time
nigh|the almost-named|void,dark
ix|the shard|stone,void
isaz|the rime-cut|ice,white,stone
sekh|the sun-scoured ground|dry,sun,death
vaur|the root-choked ground|plant,dark,land
agh|the drowning|water,death,void
"""),
        "stems": _parse_lex("""
karak|a mountain-hold|stone,land,power
gund|underground|depths,land
skarn|waste-rock|stone,dry
ashurn|ash-drift|sand,dry,fire
nud|hollow|depths
felak|hewer|craft,war
aznul|bitter water|water,dark
zigil|spike of ore|stone,craft
azoth|the primal solvent|void,craft,sacred
nghar|throat of the world|depths,void,air
vhor|spiral hunger|void,death
cthene|the non-colour|void,dark
sotha|the later silence|time,void,death
thol|a pit that thinks|depths,void,stone
phlage|the cold burning|fire,ice,void
umbral|the bodiless shade|dark,void
rixen|broken interval|time,void
nyxil|lidless dark|night,void,sky
vulth|ash of angels|death,sacred,sky
shathur|cloud-peak|sky,stone
brokk|smith-secret|craft,fire
gorth|the strangling wood|plant,dark,void
morgh|black bough|plant,dark
skell|bare thorn|plant,war,dry
nkai|the low wet city|depths,water,void
ulhu|that which dreams wetly|water,void,night
uzbad|lord of the delve|power,blood
thror|the burgeoning line|power,blood,time
"""),
        "suffixes": _parse_lex("""
dum|excavated hall|depths,land
bar|home|land
ul|the deep|depths
rond|vault|stone,land
thul|echo|depths,air
kaz|hewn stone|stone,craft
nun|the under-place|depths
ruk|the broken thing|war,stone
oth|the ending|void,time
azh|the stain|void,blood
aeth|breath inverted|air,void
urzh|the buried vowel|depths,void
qar|of the angle|void,stone
goth|the darkening|dark,void
mor|the blackness|dark,death
gath|the wall-work|war,stone
zad|throne of|power
dun|the dead flat|dry,land,sand
drun|standing timber|plant
lun|drowned water|water,dark
"""),
        "generic": {
            "range": ["Fangs", "Black Teeth", "Broken Wall"],
            "river": ["Black Water", "Scar", "Vein"],
            "sea": ["Drowned Sea", "Black Water"],
            "gulf": ["Maw", "Gulf", "Sink"],
            "bay": ["Bight", "Hollow", "Bay"],
            "strait": ["Gullet", "Narrows", "Rift"],
            "forest": ["Tanglewood", "Old Wood"],
            "desert": ["Ash Waste", "Cinders", "Dead Lands"],
            "lake": ["Sunken Water", "Black Mere"],
            "realm": ["Dominion", "Shadow", "Old Kingdom"],
        },
    },
}

# Preserve the historical implicit pool and its RNG order. New inspirations
# are offered in the catalogue but are opt-in for generated worlds.
LEGACY_FAMILY_ORDER = tuple(FAMILIES)
from .naming_styles import STYLES as _NAMING_STYLES
for _key, _raw_spec in _NAMING_STYLES.items():
    FAMILIES[_key] = {**_raw_spec, **{
        bank: [{**row, "meaning_scope": "invented"} for row in _parse_lex(_raw_spec[bank])]
        for bank in ("prefixes", "stems", "suffixes")}}
FAMILY_ORDER = list(FAMILIES)

# Tongues an author defined for one world are installed for the duration of
# that world's work -- a build, a re-simulation, a rename -- and never leak
# into the module tables another world reads at the same time.
_INSTALLED_TONGUES = contextvars.ContextVar("atlas_installed_tongues", default=None)
# The author's lexicon for the same world (world/lexicon.py): each family it
# touches, with its roots respelled, re-glossed, locked or added. Installed
# with the tongues, so every reader of ``family_specs()`` -- a build, a name
# asked for by meaning, a registry's alternatives -- speaks the author's words.
_LEXICON_SPECS = contextvars.ContextVar("atlas_lexicon_specs", default=None)


def installed_specs():
    return dict(_INSTALLED_TONGUES.get() or {})


def family_specs():
    """Every selectable built-in family, plus this world's authored tongues."""
    merged = dict(FAMILIES)
    merged.update(installed_specs())
    merged.update(_LEXICON_SPECS.get() or {})
    return merged


def family_order():
    return list(FAMILIES) + list(installed_specs())


def default_family_order():
    """Legacy six and authored tongues; new built-ins require explicit intent."""
    return list(LEGACY_FAMILY_ORDER) + list(installed_specs())


def install_tongues(specs):
    """Install compiled tongue specs; returns a token for ``uninstall_tongues``.

    Specs read from a world folder (world/tongues.specs_from_world_dir) carry
    that world's lexicon as ``specs.lexicon``, and it is installed with them.
    """
    tongues = _INSTALLED_TONGUES.set(dict(specs or {}))
    lexicon = getattr(specs, "lexicon", None)
    overlaid = None
    if lexicon:
        from .lexicon import overlay_specs
        base = dict(FAMILIES)
        base.update(specs or {})
        overlaid = overlay_specs(base, lexicon)
    return tongues, _LEXICON_SPECS.set(overlaid)


def uninstall_tongues(token):
    tongues, lexicon = token
    _LEXICON_SPECS.reset(lexicon)
    _INSTALLED_TONGUES.reset(tongues)


@contextlib.contextmanager
def installed_tongues(specs):
    token = install_tongues(specs)
    try:
        yield
    finally:
        uninstall_tongues(token)


_FAMILY_LABELS = {
    "vahlen": "Vahlen", "aeloria": "Aeloria", "qadir": "Qadir",
    "shen": "Shen", "motu": "Motu", "khorash": "Khorash",
}


def family_label(key):
    spec = family_specs().get(key) or {}
    return spec.get("label") or _FAMILY_LABELS.get(key, str(key).title())


def family_catalog():
    """Stable author-facing language-family choices, tongues included."""
    specs = family_specs()
    return [{"id": key, "label": family_label(key),
             "description": specs[key]["blurb"],
             **({"optional": True, "meaning_scope": "invented", "sound_description": specs[key]["sound_description"]}
                if specs[key].get("meaning_scope") == "invented" else {}),
             "custom": key not in FAMILIES}
            for key in family_order()]

# How many places one root may head before the world starts sounding like a
# generator. Two is too tight for a tongue naming two hundred features out of a
# fifty-word dictionary; four stops reading as a language.
_HEAD_CAP = 3

# Hearths on one shore nearer each other than this are one language region
# and speak kindred tongues; further apart, or across open sea, each region
# grows a family of its own while the World Brief's range allows. About the
# width of Europe: neighbours sound related, a continent away does not.
REGION_KM = 4200.0


class Language:
    """
    One family, instantiated as a particular speech community.

    Two hearths of the same stock each take a subset of the family's dictionary
    and may hold a few loanwords from a neighbour, so they are audibly related
    without being the same language — which is the thing the old engine could
    not do, because copying a family wholesale made neighbours identical.
    """

    def __init__(self, key, seed, loan_from=None):
        self.key = key
        #: All a draft reads of its language, beside the installed tongues
        #: (:class:`DraftMemo`): its dictionary is drawn here and never again.
        # A language seeded by a sequence (a Deep Time history's past names,
        # world/geologic_history_eras.py ``_past_name``) keeps the whole of it.
        seed_key = (tuple(int(part) for part in seed) if isinstance(seed, (list, tuple))
                    else int(seed))
        self.identity = (str(key), seed_key, None if loan_from is None else str(loan_from))
        specs = family_specs()
        self.spec = spec = specs[key]
        self.loan_from = loan_from if loan_from in specs and loan_from != key else None
        rng = np.random.default_rng(seed)

        def take(pool, keep):
            # The author's added roots are not in the draw, so adding one
            # leaves every other word of a dialect where it was; they and the
            # roots the author locked are in every dialect of the tongue.
            drawn = [m for m in pool if not m.get("added")]
            n = max(6, int(round(len(drawn) * keep)))
            n = min(n, len(drawn))
            idx = rng.choice(len(drawn), size=n, replace=False)
            chosen = {int(i) for i in idx}
            chosen |= {i for i, m in enumerate(drawn) if m.get("locked")}
            return ([drawn[i] for i in sorted(chosen)]
                    + [m for m in pool if m.get("added")])

        self.prefixes = take(spec["prefixes"], 0.78)
        self.stems = take(spec["stems"], 0.78)
        self.suffixes = take(spec["suffixes"], 0.80)

        # Loanwords. A frontier people borrows the words for things the
        # neighbours had first, which is why a small, fixed share is right and a
        # blend of equals is not.
        if self.loan_from:
            other = family_specs()[self.loan_from]
            for bank, key_ in ((self.prefixes, "prefixes"),
                               (self.stems, "stems"),
                               (self.suffixes, "suffixes")):
                pool = [m for m in other[key_] if not m.get("added")]
                n = max(1, len(pool) // 6)
                idx = rng.choice(len(pool), size=min(n, len(pool)), replace=False)
                borrowed = [pool[i] for i in sorted(idx)]
                if spec.get("sounds"):
                    # A tongue with its own sounds says a borrowed word in
                    # them, as real languages do: the loan keeps its meaning
                    # and gets a spelling of its own, apart from the native
                    # word for the same thing.
                    from .tongue_sounds import respell
                    borrowed = respell(borrowed, spec["sounds"], f"{key}<{self.loan_from}",
                                       key_, {})
                bank.extend(borrowed)

        self.generic = spec["generic"]
        self.stress = spec.get("stress", "penultimate")
        # A tongue that writes its stress puts an acute on the stressed vowel
        # of every name it gives (world/tongues.py "accent").
        self.accent = bool(spec.get("accent"))
        self._prepared_banks = {}
        self._large_tiers = {}

    # -- sound ---------------------------------------------------------

    def syllables(self, stem):
        """The stem's syllables, by the tongue's own letters when it has them."""
        if self.spec.get("say"):
            from .shipped_tongues import reading
            reader = reading(self.spec)
            if reader:
                return reader[1](stem) or [str(stem).lower()]
        sounds = self.spec.get("sounds")
        if sounds:
            from .tongue_sounds import split_syllables
            parts = []
            if self.accent:
                stem = _unaccent(stem)
            for chunk in re.split(r"[\s\-']+", str(stem)):
                parts.extend(split_syllables(chunk, sounds))
            return parts or [str(stem).lower()]
        return _syllables(stem)

    def say(self, stem):
        if self.spec.get("say"):
            # A shipped tongue says its words its own way (world/shipped_tongues.py).
            from .shipped_tongues import reading
            reader = reading(self.spec)
            if reader:
                return reader[0](stem)
        if self.spec.get("sounds"):
            return pronounce(stem, self.stress, syllables=self.syllables(stem))
        return pronounce(stem, self.stress)

    def mark(self, stem):
        """The stem as this tongue writes it: with its stress marked, if it
        marks stress, and exactly as it is if not."""
        if not self.accent:
            return stem
        sounds = self.spec.get("sounds")
        if sounds:
            vowels = {ch for unit in sounds.get("vowels") or [] for ch in unit}
            return mark_stress(stem, self.stress, self.syllables(stem), vowels)
        return mark_stress(stem, self.stress)

    # -- assembly ------------------------------------------------------

    def _bank(self, slot):
        return {"prefix": self.prefixes, "suffix": self.suffixes}.get(slot, self.stems)

    def _take(self, rng, slot, kind, used, narrow):
        key = (slot, kind)
        if key not in self._prepared_banks:
            primary, broad = PRIMARY_DOMAINS.get(kind, ()), BROAD_DOMAINS.get(kind, ())
            self._prepared_banks[key] = [
                (m, m['form'].lower(), bool(_overlap(m['tags'], primary)),
                 1 + _overlap(m['tags'], broad) * 6) for m in self._bank(slot)]
        prepared = self._prepared_banks[key]
        if len(prepared) > _LARGE_BANK:
            chosen = self._take_large(rng, key, prepared, used, narrow)
            if chosen:
                used.add(chosen["form"].lower())
            return chosen
        bank = [row for row in prepared if row[1] not in used]
        if not bank:
            bank = prepared
        pool = ([row for row in bank if row[2]] or [row for row in bank if row[3] > 1]
                or bank) if narrow else bank
        picked = _pick_weighted(rng, pool, lambda row: row[3])
        chosen = picked[0] if picked else None
        if chosen:
            used.add(chosen["form"].lower())
        return chosen

    def _take_large(self, rng, key, prepared, used, narrow):
        """The pick :meth:`_take` makes, for a bank thousands of roots long
        (an author's imported dictionary): the same root for the same draw,
        found by bisecting running weights instead of rebuilding the bank
        and scanning it for every slot of every candidate name.

        The tiers are the on-topic roots, the broadly fitting ones and the
        whole bank; a used root weighs nothing, and when every root is used
        the whole bank is back in play, exactly as in :meth:`_take`.
        """
        tiers = self._large_tiers.get(key)
        if tiers is None:
            tiers = []
            for keep in (lambda row: row[2], lambda row: row[3] > 1, lambda row: True):
                rows = [row for row in prepared if keep(row)]
                weights = np.array([max(0.15, float(row[3])) for row in rows], dtype=np.float64)
                at: Dict[str, list] = {}
                for index, row in enumerate(rows):
                    at.setdefault(row[1], []).append(index)
                tiers.append((rows, weights, np.cumsum(weights), at))
            self._large_tiers[key] = tiers
        everything = tiers[2]
        excluded = {index for form in used for index in everything[3].get(form, ())}
        if len(excluded) >= len(everything[0]):
            used = ()
        order = tiers if narrow else tiers[2:]
        for rows, weights, running, at in order:
            gone = sorted(index for form in used for index in at.get(form, ()))
            if len(gone) >= len(rows):
                continue
            # The plain sum of whole-number weights, as _pick_weighted adds them.
            total = float(running[-1]) - float(sum(weights[index] for index in gone))
            r = float(rng.random()) * total
            # The first root whose running weight, less the used roots before
            # it, reaches r; each pass can only move it later.
            lost, index = 0.0, int(np.searchsorted(running, r, side="left"))
            while True:
                now = float(sum(weights[g] for g in gone if g <= index))
                if now == lost:
                    break
                lost = now
                index = int(np.searchsorted(running, r + lost, side="left"))
            gone_set = set(gone)
            while index < len(rows) and index in gone_set:
                index += 1
            if index >= len(rows):
                index = max(i for i in range(len(rows)) if i not in gone_set)
            return rows[index][0]
        return None

    def _assemble(self, rng, kind):
        """
        One candidate: pick a shape, then fill it.

        Exactly one slot is the *anchor* and must come from the on-topic pool;
        the others draw from the whole dictionary, weighted toward the kind but
        not confined to it. Narrowing every slot was the obvious thing to do and
        the wrong one: vahlen holds four words for sun and dryness, so every
        desert it named began with the same morpheme — `Sumarwold`, `Sumarvik`,
        `Sumareljos`. One anchor guarantees the name is about the thing; the
        free slots are where the variety lives.
        """
        # Two-morpheme names are the common shape in every real toponymy; three
        # is the exception, and a name that reaches four stops being sayable.
        two = [p for p in self.spec["patterns"] if len(p) == 2]
        rest = [p for p in self.spec["patterns"] if len(p) != 2]
        pattern = _pick(rng, two) if (two and _chance(rng, 0.80)) else _pick(rng, rest or two)
        # The head of a compound is its last element, and the head is where a
        # language usually puts the word that classifies the thing — `Jokulfell`
        # is a mountain of the glacier, `Jokulostad` is a homestead of one. So
        # the anchor sits on the head most of the time, and wanders otherwise.
        anchor = (len(pattern) - 1 if _chance(rng, 0.62)
                  else int(rng.integers(0, len(pattern))))
        used, parts = set(), []
        for i, slot in enumerate(pattern):
            m = self._take(rng, slot, kind, used, narrow=(i == anchor))
            if m:
                parts.append(m)
        if len(parts) < 2:
            m = self._take(rng, "stem", kind, used, narrow=True)
            if m:
                parts.append(m)
        return parts

    def stem(self, rng, kind, tries=26):
        """
        A bare name in this language: morphemes, glued, filtered.

        Returns (display, parts). The loop is the whole quality mechanism — a
        candidate is rejected for being unsayable, for saying nothing about the
        kind, or for colliding with somewhere a reader has heard of, and the
        cost of a redraw is nothing. The type-fit test relaxes for the last
        third of the attempts so a family that lacks the vocabulary settles for
        a related word instead of for the first thing it happened to build.
        """
        sayable = None
        first = None
        for attempt in range(tries):
            parts = self._assemble(rng, kind)
            if not parts:
                continue
            # Different roots can say the same thing (ulf/varg both mean
            # wolf). A compound should add meaning rather than repeat it.
            senses = [_first_sense(p.get("meaning", "")).strip().casefold() for p in parts]
            repeated = len([sense for sense in senses if sense]) != len({sense for sense in senses if sense})
            raw = _glue(rng, [p["form"] for p in parts], self.spec)
            raw = raw.strip("'-") if self.spec.get("sounds") else _tidy(raw)
            name = _title(raw)
            if first is None:
                first = (name, parts)
            if repeated:
                continue
            if _is_ugly(name, self.spec):
                continue
            if sayable is None:
                sayable = (name, parts)
            if _has_type_fit(parts, kind, strict=attempt < tries * 2 // 3):
                return name, parts
        return sayable or first or ("Aeth", [])

    def _article(self, rng, name):
        # A bound article on a name that already carries a linking hyphen gives
        # `el-Rasuqanat-Ahr`, which reads as a catalogue number.
        arts = self.spec.get("article")
        if arts and "-" not in name and _chance(rng, self.spec.get("article_chance", 0.0)):
            return _title(_pick(rng, arts) + name)
        return name

    # -- the public shapes ---------------------------------------------

    # Landmarks a place gets named after: a crossing, a shelter, a grave. These
    # are what make a toponymy sound lived-in rather than generated -- real maps
    # are full of somebody's ford and somebody's rest, and almost every one of
    # them is a person plus a thing that happened there.
    POSSESSIVE_HEADS = {
        "city": ["Ford", "Crossing", "Rest", "Watch", "Landing", "Gate",
                 "Bridge", "Mill", "Hold", "Barrow"],
        "range": ["Seat", "Throne", "Watch", "Grave", "Anvil"],
        "river": ["Ford", "Race", "Crossing", "Bend"],
        "forest": ["Wood", "Chase", "Hunt"],
        "lake": ["Mere", "Pool", "Rest"],
        "bay": ["Anchorage", "Landing", "Refuge"],
    }

    def _possessive(self, stem):
        """`stem`'s -- the apostrophe rule real English place names use."""
        return stem + ("'" if stem.endswith("s") else "'s")

    def compose(self, rng, kind):
        """
        Everything the world knows about one name: the name, what it is built
        from, what it means, how to say it, and what the neighbours call it.
        """
        return self.record(kind, self.draft(rng, kind))

    def draft(self, rng, kind):
        """The part of :meth:`compose` that draws on ``rng``: the name, its
        stem, its roots and their gloss, as ``(name, stem, parts, gloss)``.

        A caller that may turn the name down (a repeat, one too like another)
        drafts it, and asks :meth:`record` for the rest only for the one it
        keeps: saying a name and finding its exonym took most of the time
        spent on the many drafts a world turns down.
        """
        # A summit is named from the words a range is (stone, sky).
        base_kind = "range" if kind == "peak" else kind if kind in PRIMARY_DOMAINS else "continent"
        stem, parts = self.stem(rng, base_kind)
        gloss = _compose_gloss(parts)
        # Keep the old semantic reading for the generic-double check: naming
        # must not move when the displayed meaning gets better grammar.
        name = self._decorate(rng, stem, _name_gloss(parts), kind)
        if self.accent:
            # Marked here, where every name begins, so a realm, a manor and
            # a person drafted without a record are written the same way.
            marked = self.mark(stem)
            name, stem = name.replace(stem, marked), marked
        return name, stem, parts, gloss

    def record(self, kind, draft):
        """Everything :meth:`compose` returns for a drafted name."""
        name, stem, parts, gloss = draft
        # Say the name, not the English scaffolding around it: the reader needs
        # `STAYN-borg`, not `BUL-wark-of-stayn-borg`.
        readable, ipa = self.say(stem)
        return {
            "name": name,
            # The bare name under the English scaffolding. The forge dedupes on
            # this rather than on `name`, because "Isles of Matariki" and
            # "Matariki" are two labels for the same word.
            "stem": stem,
            "kind": kind,
            "lang": self.key,
            "roots": [{"form": _title(p["form"]), "meaning": _first_sense(p["meaning"])}
                      for p in parts],
            "gloss": gloss,
            "say": readable,
            "ipa": ipa,
            "exonym": exonym(stem),
            "review_warnings": _famous_name_warnings(_unaccent(stem), parts),
            **({"meaning_scope": "invented"} if self.spec.get("meaning_scope") == "invented"
               or any(p.get("meaning_scope") == "invented" for p in parts) else {}),
        }

    def _decorate(self, rng, stem, gloss, kind):
        """Wrap the bare name in whatever scaffolding a map of this kind prints."""
        # Continents and the world itself are just a name. A generic term on a
        # landmass ("The Wastes of X") is how they started reading as labels
        # instead of places.
        if kind in ("continent", "world", "person"):
            return stem
        if kind == "city":
            stem = self._article(rng, stem)
            heads = self.POSSESSIVE_HEADS["city"]
            roll = float(rng.random())
            # A minority of settlements are named for something that happened
            # at them rather than for what the words mean. Kept a minority on
            # purpose: a map where every town is Somebody's Ford is as
            # monotonous as a map where none of them are.
            #
            # Only short names take one. Bolting a head onto a three-morpheme
            # compound produced `Fjordreviklanding` and `Thrakbrokkbarhold`:
            # the trick works because the base is a person or a small word, and
            # stops working the moment the base is already a mouthful.
            if len(_letters(stem)) <= 7:
                if roll < 0.10:
                    return f"{self._possessive(stem)} {_pick(rng, heads)}"
                # Glued into one word, an English head would put letters
                # in the name that a tongue with its own sounds never has.
                if roll < 0.17 and not self.spec.get("sounds"):
                    return _title(_tidy(stem + str(_pick(rng, heads)).lower()))
            return stem

        if kind == "peak":
            return self._summit(rng, stem, gloss)
        stem = self._article(rng, stem)
        gens = self.generic.get(kind) or WETLAND_GENERICS.get(kind)
        if kind == "sea" and gens:
            # A "sea" here is a stretch of open ocean (the ocean sites): the
            # coast-shaped words drew "The Straits of Samahr" and "The Bay of
            # Foroduil" a thousand kilometres from any shore (world sweep,
            # 2026-12-11). Enclosed waters are named by their own kind.
            gens = [gen for gen in gens if str(gen) not in COAST_SHAPED_SEA_WORDS] or ["Sea"]
        if not gens:
            return stem
        # The stem already says "running water"; it does not also need "River".
        # Compare the translated meaning of the invented stem with the
        # concept expressed by each poetic generic, not their surface text.
        if any(_generic_doubles_translation(gloss, gen, kind) for gen in gens):
            if kind == "river":
                return f"The {stem}"
            return stem

        gen = str(_pick(rng, gens))
        roll = float(rng.random())
        heads = self.POSSESSIVE_HEADS.get(kind)
        if heads and roll > 0.93 and len(_letters(stem)) <= 9:
            return f"{self._possessive(stem)} {_pick(rng, heads)}"
        if kind in ("range", "sea", "gulf", "bay", "strait", "desert", "forest", "lake",
                    "bog", "marsh", "swamp"):
            if roll < 0.38:
                return f"The {gen} of {stem}"
            if roll < 0.74:
                return f"{stem} {gen}"
            return stem
        if kind == "river":
            if roll < 0.50:
                return f"The {stem}"
            if roll < 0.86:
                return f"{stem} {gen}"
            return f"The {gen} of {stem}"
        if kind == "realm":
            return f"{gen} of {stem}" if roll < 0.5 else stem
        return stem

    #: How a summit is written: "Mount X" most often, as the world's atlases
    #: letter their peaks, then "X Peak", "X Horn" and the bare name.
    SUMMIT_PATTERNS = (("Mount {s}", 0.48), ("{s} Peak", 0.72), ("{s} Horn", 0.84))

    def _summit(self, rng, stem, gloss):
        """A peak's name: the stem in a summit's pattern, or the bare stem
        where its meaning already says mountain or peak ("Mount Stonepeak"
        is a stutter)."""
        roll = float(rng.random())
        if any(_generic_doubles_translation(gloss, word, "range") for word in ("Mount", "Peak")):
            return stem
        for pattern, below in self.SUMMIT_PATTERNS:
            if roll < below:
                return pattern.format(s=stem)
        return stem

    def place(self, rng, kind):
        """A full place name. The string form of `compose`."""
        return self.draft(rng, kind)[0]

    def city(self, rng):
        return self.draft(rng, "city")[0]

    def person(self, rng):
        """
        A given name — the roots a people uses for its own children, which is
        blood, rank and the sacred, not geography.
        """
        return self.draft(rng, "person")[0]

    @staticmethod
    def _demonym_source(name):
        s = _core_of(name or "")
        if s.lower().startswith("al-") or s.lower().startswith("el-"):
            s = s[3:]
        s = re.split(r"[\s'\-]", s)[0]
        return s

    def _demonym_form(self, source):
        if not source:
            return "the folk"
        s = source[0].upper() + source[1:]
        key = self.key
        # A suffix that starts with a vowel takes the place of the word's
        # final vowels rather than piling onto them: Tonokese, not Tonokuese.
        bare = re.sub(r"(?<=...)[aeiou]+$", "", s, flags=re.I)
        if key == "vahlen":
            return re.sub(r"(?<=...)y$", "", bare, flags=re.I) + "ish"
        if key == "aeloria":
            return s if s.lower().endswith("n") else s + "n"
        if key in ("qadir", "khorash"):
            return s if s.lower().endswith("i") else (
                s[:-1] if s[-1].lower() in "aeouy" else s) + "i"
        if key == "motu":
            return s if s.lower().endswith(("a", "i", "u")) else s + "a"
        if key == "shen":
            return s if s.lower().endswith(("n", "i")) else bare + "ese"
        return s

    def demonym_candidates(self, name):
        """Return stable short-to-specific demonym forms for one place.

        The first value is the historical compact output.  A full-stem form is
        available only as a collision fallback, so worlds without a collision
        retain byte-identical demonyms.
        """
        source = self._demonym_source(name)
        if not source:
            return ["the folk"]
        # Trim to whole syllables, stopping at whichever boundary sits closest
        # to seven letters.
        syls = _syllables(source)
        base, i = "", 0
        while i < len(syls) and (len(base) < 4 or len(base) + len(syls[i]) <= 7):
            base += syls[i]
            i += 1
        compact = (base or source)[:9]
        candidates = []
        for value in (self._demonym_form(compact),
                      self._demonym_form(source)):
            if value not in candidates:
                candidates.append(value)
        return candidates

    def demonym(self, name):
        """
        A people-name from a city stem, not 'The {City} Folk'.

        A demonym is shorter than the place: Roma gives Roman, Napoli gives
        Neapolitan, and nobody has ever called themselves a Vaurzigildumi. The
        stem is cut back to a syllable boundary near seven letters first, which
        is where the mouth would have cut it anyway.
        """
        return self.demonym_candidates(name)[0]


# ---------------------------------------------------------------------------

_CULTURE_QUALIFIERS = (
    "Amber", "Beryl", "Cedar", "Doran", "Elder", "Flint", "Garnet",
    "Hazel", "Ivory", "Juniper", "Kestrel", "Laurel", "Morrow", "North",
    "Opal", "Pellar", "Quartz", "Rowan", "Sable", "Thorn", "Umber",
    "Vesper", "Willow", "Xanthic", "Yarrow", "Zephyr",
)


def resolve_unique_demonyms(records):
    """Choose deterministic, reader-distinct demonyms in record order.

    Each record supplies ``id``, ``language``, ``city`` and optionally the
    generated ``realm_stem``.  No-collision records keep ``Language.demonym``
    exactly.  Collisions try the city's full stem, then realm-derived forms,
    before a stable word qualifier.  There are deliberately no numeric suffixes
    and no use of Python's randomized process hash.
    """
    used_exact, used_skeletons, used_openings = set(), set(), set()
    output = {}
    for record in records:
        identity = str(record.get("id") or "")
        language = record.get("language")
        if not identity or not isinstance(language, Language):
            raise ValueError("Every demonym record needs an id and Language")
        city = str(record.get("city") or "")
        realm_stem = str(record.get("realm_stem") or "").strip()
        primary = language.demonym(city)
        candidates = list(language.demonym_candidates(city))
        if realm_stem:
            candidates.extend(language.demonym_candidates(realm_stem))
            candidates.append(f"{realm_stem} {primary}")
        if city:
            candidates.append(f"{city} {primary}")
        start = _stable_hash(("culture", identity)) % len(_CULTURE_QUALIFIERS)
        candidates.extend(
            f"{_CULTURE_QUALIFIERS[(start + offset) % len(_CULTURE_QUALIFIERS)]} "
            f"{primary}"
            for offset in range(len(_CULTURE_QUALIFIERS))
        )

        chosen = None
        seen_candidates = set()
        for candidate in candidates:
            candidate = str(candidate or "").strip()
            if not candidate or candidate in seen_candidates:
                continue
            seen_candidates.add(candidate)
            exact, skeleton, opening = collision_signature(candidate)
            if (not exact or exact in used_exact or skeleton in used_skeletons
                    or opening in used_openings):
                continue
            chosen = candidate
            used_exact.add(exact)
            used_skeletons.add(skeleton)
            used_openings.add(opening)
            break
        if chosen is None:
            raise ValueError(f"Could not derive a unique culture name for {identity}")
        output[identity] = chosen
    return output


# ---------------------------------------------------------------------------

from .realm_tongues import SHARED_KINDS as _SHARED_REALM_KINDS  # noqa: E402


#: The drafts a build's name forge drew, beside the world's checkpoints
#: (world/stage_checkpoint.py), for the next build's forge to take back.
DRAFT_MEMO = "name-drafts.json"
DRAFT_MEMO_SCHEMA = 1


class DraftMemo:
    """Drafts an earlier forge drew, given back without drafting them.

    A draft (:meth:`Language.draft`) reads only its language -- its family,
    the seed its dictionary was drawn with and the family it borrows from,
    all fixed when the language is made (``Language.identity``) -- the kind
    of name, and the generator it is drawn from, which the forge seeds from
    the world and the feature (``NameForge._rng_for``). The same three, with
    the same code and installed tongues (``identity``), give the same draft.
    The forge drafts some fifteen names for every one it keeps, and a
    rebuild asks for the drafts the last one asked for at every place it
    did not move. Which draft a place keeps is decided as always, against
    the names before it.
    """

    def __init__(self, identity: str, saved: Optional[Dict[str, Any]] = None):
        self.identity = identity
        self.held: Dict[str, Any] = {}
        if isinstance(saved, dict) and saved.get("identity") == identity:
            # Saved once a morpheme, each draft naming its parts by number.
            morphemes = saved.get("morphemes")
            drafts = saved.get("drafts")
            if isinstance(morphemes, list) and isinstance(drafts, dict):
                for key, row in drafts.items():
                    try:
                        name, stem, parts, gloss = row
                        self.held[key] = [name, stem, [morphemes[index] for index in parts], gloss]
                    except (TypeError, ValueError, IndexError):
                        continue
        self.found: Dict[str, Any] = {}
        self.recalled = 0

    @classmethod
    def read(cls, path: str, identity: str) -> "DraftMemo":
        try:
            with open(path, encoding="utf-8") as handle:
                saved = json.load(handle)
        except (OSError, ValueError):
            saved = None
        return cls(identity, saved)

    def save(self, path: str) -> None:
        import os
        from .manifest import atomic_write_json
        numbers: Dict[str, int] = {}
        morphemes: list = []
        drafts = {}
        for key, (name, stem, parts, gloss) in self.found.items():
            indices = []
            for part in parts:
                text = json.dumps(part, sort_keys=True)
                if text not in numbers:
                    numbers[text] = len(morphemes)
                    morphemes.append(part)
                indices.append(numbers[text])
            drafts[key] = [name, stem, indices, gloss]
        os.makedirs(os.path.dirname(path), exist_ok=True)
        atomic_write_json(path, {"identity": self.identity, "morphemes": morphemes,
                                 "drafts": drafts}, compact=True)

    def draft(self, lang, seed: int, kind: str):
        """``lang.draft`` from a generator seeded ``seed``."""
        key = json.dumps([list(lang.identity), int(seed), str(kind)])
        held = self.held.get(key)
        if held is not None:
            draft = self._read(held)
            if draft is not None:
                self.found[key] = held
                self.recalled += 1
                return draft
        draft = lang.draft(np.random.default_rng(seed), kind)
        name, stem, parts, gloss = draft
        # A morpheme's tags are a tuple; JSON writes it as a list, and the
        # draft is kept with which values to read back as tuples.
        kept = [name, stem, [[{k: list(v) if isinstance(v, tuple) else v for k, v in part.items()},
                              sorted(k for k, v in part.items() if isinstance(v, tuple))]
                             for part in parts], gloss]
        try:
            # Only what reads back as it was drafted is kept.
            if self._read(json.loads(json.dumps(kept))) == draft:
                self.found[key] = kept
        except (TypeError, ValueError):
            pass
        return draft

    @staticmethod
    def _read(held):
        try:
            name, stem, parts, gloss = held
            return (name, stem, [{k: tuple(v) if k in tuples else v for k, v in part.items()}
                                 for part, tuples in parts], gloss)
        except (TypeError, ValueError, AttributeError):
            return None


class NameForge:
    """
    Assigns a language to every hearth, then names features in the language of
    whichever hearth is nearest.
    """

    def __init__(self, grid, cfg, civ, seed, nation_brief=None, *, world_key=0,
                 held_languages=None, realm_tongues=None):
        """``held_languages`` (a local rebuild, world/local_peoples.py) maps a
        hearth id to its saved assignment (``family``, ``loan_from``,
        ``inherited_geographically``): the hearth keeps it, and only a hearth
        without one is given a tongue by the land. ``"selected"`` holds the
        saved families, and ``"realm_seats"`` each realm's saved seat cell
        by its ``C<owner>`` key: a realm whose seat was placed again speaks
        the tongue it spoke there, and keeps its name.

        ``realm_tongues`` (lore_overrides ``realm_tongues``,
        world/realm_tongues.py) is the language the author chose for a
        nation, by its ``C<n>`` key: its name, its people and every place
        inside its borders are named in it, and a second language, when
        chosen, in one stretch of its ground. Read once the realms are known
        (:meth:`name_world`); a world without any names exactly as before."""
        self.g = grid
        self.cfg = cfg
        self.civ = civ
        self.seed = int(seed)
        self.world_key = world_key
        from .realm_tongues import clean_all as _clean_realm_tongues
        self.realm_tongues = _clean_realm_tongues(realm_tongues, set(family_order()))
        self._realm_grid = None
        self._realm_tongue = {}
        rng = np.random.default_rng(self.seed ^ 0x5EED)

        cradles = list(civ.cradles)
        # "Only the realms I draw" (feature_edits.apply_realm_source): the
        # model's own hearths raise no flag, but they are still where the
        # world's peoples began, so their towns speak their tongues and the
        # world keeps its languages. They follow the realms' own hearths, in
        # the order they were chosen, so a world with no drawn realm speaks
        # exactly what it spoke with its generated ones.
        secondary = list(getattr(civ, "secondary", None) or [])
        extra = [(j, place) for j, place in enumerate(secondary)
                 if place.get("realm_generated")]
        hearths = cradles + [place for _j, place in extra]
        hearth_ids = ([f"C{i + 1}" for i in range(len(cradles))]
                      + [f"s{j + 1}" for j, _place in extra])
        # Who can reach whom across the sea (world/contact.py). A build sets
        # it on the civilisation before the sea lanes; a NameForge made on
        # its own reads it from the land.
        self.contact = getattr(civ, "contact", None)
        if self.contact is None and getattr(civ, "land", None) is not None:
            from .contact import build_contact
            self.contact = build_contact(grid, civ.land, cfg, civ)
        # A shore of its own -- a continent and the islands off it -- with
        # nobody's hearth on it grows its own tongue, from its best seat,
        # rather than speaking whatever the nearest hearth across the ocean
        # speaks. A small island does so only when the author's divide cuts
        # it off from every hearth; otherwise it is settled from the nearest.
        if self.contact is not None:
            contact = self.contact
            minimum = float(getattr(cfg, "settled_landmass_min_km2", 1.0e6))
            held_shores = {contact.shore_at(p["row"], p["col"]) for p in hearths}
            held_worlds = {contact.world_at(p["row"], p["col"]) for p in hearths}
            taken = {j for j, _place in extra}
            pool = sorted(((j, place, "s") for j, place in enumerate(secondary)
                           if j not in taken),
                          key=lambda row: (not row[1].get("landmass_seat", False),
                                           -float(row[1].get("suitability", 0.0)), row[0]))
            pool += [(j, place, "t") for j, place in
                     enumerate(getattr(civ, "towns", None) or [])]
            for j, place, prefix in pool:
                shore = contact.shore_at(place["row"], place["col"])
                world = contact.world_at(place["row"], place["col"])
                if shore < 0 or shore in held_shores:
                    continue
                large = (prefix == "s"
                         and contact.shore_area_km2[shore] >= minimum)
                cut_off = contact.divided and world not in held_worlds
                if not (large or cut_off):
                    continue
                hearths.append(place)
                hearth_ids.append(f"{prefix}{j + 1}")
                held_shores.add(shore)
                held_worlds.add(world)
        self._hearths = hearths
        self.hearth_ids = hearth_ids
        brief_realms = [realm for realm in
                        ((nation_brief or {}).get("realms") or [])
                        if isinstance(realm, dict)]
        realms_by_id = {str(realm.get("id")): realm for realm in brief_realms
                        if realm.get("id")}
        realm_constraints = [None] * len(hearths)
        used_realm_ids = set()
        for index, cradle in enumerate(cradles):
            realm_id = str(cradle.get("nation_realm_id") or "")
            if realm_id and realm_id in realms_by_id:
                realm_constraints[index] = realms_by_id[realm_id]
                used_realm_ids.add(realm_id)
        # A realm without a pinned homeland still corresponds to a founding
        # hearth. Fill the remaining slots in brief order after exact anchor
        # identities have been matched.
        remaining_realms = [realm for realm in brief_realms
                            if str(realm.get("id") or "") not in used_realm_ids]
        for index in range(len(cradles)):
            if realm_constraints[index] is None and remaining_realms:
                realm_constraints[index] = remaining_realms.pop(0)

        def family_values(value):
            values = value if isinstance(value, (list, tuple)) else str(
                value or "").split(",")
            return [key for key in family_order() if key in {
                str(item).strip().lower() for item in values}]

        relation = str(getattr(
            cfg, "name_family_relation", "related_cluster") or
            "related_cluster").lower()
        if relation not in ("one_family", "related_cluster", "varied_world"):
            relation = "related_cluster"
        allowed = family_values(getattr(cfg, "name_allowed_families", ()))
        forbidden = set(family_values(
            getattr(cfg, "name_forbidden_families", ())))
        available = [key for key in (allowed or default_family_order())
                     if key not in forbidden]
        intent_warnings = []
        if not available:
            available = default_family_order()
            intent_warnings.append({
                "code": "empty_family_pool",
                "message": ("Every language family was excluded; CartoVox used "
                            "the default naming pool so naming could continue."),
                "resolution": "review_world_brief",
            })

        requested_lo = max(1, int(getattr(cfg, "name_family_min", 2)))
        requested_hi = max(requested_lo, int(getattr(
            cfg, "name_family_max", 4)))
        locked = []
        preferred = []
        for realm in realm_constraints:
            if not realm:
                continue
            family = str(realm.get("language_family") or "").lower()
            mode = str(realm.get("language_family_mode") or "prefer").lower()
            if family not in family_order():
                continue
            if mode in ("prefer", "lock") and not allowed and family not in forbidden and family not in available:
                available.append(family)
            if mode == "lock":
                if family not in locked:
                    locked.append(family)
                if family not in available:
                    intent_warnings.append({
                        "code": "realm_lock_overrides_world_brief",
                        "realm_id": realm.get("id"),
                        "family": family,
                        "message": ("A realm lock uses a family excluded by "
                                    "the World Brief; the explicit realm lock won."),
                        "resolution": "review_language_intent",
                    })
            elif mode == "prefer":
                if family in available and family not in preferred:
                    preferred.append(family)

        self.requested_tongues = set(locked + preferred)

        # Realm requests can explicitly add an optional family to the pool;
        # bound the range against that completed pool rather than the six.
        lo, hi = requested_lo, requested_hi
        lo, hi = min(lo, len(available)), min(hi, len(available))
        if hearths:
            lo, hi = min(lo, len(hearths)), min(hi, len(hearths))
        if relation == "one_family":
            lo = hi = 1

        # The land proposes how many families there are; the World Brief's
        # range bounds it. A language region is the hearths of one shore
        # that lie within REGION_KM of each other: a cut-off continent grows
        # a family of its own, a great continent may hold several, and a
        # world with one compact heartland keeps few. A divide the author
        # keeps (distant or out of contact) asks for one family per world
        # at least, so no family is spoken on both sides of it.
        contact = self.contact
        divided = bool(contact is not None and contact.divided)
        self._hearth_shore = [contact.shore_at(p["row"], p["col"]) if contact is not None
                              else 0 for p in hearths]
        self._hearth_world = [contact.world_at(p["row"], p["col"]) if divided
                              else 0 for p in hearths]
        points = np.array([grid.xyz[p["row"], p["col"]] for p in hearths],
                          dtype=float).reshape(-1, 3)

        def km(i, j):
            return float(np.arccos(np.clip(points[i] @ points[j], -1.0, 1.0))
                         * grid.radius_km)

        from .contact import groups_of
        regions = groups_of(len(hearths), (
            (i, j) for i in range(len(hearths)) for j in range(i + 1, len(hearths))
            if self._hearth_shore[i] == self._hearth_shore[j]
            and self._hearth_world[i] == self._hearth_world[j]
            and km(i, j) < REGION_KM)).tolist()
        region_count = len(set(regions))
        world_count = len(set(self._hearth_world)) if hearths else 0
        geographic = max(region_count, world_count, 1)

        shuffled = list(available)
        rng.shuffle(shuffled)
        # A tongue the author defined is one they mean to hear: it leads the
        # draw after the realms' own asks, so a world never leaves it out
        # for want of a lucky shuffle. Reordered after the shuffle, so the
        # random stream -- and a world without tongues -- is unchanged.
        shuffled = ([key for key in shuffled if key.startswith("tongue:")]
                    + [key for key in shuffled if not key.startswith("tongue:")])
        if relation == "varied_world":
            target = hi
        else:
            target = int(min(max(geographic, lo), hi))
        target = max(target, len(locked))
        selected = []
        for family in locked + preferred + shuffled:
            if family not in selected:
                selected.append(family)
            if len(selected) >= target:
                break
        if len(locked) > hi:
            intent_warnings.append({
                "code": "realm_locks_exceed_family_range",
                "message": ("Distinct realm locks exceed the World Brief's "
                            "family maximum; all explicit locks were kept."),
                "resolution": "review_language_intent",
            })
        if divided and len(selected) < world_count and relation != "one_family":
            intent_warnings.append({
                "code": "divide_shares_family",
                "message": ("There are more worlds out of reach of one another "
                            "than families to give them, so some families are "
                            "spoken on both sides of an ocean no one crosses."),
                "resolution": "review_language_intent",
            })

        requests = []
        for realm in realm_constraints:
            requested = str((realm or {}).get("language_family") or "").lower()
            mode = str((realm or {}).get("language_family_mode") or "prefer").lower()
            requests.append((realm, requested, mode))
        worlds_speaking = {}

        def free(world, family):
            """Whether a family is not yet spoken across the divide."""
            return not divided or worlds_speaking.get(family, {world}) <= {world}

        def speak(world, family):
            worlds_speaking.setdefault(family, set()).add(world)

        # Each region's family, in the order of its first hearth (the
        # cradles' own order, best ground first). A region holding a realm
        # locked to a family speaks it.
        head = {}
        for i, region in enumerate(regions):
            head.setdefault(region, i)
        region_family = {}
        for i, (_realm, requested, mode) in enumerate(requests):
            if mode == "lock" and requested in family_order():
                region_family.setdefault(regions[i], requested)
                speak(self._hearth_world[i], requested)
        # Every world's first region chooses before any world's second, so
        # a family is left for each side of a divide while there are enough.
        opening = {}
        for region, first in head.items():
            opening.setdefault(self._hearth_world[first], region)
        firsts = set(opening.values())
        for region, first in sorted(head.items(),
                                    key=lambda item: (item[0] not in firsts, item[1])):
            if region in region_family:
                continue
            world = self._hearth_world[first]
            fresh = [key for key in selected if key not in region_family.values()
                     and free(world, key)]
            if fresh:
                family = fresh[0]
            else:
                # More regions than families: the nearest region already
                # speaking one, on this side of any divide, lends it.
                near = sorted((km(head[other], first), key)
                              for other, key in region_family.items()
                              if self._hearth_world[head[other]] == world)
                usable = [key for key in selected if free(world, key)] or selected
                family = near[0][1] if near else usable[0]
            region_family[region] = family
            speak(world, family)

        families = [None] * len(hearths)
        inherited = [False] * len(hearths)
        held = [False] * len(hearths)
        for i, (_realm, requested, mode) in enumerate(requests):
            region, world = regions[i], self._hearth_world[i]
            if mode == "lock" and requested in family_order():
                families[i], held[i] = requested, True
            elif mode == "prefer" and requested in selected and rng.random() < 0.7:
                families[i], held[i] = requested, True
            elif i == head[region]:
                families[i] = region_family[region]
            elif relation == "varied_world":
                unspoken = [key for key in selected if key not in families
                            and free(world, key)]
                if unspoken and rng.random() < 0.75:
                    families[i] = unspoken[0]
                else:
                    families[i], inherited[i] = region_family[region], True
            else:
                families[i], inherited[i] = region_family[region], True
            speak(world, families[i])
        # Every selected family is spoken somewhere: the hearth furthest from
        # its region's first takes one up, so a great continent's far end
        # speaks a family of its own before a family goes unspoken.
        for key in [key for key in selected if key not in families]:
            spare = [(km(i, head[regions[i]]), i) for i in range(len(hearths))
                     if inherited[i] and not held[i]
                     and free(self._hearth_world[i], key)]
            if not spare:
                continue
            _far, i = max(spare)
            families[i], inherited[i] = key, False
            speak(self._hearth_world[i], key)

        # A local rebuild: a hearth keeps the tongue it spoke, whatever the
        # language regions the land draws now.
        held_languages = dict(held_languages or {})
        self._held_realm_seats = {str(key): (int(cell[0]), int(cell[1])) for key, cell in
                                  (held_languages.get("realm_seats") or {}).items()}
        kept = {}
        for i, hearth_id in enumerate(self.hearth_ids):
            saved = held_languages.get(hearth_id)
            if saved and saved.get("family") in family_order():
                families[i], inherited[i] = saved["family"], bool(saved.get("inherited_geographically"))
                kept[i] = saved.get("loan_from")
        if kept and held_languages.get("selected"):
            selected = [key for key in held_languages["selected"] if key in family_order()] or selected
        self.hearth_lang = []
        assignments = []
        for i, c in enumerate(hearths):
            realm, requested, mode = requests[i]
            fam, loan = families[i], None
            if i in kept:
                loan = kept[i]
            elif inherited[i]:
                # A daughter speech keeps its parent's dictionary and picks up
                # a handful of words from the nearest hearth speaking another
                # family on its side of any divide, so the two read as kin
                # rather than as a copy-paste.
                nearest = sorted((km(i, j), families[j]) for j in range(len(hearths))
                                 if families[j] != fam
                                 and self._hearth_world[j] == self._hearth_world[i])
                loan = nearest[0][1] if nearest else next(
                    (key for key in selected if key != fam
                     and free(self._hearth_world[i], key)), None)
            self.hearth_lang.append(
                Language(fam, self.seed + 1000 * i + _stable_hash(fam) % 997,
                         loan_from=loan))
            assignments.append({
                "hearth_id": self.hearth_ids[i],
                "realm_id": (realm or {}).get("id"),
                "realm": (realm or {}).get("name"),
                "requested_family": requested or None,
                "request_mode": mode if requested else None,
                "family": fam,
                "inherited_geographically": inherited[i],
                "loan_from": loan,
                "region": int(regions[i]),
                **({"world": int(self._hearth_world[i])} if divided else {}),
            })

        spoken = [key for key in family_order()
                  if any(language.key == key for language in self.hearth_lang)]
        self.language_intent = {
            "relation": relation,
            "requested_range": [requested_lo, requested_hi],
            "effective_range": [lo, hi],
            "available_families": available,
            "selected_families": selected,
            "spoken_families": spoken,
            # How many families the land asked for: one per language region,
            # and one per world the author's divide keeps apart.
            "geographic_target": geographic,
            "language_regions": region_count,
            "assignments": assignments,
            "warnings": intent_warnings,
        }
        if contact is not None:
            self.language_intent["contact"] = contact.summary()

        # The old tongue obeys the same allow/forbid contract. Khorash remains
        # the default when selected; otherwise another selected family fills
        # the role without reintroducing an excluded one.
        ancient_family = ("khorash" if "khorash" in selected else selected[-1])
        self.ancient = Language(ancient_family, self.seed + 77)
        self.language_intent["ancient_family"] = ancient_family
        self._cache = {}
        self.etymology = {}
        self._skeletons = set()
        self._openings = set()
        self._names = set()
        self._heads = {}
        # Every collision-state mutation comes from accepting a draft or
        # reserving a kept name. Equal event prefixes reconstruct equal state.
        self._choice_history = hashlib.sha256()
        # Look-alikes: every name drawn, and the important ones (realms,
        # capitals, seas, continents, ranges, rivers...) on their own, so a
        # name gives way to the more important names drawn before it.
        from .naming import LookAlikes
        self._alikes = LookAlikes()
        self._major_alikes = LookAlikes()

    # ------------------------------------------------------------------

    #: Drafts an earlier build's forge drew (:class:`DraftMemo`), or None.
    draft_memo = None
    choice_memo = None
    _choice_history = None

    def _record_collision_event(self, *changes):
        if self._choice_history is not None:
            # JSON escapes newlines in each value, keeping events delimited.
            record = json.dumps(changes, ensure_ascii=True, separators=(',', ':'))
            self._choice_history.update(record.encode('ascii') + b'\n')

    def _rng_for(self, key):
        h = _stable_hash((self.seed, key)) % (2 ** 31)
        return np.random.default_rng(h)

    def _draft(self, lang, key, kind):
        """``lang.draft`` from the generator ``_rng_for(key)`` gives."""
        memo = self.draft_memo
        if memo is None or getattr(lang, "identity", None) is None:
            return lang.draft(self._rng_for(key), kind)
        return memo.draft(lang, _stable_hash((self.seed, key)) % (2 ** 31), kind)

    @staticmethod
    def _shape(rec):
        """
        The two ways a new name can sound like an old one.

        The consonant spine is what a reader remembers, and it catches
        `Uldgund` against `Uldgundbar`. The opening is what a reader reads
        first, and it catches what the spine cannot: `Lithan` and `Lithas`
        have different spines and are the same name.

        Both are taken from the stem, not from the decorated label — `Isles of
        Matariki` and `Matariki` are one word wearing two hats.
        """
        _exact, skeleton, opening = collision_signature(
            rec.get("stem") or rec.get("name") or "")
        return skeleton, opening

    @staticmethod
    def _is_major(key):
        """Whether the name drawn under ``key`` is one the Naming studio
        counts as major: everything but towns, secondary cities, summits
        and natural regions. Capitals are cities keyed ``C<n>``."""
        if not isinstance(key, tuple) or not key:
            return True
        if key[0] == "continuity" and len(key) >= 3:
            bucket, ident = key[1], key[2]
            if bucket == "physiography":
                return False
            return bucket != "cities" or str(ident).startswith("C")
        if key[0] == "city" and len(key) >= 2:
            return str(key[1]).startswith("C")
        if len(key) >= 2 and isinstance(key[1], tuple) and key[1][:1] == ("region",):
            return False
        if key[0] == "peak":
            return False
        return True

    def _fresh(self, lang, key, kind, tries=20):
        memo = self.choice_memo
        if memo is None or type(lang) is not Language or self._choice_history is None:
            return self._fresh_uncached(lang, key, kind, tries)
        # The earlier draws and the reservations made by continuity determine
        # how every candidate scores. The digest covers those actual mutations
        # without sorting and copying three growing sets for every feature.
        state = (self.seed, lang.identity, key, kind, tries,
                 getattr(self.cfg, 'name_max_syllables', 4),
                 getattr(self.cfg, 'name_apostrophe_policy', 'rare'),
                 self._choice_history.digest())
        from .publication_cache import input_digest
        stamp = input_digest(state)
        held = memo.get(stamp)
        if held is not None:
            self._remember_choice(held, self._is_major(key))
            return held
        result = self._fresh_uncached(lang, key, kind, tries)
        memo.put(stamp, result)
        return result

    def _remember_choice(self, best, major):
        spine, opening = self._shape(best)
        self._names.add(_unaccent(best['name']))
        self._skeletons.add(spine)
        self._openings.add(opening)
        word = best.get('stem') or best.get('name') or ''
        self._alikes.add(word)
        if major:
            self._major_alikes.add(word)
        head = self._lead_root(best)
        self._heads[head] = self._heads.get(head, 0) + 1
        self._record_collision_event('draw', best['name'], spine, opening, word, head, major)

    def _fresh_uncached(self, lang, key, kind, tries=20):
        """
        Compose a name that does not sound like one this world already used.

        Each feature is seeded from its own identity so that its name never
        moves between runs — which also means nothing stops two features
        landing on the same draw. Two tests: the consonant spine, which catches
        `Uldgund` against `Uldgundbar`, and a cap on how many places one root
        may lead. Real toponymies do repeat their roots — there are two dozen
        Newtowns — but a range called Jokulfell beside Jokulborg beside
        Jokulethrym reads as a generator, not as a language.

        Both have to be able to give up: a world with two hundred khorash
        features and two khorash words for dryness must repeat itself somewhere.
        But giving up means taking the *least* repetitive candidate seen, not
        the last one drawn — returning the last is how two places of power both
        came out `Karak'Skell`.

        Worse than any repeat is a name a reader takes for a more important
        one (:class:`world.naming.LookAlikes`): a major name stays clear of
        the major names drawn before it, by the stricter test, and every
        other name stays clear of them by the Naming studio's own. Last, a
        name stays clear of every name before it by the studio's test.
        """
        best, best_score = None, None
        # Drafts are scored on their name, stem and lead root; the one kept
        # is recorded in full below.
        drafting = hasattr(lang, "draft") and hasattr(lang, "record")
        major = self._is_major(key)
        # A major name has fewer of its own kind to avoid and more to lose
        # by looking like one: it may draw twice as long.
        for salt in range(tries * 2 if major else tries):
            salted = key if salt == 0 else (key, salt)
            if drafting:
                draft = self._draft(lang, salted, kind)
                rec = {"name": draft[0], "stem": draft[1], "draft": draft,
                       "roots": [{"form": _title(draft[2][0]["form"])}] if draft[2] else []}
            else:
                rec = lang.compose(self._rng_for(salted), kind)
            spine, opening = self._shape(rec)
            head = self._lead_root(rec)
            seen_heads = self._heads.get(head, 0)
            max_syllables = max(2, int(getattr(self.cfg, "name_max_syllables", 4)))
            apostrophe_policy = str(getattr(
                self.cfg, "name_apostrophe_policy", "rare")).lower()
            policy_bad = (
                len(_syllables(rec.get("stem") or rec.get("name") or "")) > max_syllables
                or (apostrophe_policy in ("forbid", "never", "none")
                    and "'" in rec.get("name", ""))
            )
            # Ranked, worst term first: the author's readability policy, a
            # look-alike of a more important name, an outright repeat, a
            # shared spine/opening, a look-alike of any name, and an
            # over-used root.
            word = rec.get("stem") or rec.get("name") or ""
            looks_like_any = self._alikes.high(word)
            looks_like_major = (self._major_alikes.strict(word) or looks_like_any
                                if major else self._major_alikes.high(word))
            score = (1 if policy_bad else 0,
                     1 if looks_like_major else 0,
                     1 if _unaccent(rec["name"]) in self._names else 0,
                     1 if spine in self._skeletons else 0,
                     1 if opening in self._openings else 0,
                     1 if looks_like_any else 0,
                     seen_heads)
            if score < (0, 0, 0, 0, 0, 0, _HEAD_CAP):
                best = rec
                break
            if best_score is None or score < best_score:
                best, best_score = rec, score
        if best:
            best = lang.record(kind, best["draft"]) if drafting else dict(best)
            max_syllables = max(2, int(getattr(self.cfg, "name_max_syllables", 4)))
            old_stem = str(best.get("stem") or "")
            stem_syllables = (lang.syllables(old_stem) if hasattr(lang, "syllables")
                              else _syllables(old_stem))
            if old_stem and len(stem_syllables) > max_syllables:
                short_stem = _title("".join(stem_syllables[:max_syllables]))
                if hasattr(lang, "mark"):
                    short_stem = lang.mark(short_stem)
                best["name"] = str(best.get("name") or old_stem).replace(
                    old_stem, short_stem)
                best["stem"] = short_stem
                best["say"], best["ipa"] = (
                    lang.say(short_stem) if hasattr(lang, "say") else pronounce(
                        short_stem, getattr(lang, "stress", "penultimate")))
                best["exonym"] = exonym(short_stem)
            apostrophe_policy = str(getattr(
                self.cfg, "name_apostrophe_policy", "rare")).lower()
            if apostrophe_policy in ("forbid", "never", "none"):
                # Possessive templates are converted to the compact map form
                # ("Yukijima Bend") instead of leaving an ungrammatical bare s.
                best["name"] = re.sub(r"['’]s\b", "", best["name"])
                best["name"] = best["name"].replace("'", "").replace("’", "")
                best["stem"] = str(best.get("stem") or "").replace("'", "").replace("’", "")
            # Names are kept without their stress marks, so a tongue that
            # writes them repeats no more than one that does not.
            if _unaccent(best["name"]) in self._names:
                # Repeated village names are realistic, but on a fantasy map
                # they look like generator collisions. Keep the semantic name
                # and add the kind of stable qualifier real settlements gain.
                qualifiers = ("Old", "New", "Upper", "Lower", "East",
                              "West", "North", "South")
                start = _stable_hash((self.seed, key, "qualifier")) % len(qualifiers)
                for offset in range(len(qualifiers)):
                    qualifier = qualifiers[(start + offset) % len(qualifiers)]
                    candidate = f"{qualifier} {best['name']}"
                    if _unaccent(candidate) not in self._names:
                        best["name"] = candidate
                        best["roots"] = ([{"form": qualifier,
                                          "meaning": qualifier.lower()}]
                                         + list(best.get("roots") or []))
                        best["say"], best["ipa"] = (
                            lang.say(best["stem"]) if hasattr(lang, "say") else pronounce(
                                best["stem"], getattr(lang, "stress", "penultimate")))
                        break
            self._remember_choice(best, major)
        return best

    @staticmethod
    def _lead_root(rec):
        roots = rec.get("roots") or []
        return roots[0]["form"].lower() if roots else ""

    # -- the languages the author chose for nations (world/realm_tongues.py)

    def _seat_of(self, owner, settle):
        """The cell a realm is seated on: its founding hearth, else its seat."""
        cradles = list(self.civ.cradles)
        if owner < len(cradles):
            return int(cradles[owner]["row"]), int(cradles[owner]["col"])
        seats = list(getattr(settle, "realm_seats", []) or []) if settle is not None else []
        if owner < len(seats) and seats[owner] is not None:
            seat = seats[owner]
            return int(seat["row"]), int(seat["col"])
        return None

    def _hearth_lang_at(self, row, col):
        """The tongue the land gives this cell, whatever a nation chose."""
        grid, self._realm_grid = self._realm_grid, None
        try:
            return self.lang_at(row, col)
        finally:
            self._realm_grid = grid

    def _tongue_for(self, family, key, near):
        """A speech community of ``family`` for the nation ``key``: the
        hearth nearest ``near`` that already speaks it, so the nation shares
        that dialect's words, else a dialect of its own that keeps a few
        words of the tongue its land spoke before."""
        p = self.g.xyz[near[0], near[1]]
        best, found = None, None
        for i, language in enumerate(self.hearth_lang):
            if language.key != family:
                continue
            c = self._hearths[i]
            d = 1.0 - float(np.dot(p, self.g.xyz[c["row"], c["col"]]))
            if best is None or d < best:
                best, found = d, language
        if found is not None:
            return found
        for primary, second, _anchor, _cos, _key in self._realm_tongue.values():
            for language in (primary, second):
                if language is not None and language.key == family:
                    return language
        before = self._hearth_lang_at(*near)
        return Language(family, self.seed + 4099 + _stable_hash((family, key)) % 99991,
                        loan_from=before.key if before is not None else None)

    def _install_realm_tongues(self, settle):
        """Give each nation the author chose a language for its own, and its
        second language the stretch of ground it is spoken in."""
        from .realm_tongues import SHARES
        self._realm_tongue = {}
        self._realm_grid = None
        applied = {}
        realm = getattr(settle, "realm", None) if settle is not None else None
        if not self.realm_tongues or realm is None:
            if self.realm_tongues:
                self.language_intent["realm_tongues"] = {}
            return
        realm = np.asarray(realm)
        if realm.shape != (self.g.h, self.g.w):
            self.language_intent["realm_tongues"] = {}
            return
        xyz = self.g.xyz
        for key, spec in self.realm_tongues.items():
            owner = int(key[1:]) - 1
            cells = np.argwhere(realm == owner)
            if not cells.size:
                continue
            seat = self._seat_of(owner, settle)
            if seat is None or realm[seat] != owner:
                seat = tuple(int(v) for v in cells[len(cells) // 2])
            primary = self._tongue_for(spec["family"], key, seat)
            second, anchor, cos_limit, zone = None, None, None, None
            if spec.get("also"):
                second = self._tongue_for(spec["also"], f"{key}/also", seat)
                points = xyz[cells[:, 0], cells[:, 1]]
                # Where the second language comes from: the nearest hearth
                # that speaks it, over the border; else the nation's ground
                # farthest from its capital.
                speakers = [self._hearths[i] for i, language in enumerate(self.hearth_lang)
                            if language.key == spec["also"]]
                if speakers:
                    source = np.array([xyz[c["row"], c["col"]] for c in speakers])
                    closeness = (points @ source.T).max(axis=1)
                    start = cells[int(np.argmax(closeness))]
                else:
                    start = cells[int(np.argmin(points @ xyz[seat]))]
                anchor = xyz[int(start[0]), int(start[1])]
                cosine = np.clip(points @ anchor, -1.0, 1.0)
                share = SHARES[spec["share"]]
                cos_limit = float(np.quantile(cosine, 1.0 - share))
                zone = {"lat": round(float(self.g.lat_deg[int(start[0])]), 4),
                        "lon": round(float(self.g.lon_deg[int(start[1])]), 4),
                        "km": round(float(np.arccos(cos_limit) * self.g.radius_km), 1)}
            self._realm_tongue[owner] = (primary, second, anchor, cos_limit, key)
            applied[key] = {**spec, **({"zone": zone} if zone else {}),
                            "spoken": primary.key}
        self._realm_grid = realm if self._realm_tongue else None
        self.language_intent["realm_tongues"] = applied

    def _realm_lang(self, row, col):
        """``(language, realm key)`` when a nation the author gave a
        language holds this cell, else None."""
        if self._realm_grid is None or row is None:
            return None
        entry = self._realm_tongue.get(int(self._realm_grid[row, col]))
        if entry is None:
            return None
        primary, second, anchor, cos_limit, key = entry
        if second is not None and float(np.dot(self.g.xyz[row, col], anchor)) >= cos_limit:
            return second, key
        return primary, key

    def _owner_lang(self, owner):
        """The language a realm's own name, capital and people are named in."""
        entry = self._realm_tongue.get(int(owner))
        if entry is not None:
            return entry[0]
        return self.hearth_lang[owner] if owner < len(self.hearth_lang) else None

    def languages_in_use(self):
        """Every speech community this forge names in: the hearths', the
        nations' the author chose, and the old tongue."""
        out = list(self.hearth_lang)
        for primary, second, _anchor, _cos, _key in self._realm_tongue.values():
            out.extend(language for language in (primary, second)
                       if language is not None and language not in out)
        return out + [self.ancient]

    def _place_lang(self, row, col, kind=None):
        """``(language, realm key or None)`` a place here is named in."""
        if kind not in _SHARED_REALM_KINDS:
            found = self._realm_lang(row, col)
            if found is not None:
                return found
        return self.lang_at(row, col), None

    def lang_at(self, row, col):
        """The language of the nearest hearth to this cell.

        Nearest on the same shore when that shore has a hearth: an island
        off a continent speaks the continent's tongue, not the tongue of a
        nearer coast across open sea. Off every hearth's shore, nearest on
        the same side of a divide the author keeps; then nearest of all.
        A nation the author gave a language speaks it inside its borders.
        """
        found = self._realm_lang(row, col)
        if found is not None:
            return found[0]
        if not self.hearth_lang:
            return self.ancient
        p = self.g.xyz[row, col]
        candidates = range(len(self._hearths))
        contact = getattr(self, "contact", None)
        if contact is not None and getattr(self, "_hearth_shore", None):
            shore = contact.shore_at(row, col)
            same = [i for i in candidates if self._hearth_shore[i] == shore]
            if shore >= 0 and same:
                candidates = same
            elif contact.divided:
                world = contact.world_at(row, col)
                same = [i for i in candidates if self._hearth_world[i] == world]
                if world >= 0 and same:
                    candidates = same
        best, bi = 1e18, 0
        for i in candidates:
            c = self._hearths[i]
            q = self.g.xyz[c["row"], c["col"]]
            d = 1.0 - float(np.dot(p, q))
            if d < best:
                best, bi = d, i
        return self.hearth_lang[bi]

    def _record(self, bucket, key, rec):
        self.etymology.setdefault(bucket, {})[key] = rec

    def name(self, kind, key, row=None, col=None, lang=None, bucket=None, draw=None):
        """Deterministic name for a feature. `key` must be stable across runs.

        ``draw``, when given, seeds the name instead of ``key``, which is then
        only where it is recorded: a natural region is recorded by its number
        and drawn from its own ground (world/physiography.name_regions).
        """
        ck = (kind, key if draw is None else draw)
        if ck in self._cache:
            return self._cache[ck]
        realm_key = None
        if lang is None:
            if row is not None:
                lang, realm_key = self._place_lang(row, col, kind)
            else:
                lang = self.ancient
        rec = self._fresh(lang, ck, kind)
        if realm_key:
            rec["realm_tongue"] = realm_key
        self._cache[ck] = rec["name"]
        if bucket:
            self._record(bucket, key, rec)
        return rec["name"]

    def name_built(self, places):
        """Names for built islands (world/built_islands.places), by record id.

        An author's own name stands. Otherwise one is drawn in the tongue
        spoken nearest the island, as a town's is, seeded by the record's id
        so it holds from rebuild to rebuild. Called after every other name is
        drawn, so a world's other names do not move when an island is added.
        """
        from .built_islands import NAME_KIND
        out = {}
        for place in places:
            key = place["id"]
            if place.get("name"):
                out[key] = place["name"]
                continue
            lang = self.lang_at(place["row"], place["col"])
            rec = self._fresh(lang, ("built", key), NAME_KIND)
            out[key] = rec["name"]
            self._record("built", key, rec)
        return out

    def name_peaks(self, stats, ranges):
        """Each high range's summit, in the tongue spoken there: ``peaks``
        (``S<n>``, the range ``M<n>``'s) and ``peak_sites``, the World map's
        to letter on their peaks (world/world_labels.py). Called after every
        other name is drawn, the natural regions and built islands too: each
        name drawn joins the record later draws avoid, so no other place's
        name moves for them. Empty for a world with no high range."""
        peaks, peak_sites = {}, []
        for i, rec in enumerate(stats.get("mountain_ranges", []), 1):
            summit = rec.get("summit") if isinstance(rec.get("summit"), dict) else None
            height = float(rec.get("max_elev_m") or 0.0)
            if summit is None or height < PEAK_NAME_FLOOR_M or f"M{i}" not in ranges:
                continue
            r, c = int(summit["row"]), int(summit["col"])
            nm = self.name("peak", f"S{i}", r, c, bucket="peaks")
            peaks[f"S{i}"] = nm
            peak_sites.append({"id": f"S{i}", "row": r, "col": c, "name": nm,
                               "height_m": round(height), "range": f"M{i}"})
        return {"peaks": peaks, "peak_sites": peak_sites} if peaks else {}

    # ------------------------------------------------------------------

    def name_world(self, stats, hydro, fantasy=None, settle=None):
        """
        Walk everything the dossier measured and give it a name.

        Returns a dict of {feature-id: name} that the atlas draws and the
        worldbook prints, so map and dossier always agree. `etymology` carries
        the same ids to what each name is built from, which is what the
        gazetteer and the Compendium print underneath it.
        """
        g = self.g
        out = {"world": None, "languages": {}, "continents": {}, "oceans": {},
               "waters": {}, "ranges": {}, "rivers": {}, "lakes": {},
               "deserts": {}, "cities": {}, "realms": {}, "powers": {},
               "demonyms": {}, "peoples": {}, "cultures": {},
               "language_intent": self.language_intent}
        # The languages the author chose for nations take the ground their
        # borders hold (world/realm_tongues.py).
        self._install_realm_tongues(settle)

        if self.hearth_lang:
            rec = self._fresh(self.hearth_lang[0], ("world", self.world_key), "world")
            out["world"] = rec["name"]
            self._record("world", "world", rec)
        elif self.world_key:
            rec = self._fresh(self.ancient, ("world", self.world_key), "world")
            out["world"] = rec["name"]
            self._record("world", "world", rec)
        else:
            out["world"] = "Aeth"

        # A realm's language, keyed by its realm: the hearths that raise no
        # flag have tongues but no realm to key them by.
        for i, lg in enumerate(self.hearth_lang[:len(self.civ.cradles)]):
            out["languages"][f"C{i+1}"] = self._owner_lang(i).key

        def _rc(rec, lat_key="centroid_lat", lon_key="centroid_lon"):
            if rec.get("row") is not None and rec.get("col") is not None:
                return int(rec["row"]), int(rec["col"])
            if lat_key in rec and lon_key in rec:
                r = int(np.clip((90.0 - rec[lat_key]) / 180.0 * g.h, 0, g.h - 1))
                c = int(np.clip((rec[lon_key] + 180.0) / 360.0 * g.w, 0, g.w - 1))
                return r, c
            return None, None

        # Oceans: named from the largest bodies of open water, in the tongue of
        # whichever shore looks at them.
        out["ocean_sites"] = []
        for i, site in enumerate(stats.get("ocean_sites", []), 1):
            r, c = site["row"], site["col"]
            nm = self.name("sea", f"O{i}", r, c, bucket="oceans")
            out["oceans"][f"O{i}"] = nm
            out["ocean_sites"].append({"row": r, "col": c, "name": nm,
                                       "shore_distance_km": site.get("shore_distance_km")})

        # The waters the coast encloses. A plate with one ocean name and a flat
        # blue field reads as unfinished; these are what a reader points at.
        out["waters"] = {}
        out["water_sites"] = []
        for i, body in enumerate(stats.get("water_bodies", []), 1):
            r, c = body["row"], body["col"]
            nm = body.get("source_name") or self.name(body.get("kind", "bay"), f"W{i}", r, c, bucket="waters")
            out["waters"][f"W{i}"] = nm
            out["water_sites"].append({"row": r, "col": c, "name": nm,
                                       "kind": body.get("kind", "bay"),
                                       "area_km2": body.get("area_km2", 0.0),
                                       "lat": body.get("lat"),
                                       "lon": body.get("lon")})

        from .analysis import CONTINENT_MIN_AREA_KM2
        for i, rec in enumerate(stats.get("landmasses", []), 1):
            if rec["area_km2"] < CONTINENT_MIN_AREA_KM2:
                continue
            r, c = _rc(rec)
            if r is None:
                r = int(np.clip((90 - (rec["lat_range"][0] + rec["lat_range"][1]) / 2)
                                / 180 * g.h, 0, g.h - 1))
                c = int(np.clip((rec.get("centroid_lon", 0.0) + 180.0) / 360.0 * g.w,
                                0, g.w - 1))
            out["continents"][f"L{i}"] = self.name("continent", f"L{i}", r, c,
                                                   bucket="continents")

        for i, rec in enumerate(stats.get("mountain_ranges", []), 1):
            r, c = _rc(rec)
            out["ranges"][f"M{i}"] = self.name("range", f"M{i}", r, c, bucket="ranges")

        # Lakes carry their sites with them the way the seas do, so the atlas
        # can label one without re-deriving where the water is.
        out["lake_sites"] = []
        out["lake_id_scheme"] = "native-cell-anchors-1"
        for i, rec in enumerate(stats.get("lakes", []), 1):
            r, c = _rc(rec)
            identity = rec.get("lake_id")
            draw = ("lake-cell", int(identity)) if identity is not None and identity >= 0 else None
            nm = (rec["source_name"] if "source_name" in rec else
                  self.name("lake", f"K{i}", r, c, bucket="lakes", draw=draw))
            out["lakes"][f"K{i}"] = nm
            out["lake_sites"].append({"row": r, "col": c, "name": nm,
                                      "area_km2": rec.get("area_km2", 0.0),
                                      **({"lake_id": rec["lake_id"]} if "lake_id" in rec else {})})

        # Lakes standing where the author set them (drawn on a river guide, or
        # held at a level) are drawn on every map, named or not
        # (world/lake_display.py): their lowest cells.
        drawn = [int(lake.pit) for lake in getattr(hydro, "lake_nodes", None) or []
                 if (getattr(lake, "routing", None) or {}).get("authored_level")]
        if drawn:
            out["drawn_lake_sites"] = [{"row": cell // g.w, "col": cell % g.w} for cell in drawn]

        # Rivers, and the second name a frontier river carries.
        #
        # A border river is named twice in reality -- once on each bank, in each
        # neighbour's tongue -- and which name a map prints tells you whose map
        # it is. Here both are kept: the plate sets them either side of a solidus
        # on the close-in sheets, where there is room to read them.
        realm = getattr(settle, "realm", None) if settle is not None else None
        out["rivers_far"] = {}
        # A river that runs through lakes is one river (world/river_courses):
        # whose banks it runs between is read along its whole course, above
        # each lake as below it, under its lowest stretch's number.
        traced = list(getattr(hydro, "rivers", None) or [])
        from .river_courses import course_stretches, river_courses
        course_paths = {course["members"][-1]: course_stretches(hydro, course)
                        for course in (river_courses(hydro) if traced else [])
                        if course.get("members")}
        for i, rec in enumerate(stats.get("rivers", []), 1):
            if rec.get("unnamed") or rec.get("drowned"):
                continue  # past the largest: nameless, or named last (below)
            r, c = _rc(rec)
            out["rivers"][f"R{i}"] = self.name("river", f"R{i}", r, c, bucket="rivers")
            if realm is None or r is None:
                continue
            near_lang = self.lang_at(r, c)
            paths = None
            for index, riv in enumerate(traced):
                p = riv.get("path")
                if p is not None and len(p) and (int(p[len(p) // 2]) == r * g.w + c):
                    paths = course_paths.get(index) or [p]
                    break
            if paths is None:
                continue
            owners = set()
            for path in paths:
                for f in path[::3]:
                    y, x = divmod(int(f), g.w)
                    v = int(realm[y, x])
                    if v >= 0:
                        owners.add(v)
            if len(owners) < 2:
                continue
            # The far bank's name comes from the tongue of the *other* realm's
            # hearth, which is the whole point: two peoples, two words.
            for who in sorted(owners):
                if who >= min(len(self.hearth_lang), len(self.civ.cradles)):
                    continue
                other = self._owner_lang(who)
                if other is near_lang:
                    continue
                far = self._fresh(other, ("river-far", f"R{i}"), "river")
                out["rivers_far"][f"R{i}"] = far["name"]
                self._record("rivers_far", f"R{i}", far)
                break
        # A traced river that is the upper course of a river running through
        # a lake (world/river_courses) is that river, named under the lowest
        # stretch's number. Its name was drawn all the same, so every name
        # drawn after it is the one it always was; it is then let go.
        for i, rec in enumerate(stats.get("rivers", []), 1):
            if rec.get("upper_course"):
                for bucket in ("rivers", "rivers_far"):
                    out[bucket].pop(f"R{i}", None)
                    (self.etymology.get(bucket) or {}).pop(f"R{i}", None)

        for i, rec in enumerate(stats.get("deserts", []), 1):
            r, c = _rc(rec)
            out["deserts"][f"D{i}"] = self.name("desert", f"D{i}", r, c, bucket="deserts")

        demonym_records = []
        for i, c in enumerate(self.civ.cradles, 1):
            lang = self._owner_lang(i - 1)
            chosen = (self._realm_tongue.get(i - 1) or (None,) * 5)[4]
            crec = self._fresh(lang, ("city", f"C{i}"), "city")
            if chosen:
                crec["realm_tongue"] = chosen
            city = str(c.get("author_name") or crec["name"]).strip()
            crec["name"] = city
            out["cities"][f"C{i}"] = city
            self._record("cities", f"C{i}", crec)
            rrec = self._fresh(lang, ("realm", f"C{i}"), "realm")
            if chosen:
                rrec["realm_tongue"] = chosen
            out["realms"][f"C{i}"] = rrec["name"]
            self._record("realms", f"C{i}", rrec)
            demonym_records.append({
                "id": f"C{i}", "language": lang, "city": city,
                "realm_stem": rrec.get("stem") or rrec["name"],
            })

        for cid, demo in resolve_unique_demonyms(demonym_records).items():
            out["demonyms"][cid] = demo
            out["peoples"][cid] = f"the {demo}"
            out["cultures"][cid] = f"The {demo}"

        # Realm ownership includes secondary seats as minor polities.  Older
        # builds gave those cells owner IDs but no name anywhere else in the
        # product. Name them by the same stable C<owner> key the atlas uses,
        # while keeping their already-generated secondary-city name as capital.
        realm_seats = list(getattr(settle, "realm_seats", []) or []) \
            if settle is not None else []
        for owner, seat in enumerate(realm_seats[len(self.civ.cradles):],
                                     len(self.civ.cradles) + 1):
            key = f"C{owner}"
            # A local rebuild: a realm speaks the tongue of its saved seat,
            # as a hearth keeps its own (world/local_peoples.py).
            chosen = (self._realm_tongue.get(owner - 1) or (None,) * 5)[4]
            if chosen:
                lang = self._owner_lang(owner - 1)
            else:
                lang = self._hearth_lang_at(*getattr(self, "_held_realm_seats", {}).get(
                    key, (seat["row"], seat["col"])))
            rrec = self._fresh(lang, ("minor-realm", key), "realm")
            if chosen:
                rrec["realm_tongue"] = chosen
            out["realms"][key] = rrec["name"]
            out["languages"][key] = lang.key
            self._record("realms", key, rrec)
        for i, c in enumerate(self.civ.secondary, 1):
            key = f"s{i}"
            lang, chosen = self._place_lang(c["row"], c["col"], "city")
            rec = self._fresh(lang, ("city", key), "city")
            if chosen:
                rec["realm_tongue"] = chosen
            rec["name"] = str(c.get("author_name") or rec["name"]).strip()
            out["cities"][key] = rec["name"]
            self._record("cities", key, rec)
        for i, c in enumerate(getattr(self.civ, "towns", []), 1):
            key = f"t{i}"
            lang, chosen = self._place_lang(c["row"], c["col"], "city")
            rec = self._fresh(lang, ("city", key), "city")
            if chosen:
                rec["realm_tongue"] = chosen
            rec["name"] = str(c.get("author_name") or rec["name"]).strip()
            out["cities"][key] = rec["name"]
            self._record("cities", key, rec)

        if fantasy is not None:
            for i, r in enumerate(getattr(fantasy, "regions", []), 1):
                # Author-placed story pins keep the name the author gave them.
                if r.get("custom_lore") or r.get("author_named"):
                    out["powers"][f"P{i}"] = r.get("name", f"Site {i}")
                    continue
                # Places of power take the old tongue, not the local one --
                # they are older than whoever lives near them now.
                # The generic has to match the thing: a maelstrom called an
                # "Ash Waste" or a silverwood called "Cinders" reads as a bug,
                # because it is one.
                gen = {"firelands": "desert", "ashland": "desert",
                       "glasswaste": "desert", "blightland": "desert",
                       "feywood": "forest", "fungal": "forest",
                       "frostbound": "range", "skyland": "range",
                       "maelstrom": "sea", "sunken": "sea"}.get(r["kind"], "desert")
                prec = self._fresh(self.ancient, ("power", f"P{i}"), gen)
                out["powers"][f"P{i}"] = prec["name"]
                self._record("powers", f"P{i}", prec)

        # A smaller river whose valley the sea drowned, so its firth or ria
        # carries its name. Named after everything above: every name drawn
        # joins the record later draws avoid, so whichever rivers the sea
        # drowned, no other place's name changes.
        for i, rec in enumerate(stats.get("rivers", []), 1):
            if rec.get("drowned"):
                r, c = _rc(rec)
                out["rivers"][f"R{i}"] = self.name("river", f"R{i}", r, c, bucket="rivers")

        out["etymology"] = self.etymology
        # What each tongue is, for the gazetteer's lexicon appendix and the
        # Compendium's Tongues page. Only the families actually spoken here.
        spoken = {lg.key for lg in self.languages_in_use()}
        if not getattr(self.cfg, "generated_languages", True):
            # Keep authored tongues even before their first settlement exists.
            spoken = self.requested_tongues.union(installed_specs(), _LEXICON_SPECS.get() or {})
            for choice in self.realm_tongues.values():
                spoken.update(choice[field] for field in ("family", "also") if choice.get(field))
            out["languages"] = {seat: key for seat, key in out["languages"].items() if key in spoken}
        out["tongues"] = {}
        specs = family_specs()
        for k in family_order():
            if k not in spoken:
                continue
            hearth_ids = [self.hearth_ids[i] for i, lg in enumerate(self.hearth_lang)
                          if lg.key == k]
            out["tongues"][k] = {
                "label": family_label(k),
                "blurb": specs[k]["blurb"],
                "stress": specs[k].get("stress", "penultimate"),
                "custom": k not in FAMILIES,
                **({"meaning_scope": "invented", "sound_description": specs[k]["sound_description"]}
                   if specs[k].get("meaning_scope") == "invented" else {}),
                **({"sounds": _describe_sounds(specs[k]["sounds"]),
                    "sound_rules": _sound_rule_lines(specs[k]["sounds"])}
                   if specs[k].get("sounds") else {}),
                # A daughter tongue's line and the changes that made it.
                **({"parent": family_label(specs[k]["parent"])}
                   if specs[k].get("parent") in specs else {}),
                **({"changes": [_write_change(rule) for rule in specs[k]["changes"]]}
                   if specs[k].get("changes") else {}),
                **({"grammar": specs[k]["tongue"]["grammar"]}
                   if (specs[k].get("tongue") or {}).get("grammar") else {}),
                # IDs remain useful provenance, but prose consumes the
                # separately stored names through resolve_hearth_display_names.
                "hearth_ids": hearth_ids,
                **({"realm_ids": realm_ids} if (realm_ids := sorted(
                    (entry[4] for entry in self._realm_tongue.values()
                     if entry[0].key == k or (entry[1] is not None and entry[1].key == k)),
                    key=lambda value: int(value[1:]))) else {}),
                "hearth_names": [out["cities"].get(
                    feature_id, f"Hearth {int(feature_id[1:])}")
                    for feature_id in hearth_ids],
                "loans": sorted({lg.loan_from for lg in self.languages_in_use()
                                 if lg.key == k and lg.loan_from}),
            }
        self.named = out
        return out
