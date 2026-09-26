/* Painting a scene's fog of war (world/scene_fog.py): a covered sheet with
   each saved step played over it in order, a reveal cutting the fog away and
   a cover laying it back. Shared by the game master's preview and the
   players' view, so both show the same fog. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasFogPaint=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  const FOG='#0b0c0f';

  /* Fill `context` (width x height pixels) with the fog the steps leave. */
  function paint(context,width,height,steps,{color=FOG}={}){
    context.save();
    context.globalCompositeOperation='source-over';
    context.clearRect(0,0,width,height);
    context.fillStyle=color;
    context.fillRect(0,0,width,height);
    for(const step of steps||[]){
      const points=step.points||[];
      if(points.length<3)continue;
      context.globalCompositeOperation=step.op==='reveal'?'destination-out':'source-over';
      context.beginPath();
      points.forEach(([x,y],index)=>context[index?'lineTo':'moveTo'](x/100*width,y/100*height));
      context.closePath();
      context.fill();
    }
    context.restore();
  }

  /* The share of the sheet the players can see, from a painted context. */
  function revealed(context,width,height){
    const data=context.getImageData(0,0,width,height).data;
    let clear=0;
    for(let index=3;index<data.length;index+=4)if(data[index]<128)clear++;
    return clear/(width*height);
  }

  /* A rectangle dragged between two sheet % points, as a fog polygon. */
  function rectangle(a,b){
    const left=Math.max(0,Math.min(a.x,b.x)),right=Math.min(100,Math.max(a.x,b.x));
    const top=Math.max(0,Math.min(a.y,b.y)),bottom=Math.min(100,Math.max(a.y,b.y));
    return [[left,top],[right,top],[right,bottom],[left,bottom]].map(p=>p.map(v=>Math.round(v*1000)/1000));
  }

  return {FOG,paint,revealed,rectangle};
}));
