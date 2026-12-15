/* What can be seen from a point in a scene: its walls and closed doors cast
   sight shadows, the way a virtual tabletop will read the exported scene
   (world/vtt_export.py scene_features): a shape at least eye height blocks
   sight, a lower one does not, a Door blocks it unless it is open. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderSight=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  /* Metres per scene unit, as world/scene_height.py UNIT_METRES. */
  const UNIT_METRES={m:1,ft:.3048,mi:1609.344,km:1000,squares:1.524};
  /* world/vtt_export.py EYE_LEVEL_M. */
  const EYE_LEVEL_M=1.5;
  /* world/map_objects.py DOOR_SPAN: where a Door's opening lies. */
  const DOOR_SPAN=[[-1,.89],[1,.89]];
  const CORNERS=[[-1,-1],[1,-1],[1,1],[-1,1],[-1,-1]];

  /* An object's own points on the canvas (1000 units wide, `height` tall),
     as the canvas draws it: scaled, stretched, flipped, turned, placed. */
  function place(item,points,height){
    const scale=5*item.size,a=item.angle*Math.PI/180,c=Math.cos(a),s=Math.sin(a);
    const sx=scale*item.aspect*(item.flip?-1:1);
    // Slanted as the canvas slants it: skewX then skewY, between stretch and turn.
    const tx=Math.tan((item.shear_x||0)*Math.PI/180),ty=Math.tan((item.shear_y||0)*Math.PI/180);
    return points.map(([x,y])=>{let px=x*sx,py=y*scale;if(tx||ty)[px,py]=[(1+tx*ty)*px+tx*py,ty*px+py];return [item.x*10+px*c-py*s,item.y*height/100+px*s+py*c];});
  }

  /* The segments that block sight: [[x1,y1],[x2,y2]] pairs on the canvas. */
  function blockers(items,{height,unit='ft',sample=null,paths=null,hidden=()=>false}={}){
    const metres=UNIT_METRES[unit]||UNIT_METRES.ft,out=[];
    const add=line=>{for(let i=1;i<line.length;i++)out.push([line[i-1],line[i]]);};
    for(const item of items){
      if(!item.visible||hidden(item))continue;
      if(item.kind==='door'){if(item.door_state!=='open')add(place(item,DOOR_SPAN,height));continue;}
      if(Number(item.height||0)*metres<EYE_LEVEL_M)continue;
      if((item.kind==='path'||item.kind==='polygon')&&item.points?.length){
        const points=place(item,sample?sample(item):item.points,height);
        if(item.wall?.openings?.length){
          const walls=globalThis.CartoVoxWalls||(typeof require==='function'&&require('./cartovox-walls.js'));
          if(walls){walls.centreline(points,item.wall.openings).forEach(add);continue;}
        }
        if(item.kind==='polygon')points.push(points[0]);
        add(points);
      }else if(item.kind!=='art'&&paths){
        // A symbol stands along its own lines (a straight line along itself),
        // as world/vtt_export.py scene_features exports it.
        for(const path of paths(item)){const points=place(item,path.points,height);if(path.closed)points.push(points[0]);add(points);}
      }else add(place(item,CORNERS,height));
    }
    return out;
  }

  function hit(ox,oy,dx,dy,[[x1,y1],[x2,y2]]){
    const ex=x2-x1,ey=y2-y1,den=dx*ey-dy*ex;
    if(Math.abs(den)<1e-12)return Infinity;
    const t=((x1-ox)*ey-(y1-oy)*ex)/den,u=((x1-ox)*dy-(y1-oy)*dx)/den;
    // A point on a wall's own line sees past it (a torch hung on a wall).
    return t>1e-6&&u>=-1e-9&&u<=1+1e-9?t:Infinity;
  }

  /* The visibility polygon from (x, y) inside a width x height sheet: a ray
     to either side of every corner any blocker has, each stopped at the
     nearest blocker or the sheet's edge, in angle order. */
  function visible(x,y,segments,width,height){
    const edges=[[[0,0],[width,0]],[[width,0],[width,height]],[[width,height],[0,height]],[[0,height],[0,0]]];
    const all=segments.concat(edges),angles=[];
    for(const [a,b] of all)for(const [px,py] of [a,b]){const t=Math.atan2(py-y,px-x);angles.push(t-1e-5,t,t+1e-5);}
    angles.sort((p,q)=>p-q);
    const polygon=[];
    for(const t of angles){
      const dx=Math.cos(t),dy=Math.sin(t);let best=Infinity;
      for(const segment of all){const d=hit(x,y,dx,dy,segment);if(d<best)best=d;}
      if(Number.isFinite(best))polygon.push([x+dx*best,y+dy*best]);
    }
    return polygon;
  }

  /* Does segment [a, b] come within `radius` of (x, y)? */
  function near(x,y,radius,[[x1,y1],[x2,y2]]){
    const ex=x2-x1,ey=y2-y1,length=ex*ex+ey*ey;
    const t=length?Math.max(0,Math.min(1,((x-x1)*ex+(y-y1)*ey)/length)):0;
    const dx=x1+ex*t-x,dy=y1+ey*t-y;
    return dx*dx+dy*dy<=radius*radius;
  }

  /* Where a light at (x, y) reaching `radius` falls: its visibility polygon
     inside the square that holds its circle (and the sheet). Only blockers
     within reach are read, so a light in one room of a big dungeon casts
     its rays against that room's walls alone. Null when nothing is near
     enough to cast a shadow: the light is its plain circle. */
  function lit(x,y,radius,segments,width,height){
    const close=segments.filter(segment=>near(x,y,radius,segment));
    if(!close.length)return null;
    const left=Math.max(0,x-radius),top=Math.max(0,y-radius);
    const right=Math.min(width,x+radius),bottom=Math.min(height,y+radius);
    if(right<=left||bottom<=top)return null;
    const shifted=close.map(([[x1,y1],[x2,y2]])=>[[x1-left,y1-top],[x2-left,y2-top]]);
    return visible(x-left,y-top,shifted,right-left,bottom-top).map(([px,py])=>[px+left,py+top]);
  }

  /* Share of the sheet in view, for the status line. */
  function area(polygon){let sum=0;for(let i=0;i<polygon.length;i++){const [x1,y1]=polygon[i],[x2,y2]=polygon[(i+1)%polygon.length];sum+=x1*y2-x2*y1;}return Math.abs(sum)/2;}

  return {UNIT_METRES,EYE_LEVEL_M,DOOR_SPAN,place,blockers,visible,lit,area};
}));
