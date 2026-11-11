"""Illustrated city sheets, drawn from the plan's existing ground geometry.

The vertical offsets are pictorial height, not simulated terrain or surveyed
building heights. No street, parcel, water body or world feature is moved.
"""
from __future__ import annotations

import functools
import math
from .city_fabric import clip_halfplane


def blend(a, b, amount):
    # A sheet blends the same few dozen colour pairs some 300,000 times.
    try:
        return _blend(a, b, amount)
    except TypeError:  # a colour given as a list
        return _mixed(a, b, amount)


def _mixed(a, b, amount):
    return tuple(round(x*(1-amount)+y*amount) for x,y in zip(a,b))


_blend = functools.lru_cache(maxsize=4096)(_mixed)


def house(draw, polygon, roof, ink, *, storeys=1, scale=1, chimney=False):
    if len(polygon) < 3:
        return
    xs,ys = [p[0] for p in polygon],[p[1] for p in polygon]
    span = min(max(xs)-min(xs),max(ys)-min(ys))
    if span < 2*scale:
        draw.polygon(polygon,fill=roof)
        return
    rise = min(5*scale,max(.8*scale,span*.14+storeys*.35*scale))
    wall = blend((240,231,207),roof,.15)
    for i,a in enumerate(polygon):
        b = polygon[(i+1)%len(polygon)]
        if b[0] <= a[0]:
            draw.polygon([a,b,(b[0],b[1]-rise),(a[0],a[1]-rise)],
                         fill=wall,outline=blend(ink,wall,.5))
    raised = [(x,y-rise) for x,y in polygon]
    longest = max(range(len(polygon)),key=lambda i:math.dist(polygon[i],polygon[(i+1)%len(polygon)]))
    a,b = polygon[longest],polygon[(longest+1)%len(polygon)]
    length = math.dist(a,b) or 1
    nx,ny = -(b[1]-a[1])/length,(b[0]-a[0])/length
    offset = sum(nx*x+ny*y for x,y in raised)/len(raised)
    sun = clip_halfplane(raised,nx,ny,offset)
    shade = clip_halfplane(raised,-nx,-ny,-offset)
    draw.polygon(raised,fill=roof,outline=ink)
    if len(sun)>=3:
        draw.polygon(sun,fill=blend(roof,(247,234,201),.22),outline=blend(roof,ink,.38))
    if len(shade)>=3:
        draw.polygon(shade,fill=blend(roof,ink,.2),outline=blend(roof,ink,.38))
    if chimney and span > 7*scale:
        x,y = raised[0]
        s = min(1.4*scale,span*.1)
        draw.rectangle((x+s,y+s,x+2*s,y+3*s),fill=blend(roof,ink,.45))


def tree(draw,x,y,r,ink):
    draw.ellipse((x-r*.8,y-r*.45,x+r*1.1,y+r),fill=(58,82,52,50))
    draw.ellipse((x-r,y-r,x+r,y+r*.7),fill=(106,139,77),outline=blend(ink,(106,139,77),.55))
    for dx,dy,size in [(-.38,-.18,.5),(.3,-.35,.57),(.1,.2,.48)]:
        draw.ellipse((x+r*(dx-size),y+r*(dy-size),x+r*(dx+size),y+r*(dy+size)),
                     fill=(143,172,105),outline=(117,148,85))


def compound(draw,x,y,r,kind,ink,scale,*,garden=True):
    """A civic yard with several roof ranges, gardens and its central landmark."""
    stone=(224,216,190)
    draw.ellipse((x-r,y-r,x+r,y+r),fill=(175,192,133) if garden else stone,outline=(124,146,94) if garden else ink)
    draw.line((x-r,y,x+r,y),fill=stone,width=max(1,int(r*.1)))
    draw.line((x,y-r,x,y+r),fill=stone,width=max(1,int(r*.1)))
    for dx in ([-.55,.55] if garden else []):
        for dy in [-.55,.55]:
            s=r*.17
            draw.rectangle((x+dx*r-s,y+dy*r-s,x+dx*r+s,y+dy*r+s),fill=(132,166,93),outline=(97,127,70))
    buildings=[(-.48,-.42,.32,.2),(.48,-.42,.32,.2),(-.48,.4,.32,.2),(.48,.4,.32,.2)]
    if kind=='keep':
        buildings += [(0,-.4,.6,.16),(-.56,0,.16,.55),(.56,0,.16,.55)]
    else:
        buildings += [(0,0,.22,.66),(-.05,-.05,.64,.18)]
    for dx,dy,w,h in buildings:
        cx,cy=x+dx*r,y+dy*r
        house(draw,[(cx-w*r/2,cy-h*r/2),(cx+w*r/2,cy-h*r/2),
                    (cx+w*r/2,cy+h*r/2),(cx-w*r/2,cy+h*r/2)],
              (176,104,68),ink,storeys=2,scale=scale)
    # Dome or watch tower, deliberately larger than ordinary house detail.
    rr=r*.13
    draw.ellipse((x-rr,y-rr*1.9,x+rr,y+rr*.15),fill=(193,151,68),outline=ink)
    draw.ellipse((x-rr*.7,y-rr*1.8,x+rr*.6,y-rr*.35),fill=(237,200,108))
    draw.line((x,y-rr*2.2,x,y-rr*1.8),fill=ink,width=max(1,scale))


def city_wall(draw,points,ink,scale,width):
    draw.line([(x,y+2*scale) for x,y in points],fill=(126,125,112),width=width+scale,joint='curve')
    draw.line(points,fill=ink,width=width+scale,joint='curve')
    draw.line(points,fill=(215,215,196),width=max(1,width-scale),joint='curve')
    for a,b in zip(points,points[1:]):
        length=math.dist(a,b)
        for step in range(1,int(length/(6*scale))):
            t=step*6*scale/max(1,length)
            x,y=a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t
            draw.rectangle((x-scale,y-scale,x+scale,y+scale),fill=(164,165,148),outline=ink)
