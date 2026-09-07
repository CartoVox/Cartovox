/* Caption settings and copied drawing paths shared by recipes and controls. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderLettering=api;}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  const curves=typeof module!=='undefined'&&module.exports?require('./render-curves.js'):globalThis.AtlasRenderCurves;
  const DEFAULT={text:'New caption',x:50,y:10,size:1,angle:0,curve:0,spacing:0,font:'layer',path:[],path_offset:50};
  function number(value,low,high,label){
    if(!['number','string'].includes(typeof value)||String(value).trim()===''||!Number.isFinite(Number(value))||Number(value)<low||Number(value)>high)throw Error(`Caption ${label} must be between ${low} and ${high}.`);
    return Number(value);
  }
  function validate(value){
    if(!Array.isArray(value)||value.length>50)throw Error('Use at most 50 page captions.');
    return value.map(raw=>{
      if(!raw||typeof raw!=='object'||Array.isArray(raw)||Object.keys(raw).some(k=>!Object.hasOwn(DEFAULT,k)))throw Error('Invalid page caption option.');
      const item={...DEFAULT,...raw};
      if(typeof item.text!=='string'||!item.text.trim()||[...item.text].length>160||/[\x00-\x1f]/.test(item.text))throw Error('Captions need 1–160 printable characters.');item.text=item.text.trim();
      for(const [key,low,high]of [['x',0,100],['y',0,100],['size',.25,4],['angle',-180,180],['curve',-180,180],['spacing',0,1],['path_offset',0,100]])item[key]=number(item[key],low,high,key);
      if(!['layer','serif','italic','display'].includes(item.font))throw Error('Unknown caption typeface.');
      if(!Array.isArray(item.path)||item.path.length>256||item.path.length===1)throw Error('Caption paths need 2–256 points, or an empty path.');
      const points=[];
      for(const p of item.path){if(!Array.isArray(p)||p.length!==2)throw Error('Caption path points must be coordinate pairs.');const pair=p.map(v=>number(v,-400,400,'path coordinate'));if(!points.length||pair.some((v,i)=>v!==points.at(-1)[i]))points.push(pair);}
      if(item.path.length&&points.length<2)throw Error('Caption path must have distinct points.');item.path=points;
      if((item.angle||item.curve||item.spacing||item.path.length)&&/[\u0590-\u08ff\u0900-\u0fff\u1780-\u17ff\u200d\ufb1d-\ufdff\ufe70-\ufeff\u{1e800}-\u{1efff}]/u.test(item.text))throw Error('This script needs straight, unrotated captions with zero letter spacing; contextual shaping on curves is not supported.');
      return item;
    });
  }
  function copyPath(object,catalog){
    if(!object||!['path','polygon','line','ellipse'].includes(object.kind))throw Error('Choose a drawn path, polygon, line or ellipse.');
    const closed=['polygon','ellipse'].includes(object.kind);
    const points=(object.handles?.length?curves.sample(object):object.points?.length?object.points:catalog.object_symbols[object.kind].paths[0].points).map(p=>[...p]);
    if(closed&&points[0].some((v,i)=>v!==points.at(-1)[i]))points.push([...points[0]]);
    const angle=object.angle*Math.PI/180,scale=object.size/2;
    const transformed=points.map(([x,y])=>{x*=scale*object.aspect*(object.flip?-1:1);y*=scale;return [x*Math.cos(angle)-y*Math.sin(angle),x*Math.sin(angle)+y*Math.cos(angle)];});
    return validate([{text:'Path caption',x:object.x,y:object.y,path:transformed}])[0].path;
  }
  return {DEFAULT,validate,copyPath};
}));
