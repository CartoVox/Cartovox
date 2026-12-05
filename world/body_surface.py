"""Read surface appearance choices and short material descriptions."""
from __future__ import annotations

import re
from collections.abc import Mapping

from .planetary_system import colour
from .ui_text import Text

MATERIALS = {
    'marble': ('Marble', '#eeeae5', '#92939e'),
    'basalt': ('Basalt', '#393b40', None),
    'sandstone': ('Sandstone', '#c58e5c', None),
    'ice': ('Ice', '#b4dded', None),
    'iron': ('Iron', '#656c73', None),
}
COLOURS = {
    'white|weiß|weiss|blanc|blanche|blanc[oa]|branc[oa]|biał[aye]': '#f0ede8',
    'black|schwarz|noir|noire|negr[oa]|pret[oa]|czarn[aye]': '#24252a',
    'silver|silber|argent|plata|prata|srebr[oa]': '#b7bec9',
    'gold|golden|dor[oa]|dourad[oa]|złot[oa]': '#c99743',
    'gr[ae]y|grau|gris|cinza|szar[aye]': '#85858a',
    'red|rot|rouge|roj[oa]|vermelh[oa]|czerwon[aye]': '#9e4538',
    'rust|rost|rouille|óxido|ferrugem|rdza': '#965037',
    'blue|blau|bleu|bleue|azul|niebiesk[iae]': '#527da2',
    'green|grün|vert|verte|verde|zielon[aye]': '#54856c',
    'purple|violet|violeta|morado|roxo|fioletow[aye]': '#80668e',
}
_MATERIAL_WORDS = {
    'marble': 'marble|marmor|marbre|mármol|mármore|marmur',
    'basalt': 'basalt|basalte|basalto|bazalt',
    'sandstone': 'sandstone|sandstein|grès|arenisca|arenito|piaskowiec',
    'ice': 'ice|eis|glace|hielo|gelo|lód',
    'iron': 'iron|eisen|fer|hierro|ferro|żelazo|żelaza',
}
_VEINS = r'\b(?:veins?|veined|adern|veines?|vein[ea]d[oa]|vetas?|veios?|żyły|żyłami)\b'
_CONNECTORS = frozenset(
    'a an the of with and in look looks looking like is are made from it they basically um aus mit und '
    'de del du en avec et le la el las los con y com e um uma z ze i oraz w'.split())
_WORD = re.compile(r'#[\w]+|[^\W_]+(?:[’-][^\W_]+)*')
_LIMIT = 160


def clean(value):
    if not isinstance(value, Mapping) or set(value) - {'description', 'material', 'base_colour', 'vein_colour'}:
        raise ValueError(Text('Choose a surface material, a short description or colours.'))
    out = {}
    description = value.get('description', '')
    if not isinstance(description, str) or len(description) > _LIMIT:
        raise ValueError(Text('Use up to 160 characters to describe a surface.'))
    if description.strip():
        out['description'] = description.strip()
    material = value.get('material', '')
    if material:
        if not isinstance(material, str) or material not in MATERIALS:
            raise ValueError(Text('Choose a surface material, a short description or colours.'))
        out['material'] = material
    for key in ('base_colour', 'vein_colour'):
        given = value.get(key)
        if given:
            found = colour(given, '')
            if not found:
                raise ValueError(Text('Write a colour as six hex digits, such as #f0ede8.'))
            out[key] = found
    return out


def _read(description):
    from .brief import _matches

    def word(pattern):
        return rf'(?<!\w)(?:{pattern})(?!\w)'

    lowered = description.lower()
    materials = sorted(_matches([(word(words), key) for key, words in _MATERIAL_WORDS.items()], lowered),
                       key=lambda hit: hit[0].start())
    colours = sorted(_matches([(word(words), value) for words, value in COLOURS.items()]
                              + [(r'(?<!\w)#[a-f0-9]{6}(?!\w)', None)], lowered),
                     key=lambda hit: hit[0].start())
    veins = list(re.finditer(_VEINS, lowered))
    read = [match.span() for match in veins]
    found = {}
    if materials:
        match, (_, key) = materials[0]
        found['material'] = key
        read.append(match.span())
    if colours:
        match, (_, value) = colours[0]
        after_material = materials and match.start() >= materials[0][0].end()
        if not veins or (match.start() < veins[0].start() and not after_material):
            found['base_colour'] = value or match.group()
            read.append(match.span())
            colours = colours[1:]
    if veins and (colours or len(materials) > 1):
        match, (_, value) = colours[0] if colours else materials[1]
        found['vein_colour'] = MATERIALS[value][1] if value in MATERIALS else value or match.group()
        read.append(match.span())
    elif veins:
        found['vein_colour'] = '#92939e'

    unread = list(dict.fromkeys(
        token.group() for token in _WORD.finditer(lowered)
        if token.group() not in _CONNECTORS
        and not any(start <= token.start() and token.end() <= end for start, end in read)
    ))
    return {**found, 'unread': unread}


def describe(choices):
    description = choices.get('description', '')
    appearance = _read(description) if description else {'unread': []}
    appearance.update({key: value for key, value in choices.items() if key != 'description'})
    if 'material' in appearance:
        _, base, vein = MATERIALS[appearance['material']]
        appearance.setdefault('base_colour', base)
        if vein:
            appearance.setdefault('vein_colour', vein)
    return appearance
