"""Opt-in arms designs. Unedited generated seals stay on the classic recipe."""
from __future__ import annotations

from collections.abc import Mapping
import random

from . import heraldry_charges as art, heraldry_geometry as geo

FURS = {
    "ermine": ("argent", "sable"), "ermines": ("sable", "argent"),
    "erminois": ("or", "sable"), "pean": ("sable", "or"),
    "vair": ("argent", "azure"), "counter-vair": ("argent", "azure"),
    "vair in pale": ("argent", "azure"), "potent": ("argent", "azure"),
    "counter-potent": ("argent", "azure"),
}
RANKS = ("sovereign", "peer", "knight", "gentleman")
CORONETS = ("duke", "marquess", "earl", "viscount", "baron")
COMPARTMENTS = ("grass", "rock", "waves")
ARRANGEMENTS = ("one", "two", "two in fess", "three", "four", "semé")
ON = ("chief", "pile", "cross", "saltire", "inescutcheon", "billet", "quarter", "canton")
WITHIN = ("orle", "bordure", "tressure")
CHARGES = tuple(k for members in art.GROUPS.values() for k in members)


def options():
    from . import heraldry as h
    return {"shapes": [*h.SHAPES, *geo.SHIELDS], "divisions": [*h.DIVISIONS, *geo.DIVISIONS],
            "ordinaries": [*h.ORDINARIES, *geo.ORDINARIES], "lines": list(geo.LINES),
            "charges": list(CHARGES), "groups": art.GROUPS, "counts": geo.COUNTS,
            "motifs": {k: art.DRAWINGS.get(k) or (h._charge_path(k),) for k in CHARGES},
            "arrangements": list(ARRANGEMENTS), "helms": RANKS, "coronets": CORONETS,
            "compartments": COMPARTMENTS, "on": ON,
            "tinctures": [{"id": k, "colour": v, "metal": k in h.METALS} for k,v in h.TINCTURES.items()]
                         + [{"id": k, "colour": h.TINCTURES[a], "metal": False, "fur": True}
                            for k,(a,b) in FURS.items()]}


def needs_workshop(value):
    from . import heraldry as h
    field, ordinary, charge = (value.get(key) or {} for key in ("field", "ordinary", "charge"))
    if not all(isinstance(v, Mapping) for v in (field, ordinary, charge)):
        raise ValueError("Choose a field, ordinary and charges")
    inks = field.get("tinctures") or []
    if not isinstance(inks, (tuple, list)) or not all(isinstance(t, str) for t in inks):
        raise ValueError("Choose the field tinctures")
    return (value.get("version") == 2 or value.get("ornaments")
            or value.get("shape", "heater") not in h.SHAPES
            or field.get("division", "plain") not in h.DIVISIONS or "count" in field or "line" in field
            or any(t not in h.TINCTURES for t in inks)
            or ordinary and (ordinary.get("kind") not in h.ORDINARIES or ordinary.get("line","plain") not in h.LINES
                             or ordinary.get("tincture") not in tuple(h.TINCTURES))
            or charge and (charge.get("kind") not in h.CHARGES or charge.get("arrangement","one") not in h.ARRANGEMENTS
                           or charge.get("tincture") in (*FURS, "proper")))


def contrast(a, b):
    from . import heraldry as h
    return a != b and (a in FURS or b in FURS or a == "proper" or h.is_metal(a) != h.is_metal(b))


def clean(value):
    from . import heraldry as h
    def select(key, choices, message):
        if not isinstance(key, str) or key not in choices:
            raise ValueError(message)
        return key

    shape = select(value.get("shape", "heater"), (*h.SHAPES, *geo.SHIELDS), "Choose a shield shape")
    field = value.get("field") or {}
    division = select(field.get("division","plain"), (*h.DIVISIONS,*geo.DIVISIONS), "Choose a division of the field")
    inks = list(field.get("tinctures") or [])
    palette = (*h.TINCTURES, *FURS)
    tierced = division.startswith("tierced") or division == "per pall inverted"
    if len(inks) != (3 if tierced else 1 if division == "plain" else 2) or any(t not in palette for t in inks):
        raise ValueError("Choose the field tinctures")
    if len(inks) > 1 and (not contrast(inks[0], inks[1]) or len(set(inks)) != len(inks)):
        raise ValueError("A divided field is one metal and one colour (the rule of tincture)")
    out = {"division": division, "tinctures": inks}
    spec = {"version": 2, "shape": shape, "field": out}
    if division != "plain":
        out["line"] = select(field.get("line", "plain"), geo.LINES, "Choose a line of partition")
    if division in geo.COUNTS:
        count = field.get("count", 8 if division in ("gyronny", "barry") else 6)
        if type(count) is not int or count not in geo.COUNTS[division]:
            raise ValueError("Choose a count for the division")
        out["count"] = count
    under = inks[0]
    if ordinary := value.get("ordinary"):
        if division != "plain":
            raise ValueError("Lay an ordinary on a plain field")
        kind = select(ordinary.get("kind"), (*h.ORDINARIES,*geo.ORDINARIES), "Choose the ordinary")
        line = select(ordinary.get("line","plain"), geo.LINES, "Choose a line of partition")
        ink = select(ordinary.get("tincture"), palette, "Choose the ordinary's tincture")
        if not contrast(ink, under):
            raise ValueError("The ordinary breaks the rule of tincture")
        spec["ordinary"] = {"kind": kind, "line": line, "tincture": ink}
        if kind in ON:
            under = ink
    if charge := value.get("charge"):
        kind = select(charge.get("kind"), CHARGES, "Choose the charge and how many")
        arrangement = select(charge.get("arrangement","one"), ARRANGEMENTS, "Choose the charge and how many")
        ink = charge.get("tincture")
        if division != "plain" and ink != "proper":
            ink = "counterchanged"
        elif not contrast(select(ink, (*palette, "proper"), "Choose the charge's tincture"), under):
            raise ValueError("The charge breaks the rule of tincture")
        spec["charge"] = {"kind": kind, "arrangement": arrangement, "tincture": ink}
    extras = value.get("ornaments") or {}
    if not isinstance(extras, Mapping):
        raise ValueError("Choose the ornaments")
    frame = {}
    for k, choices in (("helm", RANKS), ("crest", CHARGES), ("coronet", CORONETS),
                       ("compartment", COMPARTMENTS), ("left", art.BEASTS), ("right", art.BEASTS)):
        if extras.get(k):
            frame[k] = select(extras[k], choices, "Choose the ornaments")
    if extras.get("crown") is True:
        frame["crown"] = True
    if lining := extras.get("mantling"):
        if not isinstance(lining, (list, tuple)) or len(lining) != 2:
            raise ValueError("Choose both mantling tinctures")
        frame["mantling"] = [select(t, h.TINCTURES, "Choose both mantling tinctures") for t in lining]
    motto = extras.get("motto","")
    if not isinstance(motto, str) or len(motto) > 80 or any(not c.isprintable() and not c.isspace() for c in motto):
        raise ValueError("Use up to 80 characters for the motto")
    if motto.strip():
        frame["motto"] = " ".join(motto.split())
    if frame:
        spec["ornaments"] = frame
    return spec


def design(seed, context, base=None):
    """Bias toward established charges and simple fields. Vary a kept design
    without disturbing its colours, ornaments or the writer's motto."""
    from . import heraldry as h
    rng = random.Random(f"{int(seed)}:{context.get('id')}:workshop")
    def weighted(classic, full):
        return rng.choice(classic if rng.random() < .68 else full)
    charge = weighted((*h.CHARGES, "lion rampant", "eagle displayed", "rose", "fleur-de-lis"), CHARGES)
    line = weighted(("plain","plain","wavy"), geo.LINES)
    if base:
        spec = {**h.clean_spec(base), "version": 2}
        if "charge" in spec:
            spec["charge"] = {**spec["charge"], "kind": rng.choice([k for k in CHARGES if k != spec["charge"]["kind"]])}
        else:
            spec["shape"] = rng.choice([k for k in (*h.SHAPES,*geo.SHIELDS) if k != spec["shape"]])
        if "ordinary" in spec:
            spec["ordinary"] = {**spec["ordinary"], "line": line}
        elif spec["field"]["division"] != "plain":
            spec["field"] = {**spec["field"], "line": line}
        return clean(spec)
    a = rng.choice(h.COLOURS)
    b = rng.choice(h.METALS)
    if rng.random() < .35:
        a,b = b,a
    if rng.random() < .08:
        a = rng.choice(tuple(FURS))
    spec = {"version": 2, "shape": weighted(h.SHAPES, (*h.SHAPES,*geo.SHIELDS)),
            "field": {"division": "plain", "tinctures": [a]}}
    style = rng.random()
    if style < .36:
        division = weighted(h.DIVISIONS[1:], (*h.DIVISIONS[1:],*geo.DIVISIONS))
        inks = [a,b]
        if division.startswith("tierced") or division == "per pall inverted":
            inks.append(rng.choice([t for t in h.COLOURS if t not in inks]))
        spec["field"] = {"division": division, "line": line, "tinctures": inks}
        if division in geo.COUNTS:
            spec["field"]["count"] = rng.choice(geo.COUNTS[division])
    elif style < .7:
        kind = weighted(h.ORDINARIES, (*h.ORDINARIES,*geo.ORDINARIES))
        spec["ordinary"] = {"kind": kind, "line": line, "tincture": b}
        if kind in ON:
            b = a
    if style >= .7 or rng.random() < .54:
        spec["charge"] = {"kind": charge, "arrangement": weighted(("one","one","three"), ARRANGEMENTS), "tincture": b}
    if rng.random() < .18:
        spec["ornaments"] = {"helm": rng.choice(RANKS), "crest": charge, "mantling": [rng.choice(h.COLOURS), "argent"]}
    return clean(spec)


def _plural(kind):
    from .heraldry import PLURALS
    if kind in PLURALS:
        return PLURALS[kind]
    irregular = {"wolf":"wolves","fox":"foxes","phoenix":"phoenixes","goose":"geese","salmon":"salmon","starfish":"starfish",
                 "fleur-de-lis":"fleurs-de-lis","ivy leaf":"ivy leaves","oak leaf":"oak leaves",
                 "maple leaf":"maple leaves","scales":"pairs of scales","chain":"chains","lotus":"lotuses",
                 "compass":"compasses","hourglass":"hourglasses","grapes":"bunches of grapes",
                 "lightning":"flashes of lightning","octopus":"octopuses","triskelion":"triskelia",
                 "portcullis":"portcullises","arch":"arches","Maltese cross":"Maltese crosses",
                 "torch":"torches","pegasus":"pegasi","hart's head":"harts’ heads","laurel":"sprigs of laurel"}
    if kind in irregular:
        return irregular[kind]
    if kind.startswith(("lion ","stag ","horse ","eagle ","cat ","cross ","mullet ")):
        first, rest = kind.split(" ",1)
        return ("crosses" if first == "cross" else first+"s")+" "+rest
    if kind.endswith("y") and kind[-2] not in "aeiou":
        return kind[:-1]+"ies"
    return kind+"s"


def _charge_words(charge):
    from .heraldry import ROUNDELS
    kind, count, ink = charge["kind"], charge["arrangement"], charge["tincture"]
    if kind == "roundel" and ink in ROUNDELS:
        kind, ink = ROUNDELS[ink], ""
    if count == "one":
        noun = {"grapes":"bunch of grapes","scales":"pair of scales","lightning":"flash of lightning",
                "laurel":"sprig of laurel"}.get(kind,kind)
        words = ("an " if noun[0] in "aeiou" and noun != "unicorn" else "a ")+noun
    elif count == "semé":
        words = "semé of "+_plural(kind)
    else:
        words = count.split()[0]+" "+_plural(kind)+{"two":" in pale", "two in fess":" in fess",
                                                    "three":" two and one", "four":" quarterly"}[count]
    return (words+" "+ink).rstrip()


def blazon(spec, lang="en"):
    """Use conventional English blazon and localized, ordered armorial captions.

    The captions use the same heraldic vocabulary as the controls. Count
    marks keep the names of figures in the nominative in all languages.
    """
    from .ui_text import catalog
    labels = catalog(lang)
    def term(key):
        if lang == "en":
            return key
        label = key[0].upper()+key[1:]
        return labels.get(label+"|arms", labels.get(label, label))
    def description(part):
        line = part.get("line","plain")
        return "" if line == "plain" else " "+term(line+" line" if lang != "en" else line)

    field = spec["field"]
    division = field["division"]
    inks = [term(k) for k in field["tinctures"]]
    words = ""
    if division != "plain":
        words = term("quarterly" if division == "quarterly of n" else division)
        if field.get("count"):
            words += (" of " if lang == "en" else " × ")+str(field["count"])
        words += description(field)+" "
    words += (", ".join(inks[:-1])+" and "+inks[-1] if lang == "en" and len(inks)>1 else " / ".join(inks))
    parts = [words[0].upper()+words[1:]]
    charge = spec.get("charge")
    if ordinary := spec.get("ordinary"):
        kind = ordinary["kind"]
        figure = term(kind)+description(ordinary)+" "+term(ordinary["tincture"])
        if lang == "en":
            figure = ("an " if kind[0] in "aeiou" else "a ")+figure
            if kind == "flaunches":
                figure = figure[2:]
            if charge and charge["arrangement"] == "semé":
                if kind in ON:
                    figure += " "+_charge_words(charge)
                else:
                    parts[0] += " "+_charge_words(charge)
                charge = None
            if charge:
                detail = _charge_words(charge)
                if kind in WITHIN:
                    figure = detail+" within "+figure
                elif kind in ON:
                    figure = "on "+figure+" "+detail
                else:
                    figure += " accompanied by "+detail
                charge = None
        parts.append(figure)
    if charge:
        if lang == "en":
            parts.append(_charge_words(charge))
        else:
            count = {"one":"1 ×", "two":term("two in pale"), "two in fess":term("two in fess"),
                     "three":term("two and one"), "four":term("four quarterly"), "semé":term("semé")}[charge["arrangement"]]
            parts.append(f'{count} {term(charge["kind"])} {term(charge["tincture"])}')
    frame = spec.get("ornaments",{})
    if lang == "en" and frame:
        return ", ".join(parts)+". "+_honours(frame)
    for key, label in (("helm","helm"),("coronet","coronet"),("crest","crest on a torse"),
                       ("mantling","mantling"),("left","dexter supporter"),("right","sinister supporter"),
                       ("compartment","compartment"),("crown","crown"),("motto","motto")):
        if k := frame.get(key):
            if key == "crown":
                parts.append(term(label))
                continue
            if key == "motto":
                value = f"“{k}”"
            elif key == "mantling":
                value = (" lined " if lang == "en" else " / ").join(term(t) for t in k)
            else:
                value = term(k)
            parts.append(term(label)+" "+value)
    return ", ".join(parts)+"."



def _honours(frame):
    """External ornaments follow the blazon of the shield itself."""
    words = []
    if rank := frame.get("helm"):
        words.append(f"a {rank}’s helm")
    if rank := frame.get("coronet"):
        words.append(("an " if rank == "earl" else "a ")+rank+"’s coronet")
    if pair := frame.get("mantling"):
        words.append(f"mantling {pair[0]} lined {pair[1]}")
    for key, role in (("crest","for a crest on a torse"), ("left","to dexter"), ("right","to sinister")):
        if kind := frame.get(key):
            figure = _charge_words({"kind":kind,"tincture":"proper","arrangement":"one"})
            words.append(role+" "+figure)
    if base := frame.get("compartment"):
        words.append("on a compartment of "+base)
    if frame.get("crown"):
        words.append("a crown or above all")
    if motto := frame.get("motto"):
        words.append(f"motto “{motto}”")
    text = ", ".join(words)
    return text[0].upper()+text[1:]+"."
