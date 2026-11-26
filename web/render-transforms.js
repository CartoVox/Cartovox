/* Geometry for direct selection transforms, expressed in canvas author units. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderTransforms=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  /* An object's own frame on the sheet (1000 units wide, `height` tall):
     stretch, slant, turn, place, as world/map_objects.py transform_points.
     The slant is SVG's skewX then skewY, [[1+xy, x], [y, 1]] in tangents,
     whose determinant is one, so a slanted frame always inverts. */
  const sheared=item=>!!(Number(item.shear_x)||Number(item.shear_y));
  const tangent=degrees=>Math.tan((Number(degrees)||0)*Math.PI/180);
  function slant(item){const x=tangent(item.shear_x),y=tangent(item.shear_y);return [[1+x*y,x],[y,1]];}
  /* The 2x2 part of that mapping: local unit coordinates to sheet units. */
  function linear(item){
    const a=item.angle*Math.PI/180,c=Math.cos(a),s=Math.sin(a),k=slant(item);
    const sx=item.size*5*item.aspect*(item.flip?-1:1),sy=item.size*5;
    const m=[[c*k[0][0]-s*k[1][0],c*k[0][1]-s*k[1][1]],[s*k[0][0]+c*k[1][0],s*k[0][1]+c*k[1][1]]];
    return [[m[0][0]*sx,m[0][1]*sy],[m[1][0]*sx,m[1][1]*sy]];
  }
  function toSheet(item,point,height){
    const a=item.angle*Math.PI/180,scale=item.size*5;
    let x=point[0]*scale*item.aspect*(item.flip?-1:1),y=point[1]*scale;
    if(sheared(item)){const k=slant(item);[x,y]=[k[0][0]*x+k[0][1]*y,k[1][0]*x+k[1][1]*y];}
    return {x:item.x*10+x*Math.cos(a)-y*Math.sin(a),y:item.y*height/100+x*Math.sin(a)+y*Math.cos(a)};
  }
  function toLocal(item,point,height){
    const a=-item.angle*Math.PI/180,scale=item.size*5,dx=point.x-item.x*10,dy=point.y-item.y*height/100;
    let x=dx*Math.cos(a)-dy*Math.sin(a),y=dx*Math.sin(a)+dy*Math.cos(a);
    if(sheared(item)){const tx=tangent(item.shear_x),ty=tangent(item.shear_y);[x,y]=[x-tx*y,-ty*x+(1+tx*ty)*y];}
    return [x/(scale*item.aspect*(item.flip?-1:1)),y/scale];
  }
  /* The SVG transform the editor and the export draw an object with. Only a
     slanted object carries skews, so every other transform reads as before. */
  function svgTransform(item,height){
    const scale=5*item.size,slants=[['skewX',item.shear_x],['skewY',item.shear_y]].filter(([,v])=>Number(v)).map(([name,v])=>`${name}(${v}) `).join('');
    return `translate(${item.x*10} ${item.y*height/100}) rotate(${item.angle}) ${slants}scale(${scale*item.aspect*(item.flip?-1:1)} ${scale})`;
  }
  function bounds(items,height){
    if(!items.length)return null;
    let left=Infinity,top=Infinity,right=-Infinity,bottom=-Infinity;
    for(const item of items){
      const a=item.angle*Math.PI/180,w=item.size*5*item.aspect,h=item.size*5;
      let rx=Math.abs(w*Math.cos(a))+Math.abs(h*Math.sin(a));
      let ry=Math.abs(w*Math.sin(a))+Math.abs(h*Math.cos(a));
      // A slanted square's corners reach as far as its matrix rows add up.
      if(sheared(item)){const m=linear(item);rx=Math.abs(m[0][0])+Math.abs(m[0][1]);ry=Math.abs(m[1][0])+Math.abs(m[1][1]);}
      left=Math.min(left,item.x*10-rx);right=Math.max(right,item.x*10+rx);
      top=Math.min(top,item.y*height/100-ry);bottom=Math.max(bottom,item.y*height/100+ry);
    }
    return {left,top,right,bottom,cx:(left+right)/2,cy:(top+bottom)/2};
  }
  function resize(items,pivot,factor,height){
    if(!Number.isFinite(factor))throw Error(t('Invalid scale.'));
    let low=0,high=Infinity;
    for(const item of items){
      low=Math.max(low,.25/item.size);high=Math.min(high,100/item.size);
      for(const [at,origin,max] of [[item.x*10,pivot.x,1000],[item.y*height/100,pivot.y,height]]){
        const delta=at-origin;if(Math.abs(delta)<1e-10)continue;
        const ends=[-origin/delta,(max-origin)/delta].sort((a,b)=>a-b);
        low=Math.max(low,ends[0]);high=Math.min(high,ends[1]);
      }
    }
    const scale=Math.max(low,Math.min(high,factor));
    if(Math.abs(scale-1)<1e-12)return {objects:items.map(item=>({...item})),scale:1,limited:Math.abs(scale-factor)>1e-8};
    const objects=items.map(item=>({...item,size:Math.max(.25,Math.min(100,item.size*scale)),
      x:Math.max(0,Math.min(100,(pivot.x+(item.x*10-pivot.x)*scale)/10)),
      y:Math.max(0,Math.min(100,(pivot.y+(item.y*height/100-pivot.y)*scale)*100/height))}));
    return {objects,scale,limited:Math.abs(scale-factor)>1e-8};
  }
  function rotate(items,pivot,degrees,height){
    if(!Number.isFinite(degrees))throw Error(t('Invalid rotation.'));
    if(Math.abs(degrees)<1e-12)return items.map(item=>({...item}));
    const a=degrees*Math.PI/180,c=Math.cos(a),s=Math.sin(a);
    const objects=items.map(item=>{
      const x=item.x*10-pivot.x,y=item.y*height/100-pivot.y;
      return {...item,x:(pivot.x+x*c-y*s)/10,y:(pivot.y+x*s+y*c)*100/height,
        angle:((item.angle+degrees+180)%360+360)%360-180};
    });
    if(objects.some(item=>item.x < -1e-8 || item.x > 100+1e-8 || item.y < -1e-8 || item.y > 100+1e-8))throw Error(t('Rotation would move an object centre outside the canvas.'));
    objects.forEach(item=>{item.x=Math.max(0,Math.min(100,item.x));item.y=Math.max(0,Math.min(100,item.y));});
    return objects;
  }
  function turn(point,degrees){
    const a=degrees*Math.PI/180,c=Math.cos(a),s=Math.sin(a);
    return {x:point.x*c-point.y*s,y:point.x*s+point.y*c};
  }
  function worldPoint(frame,point){return turn(point,frame.angle||0);}
  function frame(items,height){
    if(!items.length)return null;
    const angle=items[0].angle;
    // A slanted object's sides are not its frame's sides, so only corner
    // handles (which scale it whole) are offered for it.
    const stretchable=items.every(item=>Math.abs(Math.sin((item.angle-angle)*Math.PI/90))<1e-8&&!sheared(item));
    if(!stretchable)return {...bounds(items,height),angle:0,stretchable:false};
    const local=items.map(item=>{const point=turn({x:item.x*10,y:item.y*height/100},-angle);
      return {...item,x:point.x/10,y:point.y*100/height,angle:item.angle-angle};});
    return {...bounds(local,height),angle,stretchable:true};
  }
  function stretch(items,frame,handle,factor,height,origin=null){
    if(!frame.stretchable || !['n','s','e','w'].includes(handle))throw Error(t('Side resizing requires objects with shared axes. Use corner handles for mixed rotations.'));
    if(!Number.isFinite(factor))throw Error(t('Invalid scale.'));
    const horizontal=handle==='e'||handle==='w',axis=horizontal?'x':'y';
    const pivot=origin?turn(checkPivot(origin,height),-(frame.angle||0))[axis]:horizontal?(handle==='w'?frame.right:frame.left):(handle==='n'?frame.bottom:frame.top);
    let low=0,high=Infinity;
    const prepared=items.map(item=>{
      const local=turn({x:item.x*10,y:item.y*height/100},-(frame.angle||0));
      const odd=Math.abs(Math.sin((item.angle-(frame.angle||0))*Math.PI/180))>.5;
      const growsSize=horizontal?odd:!odd;
      if(growsSize){low=Math.max(low,.25/item.size,item.aspect/4);high=Math.min(high,100/item.size,item.aspect/.25);}
      else {low=Math.max(low,.25/item.aspect);high=Math.min(high,4/item.aspect);}
      const origin=worldPoint(frame,{...local,[axis]:pivot});
      const center={x:item.x*10,y:item.y*height/100};
      for(const [key,max] of [['x',1000],['y',height]]){
        const delta=center[key]-origin[key];if(Math.abs(delta)<1e-10)continue;
        const ends=[-origin[key]/delta,(max-origin[key])/delta].sort((a,b)=>a-b);
        low=Math.max(low,ends[0]);high=Math.min(high,ends[1]);
      }
      return {item,local,growsSize};
    });
    const scale=Math.max(low,Math.min(high,factor));
    if(Math.abs(scale-1)<1e-12)return {objects:items.map(item=>({...item})),scale:1,limited:Math.abs(scale-factor)>1e-8,axis:horizontal?'Width':'Height'};
    const objects=prepared.map(({item,local,growsSize})=>{
      const point=worldPoint(frame,{...local,[axis]:pivot+(local[axis]-pivot)*scale});
      return {...item,x:Math.max(0,Math.min(100,point.x/10)),y:Math.max(0,Math.min(100,point.y*100/height)),
        size:Math.max(.25,Math.min(100,item.size*(growsSize?scale:1))),
        aspect:Math.max(.25,Math.min(4,item.aspect*(growsSize?1/scale:scale)))};
    });
    return {objects,scale,limited:Math.abs(scale-factor)>1e-8,axis:horizontal?'Width':'Height'};
  }
  /* A pivot may sit off the sheet -- turning a row of stalls about the well
     round the corner -- but within one sheet's width and height of it. */
  function checkPivot(point,height){
    if(!point || !Number.isFinite(point.x) || !Number.isFinite(point.y) || point.x<-1000 || point.x>2000 || point.y<-height || point.y>2*height)throw Error(t('Choose a pivot within one sheet of the canvas (−100% to 200%).'));
    return point;
  }
  function gesture(items,frame,handle,start,point,height,snap=false,origin=null){
    if(origin)checkPivot(origin,height);
    if(handle==='rotate'){
      const pivot=origin||worldPoint(frame,{x:frame.cx,y:frame.cy});
      if(Math.hypot(start.x-pivot.x,start.y-pivot.y)<1e-8)throw Error(t('The rotation handle is on the pivot. Choose another pivot position.'));
      let degrees=(Math.atan2(point.y-pivot.y,point.x-pivot.x)-Math.atan2(start.y-pivot.y,start.x-pivot.x))*180/Math.PI;
      degrees=((degrees+180)%360+360)%360-180;if(snap)degrees=Math.round(degrees/15)*15;
      return {objects:rotate(items,pivot,degrees,height),degrees};
    }
    start=turn(start,-(frame.angle||0));point=turn(point,-(frame.angle||0));
    if(['n','s','e','w'].includes(handle)){
      const horizontal=handle==='e'||handle==='w',axis=horizontal?'x':'y';
      const pivot=origin?turn(origin,-(frame.angle||0))[axis]:horizontal?(handle==='w'?frame.right:frame.left):(handle==='n'?frame.bottom:frame.top);
      if(Math.abs(start[axis]-pivot)<1e-8)throw Error(t('The handle is on the pivot axis. Choose another pivot position.'));
      return stretch(items,frame,handle,(point[axis]-pivot)/(start[axis]-pivot),height,origin);
    }
    const pivot=origin?turn(origin,-(frame.angle||0)):{x:handle.endsWith('w')?frame.right:frame.left,y:handle.startsWith('n')?frame.bottom:frame.top};
    const dx=start.x-pivot.x,dy=start.y-pivot.y;
    if(dx*dx+dy*dy<1e-16)throw Error(t('The handle is on the pivot. Choose another pivot position.'));
    return resize(items,worldPoint(frame,pivot),((point.x-pivot.x)*dx+(point.y-pivot.y)*dy)/Math.max(1e-12,dx*dx+dy*dy),height);
  }
  function units(items,height,depth=0){
    const groups=new Map();
    for(const item of items){const chain=item.group_path?.length?item.group_path:item.group?[item.group]:[],key=chain[depth]?'group:'+chain[depth]:'object:'+item.id;if(!groups.has(key))groups.set(key,[]);groups.get(key).push(item);}
    return [...groups.values()].map(members=>({members,...bounds(members,height)}));
  }
  /* `gap` is for the fixed-gap actions, in the sheet's 1000-unit width, so
     a vertical gap is the same length on the page as a horizontal one. */
  function arrange(items,height,action,target='selection',active='',depth=0,gap=0){
    if(!['left','cx','right','top','cy','bottom','space-x','space-y','centers-x','centers-y','gap-x','gap-y','spread'].includes(action) || !['selection','canvas','active'].includes(target))throw Error(t('Unknown alignment action.'));
    const parts=units(items,height,depth),spacing=action.startsWith('space-'),centers=action.startsWith('centers-'),fixed=action.startsWith('gap-'),spread=action==='spread';
    if((fixed||spread)&&(!Number.isFinite(gap)||gap<0||gap>500))throw Error(t('Choose a gap from 0 to 50% of the sheet width.'));
    if(parts.length<(spacing||centers?3:fixed||spread?2:target==='canvas'?1:2))throw Error(spacing||centers?t('Select at least three objects or complete groups for equal spacing.'):fixed?t('Select at least two objects or complete groups for a fixed gap.'):spread?t('Select at least two objects or complete groups to spread apart.'):t('Select at least two objects or complete groups, or align one selection to the canvas.'));
    const shifts=new Map();
    const place=(part,dx,dy)=>part.members.forEach(item=>shifts.set(item.id,{dx,dy}));
    if(spread){
      // Push each overlapping pair apart along the axis where they overlap
      // least, half each, until every pair clears by `gap`; items that do not
      // overlap anything stay exactly where they are.
      const moves=parts.map(()=>({dx:0,dy:0}));
      const box=i=>({left:parts[i].left+moves[i].dx,right:parts[i].right+moves[i].dx,top:parts[i].top+moves[i].dy,bottom:parts[i].bottom+moves[i].dy});
      const keepInside=i=>{const b=box(i);
        if(b.left<0)moves[i].dx-=b.left;else if(b.right>1000)moves[i].dx-=Math.min(b.right-1000,b.left);
        if(b.top<0)moves[i].dy-=b.top;else if(b.bottom>height)moves[i].dy-=Math.min(b.bottom-height,b.top);};
      let clear=false;
      for(let pass=0;pass<400&&!clear;pass++){
        clear=true;
        for(let i=0;i<parts.length;i++)for(let j=i+1;j<parts.length;j++){
          const a=box(i),b=box(j);
          const ox=Math.min(a.right,b.right)-Math.max(a.left,b.left)+gap,oy=Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)+gap;
          if(ox<=1e-6||oy<=1e-6)continue;
          clear=false;
          const horizontal=ox<=oy,centre=k=>horizontal?(box(k).left+box(k).right)/2:(box(k).top+box(k).bottom)/2;
          const direction=Math.sign(centre(j)-centre(i))||1,step=(horizontal?ox:oy)/2+1e-6;
          if(horizontal){moves[i].dx-=direction*step;moves[j].dx+=direction*step;}else{moves[i].dy-=direction*step;moves[j].dy+=direction*step;}
          keepInside(i);keepInside(j);
        }
      }
      if(!clear)throw Error(t('There is not room on the sheet to separate every item. Make some smaller or select fewer.'));
      parts.forEach((part,i)=>place(part,moves[i].dx,moves[i].dy));
    }else if(centers){
      // Centres an equal distance apart; the two outer items stay put.
      const horizontal=action==='centers-x',mid=horizontal?'cx':'cy';
      const ordered=[...parts].sort((a,b)=>a[mid]-b[mid]||a.members[0].id.localeCompare(b.members[0].id));
      const first=ordered[0][mid],step=(ordered.at(-1)[mid]-first)/(ordered.length-1);
      ordered.forEach((part,index)=>{const delta=index===0||index===ordered.length-1?0:first+step*index-part[mid];place(part,horizontal?delta:0,horizontal?0:delta);});
    }else if(fixed){
      // The first item stays put; each next one starts one gap after the last ends.
      const horizontal=action==='gap-x',lo=horizontal?'left':'top',hi=horizontal?'right':'bottom';
      const ordered=[...parts].sort((a,b)=>a[lo]-b[lo]||a[hi]-b[hi]||a.members[0].id.localeCompare(b.members[0].id));
      let cursor=ordered[0][hi];
      ordered.forEach((part,index)=>{
        const delta=index===0?0:cursor+gap-part[lo];
        place(part,horizontal?delta:0,horizontal?0:delta);
        if(index)cursor+=gap+part[hi]-part[lo];
      });
    }else if(spacing){
      const horizontal=action==='space-x',lo=horizontal?'left':'top',hi=horizontal?'right':'bottom';
      const ordered=[...parts].sort((a,b)=>a[lo]-b[lo]||a[hi]-b[hi]||a.members[0].id.localeCompare(b.members[0].id));
      const start=ordered[0][lo],end=ordered.at(-1)[hi];
      const gap=(end-start-ordered.reduce((sum,part)=>sum+part[hi]-part[lo],0))/(ordered.length-1);
      if(gap < -1e-8)throw Error(t('Not enough space for equal gaps. Move the outer items farther apart first.'));
      let cursor=start;
      ordered.forEach((part,index)=>{const delta=index===0||index===ordered.length-1?0:cursor-part[lo];place(part,horizontal?delta:0,horizontal?0:delta);cursor+=part[hi]-part[lo]+Math.max(0,gap);});
    }else{
      const horizontal=['left','cx','right'].includes(action);
      const source=bounds(items,height);
      const reference=target==='canvas'?{left:0,cx:500,right:1000,top:0,cy:height/2,bottom:height}:
        target==='active'?parts.find(part=>part.members.some(item=>item.id===active)):source;
      if(!reference)throw Error(t('Choose an active object within the selection.'));
      if(target==='canvas'){
        const delta=reference[action]-source[action];parts.forEach(part=>place(part,horizontal?delta:0,horizontal?0:delta));
      }else parts.forEach(part=>{const delta=reference[action]-part[action];place(part,horizontal?delta:0,horizontal?0:delta);});
    }
    return items.map(item=>{
      const shift=shifts.get(item.id),x=item.x+shift.dx/10,y=item.y+shift.dy*100/height;
      if(x < -1e-8 || x > 100+1e-8 || y < -1e-8 || y > 100+1e-8)throw Error(t('Alignment would move an object centre outside the canvas. No objects were changed.'));
      return {...item,x:Math.abs(x-item.x)<1e-8?item.x:Math.max(0,Math.min(100,x)),y:Math.abs(y-item.y)<1e-8?item.y:Math.max(0,Math.min(100,y))};
    });
  }
  // Translation uses the axis-aligned authoring frames, not image alpha or shadows.
  function snapTranslation(items,targets,height,dx,dy,tolerance=0){
    const box=bounds(items,height);if(!box)return {dx:0,dy:0,guides:[]};
    const limits={x:[-Math.min(...items.map(o=>o.x))*10,(100-Math.max(...items.map(o=>o.x)))*10],y:[-Math.min(...items.map(o=>o.y))*height/100,(100-Math.max(...items.map(o=>o.y)))*height/100]};
    const clamp=(v,axis)=>Math.max(limits[axis][0],Math.min(limits[axis][1],v));
    dx=clamp(dx,'x');dy=clamp(dy,'y');const hits=[];
    for(const [axis,keys,delta]of [['x',['left','cx','right'],dx],['y',['top','cy','bottom'],dy]]){
      let best=null;
      if(tolerance>0)for(const target of targets)for(let a=0;a<3;a++)for(let b=0;b<3;b++){
        if((a===1)!==(b===1))continue;
        const shift=target[keys[b]]-box[keys[a]],distance=Math.abs(shift-delta);
        if(distance<=tolerance&&shift>=limits[axis][0]&&shift<=limits[axis][1]&&(!best||distance<best.distance-1e-9))best={axis,shift,distance,target,at:target[keys[b]]};
      }
      // Equal gaps: the selection sits between two neighbours that share its
      // row (or column) and would be as far from one as from the other.
      let even=null;
      if(tolerance>0){
        const [lo,hi,across0,across1]=axis==='x'?['left','right','top','bottom']:['top','bottom','left','right'];
        const shifted=delta,beside=targets.filter(t=>t[across1]>box[across0]+(axis==='x'?dy:dx)&&t[across0]<box[across1]+(axis==='x'?dy:dx));
        const before=beside.filter(t=>t[hi]<=box[lo]+shifted+tolerance).sort((a,b)=>b[hi]-a[hi])[0];
        const after=beside.filter(t=>t[lo]>=box[hi]+shifted-tolerance).sort((a,b)=>a[lo]-b[lo])[0];
        if(before&&after){
          const shift=(after[lo]+before[hi]-box[lo]-box[hi])/2,distance=Math.abs(shift-delta);
          if(distance<=tolerance&&shift>=limits[axis][0]&&shift<=limits[axis][1]&&box[lo]+shift-before[hi]>0&&(!best||distance<best.distance-1e-9))
            even={axis,shift,distance,before,after};
        }
      }
      if(even){if(axis==='x')dx=even.shift;else dy=even.shift;hits.push(even);}
      else if(best){if(axis==='x')dx=best.shift;else dy=best.shift;hits.push(best);}
    }
    const guides=[];
    for(const hit of hits){
      if(hit.before){
        // Two gap markers of equal length, drawn across the middle of the row.
        if(hit.axis==='x'){const y=(box.top+box.bottom)/2+dy;guides.push({axis:'y',at:y,from:hit.before.right,to:box.left+dx,kind:'gap'},{axis:'y',at:y,from:box.right+dx,to:hit.after.left,kind:'gap'});}
        else{const x=(box.left+box.right)/2+dx;guides.push({axis:'x',at:x,from:hit.before.bottom,to:box.top+dy,kind:'gap'},{axis:'x',at:x,from:box.bottom+dy,to:hit.after.top,kind:'gap'});}
      }else guides.push(hit.axis==='x'?{axis:'x',at:hit.at,from:Math.min(box.top+dy,hit.target.top),to:Math.max(box.bottom+dy,hit.target.bottom)}:{axis:'y',at:hit.at,from:Math.min(box.left+dx,hit.target.left),to:Math.max(box.right+dx,hit.target.right)});
    }
    return {dx,dy,guides};
  }
  /* A side handle's edge settles on another item's edge or centre. Only for
     an unrotated frame, where the dragged edge is a straight line on the
     sheet; corner handles scale both ways at once and are left free. */
  function snapHandle(frame,handle,start,point,targets,tolerance=0){
    if(!(tolerance>0)||!['n','s','e','w'].includes(handle)||Math.abs(frame.angle||0)>1e-9)return {point,guides:[]};
    const axis=handle==='e'||handle==='w'?'x':'y',keys=axis==='x'?['left','cx','right']:['top','cy','bottom'];
    // The grip is pressed a little off the edge, and the stretch scales about
    // the opposite edge by pointer travel, so it is the edge the stretch will
    // produce that is snapped, then carried back to a pointer position.
    const pivot=frame[{e:'left',w:'right',n:'bottom',s:'top'}[handle]],edge0=frame[{e:'right',w:'left',n:'top',s:'bottom'}[handle]];
    const reach=start[axis]-pivot;
    if(Math.abs(reach)<1e-9||Math.abs(edge0-pivot)<1e-9)return {point,guides:[]};
    const edge=pivot+(edge0-pivot)*(point[axis]-pivot)/reach;
    let best=null;
    for(const target of targets)for(const key of keys){
      const distance=Math.abs(target[key]-edge);
      if(distance<=tolerance&&(!best||distance<best.distance-1e-9))best={at:target[key],distance,target};
    }
    if(!best)return {point,guides:[]};
    const snapped={...point,[axis]:pivot+(best.at-pivot)*reach/(edge0-pivot)};
    const guide=axis==='x'?{axis:'x',at:best.at,from:Math.min(frame.top,best.target.top),to:Math.max(frame.bottom,best.target.bottom)}
      :{axis:'y',at:best.at,from:Math.min(frame.left,best.target.left),to:Math.max(frame.right,best.target.right)};
    return {point:snapped,guides:[guide]};
  }
  /* A dragged vertex or caption settles on a point first: another vertex
     within reach, drawn as a ring. Otherwise each axis settles on the
     nearest edge or centre of another item's frame, as a translation does.
     `point` and every target are sheet units (1000 wide). */
  function snapPoint(point,targets,tolerance=0){
    if(!(tolerance>0))return {point,guides:[]};
    let best=null;
    for(const target of targets.points||[]){
      const distance=Math.hypot(target.x-point.x,target.y-point.y);
      if(distance<=tolerance&&(!best||distance<best.distance-1e-9))best={x:target.x,y:target.y,distance};
    }
    if(best)return {point:{x:best.x,y:best.y},guides:[{kind:'point',x:best.x,y:best.y}],vertex:true};
    const snapped={...point},guides=[];
    for(const [axis,keys,across]of [['x',['left','cx','right'],['top','bottom']],['y',['top','cy','bottom'],['left','right']]]){
      let hit=null;
      for(const frame of targets.frames||[])for(const key of keys){
        const distance=Math.abs(frame[key]-point[axis]);
        if(distance<=tolerance&&(!hit||distance<hit.distance-1e-9))hit={at:frame[key],distance,frame};
      }
      if(!hit)continue;
      snapped[axis]=hit.at;
      const along=axis==='x'?point.y:point.x;
      guides.push({axis,at:hit.at,from:Math.min(along,hit.frame[across[0]]),to:Math.max(along,hit.frame[across[1]])});
    }
    return {point:snapped,guides};
  }
  return {snapTranslation,snapHandle,snapPoint,bounds,resize,rotate,gesture,units,arrange,frame,worldPoint,stretch,checkPivot,
    sheared,slant,linear,toSheet,toLocal,svgTransform};
}));
