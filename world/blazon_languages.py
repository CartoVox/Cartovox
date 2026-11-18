"""Blazons for the interface, composed from the validated shield design."""
from __future__ import annotations

# Each row follows one design key. Compound nouns carry their explicit plurals.
# Romance nouns use gender, singular and plural. German adds the dative plural.
# Polish adds the instrumental singular and plural for accompanying charges.
CHARGES = {
    # kind       French | Spanish | Portuguese | German | Polish
    "mullet": "f étoile étoiles|f estrella estrellas|f estrela estrelas|m Stern Sterne Sternen|f gwiazda gwiazdy gwiazdą gwiazdami",
    "estoile": "f étoile_à_six_rais étoiles_à_six_rais|f estrella_de_seis_puntas estrellas_de_seis_puntas|f estrela_de_seis_pontas estrelas_de_seis_pontas|m Sechsstern Sechssterne Sechssternen|f gwiazda_sześcioramienna gwiazdy_sześcioramienne gwiazdą_sześcioramienną gwiazdami_sześcioramiennymi",
    "crescent": "m croissant croissants|m creciente crecientes|m crescente crescentes|m Halbmond Halbmonde Halbmonden|m półksiężyc półksiężyce półksiężycem półksiężycami",
    "roundel": "m disque disques|m roel roeles|m disco discos|f Scheibe Scheiben Scheiben|n koło koła kołem kołami",
    "annulet": "m annelet annelets|m anillete anilletes|m anel anéis|m Ring Ringe Ringen|m pierścień pierścienie pierścieniem pierścieniami",
    "lozenge": "f losange losanges|m losange losanges|f lisonja lisonjas|f Raute Rauten Rauten|m romb romby rombem rombami",
    "tower": "f tour tours|f torre torres|f torre torres|m Turm Türme Türmen|f wieża wieże wieżą wieżami",
    "crown": "f couronne couronnes|f corona coronas|f coroa coroas|f Krone Kronen Kronen|f korona korony koroną koronami",
    "key": "f clé clés|f llave llaves|f chave chaves|m Schlüssel Schlüssel Schlüsseln|m klucz klucze kluczem kluczami",
    "sword": "f épée épées|f espada espadas|f espada espadas|n Schwert Schwerter Schwertern|m miecz miecze mieczem mieczami",
    "tree": "m arbre arbres|m árbol árboles|f árvore árvores|m Baum Bäume Bäumen|n drzewo drzewa drzewem drzewami",
    "anchor": "f ancre ancres|f ancla anclas|f âncora âncoras|m Anker Anker Ankern|f kotwica kotwice kotwicą kotwicami",
    "sun": "m soleil soleils|m sol soles|m sol sóis|f Sonne Sonnen Sonnen|n słońce słońca słońcem słońcami",
    "trimount": "m mont_à_trois_coupeaux monts_à_trois_coupeaux|m monte_de_tres_cimas montes_de_tres_cimas|m monte_de_três_cômoros montes_de_três_cômoros|m Dreiberg Dreiberge Dreibergen|n trójwzgórze trójwzgórza trójwzgórzem trójwzgórzami",
    "fish": "m poisson poissons|m pez peces|m peixe peixes|m Fisch Fische Fischen|f ryba ryby rybą rybami",
    "garb": "f gerbe gerbes|f gavilla gavillas|m feixe feixes|f Garbe Garben Garben|m snop snopy snopem snopami",
    "axe": "f hache haches|f hacha hachas|m machado machados|f Axt Äxte Äxten|m topór topory toporem toporami",
}
ORDINARIES = {
    "fess": "f fasce|f faja|f faixa|m Balken|m pas",
    "pale": "m pal|m palo|f pala|m Pfahl|m słup",
    "bend": "f bande|f banda|f banda|m Schrägbalken|m skos",
    "bend sinister": "f barre|f barra|f barra|m Schräglinksbalken|m lewy_skos",
    "chevron": "m chevron|m cabrio|f asna|m Sparren|f krokiew",
    "cross": "f croix|f cruz|f cruz|n Kreuz|m krzyż",
    "saltire": "m sautoir|f aspa|f aspa|m Schragen|m krzyż_ukośny",
    "chief": "m chef|m jefe|m chefe|n Schildhaupt|f głowica",
    "bordure": "f bordure|f bordura|f bordadura|m Schildbord|n obramowanie",
    "pile": "f pile|f pila|f pilha|m Sturzkeil|m klin_odwrócony",
}
DIVISIONS = {
    "per pale": "parti|partido|partido|gespalten|dwudzielna w słup",
    "per fess": "coupé|cortado|cortado|geteilt|dwudzielna w pas",
    "per bend": "tranché|tronchado|fendido|schräggeteilt|dzielona w skos",
    "per bend sinister": "taillé|tajado|talhado|schräglinksgeteilt|dzielona w lewy skos",
    "per chevron": "parti en chevron|cortado en cabrio|cortado em asna|sparrenförmig geteilt|dzielona w krokiew",
    "per saltire": "écartelé en sautoir|cuartelado en aspa|franchado|schräggeviert|dzielona w krzyż ukośny",
    "quarterly": "écartelé|cuartelado|esquartelado|geviert|czterodzielna w krzyż",
    "paly": "palé|palado|palado|mehrfach gespalten|w słupy",
    "barry": "fascé|fajado|faixado|mehrfach geteilt|w pasy",
    "bendy": "bandé|bandado|bandado|mehrfach schräggeteilt|w skosy",
    "chequy": "échiqueté|jaquelado|xadrezado|geschacht|szachowana",
}
LANGUAGES = ("fr", "es", "pt", "de", "pl")
TINCTURES = {
    "or": "or|oro|ouro|Gold golden|złot",
    "argent": "argent|plata|prata|Silber silbern|srebrn",
    "gules": "gueules|gules|vermelho|Rot rot|czerwon",
    "azure": "azur|azur|azul|Blau blau|błękitn",
    "vert": "sinople|sinople|verde|Grün grün|zielon",
    "purpure": "pourpre|púrpura|púrpura|Purpur purpurn|purpurow",
    "sable": "sable|sable|negro|Schwarz schwarz|czarn",
}
ON = {"chief", "pile", "cross", "saltire"}
COUNT = {"one": 1, "two": 2, "three": 3}


def term(table, key, code):
    return table[key].split("|")[LANGUAGES.index(code)]


def noun(table, key, code):
    return [word.replace("_", " ") for word in term(table, key, code).split()]


def french_de(word):
    return ("d’" if word[0] in "aeioué" else "de ") + word


def romance_number(code, gender, singular, count):
    feminine = gender == "f"
    if code == "fr":
        numbers = ("une" if feminine else "un", "deux", "trois")
    elif code == "pt":
        numbers = ("uma" if feminine else "um", "duas" if feminine else "dois", "três")
    else:
        # Feminine nouns with stressed initial a take the short article.
        numbers = ("una" if feminine and singular not in ("ancla", "hacha", "aspa") else "un",
                   "dos", "tres")
    return numbers[count - 1]


def french_article(gender, name):
    if name[0] in "aeioué":
        return " à l’"
    return " à la " if gender == "f" else " au "


def romance_charge(charge, code):
    if charge["kind"] == "roundel" and charge["tincture"] != "counterchanged":
        metal = charge["tincture"] in ("or", "argent")
        names = {"fr": ("m besant besants", "m tourteau tourteaux"),
                 "es": ("m bezante bezantes", "m roel roeles"),
                 "pt": ("m besante besantes", "f arruela arruelas")}
        return names[code][0 if metal else 1].split()
    return noun(CHARGES, charge["kind"], code)


def romance(spec, code):
    fr, pt = code == "fr", code == "pt"
    conjunction = {"fr": " et ", "es": " y ", "pt": " e "}[code]

    def colour(key):
        word = term(TINCTURES, key, code)
        return french_de(word) if fr else "de " + word

    field = spec["field"]
    words = conjunction.join(colour(key) for key in field["tinctures"])
    if field["division"] != "plain":
        words = term(DIVISIONS, field["division"], code) + " " + words
    ordinary = spec.get("ordinary")
    charge = spec.get("charge")
    if ordinary:
        gender, name = noun(ORDINARIES, ordinary["kind"], code)
        female = gender == "f"
        article = french_article(gender, name) if fr else ", " + romance_number(code, gender, name, 1) + " "
        line = ""
        if ordinary["line"] == "wavy":
            stem = "ondé" if fr else "ondad"
            line = " " + (stem + ("e" if female else "") if fr else stem + ("a" if female else "o"))
        words += article + name + line + " " + colour(ordinary["tincture"])
    if charge:
        gender, singular, plural = romance_charge(charge, code)
        count = COUNT[charge["arrangement"]]
        article = romance_number(code, gender, singular, count)
        piece = article + " " + (singular if count == 1 else plural)
        if ordinary:
            if ordinary["kind"] == "bordure":
                # The charges lie in the field enclosed by the border.
                join = {"fr": ", en son champ ", "es": ", en el campo ", "pt": ", no campo "}[code]
            else:
                loaded = ordinary["kind"] in ON
                if fr:
                    verb = ("chargé" if loaded else "accompagné") + ("e" if female else "")
                    join = " " + verb + " "
                    piece = french_de(piece)
                else:
                    verb = ("carregad" if pt else "cargad") if loaded else ("acompanhad" if pt else "acompañad")
                    join = " " + verb + ("a" if female else "o") + " de "
            words += join + piece
        elif fr:
            # With a single charge French takes the definite article.
            words += french_article(gender, singular) + singular if count == 1 else " à " + piece
        else:
            words += ", " + piece
        if charge["tincture"] == "counterchanged":
            words += {"fr": " de l’un en l’autre", "es": " del uno en el otro", "pt": " de um no outro"}[code]
        else:
            words += " " + colour(charge["tincture"])
    return words


def german(spec):
    field = spec["field"]
    colours = [term(TINCTURES, key, "de").split()[0] for key in field["tinctures"]]
    words = "In " + colours[0] if len(colours) == 1 else "Von " + " und ".join(colours) + " " + term(DIVISIONS, field["division"], "de")
    ordinary, charge = spec.get("ordinary"), spec.get("charge")
    if ordinary:
        gender, name = noun(ORDINARIES, ordinary["kind"], "de")
        adjective = term(TINCTURES, ordinary["tincture"], "de").split()[1]
        ending = {"m":"er", "n":"es", "f":"e"}[gender]
        line = "gewellt" + ending + " " if ordinary["line"] == "wavy" else ""
        words += (" eine " if gender == "f" else " ein ") + adjective + ending + " " + line + name
    if charge:
        gender, singular, plural, dative = noun(CHARGES, charge["kind"], "de")
        count = COUNT[charge["arrangement"]]
        governed = ordinary and ordinary["kind"] != "bordure"
        if governed:
            words += ", belegt mit" if ordinary["kind"] in ON else ", begleitet von"
        elif ordinary or len(colours) > 1:
            words += ", darin"
        one = ({"m":"einem", "f":"einer", "n":"einem"} if governed else {"m":"ein", "f":"eine", "n":"ein"})[gender]
        words += " " + (one, "zwei", "drei")[count-1] + " "
        if charge["tincture"] != "counterchanged":
            ending = "en" if governed else "e" if count > 1 else {"m":"er","f":"e","n":"es"}[gender]
            words += term(TINCTURES, charge["tincture"], "de").split()[1] + ending + " "
        words += singular if count == 1 else dative if governed else plural
        if charge["tincture"] == "counterchanged":
            words += " in verwechselten Farben"
    return words


def polish(spec):
    field = spec["field"]
    def colour(key):
        return term(TINCTURES, key, "pl")

    colours = [colour(key) for key in field["tinctures"]]
    if len(colours) == 1:
        words = "W polu " + colours[0] + "ym"
    else:
        division = term(DIVISIONS, field["division"], "pl")
        words = "Tarcza " + division + ", pola " + " i ".join(c + "e" for c in colours)
    ordinary, charge = spec.get("ordinary"), spec.get("charge")
    nominative = {"m":"y", "f":"a", "n":"e"}
    if ordinary:
        gender, name = noun(ORDINARIES, ordinary["kind"], "pl")
        ending = nominative[gender]
        words += " " + name + (" falist"+ending if ordinary["line"] == "wavy" else "") + " " + colour(ordinary["tincture"]) + ending
    if charge:
        gender, singular, plural, instrument, instruments = noun(CHARGES, charge["kind"], "pl")
        count = COUNT[charge["arrangement"]]
        governed = ordinary and ordinary["kind"] != "bordure"
        if governed:
            # Agreement is with the ordinary, instrument with the charge.
            head_gender = noun(ORDINARIES, ordinary["kind"], "pl")[0]
            if ordinary["kind"] in ON:
                words += " obciążon" + nominative[head_gender]
            else:
                words += " między"
        elif ordinary or len(colours)>1:
            words += ", w polu" if ordinary else ", w nich"
        if governed:
            numbers = ("", "dwiema" if gender == "f" else "dwoma", "trzema")
            form = instrument if count == 1 else instruments
            ending = ("ą" if gender == "f" else "ym") if count == 1 else "ymi"
        else:
            numbers = ("", "dwie" if gender == "f" else "dwa", "trzy")
            form = singular if count == 1 else plural
            ending = nominative[gender] if count == 1 else "e"
        words += " " + " ".join(filter(None, (numbers[count - 1], form)))
        if charge["tincture"] == "counterchanged":
            words += " barw przemiennych"
        else:
            words += " " + colour(charge["tincture"]) + ending
    return words


def blazons(spec):
    result = {}
    for code in LANGUAGES:
        words = german(spec) if code == "de" else polish(spec) if code == "pl" else romance(spec, code)
        result[code] = words[0].upper() + words[1:] + "."
    return result
