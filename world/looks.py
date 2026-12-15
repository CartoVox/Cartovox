"""Read look data from the same loose or packaged JSON as the city workers."""
import copy
import json
import math
import re

from .web_assets import WebAssets

_catalogue = None
_GROUPS = {'looks': 'look', 'cultures': 'culture', 'moods': 'mood'}
_ID = re.compile('[a-z][a-z0-9_-]*')
_COLOUR = re.compile(r'#(?:[0-9a-f]{3}|[0-9a-f]{6})|rgba?\([0-9., ]+\)', re.I)


def _finite(n):
    return type(n) in (int, float) and math.isfinite(n)


def _validate_groups(row):
    for k in ('forms', 'trees', 'ink', 'paper', 'light', 'type', 'scene', 'world'):
        if not isinstance(row.get(k, {}), dict):
            raise ValueError(k)
    forms = row.get('forms', {})
    for k in ('roofs', 'footprints'):
        dist = forms.get(k, {})
        if (not isinstance(dist, dict) or any(not _finite(n) or n < 0 for n in dist.values())
                or dist and abs(sum(dist.values()) - 1) > 1e-6):
            raise ValueError(k)
    sizes = row.get('type', {}).get('sizes_mm', {})
    if not isinstance(sizes, dict) or any(not _finite(v) or v <= 0 for v in sizes.values()):
        raise ValueError('sizes_mm')
    for k, v in row.get('ink', {}).items():
        if k.endswith('_mm') and (not _finite(v) or v < 0):
            raise ValueError(k)
    light = row.get('light', {})
    sun = light.get('sun', 315)
    if not _finite(sun) or not 0 <= sun < 360 or not isinstance(light.get('shadows', True), bool):
        raise ValueError('light')
    for group, keys in [('trees', row.get('trees', {})), ('paper', ['texture']), ('ink', ['line']),
                        ('world', ['map_style']), ('forms', ['walls', 'towers', 'gates'])]:
        for k in keys:
            name = row.get(group, {}).get(k, 'default')
            if not isinstance(name, str) or not _ID.fullmatch(name):
                raise ValueError(k)
    for k in ('object_style', 'local'):
        if not isinstance(row.get('scene', {}).get(k, {}), dict):
            raise ValueError(k)


def validate(row, group='looks'):
    if not _ID.fullmatch(row.get('id', '')) or row.get('schema') != f'cartovox-{_GROUPS[group]}/1':
        raise ValueError(group)
    if group == 'moods':
        if not isinstance(row.get('ops'), list):
            raise ValueError('ops')
        for op in row['ops']:
            if op['op'] == 'mix':
                if not _COLOUR.fullmatch(op['toward']) or not isinstance(op['keys'], list) or not math.isfinite(op['t']):
                    raise ValueError('mix')
            elif op['op'] != 'set' or not re.fullmatch(r'render\.[a-zA-Z_]+', op['path']):
                raise ValueError('set')
        return row
    _validate_groups(row)
    colours = row.get('palette', {})
    if group == 'looks' and not {'paper', 'land', 'water', 'road', 'roof', 'ink'} <= colours.keys():
        raise ValueError('palette')
    if (not row.get('label', '').strip() or not isinstance(row.get('aliases', []), list)
            or any(not _ID.fullmatch(a) for a in row.get('aliases', []))
            or any(not _COLOUR.fullmatch(c) for k in ('palette', 'wards', 'materials')
                   for c in (row.get(k) or {}).values())):
        raise ValueError(row['id'])
    return row


def register(data):
    global _catalogue
    result = {'formulas': data['formulas'], 'aliases': {}}
    for group in _GROUPS:
        rows = data.get(group, [])
        result[group] = {validate(row, group)['id']: row for row in rows}
        if len(result[group]) != len(rows):
            raise ValueError(group)
    for row in result['looks'].values():
        for name in row.get('aliases', []):
            if name in result['looks'] or name in result['aliases']:
                raise ValueError(name)
            result['aliases'][name] = row['id']
    _catalogue = copy.deepcopy(result)


def ready():
    if _catalogue is None:
        assets = WebAssets.default()

        def read(path):
            return json.loads(assets.read(f'looks/{path}.json')[0])

        data = {'formulas': read('_formulas')}
        for group, names in read('index').items():
            prefix = '' if group == 'looks' else group + '/'
            data[group] = [read(prefix + name) for name in names]
        register(data)
    return _catalogue


def ids(*, featured=False):
    rows = sorted(ready()['looks'].values(), key=lambda r: r.get('featuredOrder', r.get('order', 0)) if featured else r.get('order', 0))
    return [r['id'] for r in rows if not featured or r.get('featured')]


def alias(name):
    return ready()['aliases'].get(name, name)


def parse_key(text):
    m = re.fullmatch(r'([\w-]+)(?:@(summer|winter|spring|autumn))?(?:~([\w-]*)(?:~([\w-]+)(?::(\d+(?:\.\d+)?))?)?)?', text)
    if not m or any(v and not _ID.fullmatch(v) for v in (m[1], m[3], m[4])) or float(m[5] or 0) > 1:
        raise ValueError(text)
    return dict(look=alias(m[1]), season=m[2] or 'summer', culture=m[3] or None, mood=m[4], amount=float(m[5] or 0))


def key(spec):
    name = alias(spec['look'])
    if spec.get('season', 'summer') != 'summer':
        name += '@' + spec['season']
    if spec.get('culture') or spec.get('mood'):
        name += '~' + (spec.get('culture') or '')
    if spec.get('mood'):
        name += '~' + spec['mood'] + ':' + format(spec.get('amount', 0), 'g')
    parse_key(name)
    return name


def _rgb(s):
    if len(s) == 4:
        s = '#' + ''.join(x*2 for x in s[1:])
    return [int(s[i:i+2], 16) for i in (1, 3, 5)]


def mix(a, b, t):
    return '#' + ''.join(f'{math.floor(x+(y-x)*t+.5):02x}' for x, y in zip(_rgb(a), _rgb(b)))


def _formula(expr, p):
    if not isinstance(expr, list):
        return p.get(expr, expr)
    op, left, right, *rest = expr
    a = _formula(left, p)
    if op == 'mix':
        return mix(a, _formula(right, p), rest[0])
    if op == 'rgba':
        return 'rgba(' + ','.join(map(str, [*_rgb(a), right])) + ')'
    if op not in ('lighter', 'darker'):
        raise ValueError(op)
    return mix(a, '#ffffff' if op == 'lighter' else '#000000', right)


def _merge(base, overlay):
    out = dict(base)
    for k, v in overlay.items():
        if k in ('__proto__', 'constructor', 'prototype'):
            raise ValueError(k)
        out[k] = _merge(base.get(k, {}), v) if isinstance(v, dict) else v
    return out


def _season(s, season):
    paper = _rgb(s['paper'])
    dark = sum(paper) < 300
    out = dict(s, season=season, id=s['id']+'@'+season)
    if season in ('spring', 'autumn'):
        spring = season == 'spring'
        grown = {'green', 'garden', 'park', 'cemetery', 'farm', 'toft'}
        tint = ('#9cc46a', .22) if spring else ('#c29a5c', .3)
        fields = ['#c7d98c', '#9cc46a'] if spring else ['#d8b36a', '#c79a52']
        out['fields'] = [mix(c, fields[i % 2], .3 if spring else .4) for i, c in enumerate(s['fields'])]
        out['wards'] = {k: mix(c, *tint) if k in grown else c for k, c in s['wards'].items()}
        if spring:
            bloom = out['blossom'] = '#b49aa8' if dark else '#f3d6df'
            out['wards']['garden'] = mix(out['wards']['garden'], bloom, .25)
            out['treeTints'] = [[mix(bloom, s['tree'], .15), .22]]
            changes = [('#c9dca0', .18), ('#9cc46a', .3), ('#8fc05e', .35), ('#4f7a32', .2), ('#9cc46a', .25), ('#9cc46a', .1)]
        else:
            out['treeTints'] = [[mix(s['tree'], '#d2a23c', .6), .32], [mix(s['tree'], '#a8502a', .6), .28]]
            changes = [('#d2b57c', .22), ('#b39a55', .35), ('#b8742e', .55), ('#6b3d1c', .45), ('#8a6a3a', .4), ('#c9a66a', .12)]
        for k, args in zip(('countryside', 'green', 'tree', 'treeDark', 'hedge', 'lot'), changes):
            out[k] = mix(s[k], *args)
        return out
    r, g, b = _rgb(s['land'])
    sepia = g-(r+b)/2 < 18 and paper[0]-paper[2] >= 20
    snow = '#8a96a8' if dark else mix(s['paper'], '#ffffff', .45) if sepia else '#f1f4f7'
    t = .45 if dark else .72
    for k, rate in dict(land=1, countryside=1, lot=.85, block=.7, road=.8, track=.55, bank=.7, green=1).items():
        out[k] = mix(s[k], snow, t*rate)
    out.update(fields=[mix(c, snow, t*1.05) for c in s['fields']],
               wards={k: mix(c, snow, t*.75) for k, c in s['wards'].items()},
               tree=mix(s['tree'], '#3a3430' if dark else '#7a6b5c', .65),
               treeDark=mix(s['treeDark'], '#1c1815' if dark else '#4a3e33', .5),
               hedge=mix(s['hedge'], '#7a6e64', .5), roof=mix(s['roof'], snow, .6), mass=mix(s['mass'], snow, .45),
               ice=mix(s['water'], snow, .55), iceEdge=mix(s['waterEdge'], snow, .3))
    out['materials'] = {k: dict(v, base=mix(v['base'], snow, .6), shade=mix(v['shade'], snow, .35),
                                line=mix(v['line'], snow, .15)) for k, v in s['materials'].items()}
    return out


def _source(spec):
    parts = parse_key(spec if isinstance(spec, str) else key(spec))
    data = ready()
    row = data['looks'][parts['look']]
    if parts['culture']:
        culture = data['cultures'][parts['culture']]
        row = _merge(row, {k: v for k, v in culture.items() if k not in ('id', 'label', 'schema', 'plan', 'tongue_hint')})
    return parts, row


def groups(spec):
    """Effective settings, including source groups whose names overlap flat city colours."""
    parts, row = _source(spec)
    f = ready()['formulas']
    style = _paint_style(parts, row)
    result = {k: _merge(base, row.get(k, {})) for k, base in f['groups'].items()}
    result['paper'].setdefault('texture', style['textures']['paper'])
    sizes = {k: style['type'][k]['size'] * 25.4 / 96 for k in f['type']['roles']}
    result['type']['sizes_mm'] = {**sizes, **result['type']['sizes_mm']}
    result['materials'] = {**row.get('materials', {}),
                           **{'roof.' + k: v['base'] for k, v in style['materials'].items() if '.' not in k}}
    return copy.deepcopy(result)


def resolve(spec):
    return copy.deepcopy(_paint_style(*_source(spec)))


def _paint_style(parts, row):
    data = ready()
    f = data['formulas']
    p = dict(row['palette'])

    def evaluate(expr):
        return _formula(expr, p)

    for k, v in f['palette'].items():
        p.setdefault(k, evaluate(v))
    flat = row.get('family') == 'flat'
    roofs = {k: evaluate(v) for k, v in f['@palette']['flat' if flat else 'materials'].items()}
    roofs.update({k.removeprefix('roof.'): v for k, v in row.get('materials', {}).items()})
    flags = {}
    amount = parts['amount']
    if parts['mood']:
        for op in data['moods'][parts['mood']]['ops'] if amount or parts['mood'] not in ('ruin', 'contours') else []:
            if op['op'] == 'set':
                flags[op['path'][7:]] = amount if op['value'] == '$amount' else op['value']
            else:
                for path in op['keys']:
                    group, name = path.split('.', 1)
                    target = roofs if group == 'materials' else p
                    for k, v in target.items():
                        if name in (k, '*') and v.startswith('#'):
                            target[k] = mix(v, op['toward'], op['t']*amount)
    font = row.get('type', {})
    material = f['material']
    style = dict(p, id=row['id'], label=row['label'], family=row.get('family', 'painted'),
                 fields=row.get('fields') or list(map(evaluate, f['fields'])),
                 wards={**{k: evaluate(v) for k, v in f['wards'].items()}, **(row.get('wards') or {})},
                 materials={k: dict(base=v, shade=_formula(material['shade'], dict(base=v)),
                                    line=_formula(material['line'], dict(base=v)),
                                    texture=material['textures'].get(k, k)) for k, v in roofs.items()},
                 relief={**{k: evaluate(v) for k, v in f['relief'].items()}, **row.get('relief', {})},
                 textures={**f['textures'], **row.get('textures', {})}, buildings=row.get('buildings', 'roofs'),
                 border=row.get('border'), night=row.get('night'),
                 type=dict(family=font.get('face', f['type']['face']), pdf='sans' if font.get('sans') else 'serif',
                           **_merge(f['type']['roles'], font.get('roles', {}))))
    for k in ('forms', 'trees', 'light', 'scene', 'world'):
        if k in row:
            style[k] = row[k]
    if flags:
        style['render'] = flags
    if parts['season'] != 'summer' and row.get('seasons', True) and style['family'] not in ('flat', 'survey'):
        style = _season(style, parts['season'])
    if parts['culture'] or parts['mood']:
        style['id'] = key(parts)
    if parts['mood'] in ('hue', 'brightness', 'saturation', 'contrast'):
        return _filter_colours(style, parts['mood'], amount)
    return style


def _filter_colours(value, mode, t):
    """Filter the resolved inks. Mirror cartovox-look.js including alpha and rounding."""
    if isinstance(value, list):
        return [_filter_colours(v, mode, t) for v in value]
    if isinstance(value, dict):
        return {k: _filter_colours(v, mode, t) for k, v in value.items()}
    if not isinstance(value, str) or not _COLOUR.fullmatch(value):
        return value
    hex_code = value.startswith('#')
    channels = _rgb(value) if hex_code else re.findall(r'[0-9.]+', value)
    r, g, b = rgb = list(map(float, channels[:3]))
    middle = (30*r + 59*g + 11*b) / 100
    lo, hi = min(rgb), max(rgb)
    span = hi - lo
    hue = 0
    if mode == 'hue' and span:
        sector = (g-b)/span if hi == r else 2+(b-r)/span if hi == g else 4+(r-g)/span
        hue = (6 + 6*t + sector) % 6
    result = []
    for i, v in enumerate(rgb):
        if mode == 'brightness':
            next_value = v + (t-.5)*160
        elif mode == 'contrast':
            next_value = 128 + (v-128)*2*t
        elif mode == 'saturation':
            next_value = middle + (v-middle)*2*t
        else:
            d = abs((hue+6-i*2) % 6 - 3)
            next_value = lo + span * min(1, max(0, d-1))
        result.append(min(255, max(0, math.floor(next_value+1e-9+.5))))
    if hex_code:
        return '#' + ''.join(f'{v:02x}' for v in result)
    text = ','.join(map(str, result))
    return f'rgba({text},{channels[3]})' if len(channels) == 4 else f'rgb({text})'


def art_directions():
    """Project the shared look documents into the established Render Studio catalogue."""
    rows = [r for r in ready()['looks'].values() if 'direction' in r]
    result = []
    for row in sorted(rows, key=lambda r: r['direction']['order']):
        direction = {k: v for k, v in row['direction'].items() if k != 'order'}
        world = {k: row['world'][k] for k in ('detail', 'appearance')}
        result.append(dict(id=row['id'], **direction, world=world, **row['scene']))
    return tuple(copy.deepcopy(result))


def scene_from_source(source):
    """Read only a registered look key from a city sheet, never imported style commands.

    A saved settlement from before look keys, or an unknown future key, keeps
    the scene builder's own defaults. The six-colour picture travels either way.
    """
    metadata = (source or {}).get('geojson', {}).get('metadata', {})
    name = metadata.get('look')
    if not isinstance(name, str) or not name or len(name) > 160:
        return None
    try:
        parts, row = _source(name)
        style = _paint_style(parts, row)
    except (ValueError, KeyError):
        return None
    scene = row.get('scene', {})
    appearance = copy.deepcopy(scene.get('local', {}).get('appearance', {}))
    appearance['art_direction'] = row['id'] if 'direction' in row else 'custom'
    appearance.setdefault('map_style', row['world']['map_style'])
    appearance.setdefault('scene', {'background': style['paper'], 'color': style['ink']})
    appearance.setdefault('lighting', {'shade': style['relief']['shadow'], 'darkness': .45})
    objects = scene.get('object_style', {'fill': mix(style['paper'], style['roof'], .3), 'stroke': style['ink']})
    return appearance, objects


def apply_scene_look(appearance, source, *, interior=False):
    """Style a newly generated scene without changing scale, door geometry or parent lamps."""
    look = scene_from_source(source)
    if look is None:
        return
    patch, objects = look
    grid = patch.pop('scene')
    for key in ('background', 'color', 'opacity'):
        if key in grid:
            appearance['scene'][key] = grid[key]
    if interior:
        # Child lighting, including edits to the parent's evening, follows scene_inherit.
        patch.pop('lighting', None)
        for item in appearance['objects']:
            if item.get('locked') and item['kind'] == 'polygon':
                item.update(fill=objects['fill'], stroke=objects['fill'])
                continue
            item['stroke'] = objects['stroke']
            if item.get('fill', 'none') != 'none':
                # Keep the kit's distinctions between fire, timber and stone.
                item['fill'] = mix(item['fill'], objects['fill'], .35)
            item['width'] = min(40, max(.25, item.get('width', 1.5) * objects.get('width_scale', 1)))
            for k in ('shadow', 'shadow_x', 'shadow_y', 'shadow_color', 'shadow_blur'):
                if k in objects:
                    item[k] = objects[k]
    appearance.update(patch)
