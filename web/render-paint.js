/* Portable object-local paint masks and isolated artwork effects. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderPaint=api;}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  const blends=['normal','multiply','screen','erase'];
  const layerBlends=['normal','multiply','screen'];
  function number(value,lo,hi){if(!['number','string'].includes(typeof value)||String(value).trim()===''||!Number.isFinite(Number(value))||Number(value)<lo||Number(value)>hi)throw Error(t('Invalid mask brush value.'));return Number(value);}
  function validateMasks(value){
    if(!Array.isArray(value)||value.length>32)throw Error(t('Use at most 32 mask strokes per object.'));
    return value.map(raw=>{
      if(!raw||typeof raw!=='object'||Array.isArray(raw)||Object.keys(raw).sort().join(',')!=='feather,mode,opacity,points,width')throw Error(t('Invalid object mask stroke.'));
      if(!['erase','restore'].includes(raw.mode))throw Error(t('Unknown mask brush mode.'));
      if(!Array.isArray(raw.points)||!raw.points.length||raw.points.length>128)throw Error(t('Mask strokes need 1–128 points.'));
      return {points:raw.points.map(p=>{if(!Array.isArray(p)||p.length!==2)throw Error(t('Invalid mask point.'));return p.map(v=>number(v,-4,4));}),width:number(raw.width,.02,2),feather:number(raw.feather,0,1),opacity:number(raw.opacity,0,1),mode:raw.mode};
    });
  }
  function validateLayerMasks(value){
    if(!Array.isArray(value)||value.length>32)throw Error(t('Use at most 32 mask strokes per drawing layer.'));
    return value.map(raw=>{
      if(!raw||typeof raw!=='object'||Array.isArray(raw)||Object.keys(raw).sort().join(',')!=='feather,mode,opacity,points,width')throw Error(t('Invalid drawing layer mask stroke.'));
      if(!['erase','restore'].includes(raw.mode))throw Error(t('Unknown mask brush mode.'));
      if(!Array.isArray(raw.points)||!raw.points.length||raw.points.length>128)throw Error(t('Layer mask strokes need 1–128 points.'));
      return {points:raw.points.map(p=>{if(!Array.isArray(p)||p.length!==2)throw Error(t('Invalid layer mask point.'));return [number(p[0],0,100),number(p[1],0,100)];}),width:number(raw.width,.1,100),feather:number(raw.feather,0,1),opacity:number(raw.opacity,0,1),mode:raw.mode};
    });
  }
  function checkLimits(objects){if(objects.reduce((n,o)=>n+o.masks.length,0)>512||objects.reduce((n,o)=>n+o.masks.reduce((m,s)=>m+s.points.length,0),0)>8192)throw Error(t('Composition masks are limited to 512 strokes and 8192 points.'));}
  function checkLayerLimits(layers){if(layers.reduce((n,l)=>n+l.masks.length,0)>256||layers.reduce((n,l)=>n+l.masks.reduce((m,s)=>m+s.points.length,0),0)>8192)throw Error(t('Drawing layer masks are limited to 256 strokes and 8192 points.'));}
  /* A slanted object's masks follow its slant, through the transform every
     other drawing uses (render-transforms.js, loaded before any stroke). */
  const frames=()=>typeof module!=='undefined'&&module.exports?require('./render-transforms.js'):globalThis.AtlasRenderTransforms;
  function local(item,p,height=500){if(frames()?.sheared(item))return frames().toLocal(item,{x:p.x*10,y:p.y*height/100},height);const a=-item.angle*Math.PI/180,dx=p.x*10-item.x*10,dy=(p.y-item.y)*height/100,s=item.size*5;return [(dx*Math.cos(a)-dy*Math.sin(a))/(s*item.aspect*(item.flip?-1:1)),(dx*Math.sin(a)+dy*Math.cos(a))/s];}
  function geometry(item,stroke,height=500){if(frames()?.sheared(item))return stroke.points.map(p=>{const at=frames().toSheet(item,p,height);return [at.x,at.y];});const a=item.angle*Math.PI/180,s=item.size*5;return stroke.points.map(p=>{const x=p[0]*s*item.aspect*(item.flip?-1:1),y=p[1]*s;return [item.x*10+x*Math.cos(a)-y*Math.sin(a),item.y*height/100+x*Math.sin(a)+y*Math.cos(a)];});}
  function layerGeometry(stroke,height=500){return stroke.points.map(p=>[p[0]*10,p[1]*height/100]);}
  /* Masks and filters cover a region of the sheet. A layer's reach the
     whole sheet and beyond; an object's only what it can paint (its reach,
     render-spatial.js): a browser sizes the work for a mask or filter by its
     region, and a sheet-sized region per object made every frame of a
     crowded canvas pay for dozens of sheet-sized masks. */
  const WIDE={x:-4000,y:-2000,width:9000,height:4500};
  const spatial=()=>typeof module!=='undefined'&&module.exports?require('./render-spatial.js'):globalThis.AtlasRenderSpatial;
  function area(item,height){const box=spatial()?.reach(item,height);return box?{x:box.left,y:box.top,width:box.right-box.left,height:box.bottom-box.top}:WIDE;}
  function filter(svg,defs,id,region=WIDE){return svg('filter',{id,filterUnits:'userSpaceOnUse',...region,'color-interpolation-filters':'sRGB'},defs);}
  function mask(svg,defs,id,region=WIDE){const el=svg('mask',{id,maskUnits:'userSpaceOnUse',maskContentUnits:'userSpaceOnUse',...region,style:'mask-type:luminance'},defs);svg('rect',{...region,fill:'white'},el);return el;}
  function content(svg,defs,outer,item,height=500){
    let parent=outer;const region=area(item,height);
    if(['screen','multiply'].includes(item.blend))outer.style.mixBlendMode=item.blend;
    if(item.shadow&&item.blend!=='erase'){const id=`paint-shadow-${item.id}`,f=filter(svg,defs,id,region);svg('feDropShadow',{dx:item.shadow_x,dy:item.shadow_y,stdDeviation:item.shadow_blur,'flood-color':item.shadow_color,'flood-opacity':item.shadow},f);parent=svg('g',{filter:`url(#${id})`},parent);}
    if(item.masks.length){const id=`paint-mask-${item.id}`,m=mask(svg,defs,id,region);
      for(const stroke of item.masks){const points=geometry(item,stroke,height),radius=Math.max(1,stroke.width*item.size*5)/2,feather=Math.min(radius,stroke.feather*item.size*5),bands=feather?24:1,color=stroke.mode==='erase'?'black':'white',paint=svg('g',{opacity:stroke.opacity},m);let previous=0;
        for(let i=1;i<=bands;i++){const t=i/bands,coverage=t*t*(3-2*t),opacity=(coverage-previous)/Math.max(1e-12,1-previous),r=Math.max(.001,radius-feather*t);previous=coverage;
          if(points.length===1)svg('circle',{cx:points[0][0],cy:points[0][1],r,fill:color,opacity},paint);
          else svg('polyline',{points:points.map(p=>p.join(',')).join(' '),stroke:color,fill:'none','stroke-width':r*2,'stroke-linecap':'round','stroke-linejoin':'round',opacity},paint);
        }
      }parent=svg('g',{mask:`url(#${id})`},parent);
    }
    if(item.blur){const id=`paint-soft-${item.id}`,f=filter(svg,defs,id,region);svg('feGaussianBlur',{stdDeviation:item.blur},f);parent=svg('g',{filter:`url(#${id})`},parent);}
    return parent;
  }
  function layerMask(svg,defs,group,layer,height=500){
    if(!layer.masks.length)return;
    const id=`paint-layer-mask-${layer.id}`,m=mask(svg,defs,id);
    for(const stroke of layer.masks){const points=layerGeometry(stroke,height),radius=Math.max(1,stroke.width*10)/2,feather=Math.min(radius,stroke.feather*radius),bands=feather?24:1,color=stroke.mode==='erase'?'black':'white',paint=svg('g',{opacity:stroke.opacity},m);let previous=0;
      for(let i=1;i<=bands;i++){const t=i/bands,coverage=t*t*(3-2*t),opacity=(coverage-previous)/Math.max(1e-12,1-previous),r=Math.max(.001,radius-feather*t);previous=coverage;
        if(points.length===1)svg('circle',{cx:points[0][0],cy:points[0][1],r,fill:color,opacity},paint);
        else svg('polyline',{points:points.map(p=>p.join(',')).join(' '),stroke:color,fill:'none','stroke-width':r*2,'stroke-linecap':'round','stroke-linejoin':'round',opacity},paint);
      }
    }
    group.setAttribute('mask',`url(#${id})`);
  }
  function erase(svg,defs,layer,art,item){
    if(item.blend!=='erase')return;
    art.remove();const id=`paint-erase-${item.id}`,m=mask(svg,defs,id),f=filter(svg,defs,`paint-black-${item.id}`);
    svg('feColorMatrix',{type:'matrix',values:'0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 1 0'},f);
    svg('g',{filter:`url(#paint-black-${item.id})`},m).append(art);
    const previous=[...layer.children],wrap=svg('g',{mask:`url(#${id})`},layer);previous.forEach(el=>wrap.append(el));
  }
  return {blends,layerBlends,validateMasks,validateLayerMasks,checkLimits,checkLayerLimits,local,geometry,layerGeometry,content,layerMask,erase};
}));
