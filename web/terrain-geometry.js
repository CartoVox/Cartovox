/* Continuous relief surfaces in a rectangular landscape or a closed planet.
 * Geometry uses saved elevations. Surface smoothing never changes source data. */
(function (root, factory) {
  const source = typeof module !== 'undefined' && module.exports ? require('./voxel-geometry.js') : root.AtlasVoxelGeometry;
  const api = Object.freeze(factory(source));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasTerrainGeometry = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (source) {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const wrap = (v, size) => ((v % size) + size) % size;
  const {fullWorld, sampling} = source;
  /* Tight scene bounds preserve depth precision between shallow land and
     water. Compute in the camera's viewing direction, including a panned or
     horizon-offset view, rather than assuming the camera aims at the origin. */
  function clipRange(mesh, position, direction) {
    const planet = mesh.surface === 'planet';
    const centreY = planet ? 0 : (mesh.base + mesh.max) / 2;
    const extent = planet
      ? Math.max(mesh.radius + mesh.max, (mesh.radius + Math.max(0, mesh.max * .4)) * 1.035) + 1
      : Math.hypot(mesh.width / 2, mesh.depth / 2, (mesh.max - mesh.base) / 2 + mesh.quantum) + 1;
    const depth = -position.x * direction.x + (centreY - position.y) * direction.y - position.z * direction.z;
    const near = Math.max(.05, depth - extent);
    return {near, far: Math.max(near + 1, depth + extent)};
  }
  function normals(position, index, sphere, w, h) {
    const result = new Float32Array(position.length);
    for (let i=0;i<index.length;i+=3) {
      const a=index[i]*3,b=index[i+1]*3,c=index[i+2]*3;
      const ax=position[b]-position[a],ay=position[b+1]-position[a+1],az=position[b+2]-position[a+2];
      const bx=position[c]-position[a],by=position[c+1]-position[a+1],bz=position[c+2]-position[a+2];
      const nx=ay*bz-az*by,ny=az*bx-ax*bz,nz=ax*by-ay*bx;
      for (const j of [a,b,c]) {result[j]+=nx;result[j+1]+=ny;result[j+2]+=nz;}
    }
    if (sphere) {
      // Share normals at the duplicated seam; a pole has one radial normal.
      for (let z=1;z<h;z++) {
        const a=z*(w+1)*3,b=(z*(w+1)+w)*3;
        for(let k=0;k<3;k++) result[a+k]=result[b+k]=result[a+k]+result[b+k];
      }
      for(const z of [0,h]) for(let x=0;x<=w;x++) {
        const i=(z*(w+1)+x)*3;result[i]=0;result[i+1]=z===0?1:-1;result[i+2]=0;
      }
    }
    for(let i=0;i<result.length;i+=3) {
      const length=Math.hypot(result[i],result[i+1],result[i+2]) || 1;
      result[i]/=length;result[i+1]/=length;result[i+2]/=length;
    }
    return result;
  }
  function build(data, options = {}) {
    source.validate(data);
    const sphere = options.surface === 'planet';
    if (sphere && !fullWorld(data)) throw new Error(t('Planet view requires a whole-world sample.'));
    const w=data.width,h=data.height,columns=w*h,stride=w+1,count=stride*(h+1);
    const cell=160/Math.max(w,h), radius=sphere?50:0;
    const metersToScene=sphere?.0002:source.landscapeScale(data);
    const film=sphere?1:Math.min(1,metersToScene/.0012);
    const scale=metersToScene*clamp(Number(options.relief)||1,.25,4);
    const sample=sampling(data,options.smoothness ?? .35), f=data.fields;
    const nodeHeights=new Float32Array(count), levels=new Float32Array(columns);
    // The water surface sits a fixed distance above the datum so it cannot
    // z-fight with flat coasts. Land is never displayed below that surface:
    // a 20 m coastal plain is low, not drowned. The inspector still reports
    // the saved elevation.
    const waterLevel=sphere?.008:.015*film;
    const display=e=>(options.seafloor===false&&e<=0?-250:e)*scale;
    const shown=e=>e>0?Math.max(display(e),waterLevel+.002*film):display(e);
    for(let i=0;i<columns;i++) levels[i]=shown(sample.heights[i]);
    const colors=[0,1,2].map(()=>new Float32Array(columns));
    for(let i=0;i<columns;i++) source.color(data,i,options.mode||'natural').forEach((v,k)=>{colors[k][i]=v;});
    // Keep the original cell colours for fragment sampling. Averaging them
    // onto mesh corners and interpolating those corners again blurred each
    // biome boundary and erased small river/lake colour cues.
    const textureWidth=w+2, textureHeight=h+2, pixels=new Uint8Array(textureWidth*textureHeight*4);
    const categorical=['biomes','realms'].includes(options.mode||'natural');
    for(let z=0;z<textureHeight;z++)for(let x=0;x<textureWidth;x++){
      const row=clamp(z-1,0,h-1), col=fullWorld(data)?wrap(x-1,w):clamp(x-1,0,w-1), i=row*w+col;
      let rgb=colors.map(c=>c[i]);
      if(options.inland!==false&&f.elevation[i]>0&&(f.lake[i]||f.is_river[i])&&['natural','biomes'].includes(options.mode||'natural')){
        const amount=f.lake[i]?.65:.3;
        rgb=rgb.map((v,k)=>v*(1-amount)+[62,123,135][k]*amount);
      }
      pixels.set([...rgb.map(v=>Math.round(clamp(v,0,255))),255],(z*textureWidth+x)*4);
    }
    if(sphere){
      for(const row of [0,1,h,h+1]){
        const sums=[0,0,0];
        for(let x=1;x<=w;x++)for(let k=0;k<3;k++)sums[k]+=pixels[(row*textureWidth+x)*4+k]/w;
        for(let x=0;x<textureWidth;x++)pixels.set([...sums.map(Math.round),255],(row*textureWidth+x)*4);
      }
    }
    const buffers=()=>({position:new Float32Array(count*3),normal:null,color:new Float32Array(count*3)});
    const terrain=buffers(), water=buffers();
    water.normal = new Float32Array(count*3);
    const indices=new Uint32Array(w*(h-(sphere?1:0))*6);
    let cursor=0,min=0,max=0;
    const polar = [0,0], polarColors = [[0,0,0],[0,0,0]];
    if(sphere) for(let x=0;x<w;x++) for(const pole of [0,1]) {
      const i=(pole===0?0:h-1)*w+x;
      polar[pole]+=sample.heights[i]/w;
      for(let k=0;k<3;k++) polarColors[pole][k]+=colors[k][i]/w;
    }
    for(let z=0;z<=h;z++) for(let x=0;x<=w;x++) {
      const i=z*stride+x, sx=x-.5,sz=z-.5;
      const e=sphere&&(z===0||z===h)?polar[z===0?0:1]:sample.bilinear(sample.heights,sx,sz);
      const y=shown(e);
      if(!Number.isFinite(y)||Math.abs(y)>500) throw new Error(t('Elevation exceeds the 3D display range.'));
      min=Math.min(min,y);max=Math.max(max,y);nodeHeights[i]=y;
      let direction=[0,1,0];
      if(sphere) {
        const latitude=Math.PI/2-z/h*Math.PI,longitude=(x===w?-Math.PI:-Math.PI+x/w*Math.PI*2);
        direction=z===0?[0,1,0]:z===h?[0,-1,0]:[Math.cos(latitude)*Math.sin(longitude),Math.sin(latitude),Math.cos(latitude)*Math.cos(longitude)];
        if(radius+y<radius*.6) throw new Error(t('Seafloor depth exceeds the planet display range.'));
        terrain.position.set(direction.map(v=>v*(radius+y)),i*3);
        water.position.set(direction.map(v=>v*(radius+waterLevel)),i*3);
      } else {
        terrain.position.set([(x-w/2)*cell,y,(z-h/2)*cell],i*3);
        water.position.set([(x-w/2)*cell,waterLevel,(z-h/2)*cell],i*3);
      }
      let rgb=colors.map(c=>sample.bilinear(c,sx,sz));
      if(sphere&&(z===0||z===h)) {
        rgb=polarColors[z===0?0:1];
      }
      const nearest=clamp(Math.floor(sz+.5),0,h-1)*w+(sphere?wrap(Math.floor(sx+.5),w):clamp(Math.floor(sx+.5),0,w-1));
      if(!(sphere&&(z===0||z===h))&&options.inland!==false&&e>0&&(f.lake[nearest]||f.is_river[nearest])&&['natural','biomes'].includes(options.mode||'natural')) {
        const amount=f.lake[nearest]?.65:.3;
        rgb=rgb.map((v,k)=>v*(1-amount)+[62,123,135][k]*amount);
      }
      terrain.color.set(rgb.map(v=>source.linear(v/255)),i*3);
      const coast=Math.exp(Math.min(e,0)/700);
      const waterRgb=[14,53,78].map((v,k)=>v+( [73,157,166][k]-v)*coast);
      water.color.set(waterRgb.map(v=>source.linear(v/255)),i*3);
      water.normal.set(direction,i*3);
      if(x<w&&z<h) {
        const a=i,b=i+1,c=i+stride,d=c+1;
        if(!sphere||z>0) {indices.set([a,c,b],cursor);cursor+=3;}
        if(!sphere||z<h-1) {indices.set([b,c,d],cursor);cursor+=3;}
      }
    }
    terrain.index=indices;water.index=indices;
    terrain.normal=normals(terrain.position,indices,sphere,w,h);
    const base=min-.55*film;
    let skirt=null;
    if(!sphere) {
      const perimeter=[];
      for(let x=0;x<w;x++) perimeter.push(x);
      for(let z=0;z<h;z++) perimeter.push(z*stride+w);
      for(let x=w;x>0;x--) perimeter.push(h*stride+x);
      for(let z=h;z>0;z--) perimeter.push(z*stride);
      const n=perimeter.length;
      skirt={position:new Float32Array(n*18),normal:new Float32Array(n*18),color:new Float32Array(n*18)};
      for(let i=0;i<n;i++) {
        const a=perimeter[i]*3,b=perimeter[(i+1)%n]*3;
        const topA=Array.from(terrain.position.slice(a,a+3)),topB=Array.from(terrain.position.slice(b,b+3));
        const lowA=[topA[0],base,topA[2]],lowB=[topB[0],base,topB[2]];
        topA[1]=Math.max(waterLevel,topA[1]);topB[1]=Math.max(waterLevel,topB[1]);
        const length=Math.hypot(topB[0]-topA[0],topB[2]-topA[2]);
        const normal=[(topB[2]-topA[2])/length,0,-(topB[0]-topA[0])/length];
        [topA,topB,lowB,topA,lowB,lowA].forEach((v,k)=>{
          skirt.position.set(v,i*18+k*3);skirt.normal.set(normal,i*18+k*3);
          skirt.color.set([.095,.091,.075],i*18+k*3);
        });
      }
    }
    return {surface:sphere?'planet':'smooth',terrain,water,skirt,levels,nodeHeights,cell,
      surfaceColour:{pixels,width:textureWidth,height:textureHeight,sourceWidth:w,sourceHeight:h,categorical,wrapX:fullWorld(data)},
      quantum:.4*film,base,max,min,radius,scale,width:w*cell,depth:h*cell,faces:indices.length/3,
      columns,waterCount:columns};
  }
  function cellAt(data, mesh, point) {
    if(mesh.surface!=='planet') return source.cellAt(data,mesh.cell,point);
    const r=Math.hypot(point.x,point.y,point.z);
    if(!r) return null;
    const lat=Math.asin(clamp(point.y/r,-1,1))*180/Math.PI;
    const lon=Math.atan2(point.x,point.z)*180/Math.PI;
    const x=wrap(Math.floor((lon+180)/360*data.width),data.width);
    const z=clamp(Math.floor((90-lat)/180*data.height),0,data.height-1);
    return {x,z,index:z*data.width+x,lat:90-(data.source_rows[z]+.5)/data.source_height*180,
      lon:-180+(data.source_columns[x]+.5)/data.source_width*360};
  }
  return {build,cellAt,sampling,fullWorld,clipRange};
}));
