"""A bounded raster reference, separate from reduced stamp artwork."""
import base64
import io
import math
from functools import lru_cache
import xml.etree.ElementTree as ET
from PIL import Image

PREFIX = 'data:image/png;base64,'
MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 16_000_000
MAX_SIDE = 8192
DEFAULT = dict(name='', data='', width=0, height=0, source_format='png', x=50, y=50,
               width_percent=100, rotation=0, opacity=.5, visible=True, export=False)

@lru_cache(maxsize=2)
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
    if not isinstance(value,dict) or set(value)!=set(DEFAULT):raise ValueError('Invalid reference-map options')
    result=dict(value)
    if not isinstance(value['name'],str) or not value['name'].strip() or len(value['name'])>120 or any(ord(c)<32 for c in value['name']):raise ValueError('Reference needs a printable name up to 120 characters')
    result['name']=value['name'].strip()
    if value['source_format'] not in ('png','jpeg'):raise ValueError('Unsupported reference source format')
    for key in ('visible','export'):
        if not isinstance(value[key],bool):raise ValueError('Reference flags must be true or false')
    for key,low,high in [('x',0,100),('y',0,100),('width_percent',.001,400),('opacity',0,1),('rotation',-180,180)]:
        v=value[key]
        if type(v) not in (int,float) or not math.isfinite(v) or not low<=v<=high:raise ValueError(f'Invalid reference {key}')
    if not isinstance(value['data'],str):raise ValueError('Reference data must be an embedded PNG')
    size=dimensions(value['data'])
    if any(type(value[k]) is not int for k in ('width','height')) or size!=(value['width'],value['height']):raise ValueError('Reference dimensions do not match its image')
    return result

def bounds(spec,width,height):
    w=width*spec['width_percent']/100;h=w*spec['height']/spec['width']
    return spec['x']*width/100-w/2,spec['y']*height/100-h/2,w,h

def render(spec,width,height,size,origin,cache):
    if not spec or not spec['export']:return Image.new('RGBA',size)
    if cache.get('reference_data')!=spec['data']:
        cache['reference_image']=Image.open(io.BytesIO(base64.b64decode(spec['data'][len(PREFIX):]))).convert('RGBA')
        cache['reference_data']=spec['data']
    source=cache['reference_image'];x,y,w,h=bounds(spec,width,height)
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

def svg(parent,spec,width,height):
    if not spec or not spec['export']:return
    x,y,w,h=bounds(spec,width,height)
    image=ET.SubElement(parent,'image',dict(id='reference-map',href=spec['data'],x=str(x),y=str(y),width=str(w),height=str(h),opacity=str(spec['opacity']),preserveAspectRatio='none'))
    image.set('transform',f"rotate({spec.get('rotation',0)} {x+w/2} {y+h/2})")
    ET.SubElement(image,'title').text=spec['name']
