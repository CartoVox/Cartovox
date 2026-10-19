"""A plate picture with independently adjustable land contrast."""
import numpy as np
from matplotlib.colors import to_rgb
from .tectonics import COLLIDE,SUBDUCT,ARC,RIDGE,RIFT,TRANSFORM


def paint(geography,data,categories,selected,land,fill):
    ids=np.asarray(data['plate_id'])
    rgb=np.full_like(geography,235.)
    for category in categories:
        if category['key'] not in selected:continue
        mask=ids==category['value']
        color=np.asarray(to_rgb(category['color']))*255
        rgb[mask]=color*.7+255*.3
        rgb[mask & land]=rgb[mask & land]*(1-fill)+geography[mask & land]*fill
    edge=(ids!=np.roll(ids,1,axis=1))
    edge[1:]|=ids[1:]!=ids[:-1]
    rgb[edge]=(62,65,72)
    if 'boundary_type' in data.files:
        boundary=np.asarray(data['boundary_type'])
        for key,color in {COLLIDE:'#b00020',SUBDUCT:'#ff7f0e',ARC:'#8c6d1f',RIDGE:'#1f77b4',RIFT:'#7b1fa2',TRANSFORM:'#4a4a4a'}.items():
            rgb[boundary==key]=np.asarray(to_rgb(color))*255
    # Small direction marks use the saved tangent field, independently of
    # its units. The hover provides physical units using the world's radius.
    if all(name in data.files for name in ('plate_velocity_east','plate_velocity_north')):
        from PIL import Image,ImageDraw
        image=Image.fromarray(np.clip(rgb,0,255).astype('uint8'));draw=ImageDraw.Draw(image)
        step=max(12,ids.shape[1]//26)
        east,north=np.asarray(data['plate_velocity_east']),np.asarray(data['plate_velocity_north'])
        for y in range(step//2,ids.shape[0],step):
            for x in range(step//2,ids.shape[1],step):
                if str(int(ids[y,x])) not in selected:continue
                norm=float(np.hypot(east[y,x],north[y,x]))
                if not np.isfinite(norm) or norm<=0:continue
                u,v=float(east[y,x])/norm,-float(north[y,x])/norm
                end=(x+u*step*.3,y+v*step*.3)
                draw.line(((x,y),end),fill='#161616',width=1)
                draw.line(((end[0]-u*3-v*2,end[1]-v*3+u*2),end,(end[0]-u*3+v*2,end[1]-v*3-u*2)),fill='#161616',width=1)
        rgb=np.asarray(image,dtype=float)
    return rgb
