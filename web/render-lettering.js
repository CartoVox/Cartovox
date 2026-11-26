/* Caption settings and copied drawing paths shared by recipes and controls. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderLettering=api;}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  const curves=typeof module!=='undefined'&&module.exports?require('./render-curves.js'):globalThis.AtlasRenderCurves;
  const DEFAULT={text:'New caption',role:'caption',source:'',x:50,y:10,size:1,angle:0,curve:0,spacing:0,font:'layer',path:[],path_offset:50,path_shift:0,upright:true};
  const ROLES={
    caption:{label:'Title or note',description:'Free text placed anywhere on the map.',font:'layer',size:1,spacing:0,curve:0,path_shift:0},
    region:{label:'Realm or region',description:'Wide display lettering for a political or cultural area.',font:'display',size:1.45,spacing:.16,curve:-18,path_shift:0},
    terrain:{label:'Terrain feature',description:'Quiet italic lettering for ranges, forests, deserts and other landforms.',font:'italic',size:1.1,spacing:.08,curve:-12,path_shift:0},
    river:{label:'River',description:'Italic lettering kept upright and offset from a watercourse.',font:'italic',size:.78,spacing:.035,curve:0,path_shift:-.7},
    road:{label:'Road or sea lane',description:'Compact route lettering kept upright and clear of the line.',font:'serif',size:.72,spacing:.025,curve:0,path_shift:-.55},
  };
  const CONTEXTUAL=/[\u0590-\u08ff\u0900-\u0fff\u1780-\u17ff\u200d\ufb1d-\ufdff\ufe70-\ufeff\u{1e800}-\u{1efff}]/u;
  function number(value,low,high,label){
    if(!['number','string'].includes(typeof value)||String(value).trim()===''||!Number.isFinite(Number(value))||Number(value)<low||Number(value)>high)throw Error(t('Caption {field} must be between {low} and {high}.',{field:label,low,high}));
    return Number(value);
  }
  function validate(value){
    if(!Array.isArray(value)||value.length>50)throw Error(t('Use at most 50 page captions.'));
    return value.map(raw=>{
      if(!raw||typeof raw!=='object'||Array.isArray(raw)||Object.keys(raw).some(k=>!Object.hasOwn(DEFAULT,k)))throw Error(t('Invalid page caption option.'));
      const item={...DEFAULT,...raw};
      if(typeof item.text!=='string'||!item.text.trim()||[...item.text].length>160||/[\x00-\x1f]/.test(item.text))throw Error(t('Captions need 1–160 printable characters.'));item.text=item.text.trim();
      if(!Object.hasOwn(ROLES,item.role))throw Error(t('Unknown caption purpose.'));
      if(typeof item.source!=='string'||item.source.length>100||(item.source&&!/^[a-zA-Z0-9:_-]+$/.test(item.source)))throw Error(t('Invalid caption source.'));
      for(const [key,low,high]of [['x',0,100],['y',0,100],['size',.25,4],['angle',-180,180],['curve',-180,180],['spacing',0,1],['path_offset',0,100],['path_shift',-4,4]])item[key]=number(item[key],low,high,key);
      if(!['layer','serif','italic','display'].includes(item.font)&&!/^font:font_[0-9a-f]{16}$/.test(item.font||''))throw Error(t('Unknown caption typeface.'));
      if(typeof item.upright!=='boolean')throw Error(t('Caption upright must be true or false.'));
      if(!Array.isArray(item.path)||item.path.length>256||item.path.length===1)throw Error(t('Caption paths need 2–256 points, or an empty path.'));
      const points=[];
      for(const p of item.path){if(!Array.isArray(p)||p.length!==2)throw Error(t('Caption path points must be coordinate pairs.'));const pair=p.map(v=>number(v,-400,400,t('path coordinate')));if(!points.length||pair.some((v,i)=>v!==points.at(-1)[i]))points.push(pair);}
      if(item.path.length&&points.length<2)throw Error(t('Caption path must have distinct points.'));item.path=points;
      if(item.spacing&&CONTEXTUAL.test(item.text))throw Error(t('Contextual captions require zero letter spacing to preserve joining.'));
      return item;
    });
  }
  function preset(value){
    const item={...DEFAULT,...value};const role=ROLES[item.role]||ROLES.caption;
    return validate([{...item,font:role.font,size:role.size,spacing:CONTEXTUAL.test(item.text)?0:role.spacing,
      curve:item.path?.length?0:role.curve,path_shift:item.path?.length?role.path_shift:0,upright:true}])[0];
  }
  function copyPath(object,catalog,ringIndex=null){
    const compound=!!object?.rings?.length;
    if(compound&&(!Number.isInteger(ringIndex)||ringIndex<0||ringIndex>=object.rings.length))throw Error(t('A compound polygon cannot be flattened into a caption path. Select its Active ring to copy one boundary; its rings and holes stay unchanged.'));
    if(!object||!['path','polygon','line','ellipse'].includes(object.kind))throw Error(t('Choose a drawn path, polygon, line or ellipse.'));
    const rings=compound?curves.validateRings(object.rings,object.kind,object.points,object.handles||[]):null;
    if(compound)curves.validateRingHandles(object.ring_handles||[],rings);
    const closed=['polygon','ellipse'].includes(object.kind);
    const points=(compound?(object.ring_handles?.[ringIndex]?.length?curves.sample(curves.ringView(object,ringIndex),256):rings[ringIndex]):object.handles?.length?curves.sample(object):object.points?.length?object.points:catalog.object_symbols[object.kind].paths[0].points).map(p=>[...p]);
    if(closed&&points[0].some((v,i)=>v!==points.at(-1)[i]))points.push([...points[0]]);
    // Closing a boundary repeats its first anchor, so 256 anchors need 257 points.
    if(points.length>256)throw Error(t('A caption path holds 256 points; this closed boundary needs {count} with its closing point. Remove an anchor from it first.',{count:points.length}));
    const angle=object.angle*Math.PI/180,scale=object.size/2;
    const tx=Math.tan((object.shear_x||0)*Math.PI/180),ty=Math.tan((object.shear_y||0)*Math.PI/180);
    const transformed=points.map(([x,y])=>{x*=scale*object.aspect*(object.flip?-1:1);y*=scale;if(tx||ty)[x,y]=[(1+tx*ty)*x+tx*y,ty*x+y];return [x*Math.cos(angle)-y*Math.sin(angle),x*Math.sin(angle)+y*Math.cos(angle)];});
    return validate([{text:'Path caption',x:object.x,y:object.y,path:transformed}])[0].path;
  }
  /* Where a caption goes to sit with a piece of artwork. `frame` is the
     artwork's frame in sheet percentages (left/right/cx across, top/bottom/cy
     down). Above and below leave a gap of about one line of the caption's own
     size. A caption is centred on its x, so left and right need its measured
     width (`extent`, from the render plan: {width, em} in sheet percent); they
     leave half a letter between text and artwork, and refuse rather than push
     the caption off the sheet or over the artwork. */
  const ALIGNMENTS={center:'Centred on it',above:'Above it',below:'Below it',left:'Left of it',right:'Right of it'};
  const SIDEWAYS=new Set(['left','right']);
  function alignTo(frame,placement,size=1,extent=null){
    if(!frame||!Object.hasOwn(ALIGNMENTS,placement))throw Error(t('Choose artwork and where the caption sits.'));
    const gap=3*Math.max(.25,Math.min(4,Number(size)||1)),round=v=>Math.round(v*100)/100,clamp=v=>round(Math.max(0,Math.min(100,v)));
    if(SIDEWAYS.has(placement)){
      const width=Number(extent?.width),em=Number(extent?.em)||0;
      if(!(width>0))throw Error(t('The caption has not been measured yet.'));
      const half=width/2,x=placement==='left'?frame.left-em/2-half:frame.right+em/2+half;
      if(x-half<0||x+half>100)throw Error(placement==='left'?t('There is no room on the sheet left of it for this caption.'):t('There is no room on the sheet right of it for this caption.'));
      return {x:round(x),y:clamp(frame.cy)};
    }
    const y=placement==='center'?frame.cy:placement==='above'?frame.top-gap:frame.bottom+gap;
    return {x:clamp(frame.cx),y:clamp(y)};
  }
  /* The plan's measurement of this caption, if it was made of the caption as
     it is now (an edit since has not been measured yet); null otherwise. */
  function measured(caption,extent){
    if(!caption||!extent)return null;
    const value={...DEFAULT,...caption};
    if(value.path.length||value.angle||value.curve)return null;
    return ['text','size','font','spacing'].every(key=>extent[key]===value[key])?extent:null;
  }
  return {DEFAULT,ROLES,CONTEXTUAL,ALIGNMENTS,SIDEWAYS,validate,preset,copyPath,alignTo,measured};
}));
