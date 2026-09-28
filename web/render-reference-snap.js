/* Snapping to the reference map: a dragged vertex, a clicked drawing point or
   a moved object settles on the nearest line of the reference image beneath
   the artwork -- an inked coast, a river, a border, the edge between two
   colours -- so a traced map follows the one it is traced from.

   The lines are found once per reference image, in the browser: the
   brightness gradient of a working copy (at most WORKING_SIDE pixels a side),
   kept where it is steep enough to be drawn rather than grain. A point then
   looks for the nearest such pixel within the snap distance, through the
   reference's own placement (render-reference.js imagePoint), so a rotated
   or calibrated reference snaps as it is shown. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasReferenceSnap=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  const WORKING_SIDE=1024;
  /* A gradient this steep (0-1, where a black line on white is 1) is a drawn
     line or a colour edge; JPEG grain and paper texture stay well below it. */
  const LINE_STRENGTH=.12;
  const reference=()=>typeof module!=='undefined'&&module.exports?require('./render-reference.js'):globalThis.AtlasRenderReference;

  /* The line strength of every pixel of an RGBA image. Transparent pixels
     read as white paper, so a traced PNG's outline is a line too. */
  function lines(pixels,width,height){
    const light=new Float32Array(width*height);
    for(let i=0;i<width*height;i++){
      const alpha=pixels[i*4+3]/255;
      light[i]=(.2126*pixels[i*4]+.7152*pixels[i*4+1]+.0722*pixels[i*4+2])*alpha+255*(1-alpha);
    }
    const strength=new Float32Array(width*height),at=(x,y)=>light[Math.min(height-1,Math.max(0,y))*width+Math.min(width-1,Math.max(0,x))];
    for(let y=0;y<height;y++)for(let x=0;x<width;x++){
      const gx=at(x+1,y-1)+2*at(x+1,y)+at(x+1,y+1)-at(x-1,y-1)-2*at(x-1,y)-at(x-1,y+1);
      const gy=at(x-1,y+1)+2*at(x,y+1)+at(x+1,y+1)-at(x-1,y-1)-2*at(x,y-1)-at(x+1,y-1);
      strength[y*width+x]=Math.min(1,Math.hypot(gx,gy)/1020);
    }
    return {width,height,strength};
  }
  /* The working size of an image of `width` x `height`. */
  function workingSize(width,height){const scale=Math.min(1,WORKING_SIDE/Math.max(width,height));return {width:Math.max(1,Math.round(width*scale)),height:Math.max(1,Math.round(height*scale))};}
  /* A sheet point (1000 units wide) from a place on the image (0-1 each
     way); on a whole-world sheet (`geographic`) a reference calibrated to
     another projection or warped answers through its control points. */
  function sheetPoint(spec,height,uv,geographic=false){return reference().sheetPoint(spec,height,uv,geographic);}
  /* Sheet units per line-field pixel around `uv`: fixed for a placed
     reference, local for one drawn from its control points. */
  function pixelSize(field,spec,height,uv,geographic){
    if(!(geographic&&reference().warped(spec)))return reference().bounds(spec,height).width/field.width;
    const a=sheetPoint(spec,height,uv,true),b=sheetPoint(spec,height,{x:uv.x+1/field.width,y:uv.y},true),c=sheetPoint(spec,height,{x:uv.x,y:uv.y+1/field.height},true);
    return a&&b&&c?Math.max(Math.hypot(b.x-a.x,b.y-a.y),Math.hypot(c.x-a.x,c.y-a.y)):0;
  }
  /* The nearest line pixel within `tolerance` sheet units of `point`, as a
     sheet point, or null when there is none. */
  function snap(field,spec,height,point,tolerance,geographic=false){
    if(!field||!spec||!(tolerance>0))return null;
    const uv=reference().imagePoint(spec,height,point,geographic);if(!uv)return null;
    const unit=pixelSize(field,spec,height,uv,geographic);if(!(unit>0))return null;
    const px=uv.x*field.width,py=uv.y*field.height,reach=tolerance/unit;
    if(px< -reach||py< -reach||px>field.width+reach||py>field.height+reach)return null;
    let best=null;
    const x0=Math.max(0,Math.floor(px-reach)),x1=Math.min(field.width-1,Math.ceil(px+reach));
    const y0=Math.max(0,Math.floor(py-reach)),y1=Math.min(field.height-1,Math.ceil(py+reach));
    for(let y=y0;y<=y1;y++)for(let x=x0;x<=x1;x++){
      const strength=field.strength[y*field.width+x];if(strength<LINE_STRENGTH)continue;
      const distance=Math.hypot(x+.5-px,y+.5-py);
      if(distance<=reach&&(!best||distance<best.distance-1e-9||(Math.abs(distance-best.distance)<=1e-9&&strength>best.strength)))best={x,y,distance,strength};
    }
    if(!best)return null;
    const at=sheetPoint(spec,height,{x:(best.x+.5)/field.width,y:(best.y+.5)/field.height},geographic);
    if(!at)return null;
    return {point:at,guides:[{kind:'point',x:at.x,y:at.y}],reference:true};
  }
  /* Decode a reference's picture into its line field, in the browser. */
  async function load(spec,doc){
    const picture=new Image();picture.src=spec.data;await picture.decode();
    const size=workingSize(picture.naturalWidth||spec.width,picture.naturalHeight||spec.height);
    const canvas=doc.createElement('canvas');canvas.width=size.width;canvas.height=size.height;
    const context=canvas.getContext('2d',{willReadFrequently:true});context.drawImage(picture,0,0,size.width,size.height);
    return lines(context.getImageData(0,0,size.width,size.height).data,size.width,size.height);
  }
  return {WORKING_SIDE,LINE_STRENGTH,lines,workingSize,sheetPoint,snap,load};
}));
