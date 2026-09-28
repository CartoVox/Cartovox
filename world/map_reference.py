"""A bounded raster reference, separate from reduced stamp artwork."""
import base64
import io
import json
import math
import re
from functools import lru_cache
import xml.etree.ElementTree as ET
from PIL import Image
import numpy as np
from . import reference_warp

PREFIX = 'data:image/png;base64,'
MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 16_000_000
MAX_SIDE = 8192
DEFAULT = dict(name='', data='', width=0, height=0, source_format='png', x=50, y=50,
               width_percent=100, rotation=0, opacity=.5, visible=True, export=False)
#: Keys a reference may carry beyond DEFAULT. ``locked`` is only written
#: when true, so a reference nobody locked is saved exactly as before.
OPTIONAL = frozenset({'calibration', 'metadata', 'locked'})
#: References one sheet may hold: ``reference`` plus the others in
#: ``extra_references``, drawn above it in order. Each can be 16 million
#: pixels, so a handful is the budget, not a hundred.
MAX_REFERENCES = 6
#: What a source file said about itself (PNG text chunks and pHYs, JPEG EXIF
#: and JFIF), read in the browser on import and kept beside the pixels.
METADATA_TEXT = ('title', 'author', 'description', 'copyright', 'software', 'created')
METADATA_CHARS = 300
_CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')


def clean_metadata(value):
    """The same rules as ``cleanMetadata`` in web/render-reference.js."""
    if not isinstance(value, dict) or not value or any(k not in METADATA_TEXT and k != 'dpi' for k in value):
        raise ValueError('Invalid reference metadata')
    for key in METADATA_TEXT:
        if key in value:
            text = value[key]
            if (not isinstance(text, str) or not text.strip() or text != text.strip()
                    or len(text) > METADATA_CHARS or _CONTROL.search(text)):
                raise ValueError(f'Invalid reference {key}')
    if 'dpi' in value:
        dpi = value['dpi']
        if (not isinstance(dpi, list) or len(dpi) != 2
                or any(type(v) not in (int, float) or not math.isfinite(v) or not 0 < v <= 100000 for v in dpi)):
            raise ValueError('Invalid reference dpi')
    return value

@lru_cache(maxsize=MAX_REFERENCES)
def dimensions(data):
    if not isinstance(data,str) or not data.startswith(PREFIX) or len(data)>len(PREFIX)+4*math.ceil(MAX_BYTES/3):
        raise ValueError('Reference must be a PNG of at most 8 MiB')
    try:
        raw=base64.b64decode(data[len(PREFIX):],validate=True)
        if len(raw)>MAX_BYTES:raise ValueError('reference size')
        with Image.open(io.BytesIO(raw)) as image:
            if image.format!='PNG' or getattr(image,'n_frames',1)!=1 or max(image.size)>MAX_SIDE or image.width*image.height>MAX_PIXELS:
                raise ValueError('reference dimensions or animation')
            size=image.size
            image.verify()
        with Image.open(io.BytesIO(raw)) as image:image.load()
        return size
    except Exception as error:
        raise ValueError('Use a complete, still PNG up to 8192 pixels per side and 16 million pixels') from error

def clean(value):
    if value is None:return None
    if isinstance(value,dict):value={'rotation':0,**value}
    if not isinstance(value,dict) or not set(DEFAULT)<=set(value) or not set(value)-set(DEFAULT)<=OPTIONAL:raise ValueError('Invalid reference-map options')
    if 'metadata' in value:clean_metadata(value['metadata'])
    result=dict(value)
    if not isinstance(value['name'],str) or not value['name'].strip() or len(value['name'])>120 or any(ord(c)<32 for c in value['name']):raise ValueError('Reference needs a printable name up to 120 characters')
    result['name']=value['name'].strip()
    if value['source_format'] not in ('png','jpeg'):raise ValueError('Unsupported reference source format')
    for key in ('visible','export','locked'):
        if key in value and not isinstance(value[key],bool):raise ValueError('Reference flags must be true or false')
    for key,low,high in [('x',0,100),('y',0,100),('width_percent',.001,400),('opacity',0,1),('rotation',-180,180)]:
        v=value[key]
        if type(v) not in (int,float) or not math.isfinite(v) or not low<=v<=high:raise ValueError(f'Invalid reference {key}')
    if not isinstance(value['data'],str):raise ValueError('Reference data must be an embedded PNG')
    size=dimensions(value['data'])
    if any(type(value[k]) is not int for k in ('width','height')) or size!=(value['width'],value['height']):raise ValueError('Reference dimensions do not match its image')
    if warped(value):
        # Drawn from its control points; its placement stays the one it was
        # calibrated from, so choosing landmarks again starts from there.
        reference_warp.model(value, value['calibration'])
    elif 'calibration' in value:
        placement = calibrated_transform(value, value['calibration'])
        if any(abs(result[k]-placement[k])>1e-6 for k in placement): raise ValueError('Reference calibration does not match its placement')
    return result


def clean_list(value, first):
    """The references after the first, drawn above it in order."""
    if not isinstance(value, list) or len(value) > MAX_REFERENCES - 1:
        raise ValueError(f'A sheet holds at most {MAX_REFERENCES} reference images')
    if value and first is None:
        raise ValueError('Further reference images need a first one')
    if any(not isinstance(item, dict) for item in value):
        raise ValueError('Invalid reference-map options')
    return [clean(item) for item in value]


def every(appearance):
    """A sheet's references, bottom first."""
    first = appearance.get('reference')
    return ([first] if first else []) + list(appearance.get('extra_references') or [])


def exported(appearance):
    return any(spec['export'] for spec in every(appearance))


def warped(spec):
    """Whether a reference is drawn from its control points (a ``version: 2``
    calibration) rather than placed by centre, width and turn."""
    calibration = spec.get('calibration') if spec else None
    return isinstance(calibration, dict) and calibration.get('version') == 2


#: Control points one calibration may hold. Two place the image exactly; each
#: one beyond that is fitted by least squares and measured against the fit.
MAX_CONTROL_POINTS = 12


def _control_points(calibration):
    if not isinstance(calibration,dict) or set(calibration)!={'version','projection','points'} or type(calibration['version']) is not int or calibration['version']!=1 or calibration['projection']!='plate-carree':
        raise ValueError('Unsupported geographic reference calibration')
    points=calibration['points']
    if not isinstance(points,list) or not 2<=len(points)<=MAX_CONTROL_POINTS: raise ValueError(f'Choose 2 to {MAX_CONTROL_POINTS} geographic control points')
    for p in points:
        if not isinstance(p,dict) or set(p)!={'u','v','lat','lon'}: raise ValueError('Invalid geographic control point')
        for key,lo,hi in [('u',0,1),('v',0,1),('lat',-90,90),('lon',-180,180)]:
            if type(p[key]) not in (int,float) or not math.isfinite(p[key]) or not lo<=p[key]<=hi: raise ValueError('Invalid geographic '+key)
    # A single unwrapped Plate Carree sheet: do not silently span the date line.
    if max(p['lon'] for p in points)-min(p['lon'] for p in points)>180: raise ValueError('Control points cross the date line; choose points within one longitude span of 180 degrees')
    return points


def _sheet_pairs(spec, points):
    """Each control point on the image (reference units) and on the world sheet (1000 × 500)."""
    ratio=spec['height']/spec['width']
    return [((p['u']*1000,p['v']*1000*ratio),((p['lon']+180)/360*1000,(90-p['lat'])/180*500)) for p in points]


def _least_squares(spec, points):
    """The similarity (scale, turn, shift) that best carries the image points onto the world's."""
    pairs=_sheet_pairs(spec,points);n=len(pairs)
    sx=sum(a[0] for a,_ in pairs)/n;sy=sum(a[1] for a,_ in pairs)/n
    tx=sum(b[0] for _,b in pairs)/n;ty=sum(b[1] for _,b in pairs)/n
    dot=cross=norm=spread=0.0
    for (x,y),(X,Y) in pairs:
        x,y,X,Y=x-sx,y-sy,X-tx,Y-ty
        dot+=x*X+y*Y;cross+=x*Y-y*X;norm+=x*x+y*y;spread+=X*X+Y*Y
    if norm<n or spread<n: raise ValueError('Choose control points spread at least 2 sheet units apart')
    return math.hypot(dot,cross)/norm,math.atan2(cross,dot),(sx,sy),(tx,ty)


def residuals(spec, calibration, radius_km=6371.0):
    """How far each control point lies from where the fitted image puts it, in km."""
    if isinstance(calibration, dict) and calibration.get('version') == 2:
        return reference_warp.residuals(spec, calibration, radius_km)
    points=_control_points(calibration)
    if len(points)==2: return dict(points=[0.0,0.0],rms_km=0.0,max_km=0.0)
    scale,angle,(sx,sy),(tx,ty)=_least_squares(spec,points);c,s=math.cos(angle),math.sin(angle)
    out=[]
    for ((x,y),_),p in zip(_sheet_pairs(spec,points),points):
        X=tx+scale*(c*(x-sx)-s*(y-sy));Y=ty+scale*(s*(x-sx)+c*(y-sy))
        lat,lon=90-Y/500*180,X/1000*360-180
        p1,p2=math.radians(lat),math.radians(p['lat']);dl=math.radians(p['lon']-lon)
        h=math.sin((p2-p1)/2)**2+math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
        out.append(2*radius_km*math.asin(min(1.0,math.sqrt(h))))
    return dict(points=out,rms_km=math.sqrt(sum(d*d for d in out)/len(out)),max_km=max(out))


def calibrated_transform(spec, calibration):
    points=_control_points(calibration)
    if len(points)>2:
        scale,angle,(sx,sy),(tx,ty)=_least_squares(spec,points);c,s=math.cos(angle),math.sin(angle)
        cx,cy=500-sx,500*spec['height']/spec['width']-sy
        result=dict(x=(tx+scale*(c*cx-s*cy))/10,y=(ty+scale*(s*cx+c*cy))/5,width_percent=scale*100,rotation=(math.degrees(angle)+540)%360-180)
        for k in ('x','y'):
            if -1e-9<result[k]<100+1e-9: result[k]=max(0,min(100,result[k]))
        for k,lo,hi in [('x',0,100),('y',0,100),('width_percent',.001,400)]:
            if not lo<=result[k]<=hi: raise ValueError('Geographic calibration exceeds reference placement limits')
        return result
    a,b=points;ratio=spec['height']/spec['width']
    ax,ay=a['u']*1000,a['v']*1000*ratio
    dx,dy=(b['u']-a['u'])*1000,(b['v']-a['v'])*1000*ratio
    ux,uy=(a['lon']+180)/360*1000,(90-a['lat'])/180*500
    ex,ey=(b['lon']-a['lon'])/360*1000,(a['lat']-b['lat'])/180*500
    before,after=math.hypot(dx,dy),math.hypot(ex,ey)
    if before<2 or after<2: raise ValueError('Choose distinct control points at least 2 sheet units apart')
    scale=after/before;angle=math.atan2(ey,ex)-math.atan2(dy,dx);c,s=math.cos(angle),math.sin(angle)
    cx,cy=500-ax,500*ratio-ay
    result=dict(x=(ux+scale*(c*cx-s*cy))/10,y=(uy+scale*(s*cx+c*cy))/5,width_percent=scale*100,rotation=(math.degrees(angle)+540)%360-180)
    for k in ('x','y'):
        if -1e-9<result[k]<100+1e-9: result[k]=max(0,min(100,result[k]))
    for k,lo,hi in [('x',0,100),('y',0,100),('width_percent',.001,400)]:
        if not lo<=result[k]<=hi: raise ValueError('Geographic calibration exceeds reference placement limits')
    return result


def bounds(spec,width,height):
    w=width*spec['width_percent']/100;h=w*spec['height']/spec['width']
    return spec['x']*width/100-w/2,spec['y']*height/100-h/2,w,h

def _source(spec,cache):
    images=cache.setdefault('reference_images',{})
    if spec['data'] not in images:
        if len(images)>=MAX_REFERENCES:images.clear()
        images[spec['data']]=Image.open(io.BytesIO(base64.b64decode(spec['data'][len(PREFIX):]))).convert('RGBA')
    return images[spec['data']]

def render(spec,width,height,size,origin,cache,geographic=True):
    """One reference over a window of the sheet. ``geographic``: the sheet is
    the whole world in longitude/latitude, where a ``version: 2``
    calibration draws the image from its control points; elsewhere it keeps
    the placement it was calibrated from."""
    if not spec or not spec['export']:return Image.new('RGBA',size)
    source=_source(spec,cache)
    if geographic and warped(spec):
        models=cache.setdefault('reference_models',{})
        key=(spec['width'],spec['height'],json.dumps(spec['calibration'],sort_keys=True))
        if key not in models:models[key]=reference_warp.model(spec,spec['calibration'])
        arrays=cache.setdefault('reference_arrays',{})
        if spec['data'] not in arrays:
            if len(arrays)>=MAX_REFERENCES:arrays.clear()
            arrays[spec['data']]=np.asarray(source)
        return Image.fromarray(reference_warp.render(spec,arrays[spec['data']],width,height,size,origin,models[key]),'RGBA')
    x,y,w,h=bounds(spec,width,height)
    sx,sy=source.width/w,source.height/h
    angle=math.radians(spec.get('rotation',0));c=round(math.cos(angle),15);s=round(math.sin(angle),15)
    dx,dy=origin[0]-(x+w/2),origin[1]-(y+h/2)
    # Inverse rotation samples each output tile directly from the original pixels.
    matrix=(sx*c,sx*s,source.width/2+sx*(c*dx+s*dy),
            -sy*s,sy*c,source.height/2+sy*(-s*dx+c*dy))
    if not spec.get('rotation',0):matrix=(sx,0,(origin[0]-x)*sx,0,sy,(origin[1]-y)*sy)
    image=source.transform(size,Image.Transform.AFFINE,matrix,resample=Image.Resampling.BICUBIC)
    if spec['opacity']<1:image.putalpha(image.getchannel('A').point(lambda a:round(a*spec['opacity'])))
    return image

#: A calibrated reference goes into SVG already drawn onto the sheet, at
#: most this many pixels across.
SVG_WARP_SIDE = 4096

def svg(parent,spec,width,height,index=0,geographic=True):
    """``index`` counts the sheet's references from the bottom; the first
    keeps the plain ids, the others number theirs."""
    if not spec or not spec['export']:return
    suffix='' if not index else f'-{index+1}'
    if geographic and warped(spec):
        # Drawn from its control points: no single rectangle and turn places
        # it, so the file carries the image already drawn onto the sheet.
        scale=min(1,SVG_WARP_SIDE/max(width,height));size=(max(1,round(width*scale)),max(1,round(height*scale)))
        drawn=render({**spec,'opacity':1},size[0],size[1],size,(0,0),{})
        out=io.BytesIO();drawn.save(out,format='PNG')
        image=ET.SubElement(parent,'image',{'id':'reference-map'+suffix,'href':PREFIX+base64.b64encode(out.getvalue()).decode('ascii'),'x':'0','y':'0','width':str(width),'height':str(height),'opacity':str(spec['opacity']),'preserveAspectRatio':'none'})
    else:
        x,y,w,h=bounds(spec,width,height)
        image=ET.SubElement(parent,'image',{'id':'reference-map'+suffix,'href':spec['data'],'x':str(x),'y':str(y),'width':str(w),'height':str(h),'opacity':str(spec['opacity']),'preserveAspectRatio':'none'})
        image.set('transform',f"rotate({spec.get('rotation',0)} {x+w/2} {y+h/2})")
    ET.SubElement(image,'title').text=spec['name']
    if spec.get('calibration'):
        ET.SubElement(image,'metadata',{'id':'reference-geographic-calibration'+suffix}).text=json.dumps(spec['calibration'],sort_keys=True)
    if spec.get('metadata'):
        # The source file's own title, author, copyright and density travel
        # with its pixels into the exported artwork.
        ET.SubElement(image,'metadata',{'id':'reference-source-metadata'+suffix}).text=json.dumps(spec['metadata'],sort_keys=True)
