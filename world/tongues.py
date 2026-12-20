"""Tongues: language families an author defines, not just picks.

CartoVox defaults to six families, with additional explicit inspirations. An author with an
empire in mind usually has real sounds in mind -- "French, Russian and a
little Latin", "Old English with Spanish and Cherokee" -- and until now had
nowhere to say so. A tongue is that request made concrete: a blend of
*flavours* from a library of real-language-inspired sound systems, each
with its own morphemes, joins and stress, plus any words the author wants
the language to contain. The blend compiles into exactly the family spec
the naming engine already reads, so a tongue names rivers, cities and
realms with the same care as the built-in six, appears in the Compendium's
Tongues page, and can be locked to a realm on the realm roster.

The flavours are inspirations, not dictionaries of real places. Legacy flavours
include borrowed common words; new styles use original roots with explicitly
fictional glosses. The engine's usual sayability, type-fit and famous-name
review gates apply to everything they build.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

import numpy as np

from .given_forms import normalise as normalise_given_forms, samples as given_samples
from .names import _parse_lex
from . import sound_changes
from .tongue_sounds import (describe as describe_sounds, guide as sound_guide,
                            normalise_sounds, readiness_notes, ready as sounds_ready,
                            respell, rules as sound_rules, writes_acute)

#: A tongue's key in the family tables. Keys are ``tongue:<slug>`` so they
#: can never collide with an installed family.
KEY_PREFIX = "tongue:"
MAX_TONGUES = 8
MAX_SAMPLES = 24
MAX_GRAMMAR_CHARS = 1200
MAX_WEIGHT = 3.0
#: How many generations a daughter tongue may sit below its eldest ancestor.
MAX_GENERATIONS = 4
#: How many parent-and-daughter word pairs a preview shows.
COGNATES_SHOWN = 8
#: How many morphemes a blended bank aims to hold; a flavour keeps at least
#: a few whatever its weight, so a "little Latin" still shows.
BANK_TARGET = 30
MIN_PER_FLAVOUR = 3

_GENERIC_DEFAULT = {
    "range": ["Mountains", "Heights", "Range"],
    "river": ["River", "Water"],
    "sea": ["Sea", "Waters"],
    "gulf": ["Gulf", "Bay"],
    "bay": ["Bay", "Cove"],
    "strait": ["Strait", "Narrows"],
    "forest": ["Forest", "Wood"],
    "desert": ["Desert", "Waste"],
    "lake": ["Lake", "Mere"],
    "realm": ["Realm", "Kingdom"],
}

FLAVOURS: Dict[str, Dict[str, Any]] = {
    "french": {
        "label": "French",
        "blurb": "Soft codas, nasal vowels, saints and castles on every hill.",
        "stress": "final",
        "apostrophe": 0.0,
        "joiners": ("", "", "-"),
        "max_cluster": 3, "hard_cluster": 4,
        "fill_vowels": ("e", "a", "o"),
        "min_len": 5, "max_len": 13,
        "patterns": (("prefix", "stem"), ("stem", "suffix"), ("prefix", "stem", "suffix"),
                     ("prefix", "suffix")),
        "generic": {"range": ["Monts", "Massif", "Heights"], "river": ["River", "Rivière"],
                    "sea": ["Sea", "Mer"], "gulf": ["Gulf", "Golfe"], "bay": ["Bay", "Baie"],
                    "strait": ["Strait", "Passage"], "forest": ["Forest", "Bois"],
                    "desert": ["Desert", "Landes"], "lake": ["Lake", "Lac"],
                    "realm": ["Kingdom", "Duchy", "Comté"]},
        "prefixes": """
beau|fair|sun,white,power
mont|hill|stone,land
val|valley|land,water
roche|rock|stone
clair|bright|sun,white
haut|high|sky,stone
vieux|old|time
neuf|new|time,craft
grand|great|power,land
noir|black|dark,night
blanc|white|white,ice
sauve|wild|plant,land
saint|hallowed|sacred
fleur|flower|plant
pont|bridge|water,craft,trade
""",
        "stems": """
ville|town|land,trade
bourg|walled town|land,war,trade
fort|stronghold|war,stone
mer|the sea|water
champ|field|land,plant
lac|lake|water
bois|wood|plant
rive|riverbank|water,land
tour|tower|stone,power
brume|mist|air,water
lune|moon|night,sky
soleil|sun|sun,fire
pierre|stone|stone
gard|watch|war,power
cour|court|power,trade
""",
        "suffixes": """
ac|place|land
ay|meadow-place|land,plant
eux|abundance|plant,water
ois|people's|power
ette|little one|craft
onne|great one|power
ières|many-place|land
euil|clearing|plant,land
ançon|stronghold|war
mont|hill|stone
""",
    },
    "russian": {
        "label": "Russian",
        "blurb": "Consonant clusters, palatal endings, winter in every second word.",
        "stress": "penultimate",
        "apostrophe": 0.0,
        "joiners": ("", "o", ""),
        "max_cluster": 4, "hard_cluster": 5,
        "fill_vowels": ("o", "a", "e"),
        "min_len": 5, "max_len": 14,
        "patterns": (("prefix", "stem"), ("stem", "suffix"), ("prefix", "stem", "suffix"),
                     ("prefix", "suffix")),
        "generic": {"range": ["Mountains", "Ridge", "Heights"], "river": ["River", "Reka"],
                    "sea": ["Sea", "More"], "gulf": ["Gulf", "Zaliv"], "bay": ["Bay", "Guba"],
                    "strait": ["Strait", "Proliv"], "forest": ["Forest", "Taiga"],
                    "desert": ["Steppe", "Waste"], "lake": ["Lake", "Ozero"],
                    "realm": ["Tsardom", "Principality", "Realm"]},
        "prefixes": """
novo|new|time,craft
star|old|time
krasno|red, beautiful|fire,blood,sun
bel|white|white,ice
cherno|black|dark,night
zlato|golden|sun,craft,trade
sever|northern|ice,land
velik|great|power
tikho|quiet|air,water
zhelez|iron|craft,war
sneg|snow|ice,white
vysok|high|sky,stone
svet|light|sun,sacred
volko|wolf|war,blood
mor|sea-|water
""",
        "stems": """
grad|city|land,power,trade
gorod|town|land,trade
gora|mountain|stone,sky
reka|river|water
ozer|lake|water
les|forest|plant
pole|open field|land
most|bridge|water,craft,trade
kamen|stone|stone
ogon|fire|fire
zima|winter|ice,time
volna|wave|water
zvezda|star|sky,night,sacred
kreml|citadel|war,stone,power
step|steppe|land,dry
""",
        "suffixes": """
sk|place|land
ov|holding|power
ovo|estate|land
insk|river-place|water
ich|son|blood
aya|homeland|land
oye|holding|land
grad|city|land,power
burg|fortress town|war,land
vka|little place|land
""",
    },
    "latin": {
        "label": "Latin",
        "blurb": "Marble vowels, -ium and -ensis, roads and legions and aqueducts.",
        "stress": "penultimate",
        "apostrophe": 0.0,
        "joiners": ("", "i", ""),
        "max_cluster": 3, "hard_cluster": 4,
        "fill_vowels": ("i", "a", "u"),
        "min_len": 5, "max_len": 13,
        "patterns": (("prefix", "stem"), ("stem", "suffix"), ("prefix", "stem", "suffix"),
                     ("prefix", "suffix")),
        "generic": {"range": ["Montes", "Alpes", "Heights"], "river": ["River", "Flumen"],
                    "sea": ["Sea", "Mare"], "gulf": ["Gulf", "Sinus"], "bay": ["Bay", "Portus"],
                    "strait": ["Strait", "Fretum"], "forest": ["Forest", "Silva"],
                    "desert": ["Desert", "Solitudo"], "lake": ["Lake", "Lacus"],
                    "realm": ["Republic", "Imperium", "Provincia"]},
        "prefixes": """
aqua|water|water
alta|high|sky,stone
nova|new|time,craft
castra|camp|war
vall|rampart|war,stone
mont|mountain|stone
aur|gold|sun,craft,trade
luc|light|sun,sacred
sol|sun|sun,fire
terra|earth|land
magna|great|power
prima|first|time,power
ferr|iron|craft,war
umbra|shade|dark,night
sacra|holy|sacred
""",
        "stems": """
flumen|river|water
silva|forest|plant
lacus|lake|water
mare|sea|water
urbs|city|land,power,trade
porta|gate|war,trade
ignis|fire|fire
petra|rock|stone
arx|citadel|war,stone,power
via|road|trade,land
templum|temple|sacred
ventus|wind|air,sky
nox|night|night,dark
stella|star|sky,sacred
campus|plain|land
""",
        "suffixes": """
ium|place|land
ia|land|land
ana|holding|power
ensis|native place|land
orum|people's|power,blood
ona|great town|land,trade
inum|the town|land
ates|folk|blood
etum|grove|plant
ensia|the province|land,power
""",
    },
    "old_english": {
        "label": "Old English",
        "blurb": "Burh and ford and leah; a thane's country of homesteads and hedges.",
        "stress": "initial",
        "apostrophe": 0.0,
        "joiners": ("", "", ""),
        "max_cluster": 3, "hard_cluster": 5,
        "fill_vowels": ("e", "a", "o"),
        "min_len": 5, "max_len": 13,
        "patterns": (("prefix", "stem"), ("stem", "suffix"), ("stem", "stem"),
                     ("prefix", "stem", "suffix")),
        "generic": {"range": ["Fells", "Downs", "Heights"], "river": ["Water", "Burn", "River"],
                    "sea": ["Sea", "Deep"], "gulf": ["Firth", "Gulf"], "bay": ["Bay", "Haven"],
                    "strait": ["Narrows", "Sound"], "forest": ["Weald", "Wood", "Forest"],
                    "desert": ["Waste", "Heath"], "lake": ["Mere", "Water"],
                    "realm": ["Kingdom", "Earldom", "Shire"]},
        "prefixes": """
aethel|noble|power,blood
east|eastern|sun,land
west|western|land,night
north|northern|ice,land
suth|southern|sun,land
wulf|wolf|war,blood
aelf|elf|sacred,void
eald|old|time
hwit|white|white,ice
blaec|black|dark,night
stan|stone|stone
beorg|hill|stone,land
grene|green|plant
mere|lake|water
cyne|royal|power
""",
        "stems": """
burh|fortified place|war,land,power
tun|enclosure|land
ham|homestead|land
wic|dwelling|land,trade
ford|river crossing|water,trade
leah|clearing|plant,land
dun|hill|stone,land
wudu|wood|plant
feld|open land|land
brycg|bridge|water,craft
sae|sea|water
heorot|hart|plant,land
fyr|fire|fire
hyll|hill|stone
weald|high forest|plant
""",
        "suffixes": """
ing|folk|blood
ley|clearing|plant,land
worth|enclosure|land
stead|place|land
thorpe|outlying farm|land
by|farmstead|land
wick|dwelling|land,trade
mouth|river mouth|water
bury|fort|war,land
combe|valley|land,water
""",
    },
    "spanish": {
        "label": "Spanish",
        "blurb": "Open vowels and rolling r's; saints, sierras and rivers of gold.",
        "stress": "penultimate",
        "apostrophe": 0.0,
        "joiners": ("", "", "-"),
        "max_cluster": 2, "hard_cluster": 4,
        "fill_vowels": ("a", "o", "e"),
        "min_len": 5, "max_len": 14,
        "patterns": (("prefix", "stem"), ("stem", "suffix"), ("prefix", "stem", "suffix"),
                     ("prefix", "suffix")),
        "generic": {"range": ["Sierra", "Cordillera", "Heights"], "river": ["River", "Río"],
                    "sea": ["Sea", "Mar"], "gulf": ["Gulf", "Golfo"], "bay": ["Bay", "Bahía"],
                    "strait": ["Strait", "Estrecho"], "forest": ["Forest", "Selva"],
                    "desert": ["Desert", "Desierto"], "lake": ["Lake", "Laguna"],
                    "realm": ["Kingdom", "Reino", "Marquesado"]},
        "prefixes": """
villa|town|land,trade
monte|mountain|stone
puerto|harbour|water,trade
rio|river|water
sierra|range|stone,sky
alta|high|sky,stone
buena|good|sun,sacred
cabo|cape|water,land
tierra|land|land
vega|fertile plain|land,plant
santa|holy|sacred
nueva|new|time,craft
""",
        "stems": """
verde|green|plant
real|royal|power
mar|sea|water
sol|sun|sun,fire
luna|moon|night,sky
fuego|fire|fire
piedra|stone|stone
campo|field|land
rosa|rose|plant
oro|gold|sun,craft,trade
cruz|cross|sacred
lobo|wolf|war,blood
nieve|snow|ice,white
sombra|shadow|dark,night
fuente|spring|water
""",
        "suffixes": """
illa|little one|craft
ejo|old place|time,land
ares|many-place|land
ona|great|power
ita|little one|craft
ada|expanse|land
oso|abounding|plant,water
ero|workplace|craft,trade
uela|small town|land
ente|flow|water
""",
    },
    "cherokee": {
        "label": "Cherokee",
        "blurb": "Every syllable open; water, bear and mountain as the oldest words.",
        "stress": "penultimate",
        "apostrophe": 0.0,
        "joiners": ("", "", ""),
        "max_cluster": 2, "hard_cluster": 3,
        "fill_vowels": ("a", "i", "u"),
        "min_len": 5, "max_len": 12,
        "open_syllable": True,
        "patterns": (("prefix", "stem"), ("stem", "suffix"), ("stem", "stem"),
                     ("prefix", "stem", "suffix")),
        "generic": {"range": ["Mountains", "Heights"], "river": ["River", "Water"],
                    "sea": ["Sea", "Great Water"], "gulf": ["Gulf", "Bay"], "bay": ["Bay", "Cove"],
                    "strait": ["Narrows", "Passage"], "forest": ["Forest", "Wood"],
                    "desert": ["Waste", "Dry Land"], "lake": ["Lake", "Still Water"],
                    "realm": ["Nation", "Country", "Towns"]},
        "prefixes": """
ama|water|water
gola|winter|ice,time
unega|white|white,ice
kanu|hawk|sky,air
galv|sky|sky
atsila|fire|fire
nvya|rock|stone
equa|great|power
usdi|little one|craft
gigage|red|blood,fire
sakoni|blue|water,sky
udalv|rain|water,air
elohi|earth|land
noqui|star|sky,night,sacred
""",
        "stems": """
yona|bear|war,land
awi|deer|plant,land
tsula|fox|craft,dark
tali|two|time
dohi|peace|sacred
nuna|hill|stone,land
wado|thanks|sacred
tsisqua|bird|sky,air
inali|black fox|dark,night
gadugi|shared labour|craft,power
uweyv|river|water
odalv|mountain|stone,sky
sali|persimmon|plant
ugidali|feather|sky,sacred
kamama|butterfly|air,plant
""",
        "suffixes": """
yi|place|land
hi|dwelling|land
ni|waterside|water,land
sdi|small place|land
ya|true heart|sacred
lv|gathering|land,power
ge|kin|power,blood
nvyi|rock place|stone
sgi|the people|blood
di|road|land,trade
""",
    },
    "greek": {
        "label": "Greek",
        "blurb": "Polis and nesos, philosophers' compounds, islands strung on light.",
        "stress": "antepenultimate",
        "apostrophe": 0.0,
        "joiners": ("", "o", ""),
        "max_cluster": 3, "hard_cluster": 4,
        "fill_vowels": ("o", "a", "i"),
        "min_len": 5, "max_len": 14,
        "patterns": (("prefix", "stem"), ("stem", "suffix"), ("prefix", "stem", "suffix"),
                     ("prefix", "suffix")),
        "generic": {"range": ["Mountains", "Oros", "Heights"], "river": ["River", "Potamos"],
                    "sea": ["Sea", "Pelagos"], "gulf": ["Gulf", "Kolpos"], "bay": ["Bay", "Ormos"],
                    "strait": ["Strait", "Porthmos"], "forest": ["Forest", "Hyle"],
                    "desert": ["Desert", "Eremos"], "lake": ["Lake", "Limne"],
                    "realm": ["League", "Kingdom", "Archonate"]},
        "prefixes": """
neo|new|time,craft
palaio|old|time
mega|great|power
kalli|beautiful|sun,white
chryso|golden|sun,craft,trade
thalasso|sea-|water
petro|rock|stone
helio|sun|sun,fire
nykto|night|night,dark
pyro|fire|fire
leuko|white|white,ice
anemo|wind|air,sky
hiero|holy|sacred
""",
        "stems": """
polis|city|land,power,trade
nesos|island|land,water
potamos|river|water
oros|mountain|stone,sky
limne|lake|water
pyrgos|tower|stone,war
hodos|road|trade,land
chora|country|land
thalassa|sea|water
astron|star|sky,night,sacred
drys|oak|plant
akra|headland|land,water
naos|temple|sacred
""",
        "suffixes": """
ia|land|land
os|ground|land
ion|place|land
eia|realm|power
ikos|kin|power,blood
opolis|city|land,trade
ene|people's|blood
issa|the great|power
antheia|flowering|plant
ida|daughter|blood
""",
    },
    "norse": {
        "label": "Old Norse",
        "blurb": "Fjords, holms and sagas; every name a small hard weather.",
        "stress": "initial",
        "apostrophe": 0.0,
        "joiners": ("", "", ""),
        "max_cluster": 3, "hard_cluster": 4,
        "fill_vowels": ("a", "e", "i"),
        "min_len": 5, "max_len": 13,
        "patterns": (("prefix", "stem"), ("stem", "suffix"), ("stem", "stem"),
                     ("prefix", "stem", "suffix")),
        "generic": {"range": ["Fells", "Fjell", "Heights"], "river": ["River", "Elv"],
                    "sea": ["Sea", "Hav"], "gulf": ["Fjord", "Gulf"], "bay": ["Vik", "Bay"],
                    "strait": ["Sund", "Strait"], "forest": ["Skog", "Forest"],
                    "desert": ["Waste", "Heath"], "lake": ["Vatn", "Lake"],
                    "realm": ["Jarldom", "Kingdom", "Thing"]},
        "prefixes": """
sol|sun|sun
storm|tempest|air,sky
ulf|wolf|war,blood
bjorn|bear|war,land
frost|rime|ice,air
gull|gold|sun,craft,trade
myrk|dark|dark,night
hvit|white|white,ice
jarn|iron|craft,war
aust|east|sun,land
vest|west|land,night
helg|holy|sacred
lang|long|land,time
""",
        "stems": """
fjord|inlet|water,land
vik|bay|water
holm|islet|land,water
stad|stead|land
berg|mountain|stone
dal|valley|land
nes|headland|land,water
ey|island|land,water
fell|fell|stone,sky
gard|enclosure|land,war
vatn|lake|water
skog|forest|plant
eld|fire|fire
""",
        "suffixes": """
by|farm|land
vik|bay|water
stad|place|land
heim|home|land
fjord|inlet|water
ness|headland|land,water
dal|valley|land
holm|islet|land,water
thing|assembly|power
vang|meadow|plant,land
""",
    },
    "arabic": {
        "label": "Arabic",
        "blurb": "A bound article, emphatic consonants, wells and walls and stars.",
        "stress": "penultimate",
        "apostrophe": 0.15,
        "joiners": ("", "-", ""),
        "max_cluster": 2, "hard_cluster": 4,
        "fill_vowels": ("a", "i", "u"),
        "min_len": 5, "max_len": 13,
        "article": ("al-", "al-", "el-"),
        "article_chance": 0.35,
        "patterns": (("prefix", "stem"), ("stem", "suffix"), ("prefix", "stem", "suffix"),
                     ("prefix", "suffix")),
        "generic": {"range": ["Jabal", "Mountains", "Heights"], "river": ["Nahr", "River"],
                    "sea": ["Bahr", "Sea"], "gulf": ["Khalij", "Gulf"], "bay": ["Bay", "Cove"],
                    "strait": ["Strait", "Bab"], "forest": ["Forest", "Grove"],
                    "desert": ["Sahra", "Desert", "Erg"], "lake": ["Lake", "Buhayra"],
                    "realm": ["Sultanate", "Emirate", "Caliphate"]},
        "prefixes": """
bahr|sea|water
jabal|mountain|stone,sky
wadi|dry riverbed|water,dry,sand
qasr|palace|power,stone
bab|gate|war,trade
nahr|river|water
ras|headland|land,water
ain|spring|water
dar|house|land,power
kaf|cliff|stone
nur|light|sun,sacred
qamar|moon|night,sky
""",
        "stems": """
madina|city|land,trade,power
sahra|desert|sand,dry
najm|star|sky,night,sacred
rimal|sands|sand,dry
hisn|fortress|war,stone
suq|market|trade
nakhl|palm|plant,water
saqr|falcon|sky,air,war
dhahab|gold|sun,craft,trade
layl|night|night,dark
rih|wind|air,sky
hajar|stone|stone
""",
        "suffixes": """
iyah|domain|land,power
an|the place|land
abad|settlement|land
ayn|two springs|water
iya|the region|land
at|host|land,power
ah|greatness|power
ain|the well|water
""",
    },
    "japanese": {
        "label": "Japanese",
        "blurb": "Mountain-river-island in clean open syllables, moon and blossom.",
        "stress": "initial",
        "apostrophe": 0.0,
        "joiners": ("", "", ""),
        "max_cluster": 1, "hard_cluster": 3,
        "fill_vowels": ("a", "i", "o"),
        "min_len": 4, "max_len": 11,
        "open_syllable": True,
        "patterns": (("prefix", "stem"), ("stem", "suffix"), ("stem", "stem"),
                     ("prefix", "stem", "suffix")),
        "generic": {"range": ["Mountains", "Sanmyaku"], "river": ["River", "Kawa"],
                    "sea": ["Sea", "Umi"], "gulf": ["Gulf", "Wan"], "bay": ["Bay", "Ura"],
                    "strait": ["Strait", "Kaikyo"], "forest": ["Forest", "Mori"],
                    "desert": ["Waste", "Sabaku"], "lake": ["Lake", "Ko"],
                    "realm": ["Province", "Shogunate", "Domain"]},
        "prefixes": """
kita|north|ice,land
minami|south|sun,land
higashi|east|sun
nishi|west|night
oo|great|power
ko|little one|craft
aka|red|fire,blood
shiro|white|white,ice
kuro|black|dark,night
hoshi|star|sky,night,sacred
tsuki|moon|night,sky
hana|blossom|plant
""",
        "stems": """
yama|mountain|stone,sky
kawa|river|water
shima|island|land,water
mori|forest|plant
umi|sea|water
saki|cape|land,water
hara|plain|land
mizu|water|water
ishi|stone|stone
hi|fire|fire
kaze|wind|air,sky
yuki|snow|ice,white
tani|valley|land
""",
        "suffixes": """
saki|cape|land,water
gawa|river|water
yama|mountain|stone
mura|village|land
machi|town|land,trade
no|ground|land
shima|island|land,water
hama|beach|water,sand
ji|temple|sacred
zaki|headland|land
""",
    },
}
from .naming_styles import MEANING_NOTE, STYLES as _NAMING_STYLES
FLAVOURS.update(_NAMING_STYLES)
# Shipped tongues (world/shipped_tongues.py) lend their sound as a flavour
# too, learned from their own words, so a blend can take "a little Enochian".
from . import shipped_tongues
for _shipped_id in shipped_tongues.SHIPPED:
    FLAVOURS[_shipped_id] = shipped_tongues.flavour(_shipped_id)
FLAVOUR_IDS = tuple(FLAVOURS)

#: Words an author may type in a theme sentence and mean a flavour by.
FLAVOUR_ALIASES = {
    "french": "french", "france": "french", "gaulish": "french", "gallic": "french",
    "russian": "russian", "russia": "russian", "slavic": "russian", "slav": "russian",
    "latin": "latin", "roman": "latin", "rome": "latin",
    "old english": "old_english", "anglo-saxon": "old_english", "anglo saxon": "old_english",
    "saxon": "old_english", "english": "old_english",
    "spanish": "spanish", "spain": "spanish", "castilian": "spanish", "iberian": "spanish",
    "cherokee": "cherokee", "tsalagi": "cherokee",
    "greek": "greek", "hellenic": "greek", "greece": "greek", "byzantine": "greek",
    "norse": "norse", "old norse": "norse", "viking": "norse", "icelandic": "norse",
    "norwegian": "norse", "scandinavian": "norse",
    "arabic": "arabic", "arab": "arabic", "moorish": "arabic",
    "japanese": "japanese", "japan": "japanese", "nihon": "japanese",
    "malay": "malay", "malay-inspired": "malay",
    "filipino": "tagalog", "tagalog": "tagalog", "tagalog-inspired": "tagalog",
    "thai": "thai", "thai-inspired": "thai",
    "playful": "playful", "simlish": "playful", "simlish-like": "playful",
    "eldritch": "eldritch", "cthulhu": "eldritch", "cthulhu-like": "eldritch",
    "enochian": "enochian",
}

#: Words for the styles added in Delta V9. They name a flavour an author
#: picks (typing them on a tongue card sets its chips), but a saved tongue
#: without flavours never has them read out of its notes: one whose notes say
#: "an eldritch, guttural tongue" keeps the names it already had.
CHOSEN_ONLY_ALIASES = frozenset((
    "malay", "malay-inspired", "filipino", "tagalog", "tagalog-inspired", "thai", "thai-inspired",
    "playful", "simlish", "simlish-like", "eldritch", "cthulhu", "cthulhu-like", "enochian"))

_VOWEL = "aeiouy"


def flavour_catalog() -> List[Dict[str, str]]:
    return [{"id": key, "label": spec["label"], "blurb": spec["blurb"],
             **({"meaning_scope": "invented"} if spec.get("meaning_scope") == "invented" else {})}
            for key, spec in FLAVOURS.items()]


def slug(value: Any) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", str(value or "").strip().lower()).strip("-")
    return text[:40]


def key_for(tongue_id: str) -> str:
    return KEY_PREFIX + slug(tongue_id)


def is_tongue_key(key: Any) -> bool:
    return str(key or "").startswith(KEY_PREFIX)


def flavours_from_text(text: Any, *, saved: bool = False) -> Dict[str, float]:
    """Read a theme sentence for the flavours it names, in the order named.

    "French/Russian/Latin" gives all three; the first named leads. ``saved``
    reads a saved tongue's notes, which leave out ``CHOSEN_ONLY_ALIASES``.
    """
    lowered = " " + re.sub(r"[^a-z\s\-]+", " ", str(text or "").lower()) + " "
    positions: Dict[str, int] = {}
    for alias, flavour in sorted(FLAVOUR_ALIASES.items(), key=lambda kv: -len(kv[0])):
        if saved and alias in CHOSEN_ONLY_ALIASES:
            continue
        match = re.search(r"\b" + re.escape(alias) + r"\b", lowered)
        if match and (flavour not in positions or match.start() < positions[flavour]):
            positions[flavour] = match.start()
    ordered = sorted(positions.items(), key=lambda kv: kv[1])
    return {flavour: (2.0 if index == 0 else 1.0) for index, (flavour, _at) in enumerate(ordered)}


# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------

def normalise_tongue(raw: Any) -> Optional[Dict[str, Any]]:
    """One tongue as the brief stores it, or None when there is nothing usable."""
    if not isinstance(raw, Mapping):
        return None
    name = re.sub(r"\s+", " ", str(raw.get("name") or "")).strip()[:60]
    tongue_id = slug(raw.get("id") or name)
    if not tongue_id:
        return None
    flavours: Dict[str, float] = {}
    raw_flavours = raw.get("flavours")
    if isinstance(raw_flavours, Mapping):
        items = raw_flavours.items()
    elif isinstance(raw_flavours, (list, tuple)):
        items = [(item, 1.0) for item in raw_flavours]
    else:
        items = []
    for key, weight in items:
        flavour = FLAVOUR_ALIASES.get(str(key).strip().lower(), str(key).strip().lower())
        if flavour not in FLAVOURS:
            continue
        try:
            weight = float(weight)
        except (TypeError, ValueError):
            weight = 1.0
        if weight > 0:
            flavours[flavour] = float(min(MAX_WEIGHT, weight))
    if not flavours:
        flavours = flavours_from_text(raw.get("notes"), saved=True)
    samples: List[str] = []
    raw_samples = raw.get("samples")
    if isinstance(raw_samples, str):
        raw_samples = re.split(r"[,\n;]+", raw_samples)
    for item in raw_samples or []:
        word = re.sub(r"[^A-Za-z'\-]+", "", str(item)).strip("'-")
        if 2 <= len(word) <= 16 and word.lower() not in {s.lower() for s in samples}:
            samples.append(word)
        if len(samples) >= MAX_SAMPLES:
            break
    out = {
        "id": tongue_id,
        "name": name or tongue_id.replace("-", " ").title(),
        "flavours": flavours,
        "samples": samples,
        "notes": str(raw.get("notes") or "").strip()[:200],
    }
    # The author's own letters and syllable shapes (world/tongue_sounds.py),
    # kept even half-finished so typing them is never lost on save.
    sounds, _notes = normalise_sounds(raw.get("sounds"))
    if sounds:
        out["sounds"] = sounds
    # A daughter tongue: the tongue it descends from, and the sound changes
    # that turned that tongue's words into its own (world/sound_changes.py).
    parent = slug(raw.get("parent"))
    if parent and parent != tongue_id:
        out["parent"] = parent
    changes = sound_changes.clean(raw.get("changes"))
    if changes:
        out["changes"] = changes
    # One voice: the lesser flavours' roots said the leading flavour's way
    # (world/borrowing.py), so a blend sounds like one language rather than
    # a word from each. Off unless asked for, so a saved tongue keeps its words.
    if raw.get("one_voice") is True:
        out["one_voice"] = True
    # A language CartoVox ships (world/shipped_tongues.py): its whole
    # dictionary and its own way of being said come with it.
    if shipped_tongues.is_shipped(raw.get("shipped")):
        out["shipped"] = str(raw["shipped"])
    # The author's grammar sketch: word order, plurals, how a question is
    # asked. Read by people, not by the names: it travels to the tongue's
    # page and its dictionary.
    grammar = str(raw.get("grammar") or "").strip()[:MAX_GRAMMAR_CHARS]
    if grammar:
        out["grammar"] = grammar
    # The order a line said in it puts subject, object and verb in
    # (world/phrasebook.py gloss); unset, the tongue's key draws one.
    order = str(raw.get("word_order") or "").upper()
    if order in ("SVO", "SOV", "VSO"):
        out["word_order"] = order
    # Its given names' feminine, masculine and neutral endings, or that it
    # makes no distinction (world/given_forms.py); unset, it derives its own.
    forms = normalise_given_forms(raw.get("given_forms"))
    if forms:
        out["given_forms"] = forms
    return out


def normalise_tongues(raw: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen = set()
    for item in (raw if isinstance(raw, (list, tuple)) else []):
        tongue = normalise_tongue(item)
        if not tongue or tongue["id"] in seen:
            continue
        seen.add(tongue["id"])
        out.append(tongue)
        if len(out) >= MAX_TONGUES:
            break
    return out


# ---------------------------------------------------------------------------
# Compilation into a family spec
# ---------------------------------------------------------------------------

def _lex(flavour: str, bank: str) -> List[Dict[str, Any]]:
    rows = _parse_lex(FLAVOURS[flavour][bank])
    if FLAVOURS[flavour].get("meaning_scope") == "invented":
        return [{**row, "meaning_scope": "invented"} for row in rows]
    return rows


def _sample_morphemes(samples: Sequence[str]) -> Dict[str, List[Dict[str, Any]]]:
    """The author's own words, as morphemes the engine can build with.

    Each sample is a stem in its own right. A long one also lends its
    opening and its ending, so the language grows around the sounds the
    author chose rather than merely quoting them.
    """
    prefixes, stems, suffixes = [], [], []
    broad = ("land", "water", "sky", "power", "sacred")
    for word in samples:
        low = word.lower()
        stems.append({"form": low, "meaning": "an author's word", "tags": broad})
        if len(low) >= 6:
            cut = next((i for i in range(2, len(low) - 2) if low[i] in _VOWEL and low[i + 1] not in _VOWEL), None)
            if cut is not None:
                prefixes.append({"form": low[:cut + 1], "meaning": f"{word}'s root", "tags": broad})
                tail = low[cut + 1:]
                if 2 <= len(tail) <= 5:
                    suffixes.append({"form": tail, "meaning": f"{word}'s ending", "tags": broad})
    return {"prefixes": prefixes, "stems": stems, "suffixes": suffixes}


def _blend_bank(rng: np.random.Generator, weights: Mapping[str, float], bank: str,
                extra: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    total = sum(weights.values()) or 1.0
    chosen: List[Dict[str, Any]] = []
    seen = set()
    for flavour, weight in weights.items():
        pool = _lex(flavour, bank)
        want = max(MIN_PER_FLAVOUR, int(round(BANK_TARGET * weight / total)))
        want = min(want, len(pool))
        index = rng.choice(len(pool), size=want, replace=False)
        for i in sorted(index):
            morpheme = pool[i]
            if morpheme["form"] in seen:
                continue
            seen.add(morpheme["form"])
            chosen.append(morpheme)
    for morpheme in extra:
        if morpheme["form"] not in seen:
            seen.add(morpheme["form"])
            chosen.append(morpheme)
    return chosen


def _weighted_mode(weights: Mapping[str, float], field: str, default: Any) -> Any:
    tally: Dict[Any, float] = {}
    for flavour, weight in weights.items():
        value = FLAVOURS[flavour].get(field, default)
        tally[value] = tally.get(value, 0.0) + weight
    return max(tally.items(), key=lambda kv: kv[1])[0] if tally else default


def _weighted_mean(weights: Mapping[str, float], field: str, default: float) -> float:
    total = sum(weights.values()) or 1.0
    return sum(FLAVOURS[f].get(field, default) * w for f, w in weights.items()) / total


def _kin(tongues: Optional[Iterable[Mapping[str, Any]]]) -> Dict[str, Dict[str, Any]]:
    return {row["id"]: row for row in normalise_tongues(list(tongues or []))}


def parent_of(tongue: Mapping[str, Any], kin: Mapping[str, Mapping[str, Any]],
              depth: int = 0) -> Optional[Mapping[str, Any]]:
    """The tongue this one descends from, when it is one of ``kin`` and the
    line back to the eldest neither loops nor runs too deep."""
    parent = kin.get(str(tongue.get("parent") or ""))
    if not parent or parent["id"] == tongue["id"]:
        return None
    seen = {tongue["id"]}
    step = parent
    for _generation in range(MAX_GENERATIONS - depth):
        if step["id"] in seen:
            return None
        seen.add(step["id"])
        step = kin.get(str(step.get("parent") or ""))
        if not step:
            return parent
    return None


def build_family(tongue: Mapping[str, Any],
                 kin: Optional[Mapping[str, Mapping[str, Any]]] = None,
                 _depth: int = 0) -> Dict[str, Any]:
    """Compile a normalised tongue into the spec the naming engine reads.

    ``kin`` is every tongue of the same brief by id, for a daughter tongue
    to find the one it descends from.
    """
    tongue = normalise_tongue(tongue) or {"id": "tongue", "name": "Tongue",
                                          "flavours": {}, "samples": [], "notes": ""}
    parent = parent_of(tongue, kin or {}, _depth)
    if parent is not None:
        return _build_daughter(tongue, parent, kin or {}, _depth)
    spec = _build_own(tongue)
    _change_sounds(spec, tongue)
    return spec


def _build_daughter(tongue: Mapping[str, Any], parent: Mapping[str, Any],
                    kin: Mapping[str, Mapping[str, Any]], depth: int) -> Dict[str, Any]:
    """A tongue descended from another: the parent's roots, meanings and
    customs, every root changed by the daughter's sound changes, so each
    word is a cognate of the parent's -- the same word, changed the same way
    everywhere -- and the daughter's own sample words beside them."""
    spec = build_family(parent, kin, depth + 1)
    spec = {**spec, "tongue": tongue, "label": tongue["name"],
            "blurb": f"{tongue['name']}: descended from {parent['name']}. "
                     + str(spec.get("blurb") or "").split(". ", 1)[-1],
            "parent": key_for(parent["id"])}
    own = _sample_morphemes(tongue["samples"])
    for bank in ("prefixes", "stems", "suffixes"):
        spec[bank] = [dict(m) for m in spec[bank]]
    _change_sounds(spec, tongue)
    for bank in ("prefixes", "stems", "suffixes"):
        known = {m["form"] for m in spec[bank]}
        spec[bank] += [m for m in own[bank] if m["form"] not in known]
    sounds = tongue.get("sounds") or {}
    if sounds.get("stress"):
        spec["stress"] = sounds["stress"]
    if sounds.get("accent") and not writes_acute(spec.get("sounds") or sounds):
        spec["accent"] = True
    return spec


def _change_sounds(spec: Dict[str, Any], tongue: Mapping[str, Any]) -> None:
    """Apply the tongue's sound changes to every root it was given, keeping
    each root's earlier spelling as ``was`` for the cognate list. The
    author's own sample words are theirs and stay as typed."""
    rules, _notes = sound_changes.parse(tongue.get("changes"))
    if not rules:
        return
    sounds = spec.get("sounds")
    vowels = list((sounds or {}).get("vowels") or sound_changes.DEFAULT_VOWELS)
    authored = {m["form"] for bank in _sample_morphemes(tongue["samples"]).values() for m in bank}
    for bank in ("prefixes", "stems", "suffixes"):
        changed = []
        for morpheme in spec[bank]:
            form = morpheme["form"]
            new = form if form in authored else sound_changes.apply(form, rules, vowels)
            if len(new) < 2:
                new = form          # a rule may not wear a root away entirely
            changed.append({**morpheme, "form": new, **({"was": form} if new != form else {})})
        spec[bank] = changed
    if sounds:
        # A changed sound the inventory did not have is a letter it has now,
        # so the tongue's syllables and stress still read every word.
        consonants, new_vowels = sound_changes.new_letters(rules, vowels)
        spec["sounds"] = {**sounds,
                          "consonants": list(sounds.get("consonants") or [])
                          + [c for c in consonants if c not in (sounds.get("consonants") or [])],
                          "vowels": list(sounds.get("vowels") or [])
                          + [v for v in new_vowels if v not in (sounds.get("vowels") or [])]}
    spec["changes"] = [dict(rule) for rule in rules]


def _build_own(tongue: Mapping[str, Any]) -> Dict[str, Any]:
    """A tongue blended from its own flavours, samples and sounds."""
    weights = dict(tongue["flavours"]) or {"latin": 1.0}
    ordered = sorted(weights.items(), key=lambda kv: -kv[1])
    dominant = ordered[0][0]
    seed = int(np.frombuffer(tongue["id"].encode("utf-8").ljust(8, b"\0")[:8], dtype=np.uint64)[0] % (2 ** 31))
    rng = np.random.default_rng(seed)
    own = _sample_morphemes(tongue["samples"])
    fill: List[str] = []
    for flavour, _weight in ordered:
        for vowel in FLAVOURS[flavour]["fill_vowels"]:
            if vowel not in fill:
                fill.append(vowel)
    patterns: List[tuple] = []
    for flavour, _weight in ordered:
        for pattern in FLAVOURS[flavour]["patterns"]:
            if pattern not in patterns:
                patterns.append(pattern)
    labels = [FLAVOURS[f]["label"] for f, _w in ordered]
    if len(labels) > 1:
        inspired = ", ".join(labels[:-1]) + " and " + labels[-1]
    else:
        inspired = labels[0]
    spec: Dict[str, Any] = {
        "tongue": tongue,
        "label": tongue["name"],
        "blurb": f"{tongue['name']}: inspired by {inspired}. " + FLAVOURS[dominant]["blurb"],
        "stress": _weighted_mode(weights, "stress", "penultimate"),
        "apostrophe": round(_weighted_mean(weights, "apostrophe", 0.0), 3),
        "joiners": tuple(FLAVOURS[dominant]["joiners"]),
        "max_cluster": int(round(_weighted_mean(weights, "max_cluster", 3))),
        "hard_cluster": int(round(_weighted_mean(weights, "hard_cluster", 4))),
        "fill_vowels": tuple(fill[:4]),
        "min_len": int(round(_weighted_mean(weights, "min_len", 5))),
        "max_len": int(round(_weighted_mean(weights, "max_len", 13))),
        "patterns": tuple(patterns),
        "generic": dict(FLAVOURS[dominant].get("generic") or _GENERIC_DEFAULT),
        "prefixes": _blend_bank(rng, weights, "prefixes", own["prefixes"]),
        "stems": _blend_bank(rng, weights, "stems", own["stems"]),
        "suffixes": _blend_bank(rng, weights, "suffixes", own["suffixes"]),
    }
    if all(FLAVOURS[f].get("open_syllable") for f, _w in ordered):
        spec["open_syllable"] = True
    if any(FLAVOURS[f].get("meaning_scope") == "invented" for f, _w in ordered):
        spec["meaning_scope"] = "invented"
        spec["sound_description"] = FLAVOURS[dominant]["blurb"]
    if "article" in FLAVOURS[dominant]:
        spec["article"] = FLAVOURS[dominant]["article"]
        spec["article_chance"] = FLAVOURS[dominant]["article_chance"]
    sounds = tongue.get("sounds")
    shipped = tongue.get("shipped")
    if shipped and not sounds_ready(sounds):
        _speak_shipped(spec, tongue, shipped, weights)
    if sounds_ready(sounds):
        _spell_in_sounds(spec, tongue, sounds)
    elif tongue.get("one_voice") and len(ordered) > 1:
        _speak_in_one_voice(spec, tongue, dominant)
    # The author's stress, and its accent mark, hold whether the words are
    # spelled in the author's letters or the flavours'.
    if sounds and sounds.get("stress"):
        spec["stress"] = sounds["stress"]
    if sounds and sounds.get("accent") and not writes_acute(sounds):
        spec["accent"] = True
    return spec


def _speak_shipped(spec: Dict[str, Any], tongue: Mapping[str, Any], shipped: str,
                   weights: Mapping[str, float]) -> None:
    """A shipped tongue: every root its own flavour has when it speaks
    nothing else (not a sample of thirty), its dictionary for the Lexicon,
    and its own reader for how its words are said."""
    if set(weights) == {shipped}:
        own = _sample_morphemes(tongue["samples"])
        for bank in ("prefixes", "stems", "suffixes"):
            rows = _lex(shipped, bank)
            known = {m["form"] for m in rows}
            spec[bank] = rows + [m for m in own[bank] if m["form"] not in known]
    meta = shipped_tongues.data(shipped)
    spec["shipped"] = shipped
    spec["say"] = shipped
    spec["blurb"] = f"{tongue['name']}: {meta['blurb']}"


def _flavour_spec(flavour: str) -> Dict[str, Any]:
    """A flavour as a spec of its own: every root it has, and its customs."""
    spec = {key: value for key, value in FLAVOURS[flavour].items()
            if key not in ("prefixes", "stems", "suffixes")}
    for bank in ("prefixes", "stems", "suffixes"):
        spec[bank] = _lex(flavour, bank)
    return spec


def _speak_in_one_voice(spec: Dict[str, Any], tongue: Mapping[str, Any], dominant: str) -> None:
    """Say every root the lesser flavours lent the way the leading one would.

    A blend of Old Norse and Japanese otherwise prints Fjordamachi beside
    Kitahara: a word from each language, not one language. Each lent root
    is said with the leading flavour's sounds and syllables
    (borrowing.adapt), the way a language takes in a loanword, keeping its
    meaning; the leading flavour's clusters, fill vowels and syllable shape
    become the tongue's. The author's sample words stay as typed. A root
    remembers what it was as ``borrowed`` ({"from", "form"})."""
    from .borrowing import adapt, profile
    lead = _flavour_spec(dominant)
    voice = profile(lead)
    authored = {m["form"] for bank in _sample_morphemes(tongue["samples"]).values() for m in bank}
    native = {m["form"] for bank in ("prefixes", "stems", "suffixes") for m in lead[bank]}
    sources = {}
    for flavour in tongue["flavours"]:
        for bank in ("prefixes", "stems", "suffixes"):
            for m in _lex(flavour, bank):
                sources.setdefault(m["form"], FLAVOURS[flavour]["label"])
    for bank in ("prefixes", "stems", "suffixes"):
        taken = {m["form"] for m in spec[bank]}
        said = []
        for morpheme in spec[bank]:
            form = morpheme["form"]
            if form in authored or form in native:
                said.append(morpheme)
                continue
            new = adapt(form, voice).lower()
            if new == form or len(new) < 2 or new in taken:
                said.append(morpheme)
                continue
            taken.add(new)
            said.append({**morpheme, "form": new,
                         "borrowed": {"from": sources.get(form, ""), "form": form}})
        spec[bank] = said
    for key in ("max_cluster", "hard_cluster", "fill_vowels", "min_len", "max_len", "stress"):
        if key in lead:
            spec[key] = lead[key]
    spec["fill_vowels"] = tuple(spec.get("fill_vowels") or ())
    if lead.get("open_syllable"):
        spec["open_syllable"] = True
    spec["blurb"] += f" Said in one voice: every word the way {FLAVOURS[dominant]['label']} says it."


def _spell_in_sounds(spec: Dict[str, Any], tongue: Mapping[str, Any],
                     sounds: Mapping[str, Any]) -> None:
    """Respell every flavour root in the author's letters and syllables.

    The meanings stay -- they are what makes a river's name about water --
    but every spelling becomes a string of the tongue's own syllables, and
    the author's sample words keep exactly the letters they were typed in.
    Roots join whole: no linking vowel, no elided letter, no apostrophe or
    article, since none of those is in the author's inventory.
    """
    authored = {m["form"] for bank in _sample_morphemes(tongue["samples"]).values()
                for m in bank}
    taken: Dict[str, str] = {}
    for bank in ("prefixes", "stems", "suffixes"):
        kept = [m for m in spec[bank] if m["form"] in authored]
        flavoured = [m for m in spec[bank] if m["form"] not in authored]
        spec[bank] = respell(flavoured, sounds, tongue["id"], bank, taken) + kept
    spec["sounds"] = dict(sounds)
    # A flavour's own words for sea and river ("Hav", "Elv") are not in the
    # author's letters either; the scaffolding stays plain English.
    spec["generic"] = dict(_GENERIC_DEFAULT)
    spec["joiners"] = ("",)
    spec["apostrophe"] = 0.0
    spec["fill_vowels"] = ()
    spec.pop("open_syllable", None)
    spec.pop("article", None)
    spec.pop("article_chance", None)
    spec["min_len"] = 3
    spec["max_len"] = 18
    spec["blurb"] += " Spelled in its own sounds: " + describe_sounds(sounds) + "."


def family_specs_for(tongues: Iterable[Mapping[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Every tongue of a brief, keyed the way the family tables expect."""
    kin = _kin(tongues)
    return {key_for(tongue_id): build_family(tongue, kin) for tongue_id, tongue in kin.items()}


def specs_from_brief(brief: Optional[Mapping[str, Any]]) -> Dict[str, Dict[str, Any]]:
    naming = (brief or {}).get("naming") if isinstance(brief, Mapping) else None
    tongues = naming.get("tongues") if isinstance(naming, Mapping) else None
    return family_specs_for(tongues or [])


class WorldTongues(dict):
    """A world's tongues, with the author's lexicon for its families beside
    them (world/lexicon.py); ``names.install_tongues`` installs both."""
    lexicon: Optional[Dict[str, Any]] = None


def specs_from_world_dir(world_dir: str) -> Dict[str, Dict[str, Any]]:
    from .manifest import load_world_brief
    from .lexicon import families as lexicon_families
    specs = WorldTongues(specs_from_brief(load_world_brief(world_dir)))
    specs.lexicon = lexicon_families(world_dir) or None
    return specs


# ---------------------------------------------------------------------------
# Preview
# ---------------------------------------------------------------------------

def _syllable_limit(value: Any) -> int:
    """The brief's name length as the generator reads it (at least 2); the
    generator's own default when the brief does not say."""
    from .config import PlanetConfig
    try:
        return max(2, int(value))
    except (TypeError, ValueError):
        return max(2, int(PlanetConfig.name_max_syllables))


def _cut_to(language: Any, made: Mapping[str, Any], limit: int) -> Dict[str, Any]:
    """A name cut to its first ``limit`` syllables, the way the generator
    cuts one it could not redraw (world/names.py)."""
    from .names import _title
    out = dict(made)
    stem = str(out.get("stem") or "")
    short = language.mark(_title("".join(language.syllables(stem)[:limit])))
    out["name"] = str(out.get("name") or stem).replace(stem, short)
    out["stem"] = short
    out["say"], _ipa = language.say(short)
    return out


PREVIEW_KINDS = ("city", "city", "city", "river", "range", "realm", "forest",
                 "lake", "sea", "continent", "city", "bay")


def settlement_examples(family: str, max_syllables=None, apostrophes=None):
    """Short, repeatable city examples from the installed family the brief allows."""
    from .names import FAMILIES, Language
    if family not in FAMILIES:
        return []
    language = Language(family, 11)
    rng = np.random.default_rng(7)
    limit = _syllable_limit(max_syllables)
    names = []
    for _ in range(36):
        made = language.compose(rng, "city")
        stem = made.get("stem")
        if not stem or len(language.syllables(stem)) > limit:
            continue
        if apostrophes == "forbid" and ("'" in stem or "’" in stem):
            continue
        if {"name": stem} not in names:
            names.append({"name": stem})
        if len(names) == 3:
            break
    return names


def preview(tongue: Mapping[str, Any], seed: int = 0, count: int = 12,
            kin: Optional[Iterable[Mapping[str, Any]]] = None,
            max_syllables: Optional[int] = None) -> Dict[str, Any]:
    """A handful of names in this tongue, with what they mean and how to say them.

    ``kin`` is the brief's other tongues, for a daughter to descend from.
    ``max_syllables`` is the brief's name length (naming.max_syllables): a
    built world redraws a longer name and cuts one it cannot avoid, so the
    preview passes over longer names and cuts the few it is left with.
    """
    from .names import Language, installed_tongues
    normalised = normalise_tongue(tongue)
    if not normalised:
        return {"names": [], "family": None, "warnings": ["Give the tongue a name."]}
    key = key_for(normalised["id"])
    relatives = _kin(kin)
    relatives[normalised["id"]] = normalised
    spec = build_family(normalised, relatives)
    warnings: List[str] = []
    warnings.extend(sound_changes.parse(tongue.get("changes") if isinstance(tongue, Mapping)
                                        else None)[1])
    if normalised.get("parent") and "parent" not in spec:
        warnings.append("The tongue it descends from is not among this brief's tongues, "
                        "or descends from it in turn; it is built from its own flavours.")
    raw_sounds = tongue.get("sounds") if isinstance(tongue, Mapping) else None
    warnings.extend(normalise_sounds(raw_sounds)[1])
    warnings.extend(readiness_notes(normalised.get("sounds")))
    if spec.get("meaning_scope") == "invented":
        warnings.append(MEANING_NOTE)
    if not normalised["flavours"] and "parent" not in spec:
        warnings.append("No flavour chosen; Latin supplies the meanings until one is."
                        if sounds_ready(normalised.get("sounds"))
                        else "No flavour chosen; Latin stands in until one is.")
    names: List[Dict[str, Any]] = []
    example: Optional[Dict[str, Any]] = None
    limit = _syllable_limit(max_syllables)
    # Its given names in each form, and the endings each form takes; a
    # daughter's come from its line, so the line is installed to read them.
    line = {key: spec}
    step = spec
    while step.get("parent") and step["parent"] not in line and len(line) <= MAX_GENERATIONS:
        parent = relatives.get(step["parent"].split(":", 1)[-1])
        if not parent:
            break
        step = build_family(parent, relatives)
        line[key_for(parent["id"])] = step
    with installed_tongues(line):
        given = given_samples(key, spec, seed=int(seed), count=3)
    with installed_tongues({key: spec}):
        language = Language(key, int(seed) * 7919 + 11)
        rng = np.random.default_rng(int(seed) * 104729 + 7)
        seen = set()
        attempts = 0
        while len(names) < count and attempts < count * 4:
            kind = PREVIEW_KINDS[attempts % len(PREVIEW_KINDS)]
            attempts += 1
            made = language.compose(rng, kind)
            stem = str(made.get("stem") or "")
            if not stem or stem.lower() in seen:
                continue
            if len(language.syllables(stem)) > limit:
                if attempts < count * 3:
                    continue
                made = _cut_to(language, made, limit)
                stem = str(made.get("stem") or "")
                if stem.lower() in seen:
                    continue
            seen.add(stem.lower())
            # The card shows where the stress falls on one word long enough
            # for every rule to fall somewhere different: three syllables.
            count_syllables = len(language.syllables(stem))
            if example is None or (example["syllables"] < 3 and count_syllables > example["syllables"]):
                example = {"word": stem, "say": made.get("say"), "syllables": count_syllables}
            names.append({
                "name": made.get("name"),
                "kind": kind,
                "gloss": made.get("gloss"),
                "say": made.get("say"),
                **({"meaning_scope": "invented"} if spec.get("meaning_scope") == "invented" else {}),
            })
    return {
        "names": names,
        "family": {
            "key": key,
            "label": spec["label"],
            "blurb": spec["blurb"],
            "stress": spec["stress"],
            **({"stress_example": {"word": example["word"], "say": example["say"]}}
               if example else {}),
            "morphemes": sum(len(spec[b]) for b in ("prefixes", "stems", "suffixes")),
            "sounds": describe_sounds(spec.get("sounds")),
            # Its sound rules in plain sentences and how each letter is said,
            # for the card under the author's letters.
            "rules": sound_rules(spec.get("sounds")),
            "guide": sound_guide(spec.get("sounds")),
            # A daughter's line and changes, with words beside their parents'.
            **({"parent": spec["parent"]} if spec.get("parent") else {}),
            "changes": sound_changes.describe(spec.get("changes") or []),
            "cognates": [{"meaning": m.get("meaning"), "from": m["was"], "to": m["form"]}
                         for bank in ("stems", "prefixes", "suffixes") for m in spec[bank]
                         if m.get("was")][:COGNATES_SHOWN],
            "given": given,
        },
        "warnings": warnings,
    }
