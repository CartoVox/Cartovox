"""How a writer names a year without its seasons in German, French, Spanish,
European Portuguese and Polish: "ewiger Winter", "pas d'été", "sin verano",
"nunca é verão", "wieczna zima".

The brief's own table (world/brief.py ``THESIS_CUES``) holds the English
phrases; :data:`CUES` adds one row for each choice of the Seasons control.
The other languages need more than their words:

* what makes a phrase something else: a summer palace ("palais d'été",
  "letni pałac"), "no winter was harder" ("kein Winter war härter"), a
  winter that is only not a hard one ("sin invierno crudo");
* how each refuses a phrase (:func:`refused`): "kein ewiger Winter", "não há
  inverno eterno". Portuguese "no" is "in the", so the English refusals
  cannot be used here;
* who only bears the name: the Queen of Eternal Winter (:func:`titled`).

Accents may be left out, as they often are in typing.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

from .ui_text import Text

_BARE = {"á": "a", "à": "a", "â": "a", "ã": "a", "ç": "c", "é": "e", "è": "e", "ê": "e", "í": "i", "î": "i",
         "ó": "o", "õ": "o", "ô": "o", "ú": "u", "û": "u", "ą": "a", "ć": "c", "ę": "e", "ł": "l", "ń": "n",
         "ś": "s", "ź": "z", "ż": "z", "ñ": "n"}


def _typed(pattern: str) -> str:
    """The pattern with every accent optional, and either apostrophe."""
    pattern = pattern.replace("'", "['’]").replace("ä", "(?:ä|ae|a)").replace("ö", "(?:ö|oe|o)")
    pattern = pattern.replace("ü", "(?:ü|ue|u)").replace("ß", "(?:ß|ss)")
    return "".join(f"[{char}{_BARE[char]}]" if char in _BARE else char for char in pattern)


def _held(gone: str, stays: str) -> Dict[str, List[str]]:
    """The phrases of each language for a year in which ``gone`` (summer or
    winter) never comes and ``stays`` never ends."""
    word = {"summer": {"de": "sommer", "fr": "étés?", "es": "(?:veranos?|estíos?)", "pt": "ver(?:ão|ões)",
                       "pt1": "verão"},
            "winter": {"de": "winter", "fr": "hivers?", "es": "inviernos?", "pt": "invernos?", "pt1": "inverno"}}
    g, s = word[gone], word[stays]

    # German. A compound ("Sommerpalast") is one word, so \b keeps it out.
    comparing = (r"(?! (?:war|waren|ist|sind|wird|wurde|hat|hatte|verging|vergeht|dauerte?|bleibt|blieb|brachte|"
                 r"gleicht|glich|konnte|kann|wie|so|vor|seit|ohne)\b)(?!-)")
    never = r"(?:nie(?:mals)?|nicht mehr|nie mehr|nie wieder)"
    other = {"sommer": "winter", "winter": "sommer"}[g["de"]]
    pair = rf"(?! (?:und|oder|noch) (?:ohne |keinen )?{other})"
    ewig = (r"(?:ewig|endlos|unendlich|immerwährend|fortwährend|andauernd|dauernd|ständig|permanent|ununterbrochen|"
            r"ganzjährig|nie endend|niemals endend|nicht endend|nimmer endend)(?:e|er|en|em|es)?")
    german = [
        rf"(?:ohne|keine?[nrms]?)(?: (?:einen|jeden|echten|richtigen|wirklichen))? {g['de']}{pair}{comparing}",
        rf"{never} (?:richtig |wieder |einen )?{g['de']}{comparing}",
        rf"{g['de']}los(?:e[nrms]?)?",
        rf"{g['de']}s? {never} (?:kommt|kommen|kam|einkehrt|zurückkehrt|wiederkehrt|beginnt|anbricht|eintritt)",
        rf"{g['de']} (?:kommt|kehrt|erscheint|beginnt|erreicht|existiert) (?:hier |dort )?{never}(?! (?:vor|bevor|ohne)\b)",
        rf"kommt (?:hier |dort )?(?:der )?{g['de']} {never}(?! (?:vor|bevor|ohne)\b)",
        rf"{g['de']} bleibt (?:hier |dort )?(?:immer |ewig |für immer )?aus", rf"{g['de']} kennt (?:man|hier) (?:hier |dort )?(?:niemand|nicht)",
        rf"{g['de']} gibt es (?:hier |dort )?(?:nicht|nie|niemals|keinen)",
        rf"{ewig} {s['de']}s?", rf"dauer{s['de']}s?",
        *([r"fimbulwinters?"] if s["de"] == "winter" else []),
        rf"{s['de']},? (?:der )?(?:nie(?:mals)?|nimmer) (?:endet|enden|aufhört|vergeht|weicht)",
        rf"{s['de']} (?:endet|vergeht|weicht) (?:nie|niemals|nimmer)(?! (?:vor|bevor|ohne)\b)", rf"{s['de']} hört (?:nie|niemals) auf",
        rf"{s['de']}s? ohne ende", rf"{s['de']} ist (?:ewig|endlos|unendlich|immerwährend)", rf"(?:ist|herrscht|bleibt)(?: es| hier| dort)* (?:immer|stets) {s['de']}(?! (?:wenn|noch|mehr))",
        rf"(?:immer|stets) {s['de']} (?:ist|herrscht)",
        rf"{s['de']} (?:dauert |herrscht )?(?:das ganze jahr|das ganze jahr über|ganzjährig|rund ums jahr)",
        rf"(?:das ganze jahr(?: über)?|ganzjährig) (?:ist |herrscht )?(?:es |hier |dort )?{s['de']}",
    ]

    # French: the adjective follows, so a hard or a wet one is ruled out.
    kind = (r"(?!s? (?:sans|chaud|froid|rude|rigoureu|doux|douce|long|court|sec|sèche|humide|pluvieu|torride|caniculaire|"
            r"brûlant|clément|glacial|éternel|perpétuel|permanent|interminable|infini|austral|indien|qui)\w*)")
    pair = r"(?!s? (?:ni|et|ou) (?:sans |d')?%s)" % {"étés?": "hiver", "hivers?": "été"}[g["fr"]]
    endless = (r"(?:éternel|perpétuel|permanent|interminable|infini|constant|continuel|incessant)s?")
    french = [
        rf"sans (?:aucun |véritable |vrai )?{g['fr']}{pair}{kind}",
        rf"(?:pas|point|jamais|guère) d'{g['fr']}{pair}{kind}",
        rf"n'(?:\w+ ){{1,4}}plus d'{g['fr']}{pair}{kind}",
        rf"aucun (?:véritable |vrai )?{g['fr']} (?=(?:ne |n')(?:vient|viendra|arrive|réchauffe|revient))",
        rf"aucun {g['fr']}(?=\s*(?:[.,;:!?]|$))", rf"privée?s? d'{g['fr']}{kind}",
        rf"ne connaît (?:pas|jamais|point|plus) (?:l'|d'|les |de vrai ){g['fr']}{pair}{kind}",
        rf"(?:l')?{g['fr']} (?:ne |n')(?:vient|vienne|revient|arrive|existe|commence)(?:nt)? (?:jamais|plus|pas)(?! (?:avant|encore))",
        rf"{s['fr']} (?:{endless}|sans fin|toute l'année|à longueur d'année)",
        rf"{endless} {s['fr']}", rf"{s['fr']} (?:est|y est|semble) (?:{endless}|sans fin)",
        rf"{s['fr']} qui (?:ne |n')(?:finit|cesse|s'achève|se termine|prend|en finit) (?:jamais|pas)(?: fin)?",
        rf"{s['fr']} (?:qui )?(?:dure|règne) toute l'année",
        rf"{s['fr']} (?:ne |n')(?:finit|cesse|s'achève|se termine|prend) jamais(?: fin)?", rf"{s['fr']} n'(?:a pas de fin|en finit (?:pas|jamais))",
        rf"(?:(?:c'|y |en )est|il fait) toujours (?:l')?{s['fr']}", rf"toute l'année,? (?:c'est |règne )?l'{s['fr']}",
    ]

    # Spanish.
    kind = (r"(?! (?:que|sin|como|tan|de|crudo|duro|riguroso|largo|corto|suave|frío|cálido|caluroso|seco|húmedo|"
            r"lluvioso|templado|eterno|perpetuo|interminable|permanente|infinito|constante|austral)\w*)")
    pair = r"(?! (?:ni|y|o) (?:sin )?%s)" % {"(?:veranos?|estíos?)": "invierno", "inviernos?": "(?:verano|estío)"}[g["es"]]
    endless = r"(?:eterno|perpetuo|interminable|permanente|infinito|constante|inacabable|perenne)s?"
    spanish = [
        rf"sin (?:ningún |verdadero )?{g['es']}{pair}{kind}",
        rf"no (?:hay|hubo|habrá|existe|tiene|tienen|conoce|conocen) (?:el |ningún |un )?{g['es']}{pair}{kind}",
        rf"(?:nunca|jamás) (?:hay|llega|es|viene|tiene|conoce|conocen) (?:el )?{g['es']}{pair}{kind}",
        rf"ningún {g['es']}(?= (?:llega|viene|calienta)\b|\s*(?:[.,;:!?]|$))",
        rf"{g['es']} (?:nunca|jamás|ya no|no) (?:llega|viene|vuelve|regresa|existe|aparece)n?\b(?! (?:hasta|antes|sin|tan|en))",
        rf"{s['es']} (?:{endless}|sin fin|sin final|(?:durante )?todo el año|el año entero)",
        rf"{endless} {s['es']}", rf"{s['es']} es (?:{endless}|para siempre)",
        rf"{s['es']} que (?:nunca|jamás|no) (?:termina|acaba|cesa|tiene fin)\b(?! (?:hasta|antes|en))",
        rf"{s['es']} (?:nunca|jamás) (?:termina|acaba|cesa)", rf"{s['es']} no (?:termina|acaba|cesa) (?:nunca|jamás)", rf"{s['es']} (?:que )?dura todo el año",
        rf"(?:es siempre|siempre es|siempre hay|es todo el año) {s['es']}", rf"todo el año (?:es |hay )?{s['es']}",
    ]

    # Portuguese. "Verão" is also "they will see", so "nunca verão" alone is
    # not a summer; "no verão" is "in summer".
    kind = (r"(?! (?:que|sem|como|tão|de|rigoroso|duro|longo|curto|suave|frio|quente|seco|húmido|chuvoso|ameno|"
            r"eterno|perpétuo|interminável|permanente|infinito|constante|austral)\w*)")
    pair = r"(?! (?:nem|e|ou) (?:sem )?%s)" % {"ver(?:ão|ões)": "inverno", "invernos?": "verão"}[g["pt"]]
    endless = r"(?:etern[oa]|perpétuo|interminável|permanente|infinito|constante|infindável|perene)s?"
    portuguese = [
        rf"sem (?:nenhum |qualquer |verdadeiro )?{g['pt']}{pair}{kind}",
        rf"não (?:há|houve|haverá|existe|tem|têm|conhece|conhecem) (?:o |nenhum |qualquer |um )?{g['pt']}{pair}{kind}",
        rf"(?:nunca|jamais) (?:há|chega|é|vem|tem|conhece|conhecem) (?:o )?{g['pt1']}{pair}{kind}",
        rf"nenhum {g['pt1']}(?= (?:chega|vem|aquece)\b|\s*(?:[.,;:!?]|$))",
        rf"{g['pt1']} (?:nunca|jamais|já não|não) (?:chega|vem|volta|regressa|existe|aparece)\b(?! (?:até|antes|sem|tão|em))",
        rf"{s['pt']} (?:{endless}|sem fim|(?:durante )?todo o ano|o ano (?:inteiro|todo))",
        rf"{endless} {s['pt']}", rf"{s['pt1']} é (?:{endless}|para sempre)",
        rf"{s['pt1']} que (?:nunca|jamais|não) (?:termina|acaba|cessa|tem fim)\b(?! (?:até|antes|em))",
        rf"{s['pt1']} (?:nunca|jamais) (?:termina|acaba|cessa)", rf"{s['pt1']} não (?:termina|acaba|cessa) (?:nunca|jamais)", rf"{s['pt1']} (?:que )?dura (?:todo o ano|o ano (?:inteiro|todo))",
        rf"(?:é sempre|sempre é|há sempre) {s['pt1']}", rf"(?:todo o ano|o ano (?:inteiro|todo)) é {s['pt1']}",
    ]

    # Polish declines both words. "Lata" is also "years", so an eternal
    # summer is "wieczne lato", never "wieczne lata".
    away = {"summer": "lata", "winter": "zimy"}[gone]
    gone_pl = {"summer": "lato", "winter": "zima"}[gone]
    kind = (r"(?!,? (?:bez|które|która|który|tak|tylu|sprzed|temu|srogi|ostr|surow|mroźn|długi|krótki|upaln|gorąc|"
            r"suche|wieczn|łagodn|niekończ)\w*)")
    pair = r"(?!,? (?:ani|i|oraz|lub) (?:bez )?%s)" % {"lata": "zimy", "zimy": "lata"}[away]
    stem = r"(?:wieczn|odwieczn|nieustann|nieskończon|całoroczn|permanentn|ciągł|bezkresn)"
    ending = r"(?:niekończąc|nieustając|niegasnąc)"
    if stays == "winter":
        stays_pl, forms = "zima", r"(?:a|ej|ą) zim(?:a|y|ie|ą|ę)"
        long_forms = r"(?:a|ej|ą) się zim(?:a|y|ie|ą|ę)"
    else:
        stays_pl = "lato"
        forms, long_forms = (rf"(?:e{gap} lato|ego{gap} lata|emu{gap} latu|ym{gap} (?:latem|lecie))"
                             for gap in ("", " się"))
    polish = [
        rf"bez (?:prawdziwego |prawdziwej )?{away}{pair}{kind}", rf"brak {away}{pair}{kind}",
        rf"(?:nigdy )?nie ma (?:tu |tam |tutaj |już |nigdy |w ogóle )*{away}{pair}{kind}",
        rf"nie zna(?:ją)? {away}{pair}{kind}",
        rf"{gone_pl} nigdy (?:tu |tam )?nie (?:nadchodzi|przychodzi|nastaje|wraca|powraca|nadejdzie)",
        rf"nigdy nie (?:nadchodzi|przychodzi|nastaje|wraca) {gone_pl}", rf"{gone_pl} (?:tu |tam )?nie istnieje",
        rf"{stem}{forms}", rf"{ending}{long_forms}", rf"{stays_pl} jest {stem}[ae]",
        rf"{stays_pl} (?:trwa |panuje )?(?:przez )?(?:cały|okrągły) rok", rf"(?:przez )?(?:cały|okrągły) rok (?:trwa |panuje |jest )?{stays_pl}",
        rf"{stays_pl}(?:,? któr[ae])? nigdy (?:się )?nie (?:kończy|mija|ustępuje|odchodzi)(?: się)?",
        rf"{gone_pl} nie (?:nadchodzi|przychodzi|nastaje|wraca|powraca) nigdy",
        rf"{stays_pl} (?:trwa )?bez końca", rf"{stays_pl} nie ma końca", rf"(?:zawsze|wiecznie) (?:jest |panuje |trwa )?{stays_pl}",
    ]
    return {"de": german, "fr": french, "es": spanish, "pt": portuguese, "pl": polish}


def _row(phrases: Dict[str, List[str]]) -> str:
    return r"(?<!\w)(?:" + "|".join(_typed(part) for parts in phrases.values() for part in parts) + r")(?!\w)"


_NONE = {
    "de": [r"(?:ohne|keine) (?:jegliche |echten )?jahreszeiten(?! wie)", r"jahreszeitenlos(?:e[nrms]?)?",
           r"weder sommer noch winter", r"weder winter noch sommer", r"(?:ohne|keinen) sommer (?:und|oder|noch) (?:ohne |keinen )?winter",
           r"(?:ohne|keinen) winter (?:und|oder|noch) (?:ohne |keinen )?sommer",
           r"das ganze jahr (?:über )?(?:gleich warm|dieselbe temperatur|die gleiche temperatur)"],
    "fr": [r"(?:sans|aucune|pas de|point de|jamais de) saisons?(?! (?:des|de|du|sèche|humide|chaude|froide|pluvieuse)\b)",
           r"ne connaît (?:pas|jamais|plus) (?:les |de )saisons", r"une seule et même saison",
           r"(?:sans|ni|pas d'|jamais d')\s?étés? (?:ni|et|ou) (?:sans |d')?hivers?", r"(?:sans|ni|pas d'|jamais d')\s?hivers? (?:ni|et|ou) (?:sans |d')?étés?",
           r"la même (?:température|chaleur) toute l'année"],
    # "Estaciones" and "estações" are also railway and space stations.
    "es": [r"(?:sin|no hay|no tiene|no existen|no conoce(?: las)?) estaciones(?: del año)?(?! (?:de|del|en|espacial|orbital|militar|minera|científica|con)\w*)",
           r"(?:sin|ni|no hay(?: ni)?) verano,? (?:ni|y|o) (?:sin )?invierno", r"(?:sin|ni|no hay(?: ni)?) invierno,? (?:ni|y|o) (?:sin )?verano",
           r"la misma temperatura todo el año"],
    "pt": [r"(?:sem|não há|não tem|não existem|não conhece(?: as)?) estações(?: do ano)?(?! (?:de|do|da|em|espacia|orbita|militar|mineira|científica|com)\w*)",
           r"(?:sem|nem|não há(?: nem)?) verão,? (?:nem|e|ou) (?:sem )?inverno", r"(?:sem|nem|não há(?: nem)?) inverno,? (?:nem|e|ou) (?:sem )?verão",
           r"a mesma temperatura (?:todo o ano|o ano (?:inteiro|todo))"],
    "pl": [r"(?:bez|nie ma|brak|nie zna(?:ją)?) pór roku",
           r"(?:bez|ani|nie ma(?: ani)?) lata,? (?:ani|i|oraz|lub) (?:bez )?zimy", r"(?:bez|ani|nie ma(?: ani)?) zimy,? (?:ani|i|oraz|lub) (?:bez )?lata",
           r"ta sama temperatura (?:przez )?cały rok"],
}
_EXTREME = {
    "de": [r"(?:harte|strenge|lange|raue|rauhe|grausame|brutale|bitterkalte|eisige|unerbittliche)[nr]? winter",
           r"extreme[nr]? jahreszeiten", r"(?:glühende|glühend heiße|sengende|brütend heiße)[nr]? sommer"],
    "fr": [r"hivers? (?:rudes?|rigoureux|brutaux|impitoyables?|cruels?|glacials|terribles)", r"hivers longs", r"(?:rudes|longs|terribles) hivers",
           r"saisons (?:extrêmes|violentes|brutales)", r"étés? (?:brûlants?|torrides?|caniculaires?)"],
    "es": [r"inviernos? (?:crudos?|duros?|rigurosos?|crueles?|brutal(?:es)?|implacables?)", r"inviernos largos", r"(?:crudos|duros|largos) inviernos",
           r"estaciones extremas", r"veranos? (?:abrasador(?:es)?|tórridos?)"],
    "pt": [r"invernos? (?:rigorosos?|duros?|cruéis|cruel|brutal|brutais|implacáve(?:l|is)|ásperos?)", r"invernos longos", r"(?:rigorosos|duros|longos) invernos",
           r"estações extremas", r"ver(?:ão|ões) (?:abrasador(?:es)?|tórridos?)"],
    "pl": [r"(?:srogi|ostr|surow|mroźn)(?:e|a|ą|ej|ych|ch) zim(?:y|a|ą|ie)?", r"długie zimy", r"(?:ekstremalne|skrajne) pory roku",
           r"(?:upalne|skwarne) lat[oa]"],
}
_GENTLE = {
    "de": [r"(?:ewig|endlos|immerwährend)(?:e|er|en|em) frühlings?", r"dauerfrühling", r"(?:milde|sanfte)[nr]? winter",
           r"(?:milde|sanfte|ausgeglichene|gleichmäßige)[nr]? jahreszeiten"],
    "fr": [r"printemps (?:éternel|perpétuel|sans fin|toute l'année)", r"éternel printemps", r"hivers? (?:doux|cléments?)", r"saisons (?:douces|clémentes|peu marquées)"],
    "es": [r"primavera (?:eterna|perpetua|sin fin|todo el año)", r"eterna primavera", r"inviernos? (?:suaves?|benignos?|templados?)",
           r"estaciones (?:suaves|poco marcadas)"],
    "pt": [r"primavera (?:eterna|perpétua|sem fim|todo o ano)", r"eterna primavera", r"invernos? (?:suaves?|amenos?)",
           r"estações (?:suaves|amenas|pouco marcadas)"],
    "pl": [r"wieczn(?:a|ej|ą) wiosn(?:a|y|ie|ą|ę)", r"łagodn(?:e|a|ą|ej|ych) zim(?:y|a|ą|ie)?", r"łagodne pory roku"],
}

#: Rows for ``THESIS_CUES``: one for each choice of the Seasons control.
CUES = (
    (_row(_held("summer", "winter")), "climate.seasonality", "no_summer", Text("no summers: winter all year")),
    (_row(_held("winter", "summer")), "climate.seasonality", "no_winter", Text("no winters: summer all year")),
    (_row(_NONE), "climate.seasonality", "none", Text("no seasons: the same warmth all year")),
    (_row(_EXTREME), "climate.seasonality", "extreme", Text("extreme seasons")),
    (_row(_GENTLE), "climate.seasonality", "gentle", Text("gentle seasons")),
)
PATTERNS = frozenset(row[0] for row in CUES)

#: What the page lists for each row: the phrases as a writer types them.
EXAMPLES = {
    CUES[0][0]: ("ewiger Winter", "kein Sommer", "pas d'été", "hiver éternel", "sin verano", "invierno eterno",
                 "sem verão", "inverno eterno", "bez lata", "wieczna zima"),
    CUES[1][0]: ("ewiger Sommer", "kein Winter", "pas d'hiver", "été éternel", "sin invierno", "verano eterno",
                 "sem inverno", "verão eterno", "bez zimy", "wieczne lato"),
    CUES[2][0]: ("keine Jahreszeiten", "sans saisons", "sin estaciones", "sem estações", "bez pór roku"),
    CUES[3][0]: ("harte Winter", "hivers rudes", "inviernos crudos", "invernos rigorosos", "srogie zimy"),
    CUES[4][0]: ("ewiger Frühling", "printemps éternel", "primavera eterna", "wieczna wiosna"),
}

#: What stands just before a phrase to refuse it.
_REFUSED = re.compile(_typed(
    r"(?<!\w)(?:"
    # German: "kein ewiger Winter", "kein Land des ewigen Winters".
    r"(?:nicht|nie|niemals|weder|noch|ohne|kein|keine[nrms]?)(?: (?:ein|eine[nrms]?|der|die|das|den|dem|des|im|in|von|vom|mit|"
    r"land|landes|welt|ort|reich|gegend|insel|so|wirklich|etwa))*"
    # French: "pas d'hiver éternel", "n'est pas un pays d'hiver éternel".
    r"|(?:pas|point|jamais|aucun|sans|ni|non)(?: (?:un|une|le|la|les|dans|en|pays|terre|monde|lieu|royaume|île|de|du|des|vraiment|où règne))*(?: ?(?:[dl]'(?:un |une )?))?"
    # Spanish: "no hay invierno eterno", "no es una tierra de invierno eterno".
    r"|(?:no|nunca|jamás|sin|ni|tampoco|ningún)(?: (?:hay|es|existe|tiene|vive en|un|una|el|la|del|de|en|tierra|mundo|país|lugar|reino|isla))+"
    r"|(?:sin|ni|ningún)"
    # Portuguese: "não há inverno eterno"; "no" is "in the" and refuses nothing.
    r"|(?:não|nunca|jamais)(?: (?:há|é|existe|tem|vive em|um|uma|o|a|do|da|de|em|terra|mundo|país|lugar|reino|ilha))+"
    r"|(?:sem|nem|nenhum|não)"
    # Polish: "nie ma wiecznej zimy", "to nie kraina wiecznej zimy".
    r"|(?:nie|nigdy|bez|ani|brak|żadn(?:a|ej|ych|e))(?: (?:ma|jest|to|zna|w|tu|tam|już|kraina|krainą|kraj|krajem|świat|światem|ziemia|miejsce|prawdziwej|żadnej))*"
    r") ?$"))

#: Titles and houses that only bear the name.
_TITLED = re.compile(_typed(
    r"(?<!\w)(?:"
    r"(?:königin(?:nen)?|könig|kaiserin|kaiser|hof|palast|schloss|burg|orden|haus|gott|göttin|herr|herrin|fürst|fürstin|prinz|"
    r"prinzessin|lied|kult|tempel|ritter|thron|krone)(?:s|es)? (?:des|vom)"
    r"|(?:angst|furcht) vor (?:dem|einem)"
    r"|(?:reine|roi|cour|palais|château|ordre|maison|dieu|déesse|seigneur|dame|prince|princesse|chant|culte|temple|trône|couronne|chevaliers?|peur) (?:de |d')(?:l'|un )?"
    r"|(?:reina|rey|corte|palacio|castillo|orden|casa|dios|diosa|señora?|dama|príncipe|princesa|canción|culto|templo|trono|corona|caballeros?|miedo) (?:del?|al)(?: un)?"
    r"|(?:rainha|rei|corte|palácio|castelo|ordem|casa|deus|deusa|senhora?|dama|príncipe|princesa|canção|culto|templo|trono|coroa|cavaleiros?|medo) (?:do|de|da)(?: um)?"
    r"|(?:królow(?:a|ej|ą)|król(?:a|em)?|dw(?:ór|orze|oru)|pałac(?:u)?|zam(?:ek|ku)|zakon(?:u)?|dom(?:u)?|b(?:óg|ogini)|pan(?:i)?|książę|księżniczka|pieśń|kult|świątynia|tron|korona|rycerze?)"
    r") ?$"))


def refused(lowered: str, match) -> Optional[str]:
    """The phrase ``match`` found with the words that refuse it, or None."""
    start = max(0, match.start() - 60)
    found = _REFUSED.search(lowered[start:match.start()])
    return lowered[start + found.start():match.end()] if found else None


def titled(lowered: str, at: int) -> bool:
    """Whether the phrase at ``at`` is only part of a name or a fear."""
    return bool(_TITLED.search(lowered[max(0, at - 40):at]))
