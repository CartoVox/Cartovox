"""Optional, independent author choices over the existing region models."""
from collections.abc import Mapping

from .desert_ground import BY_KEY
from .fantasy import FANTASY_TYPES

OPTIONS = {
    'terrain': ('Ground shape', (
        ('raise','Raise ground'), ('lower','Lower ground'), ('rough','Roughen ground'),
        ('hills','Hills'), ('lake','Lake basin'), ('deep_lake','Deep lake basin'),
        ('strait','Sea channel'), ('lowland','Lowland'), ('protect','Keep current ground'))),
    'climate': ('Area climate', (
        ('desert','Desert'), ('dry','Dry steppe'), ('wet','Wet, green country'),
        ('cold','Cold country'), ('warm','Warm country'))),
    'vegetation': ('Tree cover request', (('forest','Encourage trees'), ('open','Favor open country'))),
    'wetland': ('Wetland request', (
        ('wetland','Let climate choose wetland'), ('bog','Bog'), ('marsh','Marsh'),
        ('swamp','Swamp'), ('salt_marsh','Salt marsh'), ('mangrove','Mangrove coast'))),
    'hydrology': ('River flow request', (('sealed','Built-over ground'),)),
    'surface': ('Surface material', tuple((key,material.label) for key,material in BY_KEY.items())),
    'fantasy': ('Fantasy map coloring', tuple((key,label) for key,label,_color,_marine in FANTASY_TYPES)),
    'delta': ('River delta request', (('on','Request a river delta'),)),
}


def normalise(raw):
    if not isinstance(raw,Mapping): return {}
    return {field:value for field,(_label,choices) in OPTIONS.items()
            if isinstance((value:=raw.get(field)),str)
            and value in {'none',*(key for key,_label in choices)}}


def catalog():
    return [{'field':field,'label':label,'choices':[
        {'value':'','label':'Follow description'},
        {'value':'none','label':'No request from this area'},
        *({'value':key,'label':name} for key,name in choices)]}
        for field,(label,choices) in OPTIONS.items()]


def apply(reading,raw):
    """Change only selected effects, retaining the author's prose and identity."""
    choices=normalise(raw)
    if not choices: return reading
    reading['effect_overrides']=choices
    for field,value in choices.items():
        reading[field]=(value=='on') if field=='delta' else '' if value=='none' else value
    for row in reading['understood']:
        if any(row.get(field) for field in choices) or 'delta' in choices and row.get('kind')=='Delta':
            # The raw sentence remains canon; do not promise its superseded effects.
            row['says']='Description retained; explicit area effects are listed below'
            for field in choices:
                if field in row: row[field]=reading[field]
    for field,(label,values) in OPTIONS.items():
        controlled=field in choices
        if not controlled and not reading.get(field): continue
        value=choices[field] if controlled else 'on' if field=='delta' else reading[field]
        selected='No request from this area' if value=='none' else dict(values)[value]
        source='area control' if controlled else 'description request'
        row=dict(word=f'{source}: {field}',kind='',fantasy='',terrain='',climate='',
                 hydrology='',vegetation='',says=f'{label}{"" if controlled else " from description"}: {selected}')
        row[field]=reading[field]
        reading['understood'].append(row)
    return reading
