"""Explicit naming inspirations with original roots and fictional meanings.

These are small fantasy lexicons, not translations or models of real languages.
Shared raw banks let a built-in family and a blended tongue use the same words.
"""

MEANING_NOTE = "Root meanings are invented for this setting, not genuine translations."
_PREFIX_MEANINGS = (
    ("high sky", "sky,air"), ("bright dawn", "sun,fire"),
    ("night veil", "night,dark"), ("clear water", "water,white"),
    ("red stone", "stone,fire"), ("leaf crown", "plant,power"),
    ("old memory", "time,sacred"), ("salt wind", "air,water"),
    ("winter light", "ice,white"), ("golden sand", "sand,dry,sun"),
    ("hidden depth", "depths,void,water"), ("hearth flame", "fire,craft"),
    ("guardian", "war,power"), ("gathering", "trade,power"),
    ("earth bond", "land,sacred"), ("last echo", "death,air"),
)
_STEM_MEANINGS = (
    ("river", "water"), ("ridge", "stone,sky"), ("grove", "plant,land"),
    ("harbour", "water,trade"), ("plain", "land"), ("lake", "water"),
    ("rain", "water,sky"), ("moon", "night,sky"), ("star", "sky,sacred"),
    ("clay", "stone,craft"), ("bloom", "plant"), ("path", "land,trade"),
    ("shield", "war,craft"), ("council", "power"), ("oath", "sacred,power"),
    ("snow", "ice,white"), ("ember", "fire"), ("dune", "sand,dry"),
    ("abyss", "void,depths"), ("tomb", "death,stone"),
    ("kinship", "blood,power"), ("season", "time,plant"),
)
_SUFFIX_MEANINGS = (
    ("home", "land"), ("crossing", "water,land"), ("summit", "stone,sky"),
    ("sanctuary", "sacred,land"), ("haven", "water,trade"),
    ("clearing", "plant,land"), ("horizon", "sky,sun"),
    ("watch", "war,power"), ("hollow", "depths,stone"),
    ("hearth", "fire,craft"), ("assembly", "power,trade"), ("remnant", "time,death"),
)
_GENERICS = {
    "range": ["Range", "Heights"], "river": ["River", "Water"],
    "sea": ["Sea", "Waters"], "gulf": ["Gulf", "Bay"],
    "bay": ["Bay", "Cove"], "strait": ["Strait", "Passage"],
    "forest": ["Forest", "Wood"], "desert": ["Desert", "Waste"],
    "lake": ["Lake", "Basin"], "realm": ["Realm", "Kingdom"],
}


def _bank(forms, meanings):
    forms = forms.split()
    assert len(forms) == len(meanings)
    return "\n".join(f"{form}|{gloss}|{tags}" for form, (gloss, tags) in zip(forms, meanings))


def _style(label, sound, prefixes, stems, suffixes, *, stress="penultimate", cluster=2, apostrophe=0.0):
    return {
        "label": label, "blurb": sound + " " + MEANING_NOTE,
        "sound_description": sound, "meaning_scope": "invented",
        "stress": stress, "apostrophe": apostrophe, "joiners": ("", ""),
        "max_cluster": cluster, "hard_cluster": max(4, cluster + 1),
        "fill_vowels": ("a", "i", "u", "e"), "min_len": 5, "max_len": 14,
        "patterns": (("prefix", "stem"), ("stem", "suffix"),
                     ("prefix", "suffix"), ("stem", "stem"), ("prefix", "stem", "suffix")),
        "generic": {key: list(values) for key, values in _GENERICS.items()},
        "prefixes": _bank(prefixes, _PREFIX_MEANINGS),
        "stems": _bank(stems, _STEM_MEANINGS),
        "suffixes": _bank(suffixes, _SUFFIX_MEANINGS),
    }


STYLES = {
    "malay": _style("Malay-inspired",
        "Fantasy sound palette: flowing a/i/u vowels, gentle r/l/m/n and ng endings; Malay-inspired, not Malay.",
        "ralu malai denu silam korai nalum telai serun winai dalang melun purai garum belai renum velai",
        "lamun kerai belun sarai talum nerang palai merun selai darun kelam lenai perum menai sirum wilang berai tanum ngelum durai rilang penum",
        "nalu mirang kelai seram balun talai rerum purang silai marang denai velum"),
    "tagalog": _style("Filipino / Tagalog-inspired",
        "Fantasy sound palette: clear vowel sequences, lively p/t/k/b and ng codas; Tagalog-inspired, not a model of all Philippine languages.",
        "palio talun bimay kanio pilang walio tamay banio silun dalio kimay linio panay rulio kalun dimay",
        "balio tulay pelun kinay samio dilun pamio kalay binun talio mayun panio selay bulio kilun danay palun timio walay kanun rimio tinay",
        "lumio patay belio kinun samay dalun pilio kanay timun balay rinio tamun"),
    "thai": _style("Thai-inspired",
        "Fantasy sound palette: short kh/th/ph openings, a/ai/ia vowels and restrained m/n/ng/t/k codas; tones are not simulated.",
        "khalai tharin phalai niriam khamon sarian thaluk phimai naruk khatian sanom phirang taniai kherum manai thalum",
        "kharin thalai phanom nilam saruk khirai phiam thamon nalai khatum pirang thian samuk phalan kerai nirum theluk paniai khomun silak rianum thirang",
        "niram kharai thalom philan samai naluk khian tharum pialai manuk sirang thikai", stress="final"),
    "playful": _style("Playful invented",
        "Original playful speech: bouncy b/p/w, rounded vowels and short lilting compounds; no Simlish vocabulary is used.",
        "bopli wimpa lubo pipra wobli fumpo nibli pooba bimlu woppa lumzi piblo mumva zubli pompai wablu",
        "bimpo lubbi wopli pimu zibbo nubla pomlu wibba fumli bobra lipu wumbu pabli zumpo mibli lubpa wopnu bupmi zimlu mobbi pulwa nibbo",
        "bumli wippa lobu pimva zubbo nubli pomwa biblu fumzi weppa lumba pibnu", stress="initial"),
    "eldritch": _style("Eldritch invented",
        "Original uncanny speech: kh/zh/th clusters, dark u/o vowels and clipped endings; no Mythos names or Cthulhu vocabulary are used.",
        "khur zharn othul vrakun nethra qhurem zholk urath khezun thorum vorga nulzh zheruk khavra othrek murzh",
        "zhurem khathul vorgun nethok qhuram thazun olzhuk vrathen kheznul othram zhulvek nurath khorzin thumek vorzhul qhetrak ulzhen nethur khavom zherath othkun murvek",
        "kharem zhothul urvek nethum vrekun qhazar othrik thunul zherom khaveth ulzhar vorgath", stress="final", cluster=3, apostrophe=.35),
}
