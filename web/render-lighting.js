/* Portable scene lighting shared by recipe validation and the canvas preview. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderLighting=api;}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  const defaults={enabled:false,darkness:.45,shade:'#172033',lights:[]};
  const lightDefaults={id:'',name:'Light',x:50,y:50,radius:14,intensity:.8,softness:.7,color:'#ffd58a'};
  const maxLights=32;
  function number(value,lo,hi){if(value===null||typeof value==='boolean'||!['number','string'].includes(typeof value)||String(value).trim()===''||!Number.isFinite(Number(value))||Number(value)<lo||Number(value)>hi)throw Error(t('Invalid light source value.'));return Number(value);}
  function color(value){if(typeof value!=='string'||!/^#[0-9a-f]{6}$/i.test(value))throw Error(t('Lighting colours need six hex digits.'));return value.toLowerCase();}
  function validate(value){
    if(value==null)value={};
    if(typeof value!=='object'||Array.isArray(value)||Object.keys(value).some(key=>!Object.hasOwn(defaults,key)))throw Error(t('Invalid lighting settings.'));
    const result={...defaults,...value};
    if(typeof result.enabled!=='boolean')throw Error(t('Lighting enabled must be true or false.'));
    result.darkness=number(result.darkness,0,.95);result.shade=color(result.shade);
    if(!Array.isArray(result.lights)||result.lights.length>maxLights)throw Error(t('Use at most 32 light sources.'));
    const ids=new Set();
    result.lights=result.lights.map(raw=>{
      if(!raw||typeof raw!=='object'||Array.isArray(raw)||!Object.hasOwn(raw,'id')||Object.keys(raw).some(key=>!Object.hasOwn(lightDefaults,key)))throw Error(t('Invalid light source.'));
      const item={...lightDefaults,...raw};
      if(typeof item.id!=='string'||!/^[a-zA-Z0-9_-]{1,80}$/.test(item.id)||ids.has(item.id))throw Error(t('Invalid or duplicate light source ID.'));
      if(typeof item.name!=='string'||!item.name.trim()||item.name.length>80||[...item.name].some(char=>char.charCodeAt(0)<32))throw Error(t('Light sources need a printable name.'));
      for(const [key,lo,hi]of[['x',0,100],['y',0,100],['radius',.5,100],['intensity',0,1],['softness',0,1]])item[key]=number(item[key],lo,hi);
      item.name=item.name.trim();item.color=color(item.color);ids.add(item.id);return item;
    });
    return result;
  }
  /* `reach(x, y, radius)` answers the polygon a light at that point falls
     on, its walls' shadows cut away (render-sight.js lit), or null for its
     whole circle. */
  function render(svg,defs,parent,value,height=500,{reach=null}={}){
    const spec=validate(value);if(!spec.enabled)return null;
    const clips=spec.lights.map((item,index)=>{
      const polygon=reach?.(item.x*10,item.y*height/100,item.radius*10);
      if(!polygon||polygon.length<3)return null;
      const clip=svg('clipPath',{id:`preview-lighting-reach-${index}`,clipPathUnits:'userSpaceOnUse'},defs);
      svg('polygon',{points:polygon.map(([x,y])=>`${x.toFixed(2)},${y.toFixed(2)}`).join(' ')},clip);
      return `url(#preview-lighting-reach-${index})`;
    });
    const clipped=(attrs,index)=>clips[index]?{...attrs,'clip-path':clips[index]}:attrs;
    const group=svg('g',{'data-scene-lighting':'','data-light-count':spec.lights.length,'pointer-events':'none'},parent);
    const mask=svg('mask',{id:'preview-lighting-darkness-mask',maskUnits:'userSpaceOnUse'},defs);
    svg('rect',{width:1000,height,fill:'white'},mask);
    spec.lights.forEach((item,index)=>{
      const gradient=svg('radialGradient',{id:`preview-lighting-hole-${index}`},defs),inner=Math.max(0,1-item.softness);
      svg('stop',{offset:0,'stop-color':'black','stop-opacity':1},gradient);if(inner)svg('stop',{offset:inner,'stop-color':'black','stop-opacity':1},gradient);svg('stop',{offset:1,'stop-color':'black','stop-opacity':0},gradient);
      svg('circle',clipped({cx:item.x*10,cy:item.y*height/100,r:item.radius*10,fill:`url(#preview-lighting-hole-${index})`,opacity:item.intensity},index),mask);
    });
    svg('rect',{width:1000,height,fill:spec.shade,opacity:spec.darkness,mask:'url(#preview-lighting-darkness-mask)'},group);
    spec.lights.forEach((item,index)=>{
      const gradient=svg('radialGradient',{id:`preview-lighting-glow-${index}`},defs);
      const glow=Math.min(.32,item.intensity*.24);svg('stop',{offset:0,'stop-color':item.color,'stop-opacity':glow},gradient);if(item.softness<1)svg('stop',{offset:1-item.softness,'stop-color':item.color,'stop-opacity':glow},gradient);svg('stop',{offset:1,'stop-color':item.color,'stop-opacity':0},gradient);
      svg('circle',clipped({cx:item.x*10,cy:item.y*height/100,r:item.radius*10,fill:`url(#preview-lighting-glow-${index})`},index),group);
    });
    return group;
  }
  function handles(svg,parent,value,active,height=500){
    const spec=validate(value);if(!spec.enabled)return;
    for(const item of spec.lights){const selected=item.id===active;const group=svg('g',{'data-light-id':item.id,tabindex:0,role:'button','aria-label':t('Select light {name}',{name:item.name}),style:'cursor:move'},parent);
      svg('circle',{cx:item.x*10,cy:item.y*height/100,r:item.radius*10,fill:'transparent',stroke:selected?'#ffd166':'#fff','stroke-width':selected?3:1.5,'stroke-dasharray':'8 6','pointer-events':'stroke'},group);
      svg('circle',{cx:item.x*10,cy:item.y*height/100,r:selected?7:5,fill:item.color,stroke:'#1b2028','stroke-width':2,'pointer-events':'all'},group);
    }
  }
  return{defaults,lightDefaults,maxLights,validate,render,handles};
}));
