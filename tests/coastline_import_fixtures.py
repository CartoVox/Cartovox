"""Original deterministic artwork with independently authored coast masks.

No external map/image or output from CartoVox's detector supplies the truth.
"""
import io

import numpy as np
from PIL import Image, ImageDraw


def png_bytes(pixels):
    stream = io.BytesIO()
    Image.fromarray(np.asarray(pixels)).save(stream, format='PNG')
    return stream.getvalue()


def muted_colour_map(height=256, width=512, *, seed=7,
                     sea=(180,190,204), land=(172,184,158),
                     split_shading=False, labels=True):
    """Muted sea/land palette with value texture; returns pixels and true land."""
    y,x=np.mgrid[:height,:width]
    expected=((x-width*235/512)/(width*140/512))**2 + ((y-height*135/256)/(height*92/256))**2 < 1
    pixels=np.where(expected[...,None],land,sea).astype(np.int16)
    texture=np.random.default_rng(seed).integers(-12,13,(height,width,1))
    if split_shading:
        texture=texture+np.where(x[...,None]<width//2,-10,10)
    pixels=np.clip(pixels+texture,0,255).astype(np.uint8)
    if labels:
        image=Image.fromarray(pixels)
        ImageDraw.Draw(image).text((width*400//512,height*40//256),'SEA',
                                  fill=(45,45,45),font_size=max(8,height*16//256))
        pixels=np.asarray(image)
    return pixels,expected


def tinted_heightfield(height=160,width=320,*,tint=(10,0,-10)):
    """Continuous genuine heights with a constant RGB tint, no coastline art."""
    y,x=np.mgrid[:height,:width]
    blob=np.exp(-(((y-height/2)/(height/3.4))**2+((x-width/2)/(width/3.2))**2))
    scalar=np.clip(blob*255+np.random.default_rng(3).normal(0,10,(height,width)),0,255)
    pixels=np.clip(np.rint(scalar)[...,None]+np.asarray(tint),0,255).astype(np.uint8)
    return pixels,scalar
