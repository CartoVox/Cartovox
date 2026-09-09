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
  return {bounds,resize,rotate,gesture};
}));
