/* Geometry for direct selection transforms, expressed in canvas author units. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderTransforms=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  function bounds(items,height){
    if(!items.length)return null;
    let left=Infinity,top=Infinity,right=-Infinity,bottom=-Infinity;
    for(const item of items){
      const a=item.angle*Math.PI/180,w=item.size*5*item.aspect,h=item.size*5;
      const rx=Math.abs(w*Math.cos(a))+Math.abs(h*Math.sin(a));
      const ry=Math.abs(w*Math.sin(a))+Math.abs(h*Math.cos(a));
      left=Math.min(left,item.x*10-rx);right=Math.max(right,item.x*10+rx);
      top=Math.min(top,item.y*height/100-ry);bottom=Math.max(bottom,item.y*height/100+ry);
    }
    return {left,top,right,bottom,cx:(left+right)/2,cy:(top+bottom)/2};
  }
  function resize(items,pivot,factor,height){
    if(!Number.isFinite(factor))throw Error('Invalid scale.');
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
    const objects=items.map(item=>({...item,size:Math.max(.25,Math.min(100,item.size*scale)),
      x:Math.max(0,Math.min(100,(pivot.x+(item.x*10-pivot.x)*scale)/10)),
      y:Math.max(0,Math.min(100,(pivot.y+(item.y*height/100-pivot.y)*scale)*100/height))}));
    return {objects,scale,limited:Math.abs(scale-factor)>1e-8};
  }
  function rotate(items,pivot,degrees,height){
    if(!Number.isFinite(degrees))throw Error('Invalid rotation.');
    const a=degrees*Math.PI/180,c=Math.cos(a),s=Math.sin(a);
    const objects=items.map(item=>{
      const x=item.x*10-pivot.x,y=item.y*height/100-pivot.y;
      return {...item,x:(pivot.x+x*c-y*s)/10,y:(pivot.y+x*s+y*c)*100/height,
        angle:((item.angle+degrees+180)%360+360)%360-180};
    });
    if(objects.some(item=>item.x < -1e-8 || item.x > 100+1e-8 || item.y < -1e-8 || item.y > 100+1e-8))throw Error('Rotation would move an object center outside the canvas.');
    objects.forEach(item=>{item.x=Math.max(0,Math.min(100,item.x));item.y=Math.max(0,Math.min(100,item.y));});
    return objects;
  }
  function gesture(items,frame,handle,start,point,height,snap=false){
    const pivot=handle==='rotate'?{x:frame.cx,y:frame.cy}:{
      x:handle.endsWith('w')?frame.right:frame.left,y:handle.startsWith('n')?frame.bottom:frame.top};
    if(handle==='rotate'){
      let degrees=(Math.atan2(point.y-pivot.y,point.x-pivot.x)-Math.atan2(start.y-pivot.y,start.x-pivot.x))*180/Math.PI;
      degrees=((degrees+180)%360+360)%360-180;if(snap)degrees=Math.round(degrees/15)*15;
      return {objects:rotate(items,pivot,degrees,height),degrees};
    }
    const dx=start.x-pivot.x,dy=start.y-pivot.y;
    return resize(items,pivot,((point.x-pivot.x)*dx+(point.y-pivot.y)*dy)/Math.max(1e-12,dx*dx+dy*dy),height);
  }
  function units(items,height){
    const groups=new Map();
    for(const item of items){const key=item.group?'group:'+item.group:'object:'+item.id;if(!groups.has(key))groups.set(key,[]);groups.get(key).push(item);}
    return [...groups.values()].map(members=>({members,...bounds(members,height)}));
  }
  function arrange(items,height,action,target='selection',active=''){
    if(!['left','cx','right','top','cy','bottom','space-x','space-y'].includes(action) || !['selection','canvas','active'].includes(target))throw Error('Unknown alignment action.');
    const parts=units(items,height),spacing=action.startsWith('space-');
    if(parts.length<(spacing?3:target==='canvas'?1:2))throw Error(spacing?'Select at least three objects or complete groups for equal spacing.':'Select at least two objects or complete groups, or align one selection to the canvas.');
    const shifts=new Map();
    const place=(part,dx,dy)=>part.members.forEach(item=>shifts.set(item.id,{dx,dy}));
    if(spacing){
      const horizontal=action==='space-x',lo=horizontal?'left':'top',hi=horizontal?'right':'bottom';
      const ordered=[...parts].sort((a,b)=>a[lo]-b[lo]||a[hi]-b[hi]||a.members[0].id.localeCompare(b.members[0].id));
      const start=ordered[0][lo],end=ordered.at(-1)[hi];
      const gap=(end-start-ordered.reduce((sum,part)=>sum+part[hi]-part[lo],0))/(ordered.length-1);
      if(gap < -1e-8)throw Error('Not enough space for equal gaps. Move the outer items farther apart first.');
      let cursor=start;
      ordered.forEach((part,index)=>{const delta=index===0||index===ordered.length-1?0:cursor-part[lo];place(part,horizontal?delta:0,horizontal?0:delta);cursor+=part[hi]-part[lo]+Math.max(0,gap);});
    }else{
      const horizontal=['left','cx','right'].includes(action);
      const source=bounds(items,height);
      const reference=target==='canvas'?{left:0,cx:500,right:1000,top:0,cy:height/2,bottom:height}:
        target==='active'?parts.find(part=>part.members.some(item=>item.id===active)):source;
      if(!reference)throw Error('Choose an active object within the selection.');
      if(target==='canvas'){
        const delta=reference[action]-source[action];parts.forEach(part=>place(part,horizontal?delta:0,horizontal?0:delta));
      }else parts.forEach(part=>{const delta=reference[action]-part[action];place(part,horizontal?delta:0,horizontal?0:delta);});
    }
    return items.map(item=>{
      const shift=shifts.get(item.id),x=item.x+shift.dx/10,y=item.y+shift.dy*100/height;
      if(x < -1e-8 || x > 100+1e-8 || y < -1e-8 || y > 100+1e-8)throw Error('Alignment would move an object center outside the canvas. No objects were changed.');
      return {...item,x:Math.abs(x-item.x)<1e-8?item.x:Math.max(0,Math.min(100,x)),y:Math.abs(y-item.y)<1e-8?item.y:Math.max(0,Math.min(100,y))};
    });
  }
  return {bounds,resize,rotate,gesture,units,arrange};
}));
