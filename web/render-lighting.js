/* Portable scene lighting shared by recipe validation and the canvas preview. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderLighting=api;}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  const defaults={enabled:false,darkness:.45,shade:'#172033',lights:[]};
  const lightDefaults={id:'',name:'Light',x:50,y:50,radius:14,intensity:.8,softness:.7,color:'#ffd58a'};
  const maxLights=256;
  function number(value,lo,hi){if(value===null||typeof value==='boolean'||!['number','string'].includes(typeof value)||String(value).trim()===''||!Number.isFinite(Number(value))||Number(value)<lo||Number(value)>hi)throw Error(t('Invalid light source value.'));return Number(value);}
  function color(value){if(typeof value!=='string'||!/^#[0-9a-f]{6}$/i.test(value))throw Error(t('Lighting colours need six hex digits.'));return value.toLowerCase();}
  function validate(value){
    if(value==null)value={};
    if(typeof value!=='object'||Array.isArray(value)||Object.keys(value).some(key=>!Object.hasOwn(defaults,key)))throw Error(t('Invalid lighting settings.'));
    const result={...defaults,...value};
    if(typeof result.enabled!=='boolean')throw Error(t('Lighting enabled must be true or false.'));
    result.darkness=number(result.darkness,0,.95);result.shade=color(result.shade);
    if(!Array.isArray(result.lights)||result.lights.length>maxLights)throw Error(t('Use at most {count} light sources.', {count:maxLights}));
    const ids=new Set();
    result.lights=result.lights.map(raw=>{
      if(!raw||typeof raw!=='object'||Array.isArray(raw)||!Object.hasOwn(raw,'id')||Object.keys(raw).some(key=>!Object.hasOwn(lightDefaults,key)&&key!=='kelvin'&&key!=='flicker'))throw Error(t('Invalid light source.'));
      const item={...lightDefaults,...raw};
      if(typeof item.id!=='string'||!/^[a-zA-Z0-9_-]{1,80}$/.test(item.id)||ids.has(item.id))throw Error(t('Invalid or duplicate light source ID.'));
      if(typeof item.name!=='string'||!item.name.trim()||item.name.length>80||[...item.name].some(char=>char.charCodeAt(0)<32))throw Error(t('Light sources need a printable name.'));
      for(const [key,lo,hi]of[['x',0,100],['y',0,100],['radius',.5,100],['intensity',0,1],['softness',0,1]])item[key]=number(item[key],lo,hi);
      if('kelvin' in item)item.kelvin=number(item.kelvin,1000,40000);
      if('flicker' in item)item.flicker=number(item.flicker,0,1);
      item.name=item.name.trim();item.color=color(item.color);ids.add(item.id);return item;
    });
    return result;
  }
  // Same sRGB table and interpolation as world/map_lighting.py.
  const tints=[[1000,255,68,0],[1800,255,127,26],[2700,255,169,87],[4000,255,206,157],
    [6500,255,255,255],[10000,202,218,255],[40000,151,184,255]];
  function lightColor(item){
    const k=item.kelvin;
    if(!k)return item.color;
    for(let i=1;i<tints.length;i++){
      const a=tints[i-1],b=tints[i];
      if(k<=b[0]){
        const t=(k-a[0])/(b[0]-a[0]);
        return '#'+[1,2,3].map(j=>Math.round(a[j]+(b[j]-a[j])*t).toString(16).padStart(2,'0')).join('');
      }
    }
    return item.color;
  }
  // The current catalogue's one emitter, also available before the kit
  // picker has been mounted. The parity test pins it to the kit record.
  const brazier={bright_ft:10,dim_ft:25,color:'#ffb86b',kelvin:2200,flicker:.3};
  function shown(item,appearance){
    const layer=appearance.object_layers?.find(l=>l.id===(item.layer||'base'));
    const groups=item.group_path?.length?item.group_path:[item.group];
    return item.visible&&layer?.visible!==false&&(layer?.level||0)===(appearance.scene?.level||0)
      &&!groups.some(id=>appearance.object_groups?.[id]?.visible===false);
  }
  function emitters(spec,appearance){
    if(!spec.enabled||!appearance?.objects?.length)return spec;
    const {columns=40,unit='ft',cell_size=5}=appearance.scene||{};
    const metres=globalThis.AtlasRenderSight?.UNIT_METRES||{m:1,ft:.3048,mi:1609.344,km:1000,squares:1.524};
    const feet=columns*cell_size*metres[unit]/.3048,lights=spec.lights.slice();
    for(const item of appearance.objects){
      if(lights.length>=maxLights)break;
      const source=globalThis.CartoVoxKit?.prop(item.kind)?.light||(item.kind==='brazier'?brazier:null);
      if(!source?.dim_ft||!shown(item,appearance))continue;
      const {id,x,y}=item;
      if(spec.lights.some(l=>Math.abs(l.x-x)<100/columns&&Math.abs(l.y-y)<100/columns))continue;
      const {color,kelvin,flicker,dim_ft,bright_ft}=source;
      lights.push({...lightDefaults,id,x,y,radius:Math.min(100,100*dim_ft/feet),
        softness:1-bright_ft/dim_ft,color,kelvin,flicker});
    }
    return {...spec,lights};
  }

  // The central ray fan is a hard outer bound. Average it with four
  // displaced fans for the penumbra, never shining through a closed wall.
  function coverage(item,reach,height){
    const x=item.x*10,y=item.y*height/100,r=item.radius*10,spread=r*.045*item.softness;
    const polygon=reach?.(x,y,r),samples=[];
    if(polygon?.length>=3&&spread){
      for(const [dx,dy] of [[-.93,-.31],[.28,-.87],[.85,.39],[-.34,.98]])
        samples.push(reach(x+spread*dx,y+spread*dy,r+spread*1.1));
    }
    return {polygon,samples};
  }
  function render(svg,defs,parent,value,height=500,{reach=null,windows=[],appearance=null}={}){
    const authored=validate(value);
    if(!authored.enabled)return null;
    appearance??=globalThis.CartoVoxSceneStudio?.payload?.()?.appearance;
    const spec=emitters(authored,appearance);
    const sight=globalThis.AtlasRenderSight;
    if(!authored.lights.length&&spec.lights.length&&sight){
      const walls=sight.blockers(appearance.objects,{height,unit:appearance.scene?.unit,hidden:o=>!shown(o,appearance)});
      reach=(x,y,r)=>sight.lit(x,y,r,walls,1000,height);
    }
    const sheet={width:1000,height},points=ring=>ring.map(([x,y])=>x.toFixed(2)+','+y.toFixed(2)).join(' ');
    const clips=spec.lights.map((item,index)=>{
      const {polygon,samples}=coverage(item,reach,height);
      if(!polygon||polygon.length<3)return {};
      const id='preview-lighting-reach-'+index;
      const clip=svg('clipPath',{id,clipPathUnits:'userSpaceOnUse'},defs);
      svg('polygon',{points:points(polygon)},clip);
      const attrs={'clip-path':'url(#'+id+')'};
      if(samples.length){
        const softId='preview-lighting-penumbra-'+index;
        const soft=svg('mask',{id:softId,maskUnits:'userSpaceOnUse'},defs);
        svg('rect',{...sheet,fill:'white'},soft);
        samples.forEach((sample,k)=>{
          const layer=svg('g',{opacity:1/(k+2)},soft);
          if(!sample||sample.length<3)svg('rect',{...sheet,fill:'white'},layer);
          else{
            svg('rect',{...sheet,fill:'black'},layer);
            svg('polygon',{points:points(sample),fill:'white'},layer);
          }
        });
        attrs.mask='url(#'+softId+')';
      }
      return attrs;
    });
    const group=svg('g',{'data-scene-lighting':'','data-light-count':spec.lights.length,'pointer-events':'none'},parent);
    const mask=svg('mask',{id:'preview-lighting-darkness-mask',maskUnits:'userSpaceOnUse'},defs);
    svg('rect',{...sheet,fill:'white'},mask);
    function disc(item,index,role,colour,peak,target){
      const id='preview-lighting-'+role+'-'+index;
      const gradient=svg('radialGradient',{id},defs);
      for(let step=0;step<=8;step++){
        const t=step/8;
        svg('stop',{offset:1-item.softness*(1-t),'stop-color':colour,'stop-opacity':peak*(1-t*t*(3-2*t))},gradient);
      }
      const circle=svg('circle',{cx:item.x*10,cy:item.y*height/100,r:item.radius*10,
        fill:'url(#'+id+')',opacity:item.intensity,...clips[index]},target);
      if(item.flicker&&!globalThis.matchMedia?.('(prefers-reduced-motion: reduce)').matches){
        const values=[0,.34,.16,.77,.05,.46,.81,.29,0].map(k=>item.intensity*(1-k*item.flicker));
        svg('animate',{attributeName:'opacity',values:values.join(';'),dur:(1.7+index%7*.11)+'s',repeatCount:'indefinite'},circle);
      }
    }
    spec.lights.forEach((item,index)=>disc(item,index,'hole','black',1,mask));
    svg('rect',{...sheet,fill:spec.shade,opacity:spec.darkness,mask:'url(#preview-lighting-darkness-mask)'},group);
    spec.lights.forEach((item,index)=>disc(item,index,'glow',lightColor(item),.24,group));
    /* Lit windows sit above the ambient darkness: a small warm halo and a
       brighter pane, so a night street reads as inhabited rather than dim. */
    windows.forEach((item,index)=>{
      const gradient=svg('radialGradient',{id:`preview-window-glow-${index}`},defs);
      svg('stop',{offset:0,'stop-color':item.color||'#ffd48a','stop-opacity':.7},gradient);
      svg('stop',{offset:.45,'stop-color':item.color||'#ffd48a','stop-opacity':.3},gradient);
      svg('stop',{offset:1,'stop-color':item.color||'#ffd48a','stop-opacity':0},gradient);
      const x=item.x*10,y=item.y*height/100;
      svg('circle',{'data-window-glow':'',cx:x,cy:y,r:Math.max(14,item.size*10)*1.7,fill:`url(#preview-window-glow-${index})`,'pointer-events':'none'},group);
      svg('circle',{'data-window-pane':'',cx:x,cy:y,r:Math.max(3,item.size*2.4),fill:'#ffe6b0',opacity:.92,'pointer-events':'none'},group);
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
  return{defaults,lightDefaults,maxLights,validate,render,handles,coverage,lightColor,emitters};
}));
