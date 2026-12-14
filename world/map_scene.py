"""Flat encounter/room composition backgrounds, independent of world geography."""
import math
import re
import numpy as np
from PIL import Image, ImageColor, ImageDraw

CANVASES = {'wide': (2, 1), 'landscape': (3, 2), 'square': (1, 1), 'portrait': (2, 3), 'tall': (1, 2)}
DEFAULT = {'background':'#ddd3bd', 'grid':'square', 'columns':40, 'color':'#6f6657', 'opacity':.3, 'cell_size':5, 'unit':'ft', 'canvas':'wide', 'space':'auto',
           # The floor shown, rendered and exported; each drawing layer says
           # which floor it is on (world/map_objects.py MIN_LEVEL..MAX_LEVEL).
           'level':0}
#: The most ground one grid cell may stand for, in the scene's unit. A battle
#: map wants five feet; a town plan made a scene wants a few hundred, so that
#: a forty-column sheet spans the largest town the settlement planner draws.
MAX_CELL_SIZE = 1000
MAX_COLUMNS = 100
#: A square can be as small as one minimum-sized stamp (0.25% of the
#: sheet). Keep the ordinary limit for geographic maps and costly hex grids.
MAX_LOCAL_COLUMNS = 400
#: A region's campaign table (world/region_table.py) may be a few cells of
#: twelve miles across; a drawn scene is offered from ten.
MIN_COLUMNS = 2
DRAWN_MIN_COLUMNS = 10
#: Feet and metres for scenes drawn here; miles and kilometres for a region
#: world's campaign table; game squares for an abstract board.
UNITS = ('ft', 'm', 'mi', 'km', 'squares')


_RATIO = re.compile(r'([1-9][0-9]?):([1-9][0-9]?)')


def ratio(canvas):
    """``(width, height)`` parts of a named canvas or an ``W:H`` ratio.

    Any whole-number ratio up to 99:99 may be used, as long as it lies between
    1:2 and 2:1 -- the range the named canvases already span, and the range
    structure files record their canvas height in.
    """
    if isinstance(canvas, str) and canvas in CANVASES:
        return CANVASES[canvas]
    match = _RATIO.fullmatch(canvas) if isinstance(canvas, str) else None
    if not match:
        raise ValueError('invalid scene canvas proportions')
    x, y = int(match.group(1)), int(match.group(2))
    if not 0.5 <= x / y <= 2.0:
        raise ValueError('scene canvas proportions must lie between 1:2 and 2:1')
    return x, y


def dimensions(spec, long_edge):
    x, y = ratio(spec['canvas'])
    return max(1, round(long_edge*x/max(x,y))), max(1, round(long_edge*y/max(x,y)))


def coordinates(spec, width, height):
    extent = spec['columns'] * spec['cell_size']
    return {'space': 'local', 'origin': 'top-left', 'x_direction': 'right',
            'y_direction': 'down', 'unit': spec['unit'],
            'width': extent, 'height': extent*height/width}


def clean(value):
    from .cartography import _number
    if not isinstance(value,dict) or set(value)-set(DEFAULT):
        raise ValueError('invalid scene settings')
    result={**DEFAULT,**value}
    ratio(result['canvas'])
    if result['space'] not in ('auto', 'local'):
        raise ValueError('invalid scene coordinate space')
    for key in ('background','color'):
        if not isinstance(result[key],str) or not re.fullmatch(r'#[a-fA-F0-9]{6}',result[key]):
            raise ValueError('scene colors must be six-digit hex colors')
        result[key]=result[key].lower()
    if result['grid'] not in ('none','square','hex') or result['unit'] not in UNITS:
        raise ValueError('invalid scene grid or unit')
    limit = MAX_LOCAL_COLUMNS if result['space'] == 'local' and result['grid'] != 'hex' else MAX_COLUMNS
    for key,lo,hi in (('columns',MIN_COLUMNS,limit),('opacity',0,1),('cell_size',1,MAX_CELL_SIZE)):
        if isinstance(result[key],bool): raise ValueError('scene settings must be numbers')
        result[key]=_number(result[key],lo,hi,'scene '+key)
    if result['columns']!=int(result['columns']):raise ValueError('scene columns must be a whole number')
    from .map_objects import MAX_LEVEL, MIN_LEVEL
    level=result['level']
    if isinstance(level,bool) or not isinstance(level,(int,float)) or int(level)!=level or not MIN_LEVEL<=level<=MAX_LEVEL:
        raise ValueError(f'the scene floor is a whole number from {MIN_LEVEL} to {MAX_LEVEL}')
    result['level']=int(level)
    return result


def fitted_scale(metres, unit='ft', columns=40):
    """A grid scale whose sheet is at least ``metres`` wide, in whole units a cell.

    A picture of known size (a settlement plan) becomes the scene's sheet, so
    every distance the scene measures -- the tabletop's ruler and area, sight,
    shadows, exports -- reads in the picture's own ground. Whole units keep the
    label "40 ft per cell" rather than "39.74"; the caller draws its picture
    ``metres / sheet`` of the sheet's width, which gives up under one cell.
    Columns grow past ``columns`` only when a cell would pass the largest
    allowed. Returns the scale and the sheet's width in metres.
    """
    from .scene_height import UNIT_METRES
    if isinstance(metres, bool) or not isinstance(metres, (int, float)) or not math.isfinite(metres) or metres <= 0:
        raise ValueError('a scene sheet needs a positive width')
    units = metres / UNIT_METRES[unit]
    columns = max(columns, math.ceil(units / MAX_CELL_SIZE))
    if columns > MAX_COLUMNS:
        raise ValueError(f'a scene can span at most {MAX_COLUMNS * MAX_CELL_SIZE:,} {unit}')
    cell = max(1, math.ceil(units / columns))
    return {'columns': columns, 'cell_size': cell, 'unit': unit}, columns * cell * UNIT_METRES[unit]


def grid_paths(spec,width,height):
    step=width/spec['columns']
    if spec['grid']=='square':
        for x in np.arange(0,width+step,step):yield [(x,0),(x,height)]
        for y in np.arange(0,height+step,step):yield [(0,y),(width,y)]
    elif spec['grid']=='hex':
        radius=step/math.sqrt(3)
        for row in range(-1,math.ceil(height/(radius*1.5))+2):
            for col in range(-1,int(spec['columns'])+2):
                x,y=(col+(row%2)*.5)*step,row*radius*1.5
                points=[(x+radius*math.cos(math.radians(60*i-30)),y+radius*math.sin(math.radians(60*i-30))) for i in range(6)]
                yield points+[points[0]]


def scale_label(spec):
    """The grid scale as the editor and the exported sheet both print it."""
    count = spec['cell_size']
    if spec['unit'] == 'squares':
        return f"1 cell = {count:g} game square{'' if count == 1 else 's'}"
    return f"{count:g} {spec['unit']} per cell"


def render_grid(window):
    spec=window.plan['appearance']['scene']
    width,height=(window.plan['resolution'][k] for k in ('width','height'))
    image=Image.new('RGBA',window.size)
    overlay=Image.new('RGBA',window.size)
    draw=ImageDraw.Draw(overlay)
    for points in grid_paths(spec,width,height):
        draw.line([tuple(p) for p in np.rint(points).astype(int)-window.origin],fill=ImageColor.getrgb(spec['color'])+(round(255*spec['opacity']),),width=max(1,round(width/1000)))
    image.alpha_composite(overlay)
    if spec['grid'] != 'none':
        from .render_studio import _font_for
        font = _font_for({}, max(8, round(width/1000*12)))
        draw = ImageDraw.Draw(image)
        margin = max(4,round(width*.012))
        label = scale_label(spec)
        x,y = margin-window.origin[0],height-margin-window.origin[1]
        draw.text((x,y),label,font=font,anchor='lb',fill=ImageColor.getrgb(spec['color'])+(255,),stroke_width=max(1,round(width/1000*2)),stroke_fill=ImageColor.getrgb(spec['background'])+(255,))
    return np.asarray(image)


def render(window):
    return np.asarray(Image.new('RGBA',window.size,ImageColor.getrgb(window.plan['appearance']['scene']['background'])+(255,)))
