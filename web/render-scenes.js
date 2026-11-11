/* Original encounter layouts. Scene units never alter a world's coordinates. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderScenes=api;}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  const canvases={wide:[2,1],landscape:[3,2],square:[1,1],portrait:[2,3],tall:[1,2]};
  /* A named canvas, or any whole-number W:H between 1:2 and 2:1 (mirrors
     world/map_scene.py ratio). */
  function ratio(canvas){
    if(typeof canvas==='string'&&Object.hasOwn(canvases,canvas))return canvases[canvas];
    const match=typeof canvas==='string'&&/^([1-9][0-9]?):([1-9][0-9]?)$/.exec(canvas);
    if(!match)throw Error('Invalid scene canvas proportions.');
    const x=Number(match[1]),y=Number(match[2]);
    if(x/y<.5||x/y>2)throw Error('Scene canvas proportions must lie between 1:2 and 2:1.');
    return [x,y];
  }
  function aspect(spec){const [x,y]=ratio(spec.canvas||'wide');return x/y;}
  function validate(value,defaults){
    if(!value||typeof value!=='object'||Array.isArray(value)||Object.keys(value).some(k=>!Object.hasOwn(defaults,k)))throw Error('Invalid scene settings.');
    const item={...defaults,...value};
    if(!Object.hasOwn(item,'canvas'))item.canvas='wide';
    if(typeof item.canvas==='string')item.canvas=item.canvas.trim();
    ratio(item.canvas);
    if(!Object.hasOwn(item,'space'))item.space='auto';
    if(!['auto','local'].includes(item.space))throw Error('Invalid scene coordinate space.');
    for(const key of ['background','color']){if(typeof item[key]!=='string'||!/^#[a-f0-9]{6}$/i.test(item[key]))throw Error('Invalid scene color.');item[key]=item[key].toLowerCase();}
    if(!['none','square','hex'].includes(item.grid)||!['ft','m','mi','km','squares'].includes(item.unit))throw Error('Invalid scene grid or unit.');
    for(const [key,lo,hi]of [['columns',2,100],['opacity',0,1],['cell_size',1,1000]]){const v=item[key];if(!['string','number'].includes(typeof v)||String(v).trim()===''||!Number.isFinite(Number(v))||Number(v)<lo||Number(v)>hi)throw Error(`Invalid scene ${key}.`);item[key]=Number(v);}
    if(!Number.isInteger(item.columns))throw Error('Scene columns must be a whole number.');
    // The floor shown (world/map_scene.py level; layers carry theirs).
    if(!Object.hasOwn(item,'level'))item.level=0;
    if(!['string','number'].includes(typeof item.level)||String(item.level).trim()===''||!Number.isInteger(Number(item.level))||Number(item.level)<-5||Number(item.level)>10)throw Error('Invalid scene floor.');
    item.level=Number(item.level);
    return item;
  }
  function scaleLabel(spec){
    const count=Number(spec.cell_size);
    if(spec.unit==='squares')return `1 cell = ${count} game square${count===1?'':'s'}`;
    return `${count} ${spec.unit} per cell`;
  }
  const templates={blank:'Scene paper',hall:'Keep interior',camp:'Woodland encounter',village:'Village square'};
  /* The layouts are drawn on a wide 2:1 sheet (1000 x 500 units). On other
     proportions the drawing keeps its own shape: it is scaled to fill as
     much of the canvas as it can and, on an upright canvas, turned a quarter
     so the long side runs down it. Sizes are fractions of the sheet's width,
     so they scale with the drawing; line shapes ride on their object. */
  function fit(objects,aspect=2){
    const height=1000/aspect,flat=Math.min(1,height/500),turned=Math.min(2,height/1000);
    const turn=turned>flat,scale=turn?turned:flat;
    return objects.map(item=>{
      let dx=item.x*10-500,dy=item.y*5-250;
      if(turn)[dx,dy]=[-dy,dx];
      const angle=turn?((Number(item.angle)||0)+90+180)%360-180:Number(item.angle)||0;
      return {...item,x:Math.round((500+dx*scale)/10*100)/100,y:Math.round((height/2+dy*scale)/height*10000)/100,
        size:Math.min(100,Math.round(item.size*scale*100)/100),angle};
    });
  }
  function layout(id,defaults,aspect=2){
    if(!Object.hasOwn(templates,id))throw Error('Unknown scene layout.');
    const objects=[];
    function add(kind,x,y,size,other={}){objects.push({...JSON.parse(JSON.stringify(defaults)),id:crypto.randomUUID(),kind,name:kind[0].toUpperCase()+kind.slice(1),x,y,size,...other});}
    if(id==='hall'){
      // The floor lies flat; the walls stand ten units tall and block sight
      // (render-sight.js, and the tabletop export), with a door in the
      // dividing wall's gap.
      add('rectangle',50,50,36,{aspect:2,fill:'#c0b5a0',stroke:'#c0b5a0',width:1,name:'Keep floor'});
      add('rectangle',50,50,36,{aspect:2,fill:'none',width:12,height:10,name:'Outer walls'});
      add('line',50,30.5,16.5,{angle:90,width:10,height:10,name:'Dividing wall, north'});
      add('line',50,70.5,15.5,{angle:90,width:10,height:10,name:'Dividing wall, south'});
      add('door',51.78,51,4,{angle:90,fill:'#966744',stroke:'#493d30',width:3,name:'Interior door'});
      add('rectangle',30,45,10,{aspect:1.8,fill:'#a38458',name:'Long table'});
      for(const y of [28,68])for(const x of [62,72])add('rectangle',x,y,6,{aspect:.6,fill:'#ded8c9',name:'Bed'});
      for(const y of [25,75])add('ellipse',20,y,3,{fill:'#88816e',name:'Pillar',shadow:.5});
    }else if(id==='camp'){
      for(const [x,y,size]of [[15,20,12],[25,74,10],[38,14,8],[80,20,14],[88,70,10],[66,80,9]])add('tree',x,y,size,{fill:'#809764',shadow:.35,name:'Woodland tree'});
      for(const [x,y]of [[42,38],[57,35],[48,65]])add('camp',x,y,9,{fill:'#d0b483',shadow:.25});
      add('ellipse',51,50,3,{fill:'#e2944d',stroke:'#8d5535',name:'Campfire'});
      add('path',50,50,65,{points:[[-1,.1],[-.5,.5],[.1,.1],[.55,.2],[1,-.1]],width:18,stroke:'#ae9c77',fill:'none',name:'Winding trail'});
      objects.unshift(objects.pop());
    }else if(id==='village'){
      add('rectangle',50,50,18,{aspect:1.6,fill:'#cbbfaa',name:'Village square'});
      for(const [x,y]of [[25,26],[45,24],[69,24],[22,74],[46,78],[76,70]])add('house',x,y,9,{fill:'#c5a776',shadow:.4});
      add('ellipse',50,50,4,{fill:'#81aab0',width:4,name:'Town well'});
    }
    return fit(objects,aspect);
  }
  /* A battle map read from the scene's linked world place
     (world/battle_ground.py, GET /api/scenes/<id>/ground): the server lays
     the objects out; each takes the editor's defaults under its own fields. */
  function fromGround(ground,defaults,aspect=2){
    if(!ground||!Array.isArray(ground.objects))throw Error('The linked place could not be read.');
    // A road or ridge laid down the whole sheet still reaches both edges of
    // an upright canvas: its line is stretched along its own length.
    const height=1000/aspect;
    return ground.objects.map(item=>{
      const along=item.kind==='path'&&item.size>=100&&Math.abs(Math.abs(Number(item.angle)||0)-90)<1e-6;
      return {...JSON.parse(JSON.stringify(defaults)),id:crypto.randomUUID(),
        name:item.kind[0].toUpperCase()+item.kind.slice(1).replaceAll('_',' '),...item,
        ...(along&&height>1000?{aspect:Math.min(4,height/1000)}:{})};
    });
  }
  return {validate,templates,layout,fit,fromGround,scaleLabel,aspect,ratio,named:Object.keys(canvases)};
}));
