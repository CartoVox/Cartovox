"""The seasons a writer asks for in German, French, Spanish, European
Portuguese and Polish (world/season_words.py), and the phrases that only look
like them."""

import pytest

from world.brief import read_thesis

HITS = {
    "no_summer": """
        Ein Land des ewigen Winters.|Hier kommt der Sommer nie.|Der Sommer kommt nie.|Es gibt keinen Sommer.
        Eine Welt ohne Sommer|Dänemark ohne Sommer, düster und kalt|der ewige Winter hält das Land gefangen
        ein sommerloses Land|Es ist immer Winter.|Der Winter endet nie.|ein Winter, der niemals endet
        Endloser Winter liegt über den Inseln.|Dauerwinter|ein Winter ohne Ende|Es wird nie Sommer.
        Das ganze Jahr herrscht Winter.|Winter das ganze Jahr über|Sommer gibt es hier nicht.|Der Winter ist ewig.
        ein Land, in dem der Sommer nie zurückkehrt|ein immerwaehrender Winter|Kein Sommer, nur Eis.
        Der Winter hört nie auf.|Hier herrscht das ganze Jahr Winter.|ohne einen Sommer|Es wird niemals Sommer.|Der Sommer bleibt aus.
        ein Land im ewigen Winter|wo immer Winter ist|Hier ist es immer Winter.|Der Sommer kommt hier nie.
        Un pays d'hiver éternel|Un pays sans été.|Il n'y a pas d'été.|Il n’y a jamais d’été ici.|Il n'y a plus d'été.
        L'été ne vient jamais.|L'hiver ne finit jamais.|un hiver sans fin|un éternel hiver|un hiver qui ne finit pas
        L'hiver dure toute l'année.|C'est toujours l'hiver.|Un pays qui ne connaît pas l'été|un hiver perpétuel
        un pays sans ete|hiver eternel|Toute l'année, c'est l'hiver.|L'hiver est éternel.|un royaume d'hivers interminables
        L'été n'arrive jamais.|un royaume où l'été n'existe pas|un pays privé d'été|L'hiver règne toute l'année.|Aucun été, seulement la neige.
        où il fait toujours hiver|Pas d'été ni de printemps.
        El verano no existe.|El invierno no termina nunca.|El invierno dura todo el año.|donde nunca es verano|No tiene veranos.|Ningún verano, solo hielo.
        Una tierra de invierno eterno.|Un mundo sin verano.|No hay verano.|Aquí nunca llega el verano.|El verano nunca llega.
        un invierno sin fin|un invierno que nunca termina|Siempre es invierno.|Es siempre invierno.|invierno todo el año
        Ya no hay verano.|sin ningún verano|un invierno perpetuo|El invierno nunca acaba.|El invierno es eterno.|tierras sin veranos
        Uma terra de inverno eterno.|Um mundo sem verão.|Não há verão.|O verão nunca chega.|um inverno sem fim|sem verao
        Aqui é sempre inverno.|um inverno que nunca acaba|inverno todo o ano|Já não há verão.|Nunca é verão.|no inverno eterno do norte
        O inverno dura o ano inteiro.|um país que não conhece o verão|um eterno inverno|O inverno é eterno.
        onde o verão não existe|O inverno não acaba nunca.|Não existe verão.|Nenhum verão, só gelo.|onde nunca chega o verão
        gdzie nigdy nie ma lata|Lato nie przychodzi nigdy.|Zima nie ma końca.|Przez cały rok panuje zima.|całoroczna zima
        Kraina wiecznej zimy.|Świat bez lata.|Nie ma tu lata.|Lato nigdy nie nadchodzi.|Zima trwa cały rok.
        zima, która nigdy się nie kończy|wieczna zima|niekończąca się zima|Zawsze jest zima.|Nigdy nie nadchodzi lato.
        Zima nigdy się nie kończy.|kraj, który nie zna lata|Swiat w okowach wiecznej zimy|zima przez cały rok|Zima jest wieczna.
    """,
    "no_winter": """
        Ein Land des ewigen Sommers.|Es gibt keinen Winter.|Der Winter kommt nie.|Inseln ohne Winter|Es ist immer Sommer.
        Der Sommer endet nie.|ein winterloses Land|endloser Sommer|Dauersommer|das ganze Jahr Sommer
        Un été éternel.|Il n'y a pas d'hiver.|des îles sans hiver|L'hiver ne vient jamais.|un été sans fin|C'est toujours l'été.
        verano eterno|Islas sin invierno.|No hay invierno.|El invierno nunca llega.|Siempre es verano.|un verano sin fin
        verão eterno|Ilhas sem inverno.|Não há inverno.|O inverno nunca chega.|É sempre verão.|um verão que nunca acaba
        wieczne lato|kraina wiecznego lata|Wyspy bez zimy.|Nie ma zimy.|Zima nigdy nie nadchodzi.|Lato trwa cały rok.|Zawsze jest lato.
    """,
    "none": """
        Es gibt keine Jahreszeiten.|eine Welt ohne Jahreszeiten|Es gibt weder Sommer noch Winter.|ohne Sommer und Winter
        un monde sans saisons|Il n'y a pas de saisons.|Il n'y a ni été ni hiver.|sans été ni hiver
        un mundo sin estaciones|No hay estaciones.|No hay ni verano ni invierno.|sin verano ni invierno
        um mundo sem estações|Não há estações do ano.|Não há nem verão nem inverno.|sem verão nem inverno
        świat bez pór roku|Nie ma pór roku.|Nie ma ani lata, ani zimy.|bez lata i zimy
    """,
    "extreme": """
        harte Winter und karge Felder|strenge Winter|hivers rudes et longues nuits|un hiver rigoureux
        inviernos crudos|crudos inviernos|invernos rigorosos|srogie zimy|surowe zimy
    """,
    "gentle": """
        ewiger Frühling|milde Winter|printemps éternel|des hivers doux|primavera eterna|inviernos suaves
        uma eterna primavera|invernos amenos|wieczna wiosna|łagodne zimy
        keine strengen Winter|sin inviernos crudos|sem invernos rigorosos|pas d'hiver rude|bez srogich zim
    """,
}

MISSES = """
    Der Sommerpalast des Königs steht am See.|ein Schloss ohne Sommerpalast|Im Sommer ziehen die Herden nach Norden.
    Kein Winter war härter als dieser.|Kein Sommer ist wie der andere.|Die Königin des Ewigen Winters herrscht.
    Kein ewiger Winter, aber kalt.|Es ist kein Land des ewigen Winters.|nicht ohne Sommer|Sie haben Angst vor dem ewigen Winter.
    Der Winter endet nie vor April.|Ohne Winterkleidung stirbt man.|Der Hof des ewigen Sommers tagt im Mai.
    Un palais d'été au bord du lac|la résidence d'été du roi|Il n'a jamais été roi.|Ce n'est pas un pays d'hiver éternel.
    Pas d'hiver éternel ici.|Aucun hiver n'a été plus dur.|La cour de l'hiver éternel|un pays sans été pluvieux|sans avoir été vu
    Il n'y a pas d'hiver sans neige.|une année sans saison des pluies|Le palais d'été ne ferme jamais.|en été comme en hiver
    Un palacio de verano junto al mar.|El palacio de verano nunca cierra.|En verano llegan los barcos.|Ningún invierno fue más duro.
    No hay invierno eterno.|No es una tierra de invierno eterno.|No hay invierno que dure cien años.|El invierno no termina hasta abril.
    No llega el verano.|Una red de trenes sin estaciones de tren|No hay estaciones espaciales.|La reina del invierno eterno
    El verano no llega hasta junio.|sin vacaciones de verano|Hay estaciones de esquí.
    Um palácio de verão junto ao mar.|No verão chegam os barcos.|No inverno neva.|Eles nunca verão o mar.|Não verão a terra.
    Não há inverno eterno.|Nenhum inverno foi tão duro.|A rainha do inverno eterno|O inverno não acaba até abril.|estações de comboio
    Pessoas que verão o fim|Não há estações de comboio.|Não é uma terra de inverno eterno.
    Letni pałac króla stoi nad jeziorem.|Minęły trzy lata.|Wojna trwała długie lata.|Nie ma wiecznej zimy.|wieczne lata wojny
    Królowa Wiecznej Zimy|Pałac Wiecznego Lata|Nie ma zimy bez śniegu.|Latem przypływają statki.|To nie kraina wiecznej zimy.
    Nie był tu od lat.|Zimą jest zimno, latem ciepło.|Lato nie nadchodzi przed czerwcem.|przez całe lato
    im ewigen Wechsel von Sommer und Winter|Sommer und Winter wechseln sich ab.|Der Sommer kommt nie ohne Regen.|Immer im Winter friert der Fluss zu.
    Il redoute toujours l'hiver.|L'hiver ne vient pas avant décembre.|Les étés sont courts.|El verano que nunca olvidé|Los inviernos son fríos.
    Verão e inverno alternam.|os povos que nunca verão o verão|Lato i zima następują po sobie.|od lata do zimy|bez lat wojny
"""


def _phrases(block):
    return [part.strip() for line in block.strip().splitlines() for part in line.split("|") if part.strip()]


def _seasons(text):
    return [cue["value"] for cue in read_thesis(text)["cues"] if cue.get("field") == "climate.seasonality"]


@pytest.mark.parametrize("value", HITS)
def test_the_brief_reads_seasons_in_five_more_languages(value):
    read = {text: _seasons(text) for text in _phrases(HITS[value])}
    assert {text: found for text, found in read.items() if found != [value]} == {}


def test_phrases_that_only_name_a_season_change_nothing():
    read = {text: _seasons(text) for text in _phrases(MISSES)}
    assert {text: found for text, found in read.items() if found} == {}


def test_a_refused_year_is_said_back():
    notes = str(read_thesis("Kein ewiger Winter, aber kalt."))
    assert "kein ewiger winter" in notes and "refuses a year without seasons" in notes


def test_the_vocabulary_lists_the_phrases_as_a_writer_types_them():
    from world.brief import vocabulary
    listed = str(vocabulary())
    for phrase in ("ewiger Winter", "hiver éternel", "sin verano", "sem verão", "wieczna zima"):
        assert phrase in listed
