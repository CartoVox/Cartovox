/* Original encounter layouts. Scene units never alter a world's coordinates. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderScenes=api;}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  const canvases={wide:[2,1],landscape:[3,2],square:[1,1],portrait:[2,3],tall:[1,2]};
  /* A named canvas, or any whole-number W:H between 1:2 and 2:1 (mirrors
     world/map_scene.py ratio). */
  function ratio(canvas){
    if(typeof canvas==='string'&&Object.hasOwn(canvases,canvas))return canvases[canvas];
    const match=typeof canvas==='string'&&/^([1-9][0-9]?):([1-9][0-9]?)$/.exec(canvas);
    if(!match)throw Error(t('Invalid scene canvas proportions.'));
    const x=Number(match[1]),y=Number(match[2]);
    if(x/y<.5||x/y>2)throw Error(t('Scene canvas proportions must lie between 1:2 and 2:1.'));
    return [x,y];
  }
  function aspect(spec){const [x,y]=ratio(spec.canvas||'wide');return x/y;}
  function validate(value,defaults){
    if(!value||typeof value!=='object'||Array.isArray(value)||Object.keys(value).some(k=>!Object.hasOwn(defaults,k)))throw Error(t('Invalid scene settings.'));
    const item={...defaults,...value};
    if(!Object.hasOwn(item,'canvas'))item.canvas='wide';
    if(typeof item.canvas==='string')item.canvas=item.canvas.trim();
    ratio(item.canvas);
    if(!Object.hasOwn(item,'space'))item.space='auto';
    if(!['auto','local'].includes(item.space))throw Error(t('Invalid scene coordinate space.'));
    for(const key of ['background','color']){if(typeof item[key]!=='string'||!/^#[a-f0-9]{6}$/i.test(item[key]))throw Error(t('Invalid scene colour.'));item[key]=item[key].toLowerCase();}
    if(!['none','square','hex'].includes(item.grid)||!['ft','m','mi','km','squares'].includes(item.unit))throw Error(t('Invalid scene grid or unit.'));
    for(const [key,lo,hi]of [['columns',2,100],['opacity',0,1],['cell_size',1,1000]]){const v=item[key];if(!['string','number'].includes(typeof v)||String(v).trim()===''||!Number.isFinite(Number(v))||Number(v)<lo||Number(v)>hi)throw Error({columns:t('Invalid scene columns.'),opacity:t('Invalid scene opacity.'),cell_size:t('Invalid scene cell_size.')}[key]);item[key]=Number(v);}
    if(!Number.isInteger(item.columns))throw Error(t('Scene columns must be a whole number.'));
    // The floor shown (world/map_scene.py level; layers carry theirs).
    if(!Object.hasOwn(item,'level'))item.level=0;
    if(!['string','number'].includes(typeof item.level)||String(item.level).trim()===''||!Number.isInteger(Number(item.level))||Number(item.level)<-5||Number(item.level)>10)throw Error(t('Invalid scene floor.'));
    item.level=Number(item.level);
    return item;
  }
  function scaleLabel(spec){
    const count=Number(spec.cell_size);
    if(spec.unit==='squares')return `1 cell = ${count} game square${count===1?'':'s'}`;
    return `${count} ${spec.unit} per cell`;
  }
  const templates={blank:'Scene paper',hall:'Keep interior',camp:'Woodland encounter',village:'Village square',
 tavern:'Tavern street',market:'Market',gate:'Castle',harbour:'Harbour',battlefield:'Battlefield'};
  /* The layouts are drawn on a wide 2:1 sheet (1000 x 500 units). On other
     proportions the drawing keeps its own shape: it is scaled to fill as
     much of the canvas as it can and, on an upright canvas, turned a quarter
     so the long side runs down it. Sizes are fractions of the sheet's width,
     so they scale with the drawing; line shapes ride on their object. */
  function fit(objects,aspect=2,drawn=2){
    // `drawn` is the proportion the layout was drawn at: 2 (the wide
    // sheet) or 1 (a square one).
    const height=1000/aspect,tall=1000/drawn;
    const flat=Math.min(1,height/tall),turned=Math.min(1000/tall,height/1000);
    const turn=turned>flat,scale=turn?turned:flat;
    return objects.map(item=>{
      let dx=item.x*10-500,dy=(item.y-50)*tall/100;
      if(turn)[dx,dy]=[-dy,dx];
      const angle=turn?((Number(item.angle)||0)+90+180)%360-180:Number(item.angle)||0;
      return {...item,x:Math.round((500+dx*scale)/10*100)/100,y:Math.round((height/2+dy*scale)/height*10000)/100,
        size:Math.min(100,Math.round(item.size*scale*100)/100),angle};
    });
  }
  function layout(id,defaults,aspect=2){
    if(!Object.hasOwn(templates,id))throw Error(t('Unknown scene layout.'));
    const objects=[];
    function add(kind,x,y,size,other={}){objects.push({...JSON.parse(JSON.stringify(defaults)),id:crypto.randomUUID(),kind,name:kind[0].toUpperCase()+kind.slice(1),x,y,size,...other});}
    const tile=(kind,size=4)=>globalThis.AtlasSceneTextures?.tile?.(kind,40)??size;
    const surface=(kind,x,y,size,aspect,color,angle=0,name='Ground')=>
      add('polygon',x,y,size,{aspect,angle,points:[[-1,-1],[1,-1],[1,1],[-1,1]],fill:color,stroke:'#5a503f',width:.8,
        texture:kind?`scene-texture-${kind}`:'',texture_tile:kind?tile(kind):0,name});
    // The ground under the whole sheet is locked: a drag across the scene
    // moves what stands on it, never the ground (unlock it to edit it).
    const ground=(kind,color,name='Ground')=>{surface(kind,50,50,100,2,color,0,name);objects.at(-1).locked=true;};
    const road=(kind,color,x=50,y=50,size=90,aspect=.26,angle=90,name='Road')=>
      surface(kind,x,y,size,aspect,color,angle,name);
    /* A thin walk of a material, for a quay or a road whose depth should read
       as a strip rather than a slab. */
    const band=(kind,color,x,y,size,depth,name='Quay')=>
      add('polygon',x,y,size,{points:[[-1,-depth],[1,-depth],[1,depth],[-1,depth]],fill:color,stroke:'#5a503f',width:.6,
        texture:kind?`scene-texture-${kind}`:'',texture_tile:kind?tile(kind):0,name});

    /* Houses take the city builder's plan forms, not a rectangle stamp: an L
       or T wing, a U with its yard open, or a courtyard with a hole. Each wing
       is a pitched roof with a ridge along its long axis, hip ends, and a sun
       side and a shade side; walls show at the eaves and a door faces out. */
    const roofMaterials={
      tile:{light:'#d18a61',dark:'#7f402a'}, clay:{light:'#d29169',dark:'#964f32'},
      thatch:{light:'#e2c47d',dark:'#96753e'}, slate:{light:'#c0c7ce',dark:'#505a66'},
      shingle:{light:'#b6926b',dark:'#6e4f33'}, lead:{light:'#c0cad4',dark:'#6d7a86'},
      copper:{light:'#a3d4c0',dark:'#4f8574'}, plaster:{light:'#f0e3c8',dark:'#b69b75'},
    };
    const houseWings={
      rect:[[0,0,.82,.56]],
      long:[[0,0,.94,.36]],
      L:[[.08,.05,.82,.36],[-.5,.5,.28,.44]],
      T:[[0,-.12,.9,.34],[0,.43,.34,.48]],
      U:[[0,-.18,.84,.32],[-.5,.47,.24,.46],[.5,.47,.24,.46]],
      courtyard:[[0,-.58,.62,.26],[0,.58,.62,.26],[-.58,0,.26,.54],[.58,0,.26,.54]],
    };
    const house=(form,x,y,size,angle=0,material='tile',label=null)=>{
      const wings=houseWings[form]||houseWings.rect;
      const tones=roofMaterials[material]||roofMaterials.tile;
      const a=Number(angle)*Math.PI/180, topLit=Math.cos(a)>=0;
      const turn=(lx,ly)=>[x+lx*Math.cos(a)-ly*Math.sin(a),y+lx*Math.sin(a)+ly*Math.cos(a)];
      const line=(lx1,ly1,lx2,ly2,width=.8,stroke='#493326',name='Roof line')=>
        add('path',x,y,size,{points:[[lx1,ly1],[lx2,ly2]],width,stroke,fill:'none',angle,name,height:0,cap:'round'});
      const at=(lx,ly,kind,value,extra={})=>{const [px,py]=turn(lx,ly);add(kind,px,py,value,{angle,...extra});};
      wings.forEach(([cx,cy,hl,hd],wingIndex)=>{
        const top=[[cx-hl,cy-hd],[cx+hl,cy-hd],[cx+hl,cy],[cx-hl,cy]];
        const bottom=[[cx-hl,cy],[cx+hl,cy],[cx+hl,cy+hd],[cx-hl,cy+hd]];
        const eave=[[cx-hl-.03,cy-hd-.03],[cx+hl+.03,cy-hd-.03],[cx+hl+.03,cy+hd+.03],[cx-hl-.03,cy+hd+.03]];
        add('polygon',x,y,size,{angle,points:eave,fill:'#5e4634',stroke:'#34261b',width:.65,
          name:`${label||form} eave`,height:12,shadow:.22});
        add('polygon',x,y,size,{angle,points:top,fill:topLit?tones.light:tones.dark,stroke:'#3c2b20',width:.4,
          name:`${label||form} roof, sun side`,height:12,shadow:.1});
        add('polygon',x,y,size,{angle,points:bottom,fill:topLit?tones.dark:tones.light,stroke:'#3c2b20',width:.4,
          name:`${label||form} roof, shade side`,height:12,shadow:.1});
        const hip=Math.max(.1,Math.min(hd*.9,hl*.35));
        line(cx-hl+hip,cy,cx+hl-hip,cy,2.4,'#2d1d14','Roof ridge');
        for(const [ex,ey]of [[cx-hl,cy-hd],[cx-hl,cy+hd],[cx+hl,cy-hd],[cx+hl,cy+hd]]){
          const rx=ex<cx?cx-hl+hip:cx+hl-hip;
          line(rx,cy,ex,ey,1.5,'#3a271b','Roof hip');
        }
        if(wingIndex===0){
          at(cx-hl*.38,cy+hd*.66,'window',Math.max(1.1,size*.12),{fill:'#c9dde0',stroke:'#3b2a20',width:.35,name:'Window',height:1});
          at(cx+hl*.32,cy+hd*.66,'window',Math.max(1.1,size*.12),{fill:'#c9dde0',stroke:'#3b2a20',width:.35,name:'Window',height:1});
        }
      });
      const [mainCx,mainCy,,mainHd]=wings[0];
      const [doorX,doorY]=turn(mainCx+ .08,mainCy+mainHd+.055);
      // A dark opening under the symbol makes the door legible at a glance.
      add('rectangle',doorX,doorY,Math.max(1.8,size*.19),{aspect:.35,angle,fill:'#3f281a',stroke:'#2a1c12',width:.5,name:'Doorway',height:2});
      add('door',doorX,doorY,Math.max(2.1,size*.21),{angle,fill:'#5a3820',stroke:'#2d1d14',width:.8,name:'Door',height:3});
    };
    const windowAt=(x,y,size=1.1,angle=0)=>add('window',x,y,size,{angle,fill:'#c9dde0',stroke:'#3b2a20',width:.35,name:'Window',height:1});
    const person=(x,y,name='Citizen',color='#8b4a3b')=>add('ellipse',x,y,1.25,{fill:color,stroke:'#2f241e',width:.4,name,height:2});
    if(id==='hall'){
      // The floor lies flat; the walls stand ten units tall and block sight
      // (render-sight.js, and the tabletop export), with a door in the
      // dividing wall's gap.
      add('rectangle',50,50,36,{aspect:2,fill:'#c0b5a0',stroke:'#c0b5a0',width:1,name:'Keep floor',locked:true});
      add('rectangle',50,50,36,{aspect:2,fill:'none',width:12,height:10,name:'Outer walls'});
      add('line',50,30.5,16.5,{angle:90,width:10,height:10,name:'Dividing wall, north'});
      add('line',50,70.5,15.5,{angle:90,width:10,height:10,name:'Dividing wall, south'});
      add('door',51.78,51,4,{angle:90,fill:'#966744',stroke:'#493d30',width:3,name:'Interior door'});
      // Furnished with the battle-map pieces seen from above (map_objects.py
      // BATTLE_SYMBOLS), at the sizes they take on a forty-column grid.
      add('table_long',30,45,7.5,{fill:'#a0784c',name:'Long table',height:3,shadow:.35});
      for(const x of [24,30,36])for(const [y,angle] of [[39,0],[51,180]])add('chair',x,y,1.75,{angle,fill:'#8a6440',name:'Chair',height:3});
      add('fireplace',30,24.5,5,{fill:'#7d776d',name:'Hearth',height:6});
      add('rug',30,64,6,{fill:'#9c4a3a',name:'Rug'});
      for(const y of [28,68])for(const x of [62,72])add('bed',x,y,5,{fill:'#d8cdb5',name:'Bed',height:2});
      add('chest',82,50,2.5,{angle:90,fill:'#8a5a32',name:'Chest',height:2});
      for(const y of [25,75])add('pillar',20,y,2.5,{fill:'#9a9488',name:'Pillar',shadow:.5,height:12});
    }else if(id==='camp'){
      for(const [x,y,size]of [[15,20,12],[25,74,10],[38,14,8],[80,20,14],[88,70,10],[66,80,9]])add('tree_canopy',x,y,size*.7,{fill:'#6f8a52',shadow:.35,name:'Woodland tree',height:20});
      for(const [x,y,angle]of [[42,38,-20],[57,35,15],[48,65,80]])add('tent_top',x,y,5,{angle,fill:'#cdb48a',shadow:.25,name:'Tent',height:7});
      add('campfire',51,50,2.5,{fill:'#e2944d',stroke:'#5a4a3a',name:'Campfire'});
      for(const [x,y]of [[46,49],[56,52]])add('log',x,y,3.5,{angle:90,fill:'#7a5a3c',name:'Log seat',height:2});
      add('path',50,50,65,{points:[[-1,.1],[-.5,.5],[.1,.1],[.55,.2],[1,-.1]],width:18,stroke:'#ae9c77',fill:'none',name:'Winding trail',
        cap:'round',handles:[]});
      objects.unshift(objects.pop());
    }else if(id==='village'){
      add('rectangle',50,50,18,{aspect:1.6,fill:'#cbbfaa',name:'Village square'});
      for(const [x,y,angle]of [[25,26,0],[45,22,0],[69,24,0],[22,74,0],[46,79,0],[76,70,0]])add('house_roof',x,y,7.5,{angle,fill:'#a7613f',shadow:.4,name:'House',height:15});
      add('well',50,50,3.5,{fill:'#9a9488',name:'Town well',height:3});
      for(const [x,y]of [[38,44],[62,56]])add('market_stall',x,y,5,{fill:'#c9a13b',name:'Market stall',height:8});
      for(const [x,y]of [[40,58],[60,42]])add('barrel',x,y,2.2,{fill:'#94693f',name:'Barrel',height:4});
    }else if(id==='tavern'){
      // A village street with four places you can name at a glance: the
      // tavern with its sign and benches, a stable with its cart, a smithy
      // with its forge, and a courtyard house around a shared inn yard.
      ground('grass','#96a274');
      road('cobbles','#a8916b',50,50,88,.26,90,'Cobbled street');
      const buildings=[['L',27,22,0,'tile','Tavern'],['long',73,22,0,'thatch','Stable'],
        ['U',27,77,180,'slate','Smithy'],['courtyard',73,77,180,'clay','Houses']];
      for(const [form,x,y,angle,material,label]of buildings)house(form,x,y,10,angle,material,label);
      // The inn yard: a cart at the mounting block, feed and beer close to
      // the doors that need them.
      add('wagon',50,33,3.2,{fill:'#94693f',name:'Inn yard cart',height:5});
      for(const [x,y]of [[42,31],[58,32],[63,36]])add('crate',x,y,1.5,{fill:'#b48a57',name:'Yard crate',height:3});
      for(const [x,y]of [[40,35],[61,35],[38,63],[62,64]])add('barrel',x,y,1.5,{fill:'#94693f',name:'Barrel',height:4});
      add('table_round',42,42,2.1,{fill:'#8a6440',name:'Tavern table',height:3});
      add('table_round',58,58,2.1,{fill:'#8a6440',name:'Tavern table',height:3});
      for(const [x,y,angle]of [[39,42,90],[45,42,90],[55,58,90],[61,58,90]])add('chair',x,y,2.8,{angle,fill:'#8a6440',name:'Bench',height:2});
      add('banner',33,32,3.6,{angle:0,fill:'#9b3d31',name:"Innkeeper's sign",height:10});
      add('wagon',82,36,2.8,{fill:'#94693f',name:'Stable cart',height:5});
      add('crate',79,31,1.8,{fill:'#b48a57',name:'Hay crate',height:3});
      add('campfire',34,65,1.6,{fill:'#e2944d',name:'Smithy forge',height:0});
      add('crate',37,69,1.6,{fill:'#6d5540',name:'Smithy coal',height:3});
      add('barrel',74,65,1.6,{fill:'#94693f',name:'House barrel',height:4});
      for(const [x,y]of [[40,36],[60,36],[40,64],[60,64]])
        add('brazier',x,y,1.6,{fill:'#5a5048',shadow:.3,name:'Street brazier',height:3});
      add('tree_canopy',12,43,8,{fill:'#6f8a52',shadow:.35,name:'Elm',height:20});
      add('tree_canopy',88,56,7,{fill:'#6f8a52',shadow:.35,name:'Elm',height:20});
      for(const [x,y,name,color]of [[43,30,'Innkeeper','#7a3b32'],[58,67,'Traveller','#35536b'],[31,47,'Citizen','#8b4a3b'],[68,45,'Citizen','#6b5437'],[35,37,'Stablehand','#6b5437']])person(x,y,name,color);
    }else if(id==='market'){
      // A medina market: a paved, shaded square with its stalls in rows, a
      // well at the crossing and the houses shoulder to shoulder around it.
      ground('dirt','#9b8b6c');
      surface('flagstones',50,50,28,1.15,'#cbb998',0,'Market paving');
      add('well',50,50,3.1,{fill:'#9a9488',name:'Market well',height:3});
      for(const [x,y]of [[38,40],[62,40],[38,60],[62,60]])add('market_stall',x,y,4.4,{fill:'#c9a13b',name:'Market stall',height:8});
      for(const [x,y]of [[32,48],[68,48],[47,34],[53,66]])add('market_stall',x,y,3,{fill:'#c9b48a',name:'Awning',height:6});
      const medina=[['U',30,16,0,'tile'],['courtyard',50,13,0,'plaster'],['T',70,16,0,'tile'],
        ['L',27,84,0,'thatch'],['courtyard',50,87,0,'tile'],['U',73,84,0,'plaster']];
      for(const [form,x,y,angle,material]of medina)house(form,x,y,8.5,angle,material,'Medina house');
      for(const [x,y]of [[18,34],[82,34],[18,66],[82,66]])
        add('palm_canopy',x,y,4.2,{fill:'#7d9a4e',shadow:.35,name:'Palm',height:20});
      for(const [x,y]of [[42,45],[58,55],[45,59],[55,41]])add('barrel',x,y,1.5,{fill:'#94693f',name:'Barrel',height:4});
      for(const [x,y]of [[34,54],[66,46],[48,42],[52,58]])add('crate',x,y,1.4,{fill:'#b48a57',name:'Produce crate',height:3});
      for(const [x,y]of [[33,33],[67,33],[33,67],[67,67]])add('brazier',x,y,1.6,{fill:'#5a5048',name:'Market brazier',height:3});
      add('wagon',26,50,3.2,{fill:'#94693f',name:'Market cart',height:5});
      for(const [x,y,name,color]of [[41,35,'Trader','#7a3b32'],[59,65,'Shopper','#35536b'],[35,64,'Citizen','#8b4a3b'],[64,38,'Citizen','#6b5437']])person(x,y,name,color);
      add('banner',50,24,2.7,{angle:0,fill:'#7d3f70',name:'Souk banner',height:10});
    }else if(id==='gate'){
      // A castle gate: a curtain wall with its gatehouse, the road through,
      // and a camp of retainers waiting under the towers.
      ground('grass','#95a072');
      add('polygon',50,50,80,{points:[[-.13,-.5],[.13,-.5],[.13,.5],[-.13,.5]],fill:'#a8916b',stroke:'#5a503f',width:.8,
        texture:'scene-texture-cobbles',texture_tile:tile('cobbles'),name:'Gate road'});
      add('line',50,39,72,{angle:0,points:[[-1,0],[1,0]],width:12,height:10,stroke:'#4b4034',name:'Curtain wall'});
      add('castle',50,33,7.5,{fill:'#a89f8c',stroke:'#493d30',name:'Gatehouse',height:18});
      for(const [form,x,y,angle,label]of [['T',38,33,0,'West gate tower'],['T',62,33,180,'East gate tower']])
        house(form,x,y,4.6,angle,'slate',label);
      add('door',50,33.4,3.8,{angle:0,fill:'#4e3321',stroke:'#2b1c13',width:.9,name:'Gate door',height:8});
      for(const [x,y]of [[34,33],[66,33]])add('banner',x,y,2.2,{angle:0,fill:'#7d2f2f',name:'Banner',height:9});
      for(const [x,y]of [[38,56],[62,56]])add('tent_top',x,y,3.2,{angle:0,fill:'#cdb48a',shadow:.25,name:'Retainer tent',height:7});
      for(const [x,y]of [[45,62],[55,62]])add('campfire',x,y,1.3,{fill:'#e2944d',name:'Campfire'});
      for(const [x,y]of [[26,48],[74,48]])add('tree_canopy',x,y,8,{fill:'#6f8a52',shadow:.35,name:'Tree',height:20});
      add('wagon',50,72,3.4,{fill:'#94693f',name:'Supply wagon',height:5});
      add('market_stall',50,68,2.6,{fill:'#c9a13b',name:'Camp sutler',height:7});
      for(const [x,y]of [[34,62],[66,62]])add('crate',x,y,1.6,{fill:'#b48a57',name:'Supply crate',height:3});
      for(const [x,y]of [[38,70],[62,70]])add('barrel',x,y,1.4,{fill:'#94693f',name:'Supply barrel',height:4});
      for(const [x,y,name,color]of [[43,45,'Guard','#7a3b32'],[57,45,'Guard','#35536b'],[47,68,'Retainer','#6b5437'],[53,68,'Retainer','#7a3b32'],[40,40,'Tower guard','#7a3b32'],[60,40,'Tower guard','#35536b']])person(x,y,name,color);
    }else if(id==='harbour'){
      // A working harbour: ships lie alongside the quay face, a street and
      // warehouse yard run behind it, and cranes, nets and stacked cargo make
      // the waterfront read as a place of work.
      ground('dirt','#a29373');
      add('polygon',50,10,92,{aspect:2.2,points:[[-1,-.8],[1,-.8],[1,.22],[.8,.19],[.55,.24],[.3,.2],[.05,.23],[-.2,.19],[-.5,.23],[-.78,.2],[-1,.22]],
        fill:'#6f98a8',stroke:'#5f8495',width:1,texture:'scene-texture-water',texture_tile:tile('water',32),name:'Harbour water'});
      band('flagstones','#c2b08f',50,39,84,.1,'Quay');
      band('flagstones','#5d4b38',50,39,84,.025,'Quay edge');
      add('path',50,39,84,{points:[[-1,0],[1,0]],width:2.8,stroke:'#4b3a28',fill:'none',name:'Quay edge line',height:0,cap:'butt'});
      band('cobbles','#a8916b',50,55,84,.1,'Harbour street');
      band('cobbles','#9d896b',50,76,84,.14,'Warehouse yard');
      band('cobbles','#968566',50,94,84,.2,'Back lane');
      // Full-sized working buildings front the street; their doors face it.
      const harbourBuildings=[['long',16,70,180,'slate',12,'Warehouse'],
        ['U',40,71,180,'shingle',12,'Warehouse'],['long',63,70,180,'clay',12,'Warehouse'],
        ['rect',84,72,180,'slate',8,'Harbour office']];
      for(const [form,x,y,angle,material,size,label]of harbourBuildings)house(form,x,y,size,angle,material,label);
      for(const [x,y,size]of [[26,60,2.4],[27,63,2.1],[30,61,1.8],[52,61,2.2],[53,64,1.8],[73,61,2.4],[76,63,2.1]])add('crate',x,y,size,{fill:'#b48a57',name:'Stacked cargo crate',height:3});
      for(const [x,y]of [[34,60],[48,62],[68,61],[80,60],[70,82]])add('barrel',x,y,1.6,{fill:'#94693f',name:'Cargo barrel',height:4});
      // A quay crane with its mast, jib, rope and hook.
      add('pillar',61,35,1.6,{fill:'#5b3d27',name:'Crane base',height:8});
      add('path',61,31,12,{points:[[0,1],[0,-.65],[.78,-.65]],width:1.4,stroke:'#4a3120',fill:'none',name:'Crane jib',height:0,cap:'round'});
      add('path',61,31,12,{points:[[.78,-.65],[.78,.12]],width:.55,stroke:'#4a3120',fill:'none',name:'Crane rope',height:0});
      add('path',61,31,12,{points:[[.65,.12],[.91,.12]],width:1,stroke:'#4a3120',fill:'none',name:'Crane hook',height:0});
      // A net drying on the quay, stretched between its posts.
      add('polygon',47,45,5,{aspect:1.1,points:[[-1,-.65],[1,-.65],[1,.65],[-1,.65]],fill:'#68725b',opacity:.5,
        stroke:'#3f4a38',width:.5,name:'Drying net',height:0});
      add('path',47,45,10,{points:[[-1,-.65],[1,.65],[-1,.65],[1,-.65],[-1,-.65],[0,-.65],[0,.65],[-1,0],[1,0]],width:.5,
        stroke:'#3f4a38',fill:'none',name:'Fishing net',height:0,cap:'round'});
      for(const [x,y]of [[20,43],[78,43]])add('brazier',x,y,1.6,{fill:'#5a5048',name:'Quay brazier',height:3});
      for(const [x,y]of [[30,45],[58,45],[78,45]]) add('crate',x,y,1.7,{fill:'#b48a57',name:'Quay crate',height:3});
      for(const [x,y]of [[35,50],[55,50],[75,50]]) add('barrel',x,y,1.5,{fill:'#94693f',name:'Quay barrel',height:4});
      // The ships sit wholly in the water, their hulls at the quay face.
      for(const [x,y,angle]of [[28,23.8,0],[72,23.8,0]])add('ship',x,y,7.5,{angle,fill:'#6e4f31',name:'Sailing ship',height:9});
      for(const [x,y]of [[20,32],[82,32]])add('banner',x,y,2.2,{angle:0,fill:'#355f78',name:'Quay banner',height:8});
      for(const [x,y]of [[18,38],[32,38],[68,38],[82,38]])add('path',x,y,2.2,{points:[[0,-1],[0,1]],width:2.2,stroke:'#4e3827',fill:'none',name:'Quay piling',height:5,cap:'round'});
      for(const [x,y]of [[28,40],[75,40]])add('wagon',x,y,3,{fill:'#94693f',name:'Cargo wagon',height:5});
      // A mooring line to the bollard, and a gangplank on the left ship.
      add('path',31,29,3.4,{points:[[-1,1],[1,-1]],width:.9,stroke:'#3f2c1d',fill:'none',name:'Mooring line',height:0,cap:'round'});
      add('pillar',33,37,1.2,{fill:'#4e3827',name:'Mooring bollard',height:4});
      add('path',69,29,3.4,{points:[[-1,1],[1,-1]],width:.9,stroke:'#3f2c1d',fill:'none',name:'Mooring line',height:0,cap:'round'});
      add('pillar',67,37,1.2,{fill:'#4e3827',name:'Mooring bollard',height:4});
      add('path',30,33,3.6,{points:[[-1,1],[1,-1]],width:3,stroke:'#b08a50',fill:'none',name:'Gangplank',height:1,cap:'round'});
      for(const [x,y,name,color]of [[42,42,'Docker','#7a3b32'],[60,42,'Docker','#35536b'],[50,57,'Harbour master','#6b5437'],[66,50,'Clerk','#8b4a3b'],[26,74,'Warehouse hand','#6b5437'],[57,74,'Warehouse hand','#7a3b32'],[88,58,'Citizen','#8b4a3b']])person(x,y,name,color);
      for(const [x,y]of [[32,90],[64,90],[74,90],[38,96],[68,96]])add('crate',x,y,1.8,{fill:'#b48a57',name:'Back-lane crate',height:3});
      for(const [x,y]of [[44,90],[56,90],[50,96]])add('barrel',x,y,1.5,{fill:'#94693f',name:'Back-lane barrel',height:4});
      add('market_stall',50,45,3.2,{fill:'#b58f3d',name:'Fish stall',height:8});
    }else if(id==='battlefield'){
      // A dawn field with two camps facing each other across a ford: a red
      // host on the left, a blue host on the right, and open, broken ground
      // between them with a low rise behind and a stream through the middle.
      ground('grass','#96a46e');
      add('polygon',28,24,58,{aspect:.9,points:[[-1,-.72],[-.55,-.55],[-.1,-.65],[.35,-.45],[.85,-.55],[1,-.1],[.65,.25],[.5,.55],[-.1,.48],[-.7,.6],[-1,.25]],
        fill:'#aab977',stroke:'#839159',width:.7,texture:'scene-texture-grass',texture_tile:tile('grass',40),name:'Low rise'});
      add('path',27,25,52,{points:[[-1,.18],[-.5,-.1],[-.1,.05],[.45,-.2],[.9,-.05]],width:1.6,
        stroke:'#7f8e56',fill:'none',name:'Rise contour',height:0,cap:'round'});
      for(const [x,y]of [[10,12],[16,9],[24,10],[32,13]])add('tree_canopy',x,y,6,{fill:'#5c7444',shadow:.3,name:'Edge tree',height:20});
      for(const [x,y]of [[90,12],[84,9],[75,11],[68,14]])add('tree_canopy',x,y,6,{fill:'#5c7444',shadow:.3,name:'Edge tree',height:20});
      // The ford and its banks make the no-man's-land a real gap.
      add('path',50,50,70,{points:[[-.05,-.65],[-.02,-.4],[.02,-.15],[-.03,.1],[.03,.34],[-.01,.65]],width:9,
        stroke:'#7d8f7f',fill:'none',name:'Stream bank',height:0,cap:'round'});
      add('path',50,50,70,{points:[[-.05,-.65],[-.02,-.4],[.02,-.15],[-.03,.1],[.03,.34],[-.01,.65]],width:5.5,
        stroke:'#6f98a8',fill:'none',name:'Ford stream',height:0,cap:'round'});
      add('polygon',50,50,25,{aspect:1.2,points:[[-1,-.5],[-.6,-.7],[0,-.55],[.55,-.72],[1,-.3],[.8,.4],[.35,.65],[-.2,.55],[-.8,.7],[-1,.25]],
        fill:'#a79570',stroke:'#8b7a58',width:.5,texture:'scene-texture-dirt',texture_tile:tile('dirt',40),name:'Churned ground'});
      for(const [x,y]of [[49.8,42],[50.2,47],[49.7,52],[50.3,57]])add('boulder',x,y,1.1,{fill:'#8d8a80',name:'Ford stone',height:2});
      // The red camp on the left.
      for(const [x,y,angle]of [[14,22,-10],[22,17,8],[15,38,4],[24,35,-14]])add('tent_top',x,y,3.5,{angle,fill:'#d2b98d',shadow:.25,name:'Red camp tent',height:7});
      for(const [x,y]of [[9,18],[9,30],[9,43],[27,14],[28,45]])add('banner',x,y,2.2,{angle:0,fill:'#8a3b34',name:'Red banner',height:9});
      add('campfire',20,29,1.4,{fill:'#e2944d',name:'Red campfire'});
      add('wagon',17,28,3,{fill:'#94693f',name:'Red baggage cart',height:5});
      for(const [x,y]of [[26,26],[28,33]])add('crate',x,y,1.4,{fill:'#b48a57',name:'Red camp crate',height:3});
      for(const [x,y,name,color]of [[17,33,'Red guard','#8a3b34'],[24,41,'Red guard','#8a3b34'],[10,54,'Red scout','#8a3b34']])person(x,y,name,color);
      // The blue camp on the right.
      for(const [x,y,angle]of [[86,22,10],[78,17,-8],[85,38,-4],[76,35,14]])add('tent_top',x,y,3.5,{angle,fill:'#c6b285',shadow:.25,name:'Blue camp tent',height:7});
      for(const [x,y]of [[91,18],[91,30],[91,43],[73,14],[72,45]])add('banner',x,y,2.2,{angle:0,fill:'#35536b',name:'Blue banner',height:9});
      add('campfire',80,29,1.4,{fill:'#e2944d',name:'Blue campfire'});
      add('wagon',83,28,3,{fill:'#94693f',name:'Blue baggage cart',height:5});
      for(const [x,y]of [[74,26],[72,33]])add('crate',x,y,1.4,{fill:'#b48a57',name:'Blue camp crate',height:3});
      for(const [x,y,name,color]of [[83,33,'Blue guard','#35536b'],[76,41,'Blue guard','#35536b'],[90,54,'Blue scout','#35536b']])person(x,y,name,color);
      // Broken ground and the old stones in the middle.
      add('wagon',50,62,2.8,{angle:18,fill:'#7d5b3e',name:'Broken cart',height:4});
      for(const [x,y]of [[42,34],[58,64]])add('bush',x,y,1.8,{fill:'#778f5b',name:'Bramble',height:3});
      for(const [x,y]of [[43,70],[57,30]])add('standing_stone',x,y,2.2,{fill:'#9a968c',name:'Old standing stone',height:8});
      add('banner',50,24,2.2,{angle:0,fill:'#6b5437',name:'Herald banner',height:9});
    }
    return fit(objects,aspect);
  }
  /* A battle map read from the scene's linked world place
     (world/battle_ground.py, GET /api/scenes/<id>/ground): the server lays
     the objects out; each takes the editor's defaults under its own fields. */
  function fromGround(ground,defaults,aspect=2){
    if(!ground||!Array.isArray(ground.objects))throw Error(t('The linked place could not be read.'));
    // A road or ridge laid down the whole sheet still reaches both edges of
    // an upright canvas: its line is stretched along its own length.
    const height=1000/aspect;
    // A cave is drawn on a square sheet, fitted to the canvas whole.
    if(ground.square)return fit(ground.objects.map(item=>({...JSON.parse(JSON.stringify(defaults)),id:crypto.randomUUID(),
      name:item.kind[0].toUpperCase()+item.kind.slice(1).replaceAll('_',' '),...item})),aspect,1);
    return ground.objects.map(item=>{
      const along=item.kind==='path'&&item.size>=100&&Math.abs(Math.abs(Number(item.angle)||0)-90)<1e-6;
      return {...JSON.parse(JSON.stringify(defaults)),id:crypto.randomUUID(),
        name:item.kind[0].toUpperCase()+item.kind.slice(1).replaceAll('_',' '),...item,
        ...(along&&height>1000?{aspect:Math.min(4,height/1000)}:{})};
    });
  }

  /* ---- The scene grid, in sheet units (1000 wide, `height` tall). ---- */
  const cellOf=spec=>1000/spec.columns;
  /* The nearest grid point: on a square grid a cell's corner or centre
     (every half cell; `whole` keeps to corners), on a hex grid a hex's
     centre, as the editor draws them. A scene without a grid is not snapped. */
  function snapToGrid(spec,height,at,{whole=false}={}){
    const clampTo=(v,hi)=>Math.max(0,Math.min(hi,v));
    if(spec.grid==='square'){
      const step=cellOf(spec)/(whole?1:2);
      return {x:clampTo(Math.round(at.x/step)*step,1000),y:clampTo(Math.round(at.y/step)*step,height)};
    }
    if(spec.grid==='hex'){
      const step=cellOf(spec),rise=step/Math.sqrt(3)*1.5,row0=Math.round(at.y/rise);
      let best=null;
      for(let row=row0-1;row<=row0+1;row++){
        const shift=((row%2+2)%2)*.5,col0=Math.round(at.x/step-shift);
        for(let col=col0-1;col<=col0+1;col++){
          const x=(col+shift)*step,y=row*rise,d=Math.hypot(x-at.x,y-at.y);
          if(!best||d<best.d)best={x,y,d};
        }
      }
      return {x:clampTo(best.x,1000),y:clampTo(best.y,height)};
    }
    return {x:at.x,y:at.y};
  }

  /* ---- Rooms and corridors, Dungeon Scrawl's way: floors are whole grid
     cells, each belonging to a room. A box drawn over a room joins it (and
     joins every room it overlaps into one); a box that only touches a room
     is a room of its own with a wall between them. The walls run along
     every room's outline. The room tool's own objects are known by their
     ids ("roomfloor-<room>_<n>"); anything else on the sheet is left alone,
     except that a Door standing across a wall opens it. ---- */
  const ROOM_FLOOR='roomfloor-',ROOM_WALL='roomwall-';
  const isFloor=item=>typeof item.id==='string'&&item.id.startsWith(ROOM_FLOOR);
  const isWall=item=>typeof item.id==='string'&&item.id.startsWith(ROOM_WALL);
  /* world/map_objects.py DOOR_SPAN: the line a Door's leaf sits on. */
  const DOOR_SPAN=[[-1,.89],[1,.89]];
  const round6=v=>Math.round(v*1e6)/1e6;
  function onSheet(item,[x,y],height){
    const scale=5*item.size,a=item.angle*Math.PI/180,px=x*scale*item.aspect*(item.flip?-1:1),py=y*scale;
    return [item.x*10+px*Math.cos(a)-py*Math.sin(a),item.y*height/100+px*Math.sin(a)+py*Math.cos(a)];
  }
  function inside(item,[x,y],height){
    const scale=5*item.size,a=-item.angle*Math.PI/180,dx=x-item.x*10,dy=y-item.y*height/100;
    const lx=(dx*Math.cos(a)-dy*Math.sin(a))/(scale*item.aspect),ly=(dx*Math.sin(a)+dy*Math.cos(a))/scale;
    if((item.kind==='polygon'||item.id==='ship-hull')&&item.points?.length>2){
      let hit=false;
      const p=item.points;
      for(let i=0,j=p.length-1;i<p.length;j=i++){
        if((p[i][1]>ly)!==(p[j][1]>ly)&&lx<(p[j][0]-p[i][0])*(ly-p[i][1])/(p[j][1]-p[i][1])+p[i][0])hit=!hit;
      }
      return hit;
    }
    return Math.abs(lx)<=1&&Math.abs(ly)<=1;
  }
  function gridSize(spec,height){
    const cell=cellOf(spec);
    return {cell,cols:spec.columns,rows:Math.max(1,Math.floor(height/cell+1e-6))};
  }
  const roomOf=item=>item.id.slice(ROOM_FLOOR.length).split('_')[0]||'a';
  /* The floor cells, "col,row" to the room each belongs to, read from the
     room tool's floor objects: a cell is floor where its centre lies on
     one, wherever it was moved. */
  function roomCells(items,spec,height){
    const {cell,cols,rows}=gridSize(spec,height),cells=new Map();
    for(const item of items){
      if(!isFloor(item)||item.visible===false)continue;
      const room=roomOf(item);
      const reach=item.size*5*Math.max(1,item.aspect)*1.5,cx=item.x*10,cy=item.y*height/100;
      const c0=Math.max(0,Math.floor((cx-reach)/cell)),c1=Math.min(cols-1,Math.ceil((cx+reach)/cell));
      const r0=Math.max(0,Math.floor((cy-reach)/cell)),r1=Math.min(rows-1,Math.ceil((cy+reach)/cell));
      for(let r=r0;r<=r1;r++)for(let c=c0;c<=c1;c++)if(inside(item,[(c+.5)*cell,(r+.5)*cell],height))cells.set(c+','+r,room);
    }
    return cells;
  }
  /* The floor with a box of cells laid: a new room, or, where the box
     overlaps rooms, those rooms made one with it. */
  function layRoom(cells,keys,fresh){
    const out=new Map(cells),joined=new Set(keys.filter(key=>out.has(key)).map(key=>out.get(key)));
    const room=joined.size?[...joined].sort()[0]:fresh;
    for(const [key,owner] of out)if(joined.has(owner))out.set(key,room);
    for(const key of keys)out.set(key,room);
    return out;
  }
  /* The cells a dragged box covers, its corners in sheet units. */
  function boxCells(spec,height,a,b){
    const {cell,cols,rows}=gridSize(spec,height),out=[];
    const c0=Math.max(0,Math.floor(Math.min(a.x,b.x)/cell)),c1=Math.min(cols-1,Math.ceil(Math.max(a.x,b.x)/cell)-1);
    const r0=Math.max(0,Math.floor(Math.min(a.y,b.y)/cell)),r1=Math.min(rows-1,Math.ceil(Math.max(a.y,b.y)/cell)-1);
    for(let r=r0;r<=Math.max(r0,r1);r++)for(let c=c0;c<=Math.max(c0,c1);c++)out.push(c+','+r);
    return out;
  }
  /* The floor as few rectangles as its rows allow: runs along each row,
     stacked where the rows below run the same, and cut so no piece is more
     than four times longer than it is wide (an object's stretch limit). */
  function floorRects(cells,maxRows=Infinity){
    const rows=new Map();
    for(const key of (cells instanceof Map?cells.keys():cells)){
      const [c,r]=key.split(',').map(Number);
      if(!rows.has(r))rows.set(r,[]);
      rows.get(r).push(c);
    }
    const runs=[];
    for(const [r,cs] of [...rows].sort((a,b)=>a[0]-b[0])){
      cs.sort((a,b)=>a-b);
      let start=cs[0];
      for(let i=1;i<=cs.length;i++){
        if(i===cs.length||cs[i]!==cs[i-1]+1){runs.push({c0:start,c1:cs[i-1],r});start=cs[i];}
      }
    }
    const open=new Map(),rects=[];
    for(const run of runs){
      const key=run.c0+':'+run.c1,last=open.get(key);
      if(last&&last.r1===run.r-1)last.r1=run.r;
      else{
        const rect={c0:run.c0,c1:run.c1,r0:run.r,r1:run.r};
        open.set(key,rect);
        rects.push(rect);
      }
    }
    // No piece is taller than the sheet is wide (an object's size limit).
    const tall=[];
    for(const rect of rects){
      for(let r0=rect.r0;r0<=rect.r1;r0+=maxRows)tall.push({...rect,r0,r1:Math.min(rect.r1,r0+maxRows-1)});
    }
    const out=[];
    for(const rect of tall){
      const w=rect.c1-rect.c0+1,h=rect.r1-rect.r0+1;
      if(w>4*h){
        const n=Math.ceil(w/(4*h));
        for(let i=0;i<n;i++)out.push({...rect,c0:rect.c0+Math.floor(i*w/n),c1:rect.c0+Math.floor((i+1)*w/n)-1});
      }else if(h>4*w){
        const n=Math.ceil(h/(4*w));
        for(let i=0;i<n;i++)out.push({...rect,r0:rect.r0+Math.floor(i*h/n),r1:rect.r0+Math.floor((i+1)*h/n)-1});
      }else out.push(rect);
    }
    return out;
  }
  /* Whether a Door's leaf lies along this cell side. */
  function opens(door,edge,cell,height){
    const [[ax,ay],[bx,by]]=DOOR_SPAN.map(p=>onSheet(door,p,height)),[x1,y1,x2,y2]=edge;
    const mx=(x1+x2)/2,my=(y1+y2)/2,vx=bx-ax,vy=by-ay,len=Math.hypot(vx,vy)||1;
    const t=Math.max(0,Math.min(1,((mx-ax)*vx+(my-ay)*vy)/(len*len)));
    const near=Math.hypot(ax+vx*t-mx,ay+vy*t-my)<cell*.35;
    return near&&Math.abs((vx*(x2-x1)+vy*(y2-y1))/(len*Math.hypot(x2-x1,y2-y1)))>.7;
  }
  /* The wall's edges: every cell side with floor on one side only, or
     another room on the other side, unless a Door stands across it. Each is
     [x1,y1,x2,y2] in sheet units. */
  function wallEdges(cells,spec,height,doors=[],aboard=false){
    const rooms=cells instanceof Map?cells:new Map([...cells].map(key=>[key,'a']));
    const {cell}=gridSize(spec,height),edges=[];
    const leaves=doors.filter(item=>item.kind==='door'&&item.visible!==false);
    // A side between two rooms is walled once, from the room above or left.
    const walled=(room,c,r,own)=>{const other=rooms.get(c+','+r);return other===undefined?!aboard:(own&&other!==room);};
    for(const [key,room] of rooms){
      const [c,r]=key.split(',').map(Number),x=c*cell,y=r*cell;
      const sides=[[walled(room,c,r-1,false),x,y,x+cell,y],[walled(room,c,r+1,true),x,y+cell,x+cell,y+cell],
        [walled(room,c-1,r,false),x,y,x,y+cell],[walled(room,c+1,r,true),x+cell,y,x+cell,y+cell]];
      for(const [open,...edge] of sides)if(open&&!leaves.some(door=>opens(door,edge,cell,height)))edges.push(edge);
    }
    return edges;
  }
  /* Edges joined into lines: straight runs merged, then chained at corners
     where exactly two meet, so a room's wall turns its corners square. No
     line reaches past the sheet's width or 256 points. */
  function wallLines(edges){
    const key=(x,y)=>Math.round(x*1000)+','+Math.round(y*1000);
    function merge(list,flat){
      const lines=new Map();
      for(const e of list){
        const at=Math.round((flat?e[1]:e[0])*1000);
        if(!lines.has(at))lines.set(at,[]);
        lines.get(at).push(flat?[Math.min(e[0],e[2]),Math.max(e[0],e[2]),e[1]]:[Math.min(e[1],e[3]),Math.max(e[1],e[3]),e[0]]);
      }
      const out=[];
      for(const spans of lines.values()){
        spans.sort((a,b)=>a[0]-b[0]);
        let [lo,hi,k]=spans[0];
        for(let i=1;i<=spans.length;i++){
          if(i<spans.length&&Math.abs(spans[i][0]-hi)<1e-6){hi=spans[i][1];continue;}
          out.push(flat?[[lo,k],[hi,k]]:[[k,lo],[k,hi]]);
          if(i<spans.length)[lo,hi]=spans[i];
        }
      }
      return out;
    }
    // A run longer than the sheet's width (down a tall canvas) is cut in two.
    const segments=[];
    for(const [a,b] of [...merge(edges.filter(e=>Math.abs(e[1]-e[3])<1e-6),true),...merge(edges.filter(e=>Math.abs(e[0]-e[2])<1e-6),false)]){
      const n=Math.ceil(Math.hypot(b[0]-a[0],b[1]-a[1])/1000-1e-9);
      for(let i=0;i<n;i++)segments.push([[a[0]+(b[0]-a[0])*i/n,a[1]+(b[1]-a[1])*i/n],[a[0]+(b[0]-a[0])*(i+1)/n,a[1]+(b[1]-a[1])*(i+1)/n]]);
    }
    const ends=new Map();
    segments.forEach((seg,i)=>{
      for(const p of seg){
        const k=key(...p);
        if(!ends.has(k))ends.set(k,[]);
        ends.get(k).push(i);
      }
    });
    const used=new Set(),lines=[];
    function walk(start,from){
      const line=[from];
      let seg=start,point=from;
      while(seg!==undefined&&!used.has(seg)){
        used.add(seg);
        const s=segments[seg];
        point=key(...s[0])===key(...point)?s[1]:s[0];
        line.push(point);
        const there=ends.get(key(...point));
        seg=there.length===2?there.find(i=>!used.has(i)):undefined;
      }
      return line;
    }
    // Open chains from their loose or crowded ends first, then closed loops.
    for(const [k,list] of ends){
      if(list.length===2)continue;
      for(const i of list)if(!used.has(i))lines.push(walk(i,key(...segments[i][0])===k?segments[i][0]:segments[i][1]));
    }
    for(let i=0;i<segments.length;i++)if(!used.has(i))lines.push(walk(i,segments[i][0]));
    const out=[];
    for(const line of lines){
      let piece=[line[0]];
      for(let i=1;i<line.length;i++){
        const next=[...piece,line[i]],xs=next.map(p=>p[0]),ys=next.map(p=>p[1]);
        if(next.length>256||Math.max(...xs)-Math.min(...xs)>1000||Math.max(...ys)-Math.min(...ys)>1000){
          if(piece.length>1)out.push(piece);
          piece=[line[i-1],line[i]];
        }else piece=next;
      }
      if(piece.length>1)out.push(piece);
    }
    return out;
  }
  /* A line in sheet units as a freeform path object around its middle. */
  function pathObject(line,height,fields){
    const xs=line.map(p=>p[0]),ys=line.map(p=>p[1]);
    const cx=(Math.min(...xs)+Math.max(...xs))/2,cy=(Math.min(...ys)+Math.max(...ys))/2;
    const half=Math.max(Math.max(...xs)-Math.min(...xs),Math.max(...ys)-Math.min(...ys),2.5)/2;
    return {...fields,kind:'path',x:round6(cx/10),y:round6(cy/height*100),size:round6(half/5),aspect:1,angle:0,
      points:line.map(([x,y])=>[round6((x-cx)/half),round6((y-cy)/half)])};
  }
  /* What a wall is made of, by the scene's unit: about ten feet high, so it
     blocks sight on the table, and about a third of a cell thick. */
  const WALL_HEIGHT={ft:10,m:3,squares:2,mi:.002,km:.003};
  function roomStyle(spec){
    return {floor:'#cbbfa8',wall:'#3b3128',door:'#8a6440',
      width:Math.max(3,Math.min(14,Math.round(cellOf(spec)*.3*4)/4)),height:WALL_HEIGHT[spec.unit]??10};
  }
  function deckFloor(outline, rect) {
    let points = outline;
    for (const [axis, bound, sign] of [[0, rect[0], -1], [0, rect[2], 1], [1, rect[1], -1], [1, rect[3], 1]]) {
      const kept = [];
      for (let i = 0; i < points.length; i++) {
        const a = points[i], b = points[(i + 1) % points.length];
        const from = sign * (a[axis] - bound), to = sign * (b[axis] - bound);
        if (from <= 0) kept.push(a);
        if (from * to < 0) {
          const t = from / (from - to);
          kept.push([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]);
        }
      }
      points = kept;
    }
    return points;
  }

  function joinRail(edges, outline, cell, rooms) {
    return edges.map(edge => {
      const flat = edge[1] === edge[3], axis = flat ? 0 : 1, cross = 1 - axis;
      const line = edge[cross], hits = [];
      for (let i = 0; i < outline.length; i++) {
        const a = outline[i], b = outline[(i + 1) % outline.length];
        if (a[cross] === b[cross]) continue;
        const t = (line - a[cross]) / (b[cross] - a[cross]);
        if (t >= 0 && t <= 1) hits.push(a[axis] + t * (b[axis] - a[axis]));
      }
      const run = edge.slice();
      if (!hits.length) return run;
      for (const [end, step, limit] of [[axis, -1, Math.min(...hits)], [axis + 2, 0, Math.max(...hits)]]) {
        const along = Math.round(edge[end] / cell) + step, across = Math.round(line / cell);
        const occupied = offset => rooms.has((flat ? [along, across + offset] : [across + offset, along]).join(','));
        if (!occupied(-1) || !occupied(0)) run[end] = limit;
      }
      return run;
    });
  }

  /* The room tool's objects for these floor cells: floors, then walls. */
  /* `fills` keeps a room's own floor colour (a cave's rock, a floor the
     author recoloured) through every redraw; others take the stone. */
  function roomObjects(cells,spec,height,defaults,doors=[],id=n=>String(n),fills=new Map(),hull=null){
    const {cell}=gridSize(spec,height),style=roomStyle(spec),base=JSON.parse(JSON.stringify(defaults));
    const rooms=cells instanceof Map?cells:new Map([...cells].map(key=>[key,'a'])),byRoom=new Map();
    for(const [key,room] of rooms){if(!byRoom.has(room))byRoom.set(room,[]);byRoom.get(room).push(key);}
    const outline = hull?.points?.map(point => onSheet(hull, point, height));
    const floors=[];
    for(const [room,keys] of [...byRoom].sort((a,b)=>a[0]<b[0]?-1:1)){
      for(const rect of floorRects(keys,Math.max(1,Math.floor(1000/cell+1e-6)))){
        const w=(rect.c1-rect.c0+1)*cell,h=(rect.r1-rect.r0+1)*cell;
        if (outline) {
          const polygon = deckFloor(outline, [rect.c0*cell, rect.r0*cell, (rect.c1+1)*cell, (rect.r1+1)*cell]);
          if (polygon.length >= 3) {
            const colour = fills.get(room) || style.floor;
            const floor = pathObject(polygon, height, {...base, id:`${ROOM_FLOOR}${room}_${id(floors.length)}`,
              name:'Room floor', fill:colour, stroke:colour, width:.25});
            floors.push({...floor, kind:'polygon'});
          }
          continue;
        }
        floors.push({...base,id:`${ROOM_FLOOR}${room}_${id(floors.length)}`,kind:'rectangle',name:'Room floor',x:round6((rect.c0*cell+w/2)/10),
          y:round6((rect.r0*cell+h/2)/height*100),size:round6(h/10),aspect:round6(w/h),fill:fills.get(room)||style.floor,stroke:fills.get(room)||style.floor,width:1});
      }
    }
    const edges = wallEdges(cells,spec,height,doors,Boolean(outline));
    const walls=wallLines(outline ? joinRail(edges, outline, cell, rooms) : edges).map((line,i)=>pathObject(line,height,{...base,id:ROOM_WALL+id(i),
      name:'Room wall',fill:'none',stroke:style.wall,width:style.width,height:style.height,cap:'square',join:'miter'}));
    return {floors,walls};
  }
  /* The room tool's own objects replaced by `made`: floors where the first
     old floor stood (or under everything), walls where the first old wall
     stood (or over everything). `scope` keeps the room tool to one drawing
     layer: rooms on other floors of the scene stay as they are. */
  function replaceRooms(items,made,scope=()=>true){
    const floor=item=>isFloor(item)&&scope(item),wall=item=>isWall(item)&&scope(item),mine=item=>floor(item)||wall(item);
    const kept=items.filter(item=>!mine(item));
    const slot=index=>items.slice(0,index).filter(item=>!mine(item)).length;
    const floorAt=items.findIndex(floor),wallAt=items.findIndex(wall);
    const floorSlot=floorAt<0?0:slot(floorAt),wallSlot=wallAt<0?kept.length:slot(wallAt);
    const out=[];
    for(let i=0;i<=kept.length;i++){
      if(i===floorSlot)out.push(...made.floors);
      if(i===wallSlot)out.push(...made.walls);
      if(i<kept.length)out.push(kept[i]);
    }
    return out;
  }
  /* The floor's edge nearest a point, within about half a cell, whether a
     wall or a doorway stands on it now: where the room tool's click puts or
     takes away a door. */
  function nearestEdge(cells,spec,height,at,aboard=false){
    const {cell}=gridSize(spec,height);
    let best=null;
    for(const e of wallEdges(cells,spec,height,[],aboard)){
      const d=Math.hypot((e[0]+e[2])/2-at.x,(e[1]+e[3])/2-at.y);
      if(d<cell*.6&&(!best||d<best.d))best={edge:e,d};
    }
    return best?.edge||null;
  }
  /* The floor's edges a drag runs along: from `start` to `end` on one
     wall's line (both within a third of a cell of it), every edge on that
     line, walled or a doorway, that the drag passes; null when the drag
     does not run along a wall. Where the room tool's drag puts doors. */
  function edgesAlong(cells,spec,height,start,end,aboard=false){
    const {cell}=gridSize(spec,height),flat=Math.abs(end.x-start.x)>=Math.abs(end.y-start.y);
    const line=Math.round((flat?start.y:start.x)/cell)*cell;
    if(Math.abs((flat?start.y:start.x)-line)>cell/3||Math.abs((flat?end.y:end.x)-line)>cell/3)return null;
    const lo=Math.min(flat?start.x:start.y,flat?end.x:end.y),hi=Math.max(flat?start.x:start.y,flat?end.x:end.y);
    const edges=wallEdges(cells,spec,height,[],aboard).filter(e=>{
      if((Math.abs(e[1]-e[3])<1e-6)!==flat||Math.abs((flat?e[1]:e[0])-line)>1e-6)return false;
      const mid=flat?(e[0]+e[2])/2:(e[1]+e[3])/2;
      return mid>lo-cell/2&&mid<hi+cell/2;
    });
    return edges.length?edges:null;
  }
  /* The Door standing across this edge, if any. */
  function doorAcross(items,edge,spec,height){
    const cell=cellOf(spec);
    return items.find(item=>item.kind==='door'&&opens(item,edge,cell,height))||null;
  }
  /* A Door filling one cell's side, its leaf on the edge and its swing
     falling into the floor. */
  function doorOn(edge,spec,height,cells,defaults){
    const cell=cellOf(spec),style=roomStyle(spec),size=cell/10,offset=.89*size*5;
    const [x1,y1,x2,y2]=edge,mx=(x1+x2)/2,my=(y1+y2)/2,flat=Math.abs(y1-y2)<1e-6;
    const probe=flat?[mx,my+cell/2]:[mx+cell/2,my];
    const after=cells.has(Math.floor(probe[0]/cell)+','+Math.floor(probe[1]/cell));
    // The leaf lies `offset` below the object's centre, turned with it.
    const angle=flat?(after?180:0):(after?90:-90);
    const a=angle*Math.PI/180,x=mx+offset*Math.sin(a),y=my-offset*Math.cos(a);
    return {...JSON.parse(JSON.stringify(defaults)),kind:'door',name:'Door',x:round6(x/10),y:round6(y/height*100),
      size:round6(size),angle,fill:style.door,stroke:style.wall,width:2,door_state:'closed'};
  }

  /* Each room's floor colour, from its floor objects. */
  function roomFills(items){
    const fills=new Map();
    for(const item of items)if(isFloor(item)&&!fills.has(roomOf(item)))fills.set(roomOf(item),item.fill);
    return fills;
  }

  /* ---- A cave on the grid, shaped by its rock (world/battle_ground.py
     cave): karst dissolves into rounded chambers joined by wide passages,
     a lava tube runs long and sinuous with chambers off it, a fissure is a
     zigzag of narrow cracks. Two masonry rooms open off it by doors: the
     old dungeon. The floor is the room tool's, so it stays editable. ---- */
  function seeded(seed){
    let a=seed>>>0;
    return ()=>{
      a=(a+0x6D2B79F5)>>>0;
      let t=a;
      t=Math.imul(t^t>>>15,t|1);
      t^=t+Math.imul(t^t>>>7,t|61);
      return ((t^t>>>14)>>>0)/4294967296;
    };
  }
  function caveCells(spec,height,kind,seed){
    const {cell,cols,rows}=gridSize(spec,height),rand=seeded(seed),cells=new Map();
    const span=(lo,hi)=>lo+rand()*(hi-lo),inGrid=(c,r)=>c>=1&&r>=1&&c<cols-1&&r<rows-1;
    function disc(x,y,radius,rough=.35){
      for(let r=Math.floor(y-radius-1);r<=Math.ceil(y+radius+1);r++){
        for(let c=Math.floor(x-radius-1);c<=Math.ceil(x+radius+1);c++){
          if(inGrid(c,r)&&Math.hypot(c+.5-x,r+.5-y)<=radius+(rand()-.5)*rough)cells.set(c+','+r,'cave');
        }
      }
    }
    function passage(a,b,radius,bend=0){
      const length=Math.hypot(b[0]-a[0],b[1]-a[1]),steps=Math.max(2,Math.ceil(length*2)),sway=(rand()-.5)*bend;
      const nx=-(b[1]-a[1])/(length||1),ny=(b[0]-a[0])/(length||1);
      for(let i=0;i<=steps;i++){
        const t=i/steps,off=Math.sin(t*Math.PI)*sway;
        disc(a[0]+(b[0]-a[0])*t+nx*off,a[1]+(b[1]-a[1])*t+ny*off,radius,.2);
      }
    }
    const small=Math.min(cols,rows),chambers=[];
    if(kind==='karst'){
      const count=Math.max(3,Math.round(cols*rows/240)),gap=small/4;
      for(let tries=0;chambers.length<count&&tries<500;tries++){
        const p=[span(4,cols-4),span(4,rows-4)];
        if(chambers.every(q=>Math.hypot(q[0]-p[0],q[1]-p[1])>gap))chambers.push(p);
      }
      chambers.forEach((p,i)=>{
        disc(p[0],p[1],span(2.2,Math.max(2.8,small/8)),.9);
        if(!i)return;
        const near=chambers.slice(0,i).reduce((best,q)=>Math.hypot(q[0]-p[0],q[1]-p[1])<Math.hypot(best[0]-p[0],best[1]-p[1])?q:best);
        passage(near,p,1.1,small/5);
      });
      // Water-worn: a gap nearly ringed by floor is floor too.
      for(let pass=0;pass<2;pass++){
        const add=[];
        for(let r=1;r<rows-1;r++)for(let c=1;c<cols-1;c++){
          if(cells.has(c+','+r))continue;
          let n=0;
          for(let dr=-1;dr<=1;dr++)for(let dc=-1;dc<=1;dc++)if((dr||dc)&&cells.has((c+dc)+','+(r+dr)))n++;
          if(n>=5)add.push(c+','+r);
        }
        for(const key of add)cells.set(key,'cave');
      }
    }else if(kind==='lava-tube'){
      const across=cols>=rows,long=across?cols:rows,short=across?rows:cols,radius=Math.max(1.4,short/14);
      let along=2,side=short/2,heading=0;
      const at=()=>across?[along,side]:[side,along];
      let last=at();
      while(along<long-3){
        along+=2;
        heading=Math.max(-.9,Math.min(.9,heading+(rand()-.5)*.6));
        side=Math.max(radius+3,Math.min(short-radius-3,side+heading*2));
        const next=at();
        passage(last,next,radius);
        last=next;
        if(rand()<.14)chambers.push(next);
      }
      if(chambers.length<2)chambers.push(at());
      for(const p of chambers)disc(p[0],p[1],radius*1.8,.7);
    }else{
      let p=[span(3,5),span(rows/3,rows*2/3)],heading=span(-.5,.5);
      chambers.push(p);
      while(p[0]<cols-6){
        heading=Math.max(-1.1,Math.min(1.1,heading+(rand()<.5?-1:1)*span(.5,1)));
        const length=span(3,7),next=[Math.min(cols-3,p[0]+Math.cos(heading)*length),Math.max(3,Math.min(rows-4,p[1]+Math.sin(heading)*length))];
        passage(p,next,.75);
        if(rand()<.25){
          const branch=[Math.min(cols-3,next[0]+span(0,4)),Math.max(3,Math.min(rows-4,next[1]+span(-6,6)))];
          passage(next,branch,.7);
        }
        p=next;
        if(rand()<.3)chambers.push(p);
      }
      for(const q of chambers)disc(q[0],q[1],span(1.4,2.3),.5);
    }
    // Only the largest connected floor is kept.
    const seen=new Set();
    let best=[];
    for(const start of cells.keys()){
      if(seen.has(start))continue;
      const part=[start];
      seen.add(start);
      for(let i=0;i<part.length;i++){
        const [c,r]=part[i].split(',').map(Number);
        for(const [dc,dr] of [[1,0],[-1,0],[0,1],[0,-1]]){
          const key=(c+dc)+','+(r+dr);
          if(cells.has(key)&&!seen.has(key)){seen.add(key);part.push(key);}
        }
      }
      if(part.length>best.length)best=part;
    }
    const kept=new Set(best);
    for(const key of [...cells.keys()])if(!kept.has(key))cells.delete(key);
    // The old dungeon: two masonry rooms beside the cave, a door into each.
    const doors=[],vaults=[];
    for(const name of ['vault1','vault2']){
      for(let tries=0;tries<400;tries++){
        const w=Math.round(span(3,6)),h=Math.round(span(3,5)),c0=Math.floor(span(1,cols-w-1)),r0=Math.floor(span(1,rows-h-1));
        let clear=true;
        for(let r=r0-1;r<=r0+h&&clear;r++)for(let c=c0-1;c<=c0+w&&clear;c++){
          const owner=cells.get(c+','+r),edge=r===r0-1||r===r0+h||c===c0-1||c===c0+w;
          if(owner&&(!edge||owner!=='cave'))clear=false;
        }
        if(!clear)continue;
        const ways=[];
        for(let r=r0;r<r0+h;r++)for(let c=c0;c<c0+w;c++){
          for(const [dc,dr] of [[1,0],[-1,0],[0,1],[0,-1]]){
            const nc=c+dc,nr=r+dr;
            if(nc>=c0&&nc<c0+w&&nr>=r0&&nr<r0+h)continue;
            if(cells.get(nc+','+nr)!=='cave')continue;
            ways.push(dc?[Math.max(c,nc)*cell,r*cell,Math.max(c,nc)*cell,(r+1)*cell]:[c*cell,Math.max(r,nr)*cell,(c+1)*cell,Math.max(r,nr)*cell]);
          }
        }
        if(!ways.length)continue;
        for(let r=r0;r<r0+h;r++)for(let c=c0;c<c0+w;c++)cells.set(c+','+r,name);
        doors.push(ways[Math.floor(rand()*ways.length)]);
        vaults.push({name,x:(c0+w/2)*cell,y:(r0+h/2)*cell,w:w*cell,h:h*cell});
        break;
      }
    }
    // Dressing the rock leaves on the cave floor, and the dungeon's own.
    const floor=[...cells].filter(([,room])=>room==='cave').map(([key])=>key.split(',').map(Number));
    const spot=()=>{const [c,r]=floor[Math.floor(rand()*floor.length)];return {x:(c+.5)*cell,y:(r+.5)*cell};};
    const dressing=[];
    if(kind==='karst'){
      const [c,r]=chambers[0].map(Math.floor);
      dressing.push({kind:'pond',name:'Cave pool',x:(c+.5)*cell,y:(r+.5)*cell,cells:2.4,fill:'#5f8590'});
      for(let i=0;i<Math.max(4,Math.round(floor.length/30));i++)dressing.push({kind:'pillar',name:'Stalagmite',...spot(),cells:.6,fill:'#d9ccb0'});
    }else if(kind==='lava-tube'){
      for(let i=0;i<Math.max(3,Math.round(floor.length/45));i++)dressing.push({kind:'rubble',name:'Fallen lava crust',...spot(),cells:1.2,fill:'#4a4448'});
    }else{
      for(let i=0;i<Math.max(3,Math.round(floor.length/30));i++)dressing.push({kind:'boulder',name:'Fallen boulder',...spot(),cells:span(.8,1.3)});
    }
    if(vaults[0]){
      const v=vaults[0];
      dressing.push({kind:'sarcophagus',x:v.x,y:v.y,cells:Math.min(2,v.h/cell-1)});
      dressing.push({kind:'brazier',x:v.x-v.w/2+cell*.6,y:v.y-v.h/2+cell*.6,cells:.8},{kind:'brazier',x:v.x+v.w/2-cell*.6,y:v.y-v.h/2+cell*.6,cells:.8});
    }
    if(vaults[1]){
      const v=vaults[1];
      dressing.push({kind:'chest',x:v.x,y:v.y-v.h/2+cell*.7,cells:1},{kind:'crate',x:v.x-v.w/2+cell*.6,y:v.y+v.h/2-cell*.6,cells:1},
        {kind:'barrel',x:v.x+v.w/2-cell*.6,y:v.y+v.h/2-cell*.6,cells:.9});
    }
    return {cells,doors,vaults,dressing};
  }
  const CAVE_FLOOR={karst:'#a99c84',['lava-tube']:'#6f666a',fissure:'#968e80'};

  /* ---- Furnishing a room by what it is for, as Dungeon Alchemist does:
     the pieces stand along the walls and down the middle of the box the
     room tool drew (whole cells, sheet units). Each piece is {kind, x, y,
     cells, angle}; a room too small for a piece goes without it. ---- */
  const ROOM_USES=['tavern','bedroom','library','storeroom','shrine','guardroom','kitchen','throne','crypt','forge','mine'];
  function furnish(use,box,cell,seed=1){
    const rand=seeded(seed),out=[];
    const cols=Math.round((box.right-box.left)/cell),rows=Math.round((box.bottom-box.top)/cell);
    if(!ROOM_USES.includes(use)||cols<2||rows<2)return out;
    const at=(c,r)=>({x:box.left+c*cell,y:box.top+r*cell});
    const put=(kind,c,r,cells,angle=0)=>out.push({kind,...at(c,r),cells,angle});
    const midC=cols/2,midR=rows/2;
    // Along the top wall, every `step` cells, inside its ends.
    const alongTop=(kind,cells,step,depth=.7)=>{for(let c=step/2+.5;c<cols-.5;c+=step)put(kind,c,depth,cells);};
    if(use==='tavern'){
      if(cols>=6)put('table_long',Math.min(cols-2,midC+cols/4),.9,3);
      put('fireplace',Math.max(1.5,cols/4),.8,2);
      for(let r=2.5;r<rows-1;r+=3)for(let c=2;c<cols-1;c+=3.5){
        put('table_round',c,r,1.6);
        for(const [dc,dr] of [[-1.2,0],[1.2,0],[0,-1.2],[0,1.2]])if(c+dc>.4&&c+dc<cols-.4&&r+dr>.4&&r+dr<rows-.4)put('stool',c+dc,r+dr,.55);
      }
      put('barrel',cols-.6,rows-.6,.9);put('barrel',cols-1.6,rows-.6,.9);
    }else if(use==='bedroom'){
      for(let c=1;c<cols;c+=2)put('bed',c,1.25,2);
      if(rows>=4)put('rug',midC,rows-1.4,Math.min(3,cols-1));
      put('chest',cols-.6,rows-.6,1,90);
    }else if(use==='library'){
      alongTop('bookshelf',2,2.2,.55);
      if(rows>=4)for(let c=1.2;c<cols-.5;c+=2.2)put('bookshelf',c,rows-.55,2,180);
      if(rows>=4&&cols>=4){
        put('table_long',midC,midR,Math.min(3,cols-2));
        for(const dc of [-1,0,1])if(Math.abs(dc)<cols/2-1)for(const [dr,angle] of [[-.8,0],[.8,180]])put('chair',midC+dc,midR+dr,.7,angle);
      }
    }else if(use==='storeroom'){
      for(let c=.6;c<cols;c+=1)if(rand()<.75)put(rand()<.5?'crate':'barrel',c,.6,rand()<.5?1:.9);
      for(let c=.6;c<cols;c+=1)if(rows>=3&&rand()<.55)put(rand()<.6?'crate':'barrel',c,rows-.6,1);
      if(cols>=3&&rows>=3)put('chest',midC,midR,1);
    }else if(use==='shrine'){
      put('altar',midC,1,2);
      put('brazier',Math.max(.6,midC-2),.7,.9);put('brazier',Math.min(cols-.6,midC+2),.7,.9);
      if(rows>=4)put('rug',midC,midR+.5,Math.min(rows-2,3),90);
      for(let r=2.5;r<rows-.5;r+=2.5){if(cols>=5){put('pillar',1,r,1);put('pillar',cols-1,r,1);}}
    }else if(use==='guardroom'){
      put('table_round',midC,midR,1.6);
      for(const [dc,dr] of [[-1.2,0],[1.2,0],[0,1.2]])put('stool',midC+dc,midR+dr,.55);
      put('chest',.6,.6,1);put('crate',cols-.6,.6,1);
      if(cols>=4)put('bed',cols-.6,rows-1.1,2);
    }else if(use==='kitchen'){
      put('fireplace',midC,.8,2);
      if(rows>=4)put('table_long',midC,midR+.5,Math.min(3,cols-2));
      put('barrel',.6,rows-.6,.9);put('crate',cols-.6,rows-.6,1);put('barrel',.6,rows-1.6,.9);
    }else if(use==='throne'){
      put('throne',midC,.95,1.4);
      put('brazier',Math.max(.6,midC-1.8),.7,.9);put('brazier',Math.min(cols-.6,midC+1.8),.7,.9);
      if(rows>=4)put('rug',midC,midR+1,Math.min(rows-2,4),90);
      for(let r=2.5;r<rows-.5;r+=2.5){if(cols>=5){put('pillar',1,r,1);put('pillar',cols-1,r,1);}}
    }else if(use==='crypt'){
      for(let r=1.5;r<rows-.5;r+=3)for(let c=1.5;c<cols-.5;c+=2.5)put('sarcophagus',c,r,2);
      put('web',.75,.75,1.5);if(cols>=4)put('web',cols-.75,.75,1.5,90);
    }else if(use==='forge'){
      // The forge's fire on the far wall, braziers by it, a workbench in
      // the middle, a quench barrel and stock in the corners.
      put('fireplace',midC,.8,2);
      if(cols>=4){put('brazier',Math.max(.6,midC-1.8),.7,.9);put('brazier',Math.min(cols-.6,midC+1.8),.7,.9);}
      if(rows>=4)put('table_long',midC,midR+.5,Math.min(3,cols-2));
      put('barrel',.6,rows-.6,.9);put('crate',cols-.6,rows-.6,1);
      if(rows>=3)put('chest',cols-.6,midR,1,90);
    }else if(use==='mine'){
      // A worked gallery: timber props down both sides, an ore cart, spoil
      // heaps, fallen rock and stacked crates.
      for(let r=1;r<rows-.5;r+=2.5){if(cols>=4){put('pillar',.6,r,.7);put('pillar',cols-.6,r,.7);}}
      if(cols>=3&&rows>=3)put('wagon',midC,midR,Math.min(2,cols-2),rand()<.5?0:90);
      put('rubble',Math.max(1,cols*.25),Math.max(1,rows*.75),1.2,Math.round(rand()*360)-180);
      put('boulder',Math.min(cols-1,cols*.75),Math.max(.8,rows*.25),1);
      put('crate',cols-1.2,rows-.6,1);put('barrel',1.2,.6,.9);
    }
    // Nothing stands out past the room's walls.
    return out.filter(p=>p.x>box.left&&p.x<box.right&&p.y>box.top&&p.y<box.bottom);
  }

  /* ---- A dungeon from a sentence ("a flooded crypt of six rooms"): how
     many rooms, what they are for, and whether it is flooded or ruined are
     read from its words; the plan is laid on the grid as the room tool's
     own rooms, joined by one-cell corridors with a door wherever a corridor
     meets a room, so everything stays editable with the room tool. ---- */
  const NUMBERS={one:1,two:2,three:3,four:4,five:5,six:6,seven:7,eight:8,nine:9,ten:10,eleven:11,twelve:12,
    couple:2,few:3,several:5,many:8};
  /* A word and the room use or theme it names. */
  const DUNGEON_WORDS=[
    [/\b(crypts?|tombs?|catacombs?|ossuar(y|ies)|graves?|mausoleums?|barrows?)\b/,'crypt'],
    [/\b(shrines?|temples?|chapels?|altars?|sanctums?|sanctuar(y|ies)|monaster(y|ies))\b/,'shrine'],
    [/\b(librar(y|ies)|archives?|studies|study|scriptorium|wizard'?s?|mage'?s?|towers?)\b/,'library'],
    [/\b(barracks|guard ?rooms?|guards?|garrisons?|armou?r(y|ies)|forts?|fortress(es)?|outposts?)\b/,'guardroom'],
    [/\b(thrones?|throne ?rooms?|courts?|palaces?|castles?|keeps?|lords?|kings?|queens?)\b/,'throne'],
    [/\b(kitchens?|larders?|pantr(y|ies))\b/,'kitchen'],
    [/\b(store ?rooms?|stores|cellars?|vaults?|warehouses?|smugglers?'?|treasur(y|ies)|hoards?)\b/,'storeroom'],
    [/\b(taverns?|inns?|halls?|mead ?halls?)\b/,'tavern'],
    [/\b(bed ?rooms?|dormitor(y|ies)|quarters|cells?|prisons?|dungeon cells?)\b/,'bedroom'],
    [/\b(forges?|smith(y|ies)|smithing|foundr(y|ies)|anvils?|workshops?)\b/,'forge'],
    [/\b(mines?|mine ?shafts?|quarr(y|ies)|delvings?|diggings?|lodes?)\b/,'mine'],
  ];
  /* What else stands in a dungeon of each theme, in the order rooms take
     them after the ones the sentence names. A crypt is mostly crypts. */
  const DUNGEON_MIX={
    crypt:['crypt','shrine','crypt','storeroom','crypt','guardroom','crypt','library'],
    shrine:['library','bedroom','storeroom','kitchen','shrine','crypt'],
    library:['bedroom','storeroom','library','shrine','kitchen'],
    guardroom:['bedroom','storeroom','kitchen','guardroom','throne','crypt'],
    throne:['guardroom','tavern','kitchen','bedroom','storeroom','shrine','library'],
    kitchen:['storeroom','tavern','bedroom'],
    storeroom:['guardroom','storeroom','crypt','kitchen'],
    tavern:['kitchen','bedroom','bedroom','storeroom'],
    bedroom:['bedroom','guardroom','storeroom','kitchen'],
    forge:['storeroom','guardroom','bedroom','kitchen','mine'],
    mine:['mine','storeroom','guardroom','mine','bedroom','forge','kitchen'],
    dungeon:['guardroom','storeroom','crypt','shrine','library','throne','bedroom','kitchen'],
  };
  /* A room the sentence counts ("three bedrooms", "two cells", "a kitchen
     and a pantry"): the noun and the use its room is laid for. Only nouns
     that name one room are here; a dungeon's theme ("a wizard's tower",
     "the king's keep") is read from DUNGEON_WORDS and counts nothing. */
  const ROOM_NOUNS=[
    [/^(bed ?rooms?|cells?|dormitor(y|ies)|bunk ?rooms?|prison cells?|quarters)$/,'bedroom'],
    [/^(kitchens?|larders?|pantr(y|ies)|sculler(y|ies))$/,'kitchen'],
    [/^(store ?rooms?|cellars?|vaults?|treasur(y|ies)|warehouses?)$/,'storeroom'],
    [/^(crypts?|tombs?|ossuar(y|ies)|catacombs?|burial chambers?)$/,'crypt'],
    [/^(shrines?|chapels?|temples?|sanctums?|sanctuar(y|ies))$/,'shrine'],
    [/^(librar(y|ies)|stud(y|ies)|archives?|scriptori(a|um))$/,'library'],
    [/^(guard ?rooms?|barracks|armou?r(y|ies)|garrisons?)$/,'guardroom'],
    [/^(throne ?rooms?|audience chambers?)$/,'throne'],
    [/^(halls?|great halls?|mead ?halls?|dining halls?|taverns?|taprooms?|common rooms?)$/,'tavern'],
    [/^(forges?|smith(y|ies)|foundr(y|ies)|workshops?)$/,'forge'],
    [/^(mines?|mine ?shafts?|shafts?|galler(y|ies)|quarr(y|ies)|tunnels?)$/,'mine'],
  ];
  /* Words that end a count's reach: "two cells and a kitchen" counts the
     cells, then starts again at "a". */
  const COUNT_STOPS=new Set([',','and','or','of','with','the','in','on','at','to','but','where','under','beneath','below','above']);
  /* Every counted room in the sentence, in the order it names them. A
     count may stand a few words before its noun ("two damp cells", "a
     ruined wizard library"), and a two-word noun ("throne room") is read
     before the one word in it. */
  function countedRooms(words){
    const tokens=words.match(/[a-z0-9'-]+|,/g)||[],out=[];
    const countAt=i=>{
      const word=tokens[i];
      // A list counts its bare nouns once each: "a forge, barracks and a
      // throne room" is three rooms.
      if((word===','||word==='and')&&nounAt(i+1))return [1,i+1];
      if(word==='a'&&['couple','pair'].includes(tokens[i+1])&&tokens[i+2]==='of')return [2,i+3];
      if(/^\d{1,2}$/.test(word))return [Number(word),i+1];
      if(word==='a'||word==='an')return [1,i+1];
      if(Object.hasOwn(NUMBERS,word)&&!['couple','few','several','many'].includes(word))return [NUMBERS[word],i+1];
      return null;
    };
    const nounAt=j=>{
      for(const [length,candidate] of [[2,tokens[j]+' '+tokens[j+1]],[1,tokens[j]]]){
        const found=ROOM_NOUNS.find(([re])=>re.test(candidate));
        if(found)return [found[1],length];
      }
      return null;
    };
    for(let i=0;i<tokens.length;i++){
      const counted=countAt(i);
      if(!counted)continue;
      const [count,start]=counted;
      for(let j=start;j<tokens.length&&j<start+4;j++){
        if(COUNT_STOPS.has(tokens[j])||countAt(j))break;
        const noun=nounAt(j);
        if(noun){out.push({count,use:noun[0]});i=j+noun[1]-1;break;}
      }
    }
    return out;
  }
  const FLOODED=/\b(flooded|sunken|drowned|wet|waterlogged|submerged|underwater|sewers?|cistern)\b/;
  const RUINED=/\b(ruined|ruins?|collapsed|crumbling|abandoned|derelict|ancient|old|broken)\b/;
  const SMALL=/\b(small|little|tiny)\b/,LARGE=/\b(large|big|huge|vast|sprawling|great)\b/;
  /* Words that carry no room of their own: the sentence's grammar, and
     the words for rooms and dungeons in general. */
  const PLAIN_WORDS=new Set(['a','an','the','some','its','their','his','her','my','our','your','is','are','has','have','that',
    'this','there','which','who','full','filled','half','partly','pair','room','rooms','chamber','chambers','dungeon',
    'dungeons','level','levels','floor','floors','place','one','for','by','from','into','through','beside','near','behind']);
  /* The words of the sentence the reading made nothing of, in order: not a
     count, a room, a theme, flooded, ruined or a size, nor plain grammar. */
  function unreadWords(words){
    const tokens=[...words.matchAll(/[a-z0-9'-]+/g)],known=new Array(words.length).fill(false);
    const mark=(start,length)=>{for(let k=start;k<start+length;k++)known[k]=true;};
    for(const re of [...DUNGEON_WORDS.map(([re])=>re),FLOODED,RUINED,SMALL,LARGE])
      for(const found of words.matchAll(new RegExp(re.source,'g')))mark(found.index,found[0].length);
    tokens.forEach((token,i)=>{
      const pair=tokens[i+1]?token[0]+' '+tokens[i+1][0]:null;
      if(pair&&ROOM_NOUNS.some(([re])=>re.test(pair))){mark(token.index,token[0].length);mark(tokens[i+1].index,tokens[i+1][0].length);}
      else if(ROOM_NOUNS.some(([re])=>re.test(token[0])))mark(token.index,token[0].length);
    });
    const plain=part=>!part||PLAIN_WORDS.has(part)||COUNT_STOPS.has(part)||/^\d+$/.test(part)||Object.hasOwn(NUMBERS,part);
    const out=[];
    for(const token of tokens){
      const word=token[0].replace(/^'+|'+$/g,'');
      if(known[token.index]||word.split('-').every(plain)||out.includes(word))continue;
      out.push(word);
    }
    return out;
  }
  function readDungeon(text){
    const words=String(text||'').toLowerCase();
    // A total the sentence states ("of six rooms", "ten chambers", "a
    // three-room shrine"), and the rooms it counts one kind at a time.
    let total=0;
    const stated=/\b(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|couple|few|several|many)(?:[\s-]+\w+){0,2}?[\s-]+(rooms?|chambers?)\b/.exec(words)
      ||/\b(?:of|with)\s+(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|several|many|a few)\b(?![\s-]+[a-z]+)/.exec(words);
    if(stated){const word=stated[1].replace('a few','few');total=/^\d+$/.test(word)?Number(word):NUMBERS[word];}
    const counted=countedRooms(words),sum=counted.reduce((n,row)=>n+row.count,0);
    // Each room or theme the sentence names, in the order it names them.
    const named=[];
    for(const [pattern,use] of DUNGEON_WORDS){const at=words.search(pattern);if(at>=0)named.push([at,use]);}
    named.sort((a,b)=>a[0]-b[0]);
    // One room named with "a" is usually the place itself ("a crypt", "a
    // smugglers' cellar"), not its only room; two or more counted rooms
    // are the plan ("three bedrooms, two cells, a kitchen and a pantry"),
    // and then a room it only names ("a dwarven mine with a forge and
    // barracks") is one of its rooms too.
    const plan=counted.length>1||counted.some(row=>row.count>1);
    const alsoNamed=plan?named.filter(([,use])=>!counted.some(row=>row.use===use)).length:0;
    let rooms=Math.max(total,plan?sum+alsoNamed:0);
    if(!rooms)rooms=SMALL.test(words)?3:LARGE.test(words)?9:5;
    rooms=Math.max(1,Math.min(12,rooms));
    // Each room the sentence counts comes first, as many as it says; then
    // each room or theme it only names; the theme's mix fills the rest.
    const theme=named[0]?.[1]||'dungeon',mix=DUNGEON_MIX[theme],uses=[];
    if(plan)for(const row of counted)for(let i=0;i<row.count;i++)uses.push(row.use);
    for(const [,use] of named)if(!uses.includes(use))uses.push(use);
    for(let i=0;uses.length<rooms;i++)uses.push(mix[i%mix.length]);
    // What it understood but has no room for (more than twelve rooms, or
    // more than its stated total), and the words it made nothing of.
    return {rooms,theme,uses:uses.slice(0,rooms),left:uses.slice(rooms),unread:unreadWords(words),
      flooded:FLOODED.test(words),ruined:RUINED.test(words)};
  }
  /* The plan for that sentence on this scene's grid. Rooms are boxes of
     whole cells with at least a cell between them, joined nearest-first
     (a spanning tree) and once more across, so the dungeon has a loop. */
  function siteSvg(objects, spec, height) {
    const cell = cellOf(spec);
    const colour = (value, fallback) => /^#[a-f0-9]{6}$/i.test(value || '') ? value : fallback;
    const shapes = objects.flatMap(item => {
      const x = Number(item.x) * 10, y = Number(item.y) * height / 100;
      const size = Number(item.size) * 10;
      if (![x,y,size].every(Number.isFinite)) return [];
      if (isFloor(item)) {
        const w = size * (Number(item.aspect) || 1);
        return [`<rect x="${x-w/2}" y="${y-size/2}" width="${w}" height="${size}" fill="${colour(item.fill, '#cbbfa8')}"/>`];
      }
      if (isWall(item) && Array.isArray(item.points)) {
        const points = item.points.map(([px,py]) => `${x+px*size/2},${y+py*size/2}`).join(' ');
        return [`<polyline points="${points}" fill="none" stroke="${colour(item.stroke, '#3b3128')}" stroke-width="${Number(item.width) || 1}"/>`];
      }
      if (item.kind === 'door') {
        const offset = .445 * size;
        return [`<path d="M${-size/2},${offset}h${size}" transform="translate(${x} ${y}) rotate(${Number(item.angle)||0})" stroke="#8a6440" stroke-width="3"/>`];
      }
      return [];
    });
    if (!shapes.length) return '';
    const grid = `<defs><pattern id="grid" width="${cell}" height="${cell}" patternUnits="userSpaceOnUse"><path d="M${cell},0H0V${cell}" fill="none" stroke="#403a33" stroke-opacity=".25"/></pattern></defs>`;
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 ${height}">${grid}${shapes.join('')}<rect width="1000" height="${height}" fill="url(#grid)"/></svg>`;
  }

  function sitePlan(worldId, articleId, kind, ground = {}) {
    let seed = 2166136261;
    for (const character of `${worldId}\u001f${articleId}\u001f${ground.realm_id ?? ""}`) {
      seed = Math.imul(seed ^ character.codePointAt(0), 16777619);
    }
    const rooms = 4 + (seed >>> 0) % 3;
    const wet = ground.water || ground.wetland ? 'flooded ' : '';
    const brief = {
      ruin: `an ancient ${wet}ruined keep of ${rooms} rooms`,
      temple: `a ${wet}shrine and crypt with ${rooms} rooms`,
      power: `a ${wet}shrine and library with ${rooms} rooms`,
    }[kind];
    const floors = new Map([
      ['river-valley irrigation', '#c3a57b'],
      ['maritime / archipelagic', '#b4b9ac'],
      ['highland basin', '#a9a59b'],
      ['monsoon delta', '#aa9278'],
    ]);
    return { seed: seed >>> 0, brief, floor: floors.get(ground.culture_environment) || null,
      cave: kind === 'cave' };
  }

  function dungeon(text,spec,height,seed=1){
    const brief=readDungeon(text),{cell,cols,rows}=gridSize(spec,height),rand=seeded(seed);
    const span=(lo,hi)=>lo+Math.floor(rand()*(hi-lo+1));
    const boxes=[],cells=new Map();
    // Rooms shrink to fit a crowded brief on a small grid.
    const room=Math.max(3,Math.min(7,Math.floor(Math.sqrt(cols*rows/(brief.rooms*3.2)))));
    for(let tries=0;boxes.length<brief.rooms&&tries<brief.rooms*400;tries++){
      const w=span(Math.max(2,room-2),room+1),h=span(Math.max(2,room-2),room);
      if(w+2>cols||h+2>rows)continue;
      const c0=span(1,cols-w-1),r0=span(1,rows-h-1);
      if(boxes.some(b=>c0<=b.c1+2&&c0+w-1>=b.c0-2&&r0<=b.r1+2&&r0+h-1>=b.r0-2))continue;
      boxes.push({c0,r0,c1:c0+w-1,r1:r0+h-1});
    }
    boxes.forEach((b,i)=>{for(let r=b.r0;r<=b.r1;r++)for(let c=b.c0;c<=b.c1;c++)cells.set(c+','+r,'d'+i);});
    const middle=b=>[Math.floor((b.c0+b.c1)/2),Math.floor((b.r0+b.r1)/2)];
    const links=[],joined=new Set([0]);
    while(joined.size<boxes.length){
      let best=null;
      for(const a of joined)for(let b=0;b<boxes.length;b++){
        if(joined.has(b))continue;
        const [ac,ar]=middle(boxes[a]),[bc,br]=middle(boxes[b]),d=Math.abs(ac-bc)+Math.abs(ar-br);
        if(!best||d<best.d)best={a,b,d};
      }
      links.push([best.a,best.b]);joined.add(best.b);
    }
    if(boxes.length>3){
      // One more passage, between two rooms not yet joined, for a loop.
      const a=span(0,boxes.length-1),b=(a+1+span(0,boxes.length-2))%boxes.length;
      if(!links.some(([x,y])=>(x===a&&y===b)||(x===b&&y===a)))links.push([a,b]);
    }
    // Corridors: L-shaped, one cell wide, all one hall. A door stands on
    // every side where the hall steps into a room.
    const doors=new Map(),HALL='hall';
    for(const [a,b] of links){
      const [ac,ar]=middle(boxes[a]),[bc,br]=middle(boxes[b]),path=[];
      const across=rand()<.5;
      let c=ac,r=ar;
      path.push([c,r]);
      const stepTo=(tc,tr)=>{while(c!==tc||r!==tr){if(c!==tc)c+=Math.sign(tc-c);else r+=Math.sign(tr-r);path.push([c,r]);}};
      if(across){stepTo(bc,ar);stepTo(bc,br);}else{stepTo(ac,br);stepTo(bc,br);}
      for(const [pc,pr] of path)if(!cells.has(pc+','+pr))cells.set(pc+','+pr,HALL);
      for(let i=1;i<path.length;i++){
        const [c1,r1]=path[i-1],[c2,r2]=path[i],o1=cells.get(c1+','+r1),o2=cells.get(c2+','+r2);
        if(o1===o2||(o1!==HALL&&o2!==HALL))continue;
        const edge=c1!==c2?[Math.max(c1,c2)*cell,r1*cell,Math.max(c1,c2)*cell,(r1+1)*cell]
          :[c1*cell,Math.max(r1,r2)*cell,(c1+1)*cell,Math.max(r1,r2)*cell];
        doors.set(edge.map(v=>v.toFixed(3)).join(','),edge);
      }
    }
    const rooms=boxes.map((b,i)=>({id:'d'+i,use:brief.uses[i]||'',box:{left:b.c0*cell,top:b.r0*cell,right:(b.c1+1)*cell,bottom:(b.r1+1)*cell}}));
    // A flooded dungeon has water standing in about half its rooms.
    const flooded=brief.flooded?rooms.filter((_,i)=>i%2===0).map(r=>r.box):[];
    // The rooms the grid had no space for, with the ones the reading had
    // no room for: said, not dropped in silence.
    const unlaid=[...brief.uses.slice(boxes.length),...brief.left];
    return {brief,cells,doors:[...doors.values()],rooms,flooded,unlaid};
  }

  return {validate,templates,layout,fit,fromGround,scaleLabel,aspect,ratio,named:Object.keys(canvases),snapToGrid,caveCells,CAVE_FLOOR,furnish,ROOM_USES,readDungeon,dungeon,sitePlan,siteSvg,
    rooms:{ROOM_FLOOR,ROOM_WALL,isFloor,isWall,inside,roomCells,layRoom,boxCells,floorRects,wallEdges,wallLines,roomObjects,
      replaceRooms,nearestEdge,edgesAlong,doorAcross,doorOn,roomStyle,roomFills}};
}));
