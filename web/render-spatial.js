/* Where the objects of a composition lie on the sheet: a uniform grid over
   their bounds, kept in step with edits, so the editor asks "what is under
   this point, inside this box, near this view" without walking every object. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderSpatial=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  const isNode=typeof module!=='undefined'&&module.exports;
  const transforms=isNode?require('./render-transforms.js'):globalThis.AtlasRenderTransforms;
  const curves=isNode?require('./render-curves.js'):globalThis.AtlasRenderCurves;
  /* The editor's pick target is a square two and a fifth units across in the
     object's own frame (render-objects.js drawObject); symbols reach 1.2. */
  const HIT=1.1,REACH=1.25;
  /* An object whose box spans more cells than this lives in one list that
     every query reads, so a sheet-sized backdrop costs one entry, not 400. */
  const WIDE=64;

  /* The four corners of the object's square of half-side `half` on the
     1000-unit sheet, turned, slanted and stretched as the object is. */
  function corners(item,height,half=HIT){
    return [[-half,-half],[half,-half],[half,half],[-half,half]].map(point=>{const at=transforms.toSheet(item,point,height);return [at.x,at.y];});
  }
  function boxOf(points,pad=0){
    let left=Infinity,top=Infinity,right=-Infinity,bottom=-Infinity;
    for(const [x,y] of points){if(x<left)left=x;if(x>right)right=x;if(y<top)top=y;if(y>bottom)bottom=y;}
    return {left:left-pad,top:top-pad,right:right+pad,bottom:bottom+pad};
  }
  /* Everything the editor may paint for the object: its symbol, a stroke up
     to twice its width past the outline at a mitred corner, and a shadow or
     softening spread four deviations out (past that a blur adds less than
     one step of alpha). Generous on purpose: a view that draws a little more
     than it shows is right; one that draws less is not. */
  function reach(item,height){
    const pad=2*Number(item.width||0)+Math.max(Math.abs(item.shadow_x||0),Math.abs(item.shadow_y||0))
      +4*Number(item.shadow_blur||0)+4*Number(item.blur||0)+2;
    return boxOf(corners(item,height,item.kind==='window'?3.4:REACH),pad);
  }
  // Static artwork has no DOM hit rectangle. Work in the object's frame
  // for containment, but measure stroke distance in sheet units: a local
  // tolerance would stretch with the aspect ratio and shear.
  function hitInk(item,x,y,height,tolerance,paths){
    const point=transforms.toLocal(item,{x,y},height);
    if(item.kind==='art')return Math.abs(point[0])<=1&&Math.abs(point[1])<=1;
    const limit=Math.max(tolerance,(item.width||0)/2)**2;
    function near(a,b){
      const dx=b.x-a.x,dy=b.y-a.y;
      const u=Math.max(0,Math.min(1,((x-a.x)*dx+(y-a.y)*dy)/(dx*dx+dy*dy||1)));
      return (x-a.x-u*dx)**2+(y-a.y-u*dy)**2<=limit;
    }
    if(item.rings?.length){
      return curves.ringSamples(item).reduce((inside,ring)=>inside!==curves.insideRing(point,ring),false);
    }
    for(const path of paths(item)){
      const points=item.handles?.length?curves.sample(item,Math.min(item.points.length*32+1,2049)):path.points;
      if(!points.length)continue;
      if(path.closed&&curves.insideRing(point,points))return true;
      if(path.closed&&path.fill&&item.fill!=='none'&&!item.width)continue;
      let previous=transforms.toSheet(item,points[path.closed?points.length-1:0],height);
      for(let i=path.closed?0:1;i<points.length;i++){
        const next=transforms.toSheet(item,points[i],height);
        if(near(previous,next))return true;
        previous=next;
      }
    }
    return false;
  }

  // A point can meet several layers. Keep the frontmost item first even
  // after a drag has removed and reinserted it in the grid.
  function inkAt(index,picks,x,y,tolerance,paths){
    const found=[];
    for(const id of index.search({left:x-tolerance,right:x+tolerance,top:y-tolerance,bottom:y+tolerance})){
      const pick=picks.get(id);
      if(pick&&hitInk(pick.item,x,y,index.height,tolerance,paths))found.push(pick);
    }
    return found.sort((a,b)=>b.order-a.order).map(pick=>pick.item);
  }

  /* Whether a sheet point falls on the object's pick target. */
  function hits(item,x,y,height){
    const [u,v]=transforms.toLocal(item,{x,y},height);
    if(item.rings?.length)return curves.ringSamples(item).reduce((filled,r)=>filled!==curves.insideRing([u,v],r),false);
    return Math.abs(u)<=HIT+1e-9&&Math.abs(v)<=HIT+1e-9;
  }
  /* Whether the object's pick target meets an axis-aligned box: the
     separating-axis test between the box and the turned square. */
  function meets(item,box,height){
    const quad=corners(item,height),own=boxOf(quad);
    if(own.right<box.left||own.left>box.right||own.bottom<box.top||own.top>box.bottom)return false;
    const rect=[[box.left,box.top],[box.right,box.top],[box.right,box.bottom],[box.left,box.bottom]];
    if(item.rings?.length){
      if(rect.some(([x,y])=>hits(item,x,y,height)))return true;
      for(const r of curves.ringSamples(item)){const ring=r.map(p=>{const q=transforms.toSheet(item,p,height);return [q.x,q.y];});
        if(ring.some(([x,y])=>x>=box.left&&x<=box.right&&y>=box.top&&y<=box.bottom))return true;
        for(let i=0;i<ring.length;i++)for(let j=0;j<4;j++)if(curves.touching(ring[i],ring[(i+1)%ring.length],rect[j],rect[(j+1)%4]))return true;
      }return false;
    }
    for(let i=0;i<4;i++){
      const [ax,ay]=quad[i],[bx,by]=quad[(i+1)%4],nx=ay-by,ny=bx-ax;
      if(!nx&&!ny)continue;
      let low=Infinity,high=-Infinity;for(const [x,y] of quad){const d=x*nx+y*ny;low=Math.min(low,d);high=Math.max(high,d);}
      let rlow=Infinity,rhigh=-Infinity;for(const [x,y] of rect){const d=x*nx+y*ny;rlow=Math.min(rlow,d);rhigh=Math.max(rhigh,d);}
      if(rhigh<low-1e-9||rlow>high+1e-9)return false;
    }
    return true;
  }
  const overlaps=(a,b)=>a.left<=b.right&&b.left<=a.right&&a.top<=b.bottom&&b.top<=a.bottom;

  /* A grid of `cell`-unit squares; each id sits in every cell its box
     touches. Boxes may reach past the sheet: cells are clamped to it, and a
     box wholly outside still answers queries through the edge cells. */
  function grid({width=1000,height=500,cell=50}={}){
    const columns=Math.max(1,Math.ceil(width/cell)),rows=Math.max(1,Math.ceil(height/cell));
    const cells=Array.from({length:columns*rows},()=>new Set()),boxes=new Map(),wide=new Set();
    const span=(lo,hi,count)=>[Math.max(0,Math.min(count-1,Math.floor(lo/cell))),Math.max(0,Math.min(count-1,Math.floor(hi/cell)))];
    function each(box,fn){
      const [c0,c1]=span(box.left,box.right,columns),[r0,r1]=span(box.top,box.bottom,rows);
      for(let r=r0;r<=r1;r++)for(let c=c0;c<=c1;c++)fn(cells[r*columns+c]);
    }
    function cellCount(box){const [c0,c1]=span(box.left,box.right,columns),[r0,r1]=span(box.top,box.bottom,rows);return (c1-c0+1)*(r1-r0+1);}
    function remove(id){
      const box=boxes.get(id);if(!box)return false;
      if(wide.has(id))wide.delete(id);else each(box,set=>set.delete(id));
      boxes.delete(id);return true;
    }
    function insert(id,box){
      remove(id);
      const clean={left:+box.left,top:+box.top,right:+box.right,bottom:+box.bottom};
      if(![clean.left,clean.top,clean.right,clean.bottom].every(Number.isFinite))throw Error(t('A spatial index box needs finite edges.'));
      boxes.set(id,clean);
      if(cellCount(clean)>WIDE)wide.add(id);else each(clean,set=>set.add(id));
    }
    /* Ids whose box meets `box` (edges touching count), each once. */
    function search(box){
      const found=new Set();
      for(const id of wide)if(overlaps(boxes.get(id),box))found.add(id);
      each(box,set=>{for(const id of set)if(!found.has(id)&&overlaps(boxes.get(id),box))found.add(id);});
      return found;
    }
    function point(x,y){return search({left:x,top:y,right:x,bottom:y});}
    return {insert,remove,search,point,has:id=>boxes.has(id),box:id=>boxes.get(id),
      get size(){return boxes.size;},width,height,cell,clear(){boxes.clear();wide.clear();cells.forEach(set=>set.clear());}};
  }

  /* The index an editor keeps for its objects: rebuilt when the sheet's
     shape changes, otherwise each object is re-measured only when it is a
     different object than the one measured last (edits replace objects). */
  function tracker({cell=50}={}){
    let index=null,height=0;const measured=new Map();
    /* `fresh` names objects changed in place (a point being dragged), which
       are measured again even though they are the same object. */
    function sync(items,sheetHeight,fresh=null){
      if(!index||height!==sheetHeight){index=grid({width:1000,height:sheetHeight,cell});height=sheetHeight;measured.clear();}
      const present=new Set();
      for(const item of items){
        present.add(item.id);
        if(measured.get(item.id)===item&&!fresh?.has(item.id))continue;
        measured.set(item.id,item);index.insert(item.id,reach(item,sheetHeight));
      }
      if(measured.size>present.size)for(const id of [...measured.keys()])if(!present.has(id)){measured.delete(id);index.remove(id);}
      return index;
    }
    return {sync,get index(){return index;}};
  }
  return {HIT,REACH,corners,boxOf,reach,hits,hitInk,inkAt,meets,overlaps,grid,tracker};
}));
