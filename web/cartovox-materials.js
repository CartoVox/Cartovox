/* SPDX-License-Identifier: MIT
 * Shared procedural materials. All coordinates before painting are in metres. */
(function(root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.CartoVoxMaterials = api;
})(globalThis, function() {
  'use strict';
  let records = new Map(), names = new Map(), painters = {}, loading;
  function validate(row) {
    if (!/^(ground|floor|wall|roof|water|paper|ink)\.[a-z][a-z-]*$/.test(row.id) ||
        row.family !== row.id.split('.')[0] || !row.label || !Number.isFinite(row.period_m) ||
        row.period_m <= 0 || !Array.isArray(row.tags) || !row.colours?.base) throw TypeError(row.id);
    return row;
  }
  function register(rows) {
    const next = new Map(), aliases = new Map();
    for (const row of rows) {
      validate(row);
      if (next.has(row.id)) throw TypeError(row.id);
      next.set(row.id, row);
      for (const [source,name] of Object.entries(row.legacy)) {
        const key = source+':'+name;
        if (aliases.has(key)) throw TypeError(key);
        aliases.set(key,row.id);
      }
      if (row.family === 'roof') aliases.set('roof:'+row.id.slice(5),row.id);
    }
    if (next.has('water.shallow')) {
      aliases.set('city:ripples','water.shallow#ripples');
      aliases.set('city:waterlines','water.shallow#lines');
    }
    records = next;
    names = aliases;
  }
  async function ready() {
    if (!records.size) await (loading ??= fetch('/materials/catalogue.json').then(r=>r.json()).then(register)
      .catch(e=>{loading=null;throw e;}));
  }
  function resolve(id, source='city') {
    const value = names.get(source+':'+id) ?? id;
    if (records.has(value) || (records.has('water.shallow') && /^water\.shallow#(lines|ripples)$/.test(value))) return value;
    throw RangeError(id);
  }
  function list({family,tags=[]}={}) {
    return [...records.values()].filter(r=>(!family || r.family===family) && tags.every(tag=>r.tags.includes(tag)));
  }
  function install(generators) {
    for (const name of ['raster','vector','variation','iso','bake'])
      if (typeof generators[name] !== 'function') throw TypeError(name);
    painters = generators;
  }
  function draw(name) {
    return (id,...args) => {
      if (!painters[name]) throw TypeError(name);
      return painters[name](resolve(id),...args);
    };
  }
  // world/paper_texture.py, including the offset on negative lattice coordinates.
  function hash(x,y,seed){
    let h=(Math.imul(x,374761393)+Math.imul(y,668265263)+Math.imul(seed,2246822519))>>>0;
    h=Math.imul(h^(h>>>13),1274126177);
    return ((h^(h>>>16))>>>0)/4294967295;
  }
  const smooth=t=>t*t*(3-2*t);
  const lerp=(a,b,t)=>a+(b-a)*t;
  function valueNoise(x,y,cell,seed=0){
    const u=x/cell,v=y/cell,i=Math.floor(u),j=Math.floor(v);
    const a=i+1048576,b=j+1048576,t=smooth(u-i);
    return lerp(lerp(hash(a,b,seed),hash(a+1,b,seed),t),
                lerp(hash(a,b+1,seed),hash(a+1,b+1,seed),t),smooth(v-j));
  }
  function fbm(x,y,cell,seed=0,octaves=4){
    let sum=0,norm=0,weight=1;
    for(let i=0;i<octaves;i++){
      sum+=weight*valueNoise(x,y,cell,seed+101*i);
      norm+=weight;weight*=.5;cell=Math.max(cell/2,.75);
    }
    return sum/norm;
  }
  function variation(id,{seed=0}={}){
    const periodM=records.get(id.split('#')[0]).period_m*8;
    // Never use the screen or the tile number as the origin of the wash.
    const sample=(x,y)=>[
      (fbm(x,y,periodM/5,seed)-.5)*.38,
      (valueNoise(x,y,periodM/4,seed+33)-.5)*.12,
      fbm(x,y,periodM/10,seed+71,2),
    ];
    return {periodM,sample};
  }

  const rgb=hex=>[1,3,5].map(i=>parseInt(hex.slice(i,i+2),16));
  const hex=values=>'#'+values.map(v=>Math.max(0,Math.min(255,Math.round(v))).toString(16).padStart(2,'0')).join('');
  function mix(a,b,t){
    const other=rgb(b);
    return hex(rgb(a).map((v,i)=>lerp(v,other[i],t)));
  }
  function colours(id,look){
    const name=id.split('#')[0],row=records.get(name),p=look.palette||look;
    const custom=look.materials?.[name]??(row.family==='roof'?look.materials?.[name.slice(5)]:null);
    const base=(typeof custom==='string'?custom:custom?.base)||p[row.colours.base.slice(8)]||
      (row.family==='water'?p.water:row.family==='floor'?p.road:p.land);
    const dark=key=>custom?.[key]||hex(rgb(base).map(v=>v*(1-row.colours[key][2])));
    return {base,shade:dark('shade'),line:dark('line'),light:mix(base,p.paper,.55),ink:p.ink};
  }

  // A material is a collection of paths in metres. A scene bakes several
  // repeats at once, so adjacent stones and boards have independent wear.
  // The city library supplies its sparse line-work when loaded. A scene
  // does not need the city painter (and its workers never need the studio).
  let cityMarks;
  function registerCityVectors(build){cityMarks=build;}
  function vector(id,{look,seed=0,span=1,detail,key}={}){
    if(cityMarks&&(detail==='screen'||detail==='print')){
      const alias=({'water.shallow#lines':'waterlines','water.shallow#ripples':'ripples'})[id]||records.get(id)?.legacy.city;
      if(alias)return cityMarks(look,alias,key||`${look.id}/${alias}`,seed);
    }
    const {family,period_m:unit}=records.get(id.split('#')[0]);
    const size=unit*span,c=colours(id,look),marks=[];
    const kind=id.split('.')[1],rng=()=>hash(++n,23,seed);
    let n=0;
    const jitter=a=>(rng()*2-1)*a;
    const paths=(rings,stroke,width,alpha=1)=>marks.push({kind:'lines',rings,stroke,width,alpha});
    const polygons=(rings,fill,alpha=1)=>marks.push({kind:'polygons',rings,fill,alpha});
    const dots=(points,fill,alpha=1)=>marks.push({kind:'circles',points,fill,alpha});
    const scatter=(count,fn)=>{
      const arr=[];
      for(let i=0;i<count*span*span;i++)arr.push(fn(rng()*size,rng()*size));
      return arr;
    };
    const plank=['planks','deck','palisade','shingle','timber-frame','herringbone'].includes(kind);
    const stone=['cobbles','flags','tiles','mosaic','marble','ashlar','brick','rubble','tile','slate','tatami'].includes(kind);
    if(stone||plank){
      const round=['cobbles','rubble'].includes(kind),brick=kind==='brick';
      const rows=(plank?7:round||brick?5:kind==='tatami'?2:kind==='mosaic'?9:4)*span+1;
      const tones=[[],[],[],[],[]],highlights=[],grain=[],nails=[];
      const pitch=size/rows,ratio=plank?5:brick?2:round?1:1.27;
      // Random courses whose total height is exactly the repeat. Each
      // course closes on itself, even where a long board straddles x=0.
      const heights=Array.from({length:rows},()=>1+jitter(plank?.08:.22));
      const scale=size/heights.reduce((a,b)=>a+b);
      // Vary both edges of a stone course together. They follow the same
      // periodic ridge, so mortar wanders without opening holes at a seam.
      const bed=x=>plank?0:pitch*(.14*Math.sin(6*Math.PI*x/size)+.06*Math.sin(10*Math.PI*x/size+seed));
      let y=pitch*.47;
      for(const factor of heights){
        const tall=factor*scale;
        let x=rng()*size,remaining=size;
        while(remaining>0){
          let w=pitch*ratio*(1+jitter(.31));
          if(remaining-w<pitch*ratio*.62)w=remaining;
          const gap=Math.min(w,tall)*(round?.055:plank?.024:.03);
          const a=x+gap,b=y+gap,d=x+w-gap,e=y+tall-gap;
          const r=Math.min(w,tall)*(round?.22:plank?0:.055)*(1+jitter(.4));
          const ring=[[a+r,b],[d-r,b],[d,b+r],[d,e-r],[d-r,e],[a+r,e],[a,e-r],[a,b+r]];
          if(!plank)for(const p of ring)p[1]+=bed(p[0]);
          tones[Math.floor(rng()*tones.length)].push(ring);
          highlights.push([ring[7],ring[0],ring[1]]);
          if(plank){
            for(const f of [.29,.67]){
              const v=y+tall*(f+jitter(.12));
              grain.push([[a+tall*.3,v],[a+w*.35,v+jitter(.1)*tall],[d-tall*.3,v+jitter(.06)*tall]]);
            }
            nails.push([a+tall*.15,y+tall*.5,tall*.045],[d-tall*.15,y+tall*.5,tall*.045]);
          }else if(rng()<.22){
            const z=x+w*rng()*.5+w*.2;
            grain.push([[z,b],[z+tall*.12,b+tall*.2],[z+tall*.08,b+tall*.35]]);
          }
          x+=w;remaining-=w;
        }
        y+=tall;
      }
      polygons([[[0,0],[size,0],[size,size],[0,size]]],c.line,.61);
      tones.forEach((rings,i)=>polygons(rings,i<2?mix(c.base,c.shade,.65-i*.34):mix(c.base,c.light,(i-2)*.22)));
      paths(highlights,c.light,pitch*.035,.64);
      paths(grain,c.line,pitch*.032,.43);
      if(nails.length)dots(nails,c.line,.85);
    }else if(id==='water.ice'||id==='water.lava'){
      // Fractures in the ice, or the hotter seams in cooling lava.
      const cracks=scatter(6,(x,y)=>{
        const sign=rng()<.5?1:-1;
        return [[x,y],[x+unit*.11,y+sign*unit*.12],[x+unit*.24,y+sign*unit*.11],
          [x+unit*.31,y+sign*unit*.22]];
      });
      paths(cracks,c.line,unit*.035,.5);
      paths(cracks,c.light,unit*.014,.95);
    }else if(family==='water'||kind==='sand'){
      // Broken wavelets, with a shadow under each bright crest.
      const waves=scatter(kind==='sand'?18:24,(x,y)=>{
        const w=unit*(.055+rng()*.14),d=unit*(.006+rng()*.015);
        return [[x,y],[x+w*.3,y-d],[x+w*.55,y-d*.8],[x+w,y+d*.4]];
      });
      paths(waves.map(r=>r.map(([x,y])=>[x,y+unit*.012])),c.shade,unit*.009,.32);
      paths(waves,c.light,unit*.008,kind==='sand'?.48:.84);
      dots(scatter(52,(x,y)=>[x,y,unit*(.002+.005*rng())]),c.line,.23);
    }else if(['grass','turf','garden','vines','furrows','thatch'].includes(kind)){
      const blades=scatter(80,(x,y)=>{
        const h=unit*(.02+.045*rng());
        return [[x-h*.44,y-h*.7],[x,y],[x+h*(.45+jitter(.38)),y-h]];
      });
      paths(blades,c.line,unit*.006,.52);
      paths(blades.slice(0,blades.length/2).map(r=>r.map(([x,y])=>[x+unit*.01,y])),c.light,unit*.005,.65);
    }else if(family==='ink'||kind==='grid'||kind==='lead'||kind==='copper'){
      const lines=[];
      for(let j=0;j<span*4;j++){
        const x=j*unit/4;
        lines.push([[x,0],[x+(kind.startsWith('hatch')?size:0),size]]);
        if(kind==='grid')lines.push([[0,x],[size,x]]);
      }
      paths(lines,c.ink,unit*.012,.5);
    }else{
      const big=['gravel','cave-rock'].includes(kind);
      for(const fill of [c.line,c.light,c.shade])dots(scatter(45,(x,y)=>[x,y,unit*(.003+rng()*(big?.04:.013))]),fill,.46);
      paths(scatter(9,(x,y)=>[[x,y],[x+unit*.045,y+jitter(unit*.015)],[x+unit*.087,y]]),c.line,unit*.005,.32);
    }
    return {periodM:size,size,marks,key};
  }

  function paint(ctx,{marks,size},pixels){
    const k=pixels/size;
    for(const mark of marks){
      // Group by mark, not by primitive. Repeat only the paths that meet
      // this tile. The opposite edge is drawn from the very same vertices.
      ctx.save();
      ctx.scale(k,k);
      ctx.globalAlpha=mark.alpha??1;
      ctx.lineJoin=ctx.lineCap='round';
      ctx.lineWidth=mark.width||1;
      ctx.beginPath();
      const pad=mark.width||0;
      if(mark.kind==='circles'){
        for(const [x,y,r] of mark.points){
          const a=r+pad;
          for(let u=x-a>0?x:x+size;u>=-a;u-=size)for(let v=y-a>0?y:y+size;v>=-a;v-=size){
            ctx.moveTo(u+r,v);ctx.arc(u,v,r,0,Math.PI*2);
          }
        }
      }else for(const ring of mark.rings){
        let x0=Infinity,x1=-Infinity,y0=Infinity,y1=-Infinity;
        for(const [x,y] of ring){x0=Math.min(x0,x);x1=Math.max(x1,x);y0=Math.min(y0,y);y1=Math.max(y1,y);}
        for(let dx=Math.floor((size-x0+pad)/size)*size;x1+dx>=-pad;dx-=size){
          for(let dy=Math.floor((size-y0+pad)/size)*size;y1+dy>=-pad;dy-=size){
            ctx.moveTo(ring[0][0]+dx,ring[0][1]+dy);
            for(let i=1;i<ring.length;i++)ctx.lineTo(ring[i][0]+dx,ring[i][1]+dy);
            if(mark.kind==='polygons')ctx.closePath();
          }
        }
      }
      if(mark.fill){ctx.fillStyle=mark.fill;ctx.fill();}
      if(mark.stroke){ctx.strokeStyle=mark.stroke;ctx.stroke();}
      ctx.restore();
    }
  }
  function canvas(side){
    const c=typeof document==='undefined'?new OffscreenCanvas(side,side):document.createElement('canvas');
    c.width=c.height=side;
    return c;
  }

  // A periodic wash. Sample in metres, smoothly joining translated copies
  // of the infinite field over the last quarter of this particular sheet.
  function wash(id,size,seed){
    const side=32,c=canvas(side+2),ctx=c.getContext('2d');
    const img=ctx.createImageData(c.width,c.height),data=img.data;
    const {sample}=variation(id,{seed});
    for(let j=-1;j<=side;j++)for(let i=-1;i<=side;i++){
      const x=((i+side)%side+.5)/side,y=((j+side)%side+.5)/side;
      const sx=smooth(Math.max(0,4*x-3)),sy=smooth(Math.max(0,4*y-3));
      const row=v=>{
        const a=sample(x*size,v*size);
        if(!sx)return a;
        const b=sample((x-1)*size,v*size);
        return a.map((n,k)=>lerp(n,b[k],sx));
      };
      const a=row(y),b=sy?row(y-1):a;
      const tone=lerp(a[0],b[0],sy),hue=lerp(a[1],b[1],sy);
      const v=128+tone*216+(lerp(a[2],b[2],sy)-.5)*54;
      const idx=4*((j+1)*(side+2)+i+1);
      data[idx]=v+hue*105;data[idx+1]=v;data[idx+2]=v-hue*80;data[idx+3]=255;
    }
    ctx.putImageData(img,0,0);
    return c;
  }
  const cache=new Map();
  let pixels=0;
  function raster(id,options={}){
    const {look,seed=0,span=1,pxPerM=64,texture}=options;
    const c=colours(id,look);
    const periodM=texture?.size??records.get(id.split('#')[0]).period_m*span;
    const sizePx=2**Math.max(3,Math.min(10,Math.round(Math.log2(pxPerM*periodM))));
    const key=[id,texture?.key,look.id,...Object.values(c),span,sizePx,seed].join('/');
    if(cache.has(key)){
      const result=cache.get(key);
      cache.delete(key);cache.set(key,result);return result;
    }
    const result={sizePx,periodM,canvas:canvas(sizePx)},ctx=result.canvas.getContext('2d',{willReadFrequently:!texture});
    if(!texture){ctx.fillStyle=c.base;ctx.fillRect(0,0,sizePx,sizePx);}
    // Scene originals are sampled on a closed interval. The two edge
    // pixel centres represent the very same point in the periodic field.
    if(!texture)ctx.translate(.5,.5);
    paint(ctx,texture||vector(id,options),texture?sizePx:sizePx-1);
    if(!texture){
      const cloud=wash(id,periodM,seed);
      ctx.globalCompositeOperation='overlay';
      const k=(sizePx-1)/(cloud.width-2);
      ctx.drawImage(cloud,-k,-k,k*cloud.width,k*cloud.height);
      ctx.globalCompositeOperation='source-over';
      result.variation=cloud;
    }
    // Per worker, at most eight MiB of RGBA patterns plus the small wash.
    pixels+=sizePx*sizePx;
    while(cache.size>=64||pixels>2097152){
      const first=cache.keys().next().value;
      pixels-=cache.get(first).sizePx**2;cache.delete(first);
    }
    cache.set(key,result);
    return result;
  }
  // Scene tiles are opaque washes of one pigment. Across a tile the
  // brightness varies much more than hue. Keep the average RGB at each
  // brightness, including the look's shadows and highlights. This also
  // avoids a second bake at half resolution on a 256 KiB asset overflow.
  const crcTable=Uint32Array.from({length:256},(_,k)=>{
    for(let i=0;i<8;i++)k=k&1?0xedb88320^(k>>>1):k>>>1;
    return k>>>0;
  });
  function indexedPng(canvas){
    const n=canvas.width,rgba=canvas.getContext('2d').getImageData(0,0,n,n).data;
    const raw=new Uint8Array(n*(n+1)),sums=new Uint32Array(256*4);
    let j=0;
    for(let y=0,i=0;y<n;y++){
      j++; // PNG filter 0
      for(let x=0;x<n;x++,i+=4){
        const r=rgba[i],g=rgba[i+1],b=rgba[i+2],level=(3*r+4*g+b)>>3;
        raw[j++]=level;
        const p=4*level;
        sums[p]+=r;sums[p+1]+=g;sums[p+2]+=b;sums[p+3]++;
      }
    }
    const bytes=new Uint8Array(262144),view=new DataView(bytes.buffer);
    bytes.set([137,80,78,71,13,10,26,10]);let pos=8;
    function chunk(type,write){
      const start=pos+4;pos=start;
      for(let i=0;i<4;i++)bytes[pos++]=type.charCodeAt(i);
      write();
      view.setUint32(start-4,pos-start-4);
      let crc=-1;
      for(let k=start;k<pos;k++)crc=crcTable[(crc^bytes[k])&255]^(crc>>>8);
      view.setUint32(pos,~crc);pos+=4;
    }
    chunk('IHDR',()=>{
      view.setUint32(pos,n);view.setUint32(pos+4,n);
      bytes[pos+8]=8;bytes[pos+9]=3;pos+=13;
    });
    chunk('PLTE',()=>{
      for(let i=0;i<sums.length;i+=4)for(let c=0;c<3;c++)
        bytes[pos++]=Math.round(sums[i+c]/(sums[i+3]||1));
    });
    // RFC 1951 §3.2.6. One fixed block with literals and short runs
    // of identical neighbours only (distance 1, lengths 3…10).
    const reverse=x=>{
      let v=0;for(let i=0;i<9;i++){v=(v<<1)|(x&1);x>>=1;}return v;
    };
    const codes=Uint16Array.from({length:256},(_,v)=>v<144?reverse(48+v)>>1:reverse(256+v));
    let bits=3,count=3,a=1,b=0;
    const put=(v,length)=>{
      bits|=v<<count;count+=length;
      while(count>=8){bytes[pos++]=bits;bits>>>=8;count-=8;}
    };
    const start=pos;
    pos+=8;bytes[pos++]=120;bytes[pos++]=1;
    for(let i=0;i<raw.length;){
      const v=raw[i++];
      put(codes[v],v<144?8:9);
      let run=0;
      while(run<10&&raw[i+run]===v)run++;
      if(run>=3){put(reverse(run-2)>>2,12);i+=run;}
    }
    put(0,7);if(count)bytes[pos++]=bits;
    if(pos+20>bytes.length)return null;
    // Adler-32 of unfiltered bytes, including the row filter bytes.
    for(let i=0;i<raw.length;i++){a+=raw[i];b+=a;if(!(i&4095)){a%=65521;b%=65521;}}
    view.setUint32(pos,((b%65521)<<16)|(a%65521));pos+=4;
    const end=pos;pos=start;
    chunk('IDAT',()=>{pos=end;});
    chunk('IEND',()=>{});
    let binary='';
    for(let i=0;i<pos;i+=8192)binary+=String.fromCharCode(...bytes.subarray(i,Math.min(pos,i+8192)));
    return 'data:image/png;base64,'+btoa(binary);
  }
  function bake(id,{look,seed=0,pxPerSquare=64,squareFt=5,cells,span=4}={}){
    const metres=records.get(id.split('#')[0]).period_m*span;
    cells??=metres/(squareFt*.3048);
    const options={look,seed,span,pxPerM:Math.min(512,cells*pxPerSquare)/metres};
    let result=raster(id,options);
    if(result.baked)return {...result.baked,cells};
    const requested=result;
    let png=result.sizePx===512?indexedPng(result.canvas):result.canvas.toDataURL('image/png');
    // map_art.MAX_ASSET_BYTES applies to each embedded original.
    if(!png||png.length>349546){
      result=raster(id,{...options,pxPerM:256/metres});
      png=result.canvas.toDataURL('image/png');
    }
    requested.baked=result.baked={png,variationPng:result.variation.toDataURL('image/png')};
    return {...result.baked,cells};
  }
  // The caller has already projected the face. Its coordinates are metres
  // for walls and sheet units for floors. Keep the pattern origin at (0,0)
  // in that frame even when drawing a clipped portion of a room.
  function iso(id,ctx,{points,metresPerUnit=1,pxPerM=64},{look,seed=1,opacity=1}){
    const tile=raster(id,{look,seed,span:4,pxPerM:Math.min(pxPerM,128/records.get(id).period_m)});
    const scale=tile.periodM/(metresPerUnit*tile.sizePx);
    ctx.save();
    ctx.beginPath();
    points.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y));
    ctx.closePath();
    ctx.scale(scale,scale);
    ctx.globalAlpha*=opacity;
    ctx.fillStyle=ctx.createPattern(tile.canvas,'repeat');
    ctx.fill();
    ctx.restore();
  }
  install({raster,vector,variation,iso,bake});
  if (typeof module !== 'undefined' && module.exports) register(require('./materials/catalogue.json'));
  return {validate, register, registerCityVectors, ready, resolve, list, install, valueNoise, fbm, colours, paint, raster:draw('raster'), vector:draw('vector'),
    variation:draw('variation'), iso:draw('iso'), bake:draw('bake')};
});
